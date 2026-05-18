import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from threading import Lock

from audits.adapter import OpenAIChatAdapter, ProviderError
from audits.baseline_store import build_baseline_payload, load_file_baseline, matching_baseline, save_baseline_payload
from audits.features import extract_behavior_features
from audits.fixtures import MVP_TEST_SET_VERSION
from audits.params import DEFAULT_CALL_PARAMS, params_hash
from audits.scoring import score_assertion
from audits.store import active_test_cases


def collect_baseline(options):
    api_key = options["api_key"]
    if not api_key:
        raise ValueError("Missing --api-key or OFFICIAL_BASELINE_API_KEY.")
    if options["runs_per_case"] < 1:
        raise ValueError("--runs-per-case must be at least 1.")

    adapter = OpenAIChatAdapter(options["base_url"], api_key, timeout=options["timeout"])
    call_params = dict(DEFAULT_CALL_PARAMS)
    phash = params_hash(call_params)
    payload = _payload_for_options(options, phash)
    test_cases = active_test_cases()
    tasks = _pending_tasks(payload, test_cases, options["runs_per_case"], phash)
    expected = len(test_cases) * options["runs_per_case"]
    lock = Lock()

    try:
        if options["concurrency"] <= 1:
            for test_case, run_index in tasks:
                row = _collect_one(adapter, options["model"], test_case, run_index, call_params, phash, options)
                with lock:
                    _record_result(payload, row)
        else:
            with ThreadPoolExecutor(max_workers=options["concurrency"]) as executor:
                futures = {
                    executor.submit(
                        _collect_one,
                        adapter,
                        options["model"],
                        test_case,
                        run_index,
                        call_params,
                        phash,
                        options,
                    ): test_case
                    for test_case, run_index in tasks
                }
                for future in as_completed(futures):
                    row = future.result()
                    with lock:
                        _record_result(payload, row)
        actual = _count_results(payload, phash)
        if actual != expected:
            raise ValueError(f"Baseline incomplete: collected {actual}/{expected}.")
    except Exception as exc:
        payload["is_active"] = False
        payload["last_error"] = str(exc)
        save_baseline_payload(payload)
        raise

    payload["is_active"] = True
    payload["last_error"] = ""
    save_baseline_payload(payload)
    return payload


def collect_baseline_batch(options):
    api_key = options["api_key"]
    if not api_key:
        raise ValueError("Missing --api-key or OFFICIAL_BASELINE_API_KEY.")
    models = _load_models(options["models_file"])
    if options.get("recollect_existing"):
        options["skip_existing"] = False

    successes = []
    failures = []
    for model_id in models:
        if options.get("skip_existing") and _has_active_baseline(model_id, options["runs_per_case"]):
            continue
        try:
            collect_baseline(
                {
                    "provider": options["provider"],
                    "model": model_id,
                    "base_url": options["base_url"],
                    "api_key": api_key,
                    "runs_per_case": options["runs_per_case"],
                    "timeout": options["timeout"],
                    "max_retries": options["max_retries"],
                    "retry_delay": options["retry_delay"],
                    "resume": options["resume"],
                    "concurrency": options["concurrency"],
                }
            )
            successes.append(model_id)
        except Exception as exc:
            failures.append({"model": model_id, "error": str(exc)})
    return {"successes": successes, "failures": failures}


def _payload_for_options(options, phash):
    payload = None
    existing_active = load_file_baseline(
        model_id=options["model"],
        required_runs_per_case=1,
        test_set_version=MVP_TEST_SET_VERSION,
    )
    if options.get("resume"):
        payload = existing_active
        if not payload:
            payload = _load_inactive_payload(options["model"])
    if payload is None:
        if existing_active and int(existing_active.get("runs_per_case") or 0) > options["runs_per_case"]:
            raise ValueError(
                "Refusing to replace an existing higher-run baseline with a lower-run baseline. "
                "Collect with the same or higher --runs-per-case."
            )
        payload = build_baseline_payload(
            provider=options["provider"],
            model_id=options["model"],
            test_set_version=MVP_TEST_SET_VERSION,
            runs_per_case=options["runs_per_case"],
            params_hash=phash,
            results=[],
        )
        payload["created_at"] = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
        payload["last_error"] = ""
    if payload.get("model_id") != options["model"]:
        raise ValueError("Existing baseline file does not match requested model.")
    if payload.get("test_set_version") != MVP_TEST_SET_VERSION:
        raise ValueError("Existing baseline file uses a different test set version.")
    if int(payload.get("runs_per_case") or 0) != options["runs_per_case"]:
        raise ValueError("Existing baseline file uses a different runs-per-case setting.")
    payload["is_active"] = False
    payload["params_hash"] = phash
    save_baseline_payload(payload)
    return payload


