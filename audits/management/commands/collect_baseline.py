import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from audits.adapter import OpenAIChatAdapter, ProviderError
from audits.baseline_store import build_baseline_payload, load_file_baseline, save_baseline_payload
from audits.features import extract_behavior_features
from audits.fixtures import MVP_TEST_SET_VERSION
from audits.models import TestCase
from audits.params import DEFAULT_CALL_PARAMS, params_hash
from audits.scoring import score_assertion


class Command(BaseCommand):
    help = "Collect a baseline JSON file from an OpenAI-compatible official endpoint."

    def add_arguments(self, parser):
        parser.add_argument("--provider", default="openai")
        parser.add_argument("--model", default=settings.OFFICIAL_BASELINE_MODEL)
        parser.add_argument("--base-url", default=settings.OFFICIAL_BASELINE_BASE_URL)
        parser.add_argument("--api-key", default=settings.OFFICIAL_BASELINE_API_KEY)
        parser.add_argument("--runs-per-case", type=int, default=5)
        parser.add_argument("--timeout", type=int, default=120)
        parser.add_argument("--max-retries", type=int, default=2)
        parser.add_argument("--retry-delay", type=float, default=2.0)
        parser.add_argument("--resume", action="store_true")
        parser.add_argument("--concurrency", type=int, default=1)

    def handle(self, *args, **options):
        api_key = options["api_key"]
        if not api_key:
            raise CommandError("Missing --api-key or OFFICIAL_BASELINE_API_KEY.")
        if options["runs_per_case"] < 1:
            raise CommandError("--runs-per-case must be at least 1.")

        adapter = OpenAIChatAdapter(options["base_url"], api_key, timeout=options["timeout"])
        call_params = dict(DEFAULT_CALL_PARAMS)
        phash = params_hash(call_params)
        payload = self._payload_for_options(options, phash)
        test_cases = list(TestCase.objects.filter(is_active=True).order_by("id"))
        tasks = self._pending_tasks(payload, test_cases, options["runs_per_case"], phash)
        expected = len(test_cases) * options["runs_per_case"]
        self.stdout.write(f"Pending baseline calls: {len(tasks)}")
        lock = Lock()

        try:
            if options["concurrency"] <= 1:
                for test_case, run_index in tasks:
                    row = self._collect_one(adapter, options["model"], test_case, run_index, call_params, phash, options)
                    with lock:
                        self._record_result(payload, row)
                        self._write_case_progress(payload, test_case.name, phash, options["runs_per_case"])
            else:
                completed_since_progress = 0
                with ThreadPoolExecutor(max_workers=options["concurrency"]) as executor:
                    futures = {
                        executor.submit(
                            self._collect_one,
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
                        test_case = futures[future]
                        row = future.result()
                        with lock:
                            self._record_result(payload, row)
                            completed_since_progress += 1
                            if completed_since_progress >= options["concurrency"]:
                                completed_since_progress = 0
                                self._write_total_progress(payload, phash, expected)
                            self._write_case_progress(payload, test_case.name, phash, options["runs_per_case"])

            actual = self._count_results(payload, phash)
            if actual != expected:
                raise CommandError(f"Baseline incomplete: collected {actual}/{expected}.")
        except Exception as exc:
            payload["is_active"] = False
            payload["last_error"] = str(exc)
            save_baseline_payload(payload)
            raise CommandError(f"Baseline collection failed; file left inactive. {exc}") from exc

        payload["is_active"] = True
        payload["last_error"] = ""
        save_baseline_payload(payload)
        self.stdout.write(self.style.SUCCESS(f"Created baseline file for {options['model']}."))

    def _payload_for_options(self, options, phash):
        payload = None
        existing_active = load_file_baseline(
            model_id=options["model"],
            required_runs_per_case=1,
            test_set_version=MVP_TEST_SET_VERSION,
        )
        if options["resume"]:
            payload = existing_active
            if not payload:
                inactive_payload = self._load_inactive_payload(options["model"])
                if inactive_payload:
                    self.stdout.write(f"Resuming baseline file for {options['model']}.")
                    payload = inactive_payload
        if payload is None:
            if existing_active and int(existing_active.get("runs_per_case") or 0) > options["runs_per_case"]:
                raise CommandError(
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
            payload["created_at"] = timezone.now().isoformat()
            payload["last_error"] = ""
        if payload.get("model_id") != options["model"]:
            raise CommandError("Existing baseline file does not match requested model.")
        if payload.get("test_set_version") != MVP_TEST_SET_VERSION:
            raise CommandError("Existing baseline file uses a different test set version.")
        if int(payload.get("runs_per_case") or 0) != options["runs_per_case"]:
            raise CommandError("Existing baseline file uses a different runs-per-case setting.")
        payload["is_active"] = False
        payload["params_hash"] = phash
        save_baseline_payload(payload)
        return payload

    def _load_inactive_payload(self, model_id):
        from audits.baseline_store import baseline_dir, baseline_path

        path = baseline_path(model_id)
        if not path.exists():
            return None
        import json

        payload = json.loads(path.read_text())
        if payload.get("is_active") is True:
            return None
        payload["source"] = "file"
        payload["file"] = str(path.relative_to(baseline_dir()))
        return payload

    def _pending_tasks(self, payload, test_cases, runs_per_case, phash):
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

    def _collect_one(self, adapter, model, test_case, run_index, call_params, phash, options):
        response = self._chat_completion_with_retry(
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

    def _record_result(self, payload, row):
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

    def _count_results(self, payload, phash):
        return sum(1 for row in payload.get("results") or [] if row.get("params_hash") == phash)

    def _write_case_progress(self, payload, test_case_name, phash, runs_per_case):
        case_count = sum(
            1
            for row in payload.get("results") or []
            if row.get("test_case_name") == test_case_name and row.get("params_hash") == phash
        )
        if case_count == runs_per_case:
            self.stdout.write(f"Collected {test_case_name} {case_count}/{runs_per_case}")

    def _write_total_progress(self, payload, phash, expected):
        actual = self._count_results(payload, phash)
        self.stdout.write(f"Progress {actual}/{expected}")

    def _chat_completion_with_retry(self, adapter, model, prompt, call_params, max_retries, retry_delay):
        last_exc = None
        for attempt in range(max_retries + 1):
            try:
                return adapter.chat_completion(model, prompt, call_params)
            except ProviderError as exc:
                if self._is_non_retryable_provider_error(exc):
                    raise
                last_exc = exc
                if attempt >= max_retries:
                    break
                self.stdout.write(f"Provider error on attempt {attempt + 1}; retrying.")
                time.sleep(retry_delay * (attempt + 1))
        raise last_exc

    def _is_non_retryable_provider_error(self, exc):
        message = str(exc)
        non_retryable_markers = [
            "400 Bad Request",
            "401 Unauthorized",
            "402 Payment Required",
            "403 Forbidden",
            "404 Not Found",
        ]
        return any(marker in message for marker in non_retryable_markers)
