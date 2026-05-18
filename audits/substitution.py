import json
from pathlib import Path

from audits.crypto import encrypt_api_key
from audits.models import AuditJob, now_utc
from audits.runner import estimate_job, run_job
from audits.store import (
    create_endpoint,
    create_job,
    get_job,
    list_findings_for_job,
    list_returned_models_for_job,
    save_endpoint,
    save_job,
)


def run_substitution_experiment(options):
    rows = _matrix_rows(options)
    summaries = []
    for index, row in enumerate(rows, start=1):
        try:
            summaries.append(_run_one(options, row, index))
        except Exception as exc:
            summaries.append(
                {
                    "index": index,
                    "claimed_model": row.get("claimed_model") or row.get("claimed"),
                    "request_model": row.get("request_model") or row.get("request"),
                    "status": "failed",
                    "error": str(exc),
                }
            )
    return summaries


def _matrix_rows(options):
    if options.get("matrix_file"):
        payload = json.loads(Path(options["matrix_file"]).read_text())
        if not isinstance(payload, list):
            raise ValueError("--matrix-file must contain a JSON list.")
        return payload
    if not options.get("claimed_model") or not options.get("request_model"):
        raise ValueError("Provide --claimed-model and --request-model, or --matrix-file.")
    return [
        {
            "claimed_model": options["claimed_model"],
            "request_model": options["request_model"],
        }
    ]


def _run_one(options, row, index):
    claimed_model = row.get("claimed_model") or row.get("claimed")
    request_model = row.get("request_model") or row.get("request") or claimed_model
    if not claimed_model:
        raise ValueError("Matrix row is missing claimed_model.")
    if not options.get("api_key"):
        raise ValueError("Missing --api-key.")

    endpoint = create_endpoint(
        session_key=options.get("session_key") or "substitution-experiment",
        base_url=options["base_url"],
        encrypted_api_key=encrypt_api_key(options["api_key"]),
        one_time_only=True,
    )
    job = create_job(
        session_key=options.get("session_key") or "substitution-experiment",
        endpoint_id=endpoint.id,
        claimed_model=claimed_model,
        request_model=request_model or "",
        audit_mode=options.get("mode") or "standard",
        status=AuditJob.STATUS_PENDING,
    )
    job = estimate_job(job)
    if not job.has_baseline:
        job.status = AuditJob.STATUS_FAILED
        job.error_message = job.error_message or "No matching active baseline is available."
        job.completed_at = now_utc()
        endpoint.destroy_key()
        save_endpoint(endpoint)
        job = save_job(job)
        return _summary(index, job, error=job.error_message)

    job.confirmed_at = now_utc()
    job.status = AuditJob.STATUS_RUNNING
    save_job(job)
    run_job(job.id)
    return _summary(index, get_job(job.id))


def _summary(index, job, error=None):
    findings = list_findings_for_job(job.id) if job else []
    similarity = (job.similarity_summary or {}) if job else {}
    return {
        "index": index,
        "job_id": job.id if job else None,
        "status": job.status if job else "failed",
        "claimed_model": job.claimed_model if job else "",
        "request_model": job.effective_request_model if job else "",
        "score": job.final_score if job else None,
        "risk": job.risk_level if job else "",
        "risk_type": job.suspected_risk_type if job else "",
        "dimension_scores": {
            "capability": job.capability_score,
            "behavioral": job.behavioral_score,
            "long_context": job.long_context_score,
            "json": job.json_score,
            "consistency": job.consistency_score,
            "latency": job.latency_score,
            "metadata": job.metadata_score,
        }
        if job
        else {},
        "nearest_candidate": similarity.get("nearest_model") or "",
        "nearest_gap": similarity.get("nearest_gap") or 0,
        "returned_model": ", ".join(list_returned_models_for_job(job.id)) if job else "",
        "top_findings": [
            {
                "type": finding.finding_type,
                "severity": finding.severity,
                "risk_type_hint": finding.risk_type_hint,
                "description": finding.description,
            }
            for finding in findings[:5]
        ],
        "error": error or (job.error_message if job else ""),
    }
