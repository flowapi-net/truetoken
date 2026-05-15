from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .adapter import OpenAIChatAdapter, ProviderError
from .baseline_store import (
    baseline_result_count,
    matching_baseline as find_matching_baseline,
    resolve_job_baseline,
    serialize_baseline_ref,
)
from .crypto import decrypt_api_key
from .features import extract_behavior_features
from .fixtures import MVP_TEST_SET_VERSION
from .judge import JudgeUnavailable, judge_is_configured, judge_response, should_judge
from .models import AuditFinding, AuditJob, AuditResult, TestCase
from .params import DEFAULT_CALL_PARAMS, params_hash
from .scoring import score_assertion, score_job


REQUEST_PRICE_ESTIMATE = Decimal("0.0025")
MODE_CONFIG = {
    "quick": {"runs_per_case": 1, "cost_cap": Decimal("1.0000"), "seconds": "4-8 min"},
    "standard": {"runs_per_case": 5, "cost_cap": Decimal("8.0000"), "seconds": "15-30 min"},
}


def estimate_job(job):
    active_tests = TestCase.objects.filter(is_active=True).count()
    config = MODE_CONFIG.get(job.audit_mode, MODE_CONFIG["quick"])
    runs_per_case = config["runs_per_case"]
    total_requests = active_tests * runs_per_case
    job.total_tests = total_requests
    job.runs_per_case = runs_per_case
    job.request_budget = total_requests
    job.token_budget = total_requests * 1200
    job.cost_budget_usd = config["cost_cap"]
    job.estimated_cost_usd = min(Decimal(total_requests) * REQUEST_PRICE_ESTIMATE, job.cost_budget_usd)
    job.test_set_version = MVP_TEST_SET_VERSION
    job.judge_enabled = judge_is_configured()
    baseline_ref = find_matching_baseline(job.claimed_model, required_runs_per_case=runs_per_case)
    job.baseline_metadata = serialize_baseline_ref(baseline_ref)
    if baseline_ref and baseline_ref.get("source") == "database":
        job.baseline_snapshot_id = baseline_ref["snapshot_id"]
    else:
        job.baseline_snapshot = None
    job.status = AuditJob.STATUS_AWAITING_CONFIRMATION
    if not baseline_ref:
        job.error_message = (
            f"No active real baseline found for model '{job.claimed_model}' with "
            f"{runs_per_case} run(s) per case. Run collect_baseline first."
        )
    else:
        job.error_message = ""
    job.save()
    return job


def matching_baseline(model_id, required_runs_per_case=1):
    return find_matching_baseline(model_id, required_runs_per_case=required_runs_per_case, test_set_version=MVP_TEST_SET_VERSION)


def run_next_job():
    with transaction.atomic():
        job = (
            AuditJob.objects.select_for_update(skip_locked=True)
            .filter(status=AuditJob.STATUS_AWAITING_CONFIRMATION, confirmed_at__isnull=False)
            .order_by("created_at")
            .first()
        )
        if not job:
            return None
        if not resolve_job_baseline(job):
            fail_job(job, "No matching active baseline snapshot is available for this model.")
            return job
        job.status = AuditJob.STATUS_RUNNING
        job.started_at = timezone.now()
        job.save(update_fields=["status", "started_at"])
    run_job(job.id)
    return job


