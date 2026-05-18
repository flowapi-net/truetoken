from .baseline_store import baseline_label, baseline_result_count, first_baseline_response_text, resolve_job_baseline
from .crypto import encrypt_api_key
from .forms import AuditStartForm
from .models import AuditJob
from .runner import estimate_job
from .scoring import baseline_average, why_this_score
from .store import create_endpoint, create_job, list_findings_for_job, list_results_for_job


def create_audit_job(session_key, payload):
    form = AuditStartForm(payload)
    form.full_clean()
    if not form.is_valid():
        return None, form

    endpoint = create_endpoint(
        session_key=session_key,
        base_url=form.cleaned_data["base_url"],
        encrypted_api_key=encrypt_api_key(form.cleaned_data["api_key"]),
        one_time_only=True,
    )
    job = create_job(
        session_key=session_key,
        endpoint_id=endpoint.id,
        claimed_model=form.cleaned_data["model"],
        request_model=form.cleaned_data.get("request_model") or "",
        audit_mode=form.cleaned_data["audit_mode"],
        status=AuditJob.STATUS_PENDING,
    )
    estimate_job(job)
    return job, form


def build_report_context(job):
    results = list_results_for_job(job.id)
    findings = list_findings_for_job(job.id)
    rows = representative_rows(job, results)
    baseline_ref = resolve_job_baseline(job)
    return {
        "job": job,
        "results": results,
        "rows": rows,
        "findings": findings,
        "baseline_count": baseline_result_count(baseline_ref),
        "dimension_rows": dimension_rows(job),
        "why": why_this_score(job),
        "masked_endpoint": mask_endpoint(job.endpoint.base_url if job.endpoint else ""),
        "baseline_info": baseline_info(job, baseline_ref),
    }


def representative_rows(job, results):
    rows = []
    scored = []
    baseline_ref = resolve_job_baseline(job)
    for result in results:
        baseline_score = None
        baseline_text = ""
        if baseline_ref:
            baseline_score = baseline_average(baseline_ref, result.test_case, params_hash=result.params_hash)
            baseline_text = first_baseline_response_text(baseline_ref, result.test_case, params_hash=result.params_hash)
        endpoint_score = result.judge_score if result.judge_score is not None else result.assertion_score
        gap = abs((baseline_score or 0) - (endpoint_score or 0))
        scored.append((gap, {"result": result, "baseline_score": baseline_score, "baseline_text": baseline_text}))
    for _gap, row in sorted(scored, key=lambda item: item[0], reverse=True)[:5]:
        rows.append(row)
    return rows


def dimension_rows(job):
    return [
        ("Capability Match", job.capability_score, "Primary capability and judge-assisted checks"),
        ("Behavioral Match", job.behavioral_score, "Lightweight output behavior features"),
        ("Long Context Match", job.long_context_score, "Needle and context retrieval tasks"),
        ("Tool / JSON Fidelity", job.json_score, "Structured JSON output checks"),
        ("Consistency Across Runs", job.consistency_score, "Repeated-run variance and low-score clustering"),
        ("Latency Profile", job.latency_score, "TTFT and throughput profile; auxiliary only"),
        ("API Metadata Integrity", job.metadata_score, "usage, finish_reason, and model fields"),
    ]


def mask_endpoint(base_url):
    if not base_url:
        return ""
    try:
        from urllib.parse import urlparse

        parsed = urlparse(base_url)
        host = parsed.netloc
        parts = host.split(".")
        if len(parts) >= 2:
            host = f"{parts[0][:3]}****.{parts[-1]}"
        return f"{parsed.scheme}://{host}{parsed.path}"
    except Exception:
        return "masked endpoint"


def baseline_info(job, ref=None):
    ref = ref or resolve_job_baseline(job)
    if not ref:
        return {}
    return {
        "label": baseline_label(ref),
        "created_at": ref.get("created_at", ""),
        "result_count": baseline_result_count(ref),
        "source": ref.get("source", ""),
        "model_id": ref.get("model_id", ""),
    }
