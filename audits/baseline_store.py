import json
import statistics
from pathlib import Path
from urllib.parse import quote

from django.conf import settings

from .fixtures import MVP_TEST_SET_VERSION
from .models import BaselineResult, BaselineSnapshot


BASELINE_SCHEMA_VERSION = 1


def baseline_dir():
    path = Path(getattr(settings, "BASELINE_DIR", settings.BASE_DIR / "baselines"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def baseline_relpath(model_id):
    parts = [quote(part, safe="._-") for part in model_id.split("/") if part]
    if not parts:
        parts = ["misc", "unknown"]
    elif len(parts) == 1:
        parts = ["misc", parts[0]]
    parts[-1] = f"{parts[-1]}.json"
    return Path(*parts)


def baseline_path(model_id):
    return baseline_dir() / baseline_relpath(model_id)


def baseline_key(ref):
    source = ref.get("source")
    if source == "file":
        return f"file:{ref.get('file') or ref.get('model_id')}"
    return f"db:{ref.get('snapshot_id')}"


def load_file_baseline(model_id=None, required_runs_per_case=1, test_set_version=MVP_TEST_SET_VERSION, relpath=None):
    path = baseline_dir() / relpath if relpath else baseline_path(model_id or "")
    if not path.exists():
        return None
    payload = json.loads(path.read_text())
    if payload.get("schema_version") != BASELINE_SCHEMA_VERSION:
        return None
    if payload.get("is_active") is not True:
        return None
    if test_set_version and payload.get("test_set_version") != test_set_version:
        return None
    if int(payload.get("runs_per_case") or 0) < required_runs_per_case:
        return None
    ref = dict(payload)
    ref["source"] = "file"
    ref["file"] = str(path.relative_to(baseline_dir()))
    ref["result_count"] = len(ref.get("results") or [])
    ref["key"] = baseline_key(ref)
    return ref


def list_file_baselines(required_runs_per_case=1, test_set_version=MVP_TEST_SET_VERSION):
    refs = []
    for path in baseline_dir().rglob("*.json"):
        relpath = path.relative_to(baseline_dir())
        ref = load_file_baseline(
            required_runs_per_case=required_runs_per_case,
            test_set_version=test_set_version,
            relpath=relpath,
        )
        if ref:
            refs.append(ref)
    return sorted(refs, key=lambda item: item.get("model_id", ""))


def db_baseline_ref(snapshot):
    return {
        "source": "database",
        "snapshot_id": snapshot.id,
        "official_provider": snapshot.official_provider,
        "model_id": snapshot.model_id,
        "model_version_label": snapshot.model_version_label,
        "test_set_version": snapshot.test_set_version,
        "runs_per_case": snapshot.runs_per_case,
        "created_at": snapshot.created_at.isoformat(),
        "result_count": BaselineResult.objects.filter(snapshot=snapshot).count(),
        "key": f"db:{snapshot.id}",
    }


def matching_baseline(model_id, required_runs_per_case=1, test_set_version=MVP_TEST_SET_VERSION):
    file_ref = load_file_baseline(
        model_id=model_id,
        required_runs_per_case=required_runs_per_case,
        test_set_version=test_set_version,
    )
    if file_ref:
        return file_ref
    snapshot = (
        BaselineSnapshot.objects.filter(
            is_active=True,
            model_id=model_id,
            test_set_version=test_set_version,
            runs_per_case__gte=required_runs_per_case,
        )
        .exclude(official_provider="fixture")
        .order_by("-created_at")
        .first()
    )
    return db_baseline_ref(snapshot) if snapshot else None


def candidate_baselines(required_runs_per_case=1, test_set_version=MVP_TEST_SET_VERSION):
    file_refs = list_file_baselines(
        required_runs_per_case=required_runs_per_case,
        test_set_version=test_set_version,
    )
    seen_models = {ref["model_id"] for ref in file_refs}
    db_refs = [
        db_baseline_ref(snapshot)
        for snapshot in BaselineSnapshot.objects.filter(
            is_active=True,
            test_set_version=test_set_version,
            runs_per_case__gte=required_runs_per_case,
        )
        .exclude(official_provider="fixture")
        .order_by("model_id")
        if snapshot.model_id not in seen_models
    ]
    return file_refs + db_refs


def serialize_baseline_ref(ref):
    if not ref:
        return {}
    keep = [
        "source",
        "snapshot_id",
        "official_provider",
        "model_id",
        "model_version_label",
        "test_set_version",
        "runs_per_case",
        "created_at",
        "result_count",
        "file",
        "params_hash",
    ]
    return {key: ref.get(key) for key in keep if ref.get(key) not in [None, ""]}


def resolve_job_baseline(job):
    metadata = job.baseline_metadata or {}
    if metadata.get("source") == "file":
        ref = load_file_baseline(
            model_id=metadata.get("model_id") or job.claimed_model,
            required_runs_per_case=job.runs_per_case or 1,
            test_set_version=metadata.get("test_set_version") or job.test_set_version or MVP_TEST_SET_VERSION,
            relpath=metadata.get("file"),
        )
        if ref:
            return ref
    elif metadata.get("source") == "database" and metadata.get("snapshot_id"):
        snapshot = BaselineSnapshot.objects.filter(id=metadata["snapshot_id"]).first()
        if snapshot:
            return db_baseline_ref(snapshot)
    if job.baseline_snapshot_id:
        return db_baseline_ref(job.baseline_snapshot)
    return matching_baseline(
        job.claimed_model,
        required_runs_per_case=job.runs_per_case or 1,
        test_set_version=job.test_set_version or MVP_TEST_SET_VERSION,
    )


def baseline_label(ref):
    if not ref:
        return ""
    return ref.get("model_version_label") or ref.get("model_id") or ""


def baseline_result_rows(ref, test_case=None, params_hash=None):
    if not ref:
        return []
    if ref.get("source") == "file":
        rows = ref.get("results") or []
        if test_case is not None:
            rows = [row for row in rows if row.get("test_case_name") == test_case.name]
        if params_hash is not None:
            rows = [row for row in rows if row.get("params_hash") == params_hash]
        return rows
    queryset = BaselineResult.objects.filter(snapshot_id=ref["snapshot_id"])
    if test_case is not None:
        queryset = queryset.filter(test_case=test_case)
    if params_hash is not None:
        queryset = queryset.filter(params_hash=params_hash)
    return list(
        queryset.values(
            "run_index",
            "params_hash",
            "response_text",
            "raw_response",
            "usage",
            "ttft_ms",
            "tokens_per_second",
            "behavior_features",
            "score",
        )
    )


def baseline_result_count(ref, params_hash=None):
    if not ref:
        return 0
    if ref.get("source") == "file":
        rows = ref.get("results") or []
        if params_hash is not None:
            rows = [row for row in rows if row.get("params_hash") == params_hash]
        return len(rows)
    queryset = BaselineResult.objects.filter(snapshot_id=ref["snapshot_id"])
    if params_hash is not None:
        queryset = queryset.filter(params_hash=params_hash)
    return queryset.count()


def baseline_average(ref, test_case, params_hash=None):
    scores = [row.get("score") for row in baseline_result_rows(ref, test_case=test_case, params_hash=params_hash)]
    scores = [score for score in scores if score is not None]
    return statistics.mean(scores) if scores else None


def first_baseline_response_text(ref, test_case, params_hash=None):
    rows = sorted(
        baseline_result_rows(ref, test_case=test_case, params_hash=params_hash),
        key=lambda item: item.get("run_index", 0),
    )
    if not rows:
        return ""
    return rows[0].get("response_text") or ""


def build_baseline_payload(provider, model_id, test_set_version, runs_per_case, params_hash, results):
    return {
        "schema_version": BASELINE_SCHEMA_VERSION,
        "is_active": False,
        "official_provider": provider,
        "model_id": model_id,
        "model_version_label": f"{provider} {model_id}",
        "test_set_version": test_set_version,
        "runs_per_case": runs_per_case,
        "params_hash": params_hash,
        "created_at": "",
        "results": list(results),
    }


def save_baseline_payload(payload):
    path = baseline_path(payload["model_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    payload_to_write = {key: value for key, value in payload.items() if key not in {"source", "file", "result_count", "key"}}
    tmp_path.write_text(json.dumps(payload_to_write, indent=2, ensure_ascii=False))
    tmp_path.replace(path)
    return path


def export_snapshot_to_file(snapshot):
    results = []
    for result in BaselineResult.objects.filter(snapshot=snapshot).select_related("test_case").order_by("test_case_id", "run_index"):
        results.append(
            {
                "test_case_name": result.test_case.name,
                "test_case_id": result.test_case_id,
                "run_index": result.run_index,
                "params_hash": result.params_hash,
                "response_text": result.response_text,
                "usage": result.usage,
                "ttft_ms": result.ttft_ms,
                "tokens_per_second": result.tokens_per_second,
                "behavior_features": result.behavior_features,
                "score": result.score,
            }
        )
    params_hash_value = results[0]["params_hash"] if results else ""
    payload = build_baseline_payload(
        provider=snapshot.official_provider,
        model_id=snapshot.model_id,
        test_set_version=snapshot.test_set_version,
        runs_per_case=snapshot.runs_per_case,
        params_hash=params_hash_value,
        results=results,
    )
    payload["is_active"] = snapshot.is_active
    payload["created_at"] = snapshot.created_at.isoformat()
    return save_baseline_payload(payload)