def _load_inactive_payload(model_id):
    from audits.baseline_store import baseline_dir, baseline_path

    path = baseline_path(model_id)
    if not path.exists():
        return None
    payload = json.loads(path.read_text())
    if payload.get("is_active") is True:
        return None
    payload["source"] = "file"
    payload["file"] = str(path.relative_to(baseline_dir()))
    return payload


def _pending_tasks(payload, test_cases, runs_per_case, phash):
    tasks = []
    existing = {
        (row.get("test_case_name"), row.get("run_index"))
        for row in (payload.get("results") or [])
        if row.get("params_hash") == phash
    }
    for test_case in test_cases:
        for run_index in range(runs_per_case):
            if (test_case.name, run_index) not in existing:
                tasks.append((test_case, run_index))
    return tasks


def _collect_one(adapter, model, test_case, run_index, call_params, phash, options):
    response = _chat_completion_with_retry(
        adapter,
        model,
        test_case.prompt_template,
        call_params,
        max_retries=options["max_retries"],
        retry_delay=options["retry_delay"],
    )
    return {
        "test_case_name": test_case.name,
        "test_case_id": test_case.id,
        "run_index": run_index,
        "params_hash": phash,
        "response_text": response.response_text,
        "usage": response.usage,
        "ttft_ms": response.ttft_ms,
        "tokens_per_second": response.tokens_per_second,
        "behavior_features": extract_behavior_features(response.response_text),
        "score": score_assertion(response.response_text, test_case.assertion_config),
    }


def _record_result(payload, row):
    results = payload.setdefault("results", [])
    existing = next(
        (
            index
            for index, current in enumerate(results)
            if current.get("test_case_name") == row["test_case_name"]
            and current.get("run_index") == row["run_index"]
            and current.get("params_hash") == row["params_hash"]
        ),
        None,
    )
    if existing is None:
        results.append(row)
    else:
        results[existing] = row
    save_baseline_payload(payload)


def _count_results(payload, phash):
    return sum(1 for row in payload.get("results") or [] if row.get("params_hash") == phash)


def _chat_completion_with_retry(adapter, model, prompt, call_params, max_retries, retry_delay):
    last_exc = None
    for attempt in range(max_retries + 1):
        try:
            return adapter.chat_completion(model, prompt, call_params)
        except ProviderError as exc:
            if _is_non_retryable_provider_error(exc):
                raise
            last_exc = exc
            if attempt >= max_retries:
                break
            time.sleep(retry_delay * (attempt + 1))
    raise last_exc


def _is_non_retryable_provider_error(exc):
    message = str(exc)
    non_retryable_markers = [
        "400 Bad Request",
        "401 Unauthorized",
        "402 Payment Required",
        "403 Forbidden",
        "404 Not Found",
    ]
    return any(marker in message for marker in non_retryable_markers)


def _load_models(models_file):
    path = Path(models_file)
    payload = json.loads(path.read_text())
    if not isinstance(payload, list):
        raise ValueError("--models-file must contain a JSON list.")
    models = []
    for item in payload:
        if isinstance(item, str):
            models.append(item)
        elif isinstance(item, dict) and item.get("model"):
            models.append(item["model"])
        elif isinstance(item, dict) and item.get("model_id"):
            models.append(item["model_id"])
    seen = set()
    deduped = []
    for model_id in models:
        if model_id not in seen:
            seen.add(model_id)
            deduped.append(model_id)
    if not deduped:
        raise ValueError("--models-file did not contain any model ids.")
    return deduped


def _has_active_baseline(model_id, runs_per_case):
    ref = matching_baseline(
        model_id=model_id,
        required_runs_per_case=runs_per_case,
        test_set_version=MVP_TEST_SET_VERSION,
    )
    return bool(ref)