def run_job(job_id):
    job = AuditJob.objects.select_related("endpoint", "baseline_snapshot").get(id=job_id)
    endpoint = job.endpoint
    if not endpoint or not endpoint.encrypted_api_key:
        fail_job(job, "API key is unavailable for this audit job.")
        return

    api_key = decrypt_api_key(endpoint.encrypted_api_key)
    adapter = OpenAIChatAdapter(endpoint.base_url, api_key)
    tests = list(TestCase.objects.filter(is_active=True).order_by("id"))
    call_params = dict(DEFAULT_CALL_PARAMS)
    phash = params_hash(call_params)
    baseline_ref = resolve_job_baseline(job)
    if not baseline_ref:
        fail_job(job, "No matching active baseline is available for this model.")
        return
    if not job.baseline_metadata:
        job.baseline_metadata = serialize_baseline_ref(baseline_ref)
        job.save(update_fields=["baseline_metadata"])
    baseline_count = baseline_result_count(baseline_ref, phash)
    if baseline_count < len(tests) * job.runs_per_case:
        fail_job(job, "Matching baseline is incomplete or was collected with different call parameters.")
        return
    completed = 0
    failed = 0
    stopped_for_budget = False

    try:
        for test_case in tests:
            for run_index in range(job.runs_per_case):
                if completed + failed >= (job.request_budget or len(tests) * job.runs_per_case):
                    stopped_for_budget = True
                    break
                prompt = test_case.prompt_template
                try:
                    adapter_response = adapter.chat_completion(job.effective_request_model, prompt, call_params)
                    assertion_score = score_assertion(adapter_response.response_text, test_case.assertion_config)
                    behavior_features = extract_behavior_features(adapter_response.response_text)
                    judge_score = None
                    if should_judge(test_case):
                        try:
                            judge_score, _reason = judge_response(test_case, adapter_response.response_text)
                        except JudgeUnavailable:
                            job.judge_unavailable = True
                            job.save(update_fields=["judge_unavailable"])
                    AuditResult.objects.create(
                        job=job,
                        test_case=test_case,
                        run_index=run_index,
                        prompt_rendered=prompt,
                        params_hash=phash,
                        response_text=adapter_response.response_text,
                        raw_response=adapter_response.raw_response,
                        usage=adapter_response.usage,
                        ttft_ms=adapter_response.ttft_ms,
                        tokens_per_second=adapter_response.tokens_per_second,
                        inter_token_times=adapter_response.inter_token_times_ms,
                        finish_reason=adapter_response.finish_reason,
                        model_returned=adapter_response.model_returned,
                        assertion_score=assertion_score,
                        judge_score=judge_score,
                        behavior_features=behavior_features,
                    )
                    completed += 1
                except ProviderError as exc:
                    AuditResult.objects.create(
                        job=job,
                        test_case=test_case,
                        run_index=run_index,
                        prompt_rendered=prompt,
                        params_hash=phash,
                        error_message=str(exc),
                    )
                    failed += 1
                job.completed_tests = completed
                job.failed_tests = failed
                job.save(update_fields=["completed_tests", "failed_tests"])
            if stopped_for_budget:
                break

        if stopped_for_budget:
            AuditFinding.objects.create(
                job=job,
                finding_type="budget_limit_reached",
                severity="warning",
                risk_type_hint="",
                description="The audit stopped after reaching the configured request budget.",
                evidence={"request_budget": job.request_budget, "completed": completed, "failed": failed},
                confidence=1.0,
            )
        if job.judge_unavailable:
            AuditFinding.objects.create(
                job=job,
                finding_type="judge_unavailable",
                severity="warning",
                risk_type_hint="",
                description="LLM-as-judge was unavailable for one or more judge-scored tasks, so deterministic scoring was used where possible.",
                evidence={"judge_model": settings.JUDGE_MODEL if settings.JUDGE_MODEL else ""},
                confidence=1.0,
            )

        job.status = AuditJob.STATUS_SCORING
        job.save(update_fields=["status"])
        score_job(job)
        job.status = AuditJob.STATUS_COMPLETED
        job.completed_at = timezone.now()
        job.save(update_fields=["status", "completed_at"])
    except Exception as exc:
        fail_job(job, str(exc))
    finally:
        endpoint.destroy_key()


def fail_job(job, message):
    job.status = AuditJob.STATUS_FAILED
    job.error_message = message
    job.completed_at = timezone.now()
    job.save(update_fields=["status", "error_message", "completed_at"])
    if job.endpoint:
        job.endpoint.destroy_key()
