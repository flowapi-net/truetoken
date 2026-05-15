import json

from django.http import Http404, JsonResponse
from django.views.decorators.http import require_POST

from .adapter import OpenAIChatAdapter, ProviderError
from .baseline_store import baseline_label, baseline_result_count, first_baseline_response_text, resolve_job_baseline
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .crypto import encrypt_api_key
from .forms import AuditStartForm
from .models import AuditFinding, AuditJob, AuditResult, UserEndpoint
from .runner import estimate_job
from .scoring import baseline_average, why_this_score


def _session_key(request):
    if not request.session.session_key:
        request.session.create()
    return request.session.session_key


def _job_for_session(request, job_id):
    return get_object_or_404(AuditJob, id=job_id, session_key=_session_key(request))


def home(request):
    return render(request, "audits/home.html")


def new_audit(request):
    if request.method == "POST":
        form = AuditStartForm(request.POST)
        if form.is_valid():
            session_key = _session_key(request)
            endpoint = UserEndpoint.objects.create(
                session_key=session_key,
                base_url=form.cleaned_data["base_url"],
                encrypted_api_key=encrypt_api_key(form.cleaned_data["api_key"]),
                one_time_only=True,
            )
            job = AuditJob.objects.create(
                session_key=session_key,
                endpoint=endpoint,
                claimed_model=form.cleaned_data["model"],
                request_model=form.cleaned_data.get("request_model") or "",
                audit_mode=form.cleaned_data["audit_mode"],
                status=AuditJob.STATUS_PENDING,
            )
            estimate_job(job)
            return redirect("estimate", job_id=job.id)
    else:
        form = AuditStartForm()
    return render(request, "audits/new.html", {"form": form})


@require_POST
def list_models(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON payload."}, status=400)

    base_url = (payload.get("base_url") or "").strip()
    api_key = (payload.get("api_key") or "").strip()
    if not base_url or not api_key:
        return JsonResponse({"error": "Base URL and API key are required."}, status=400)

    try:
        models = OpenAIChatAdapter(base_url, api_key).list_models()
    except ProviderError as exc:
        return JsonResponse({"error": str(exc)}, status=502)

    return JsonResponse({"models": models})


def estimate(request, job_id):
    job = _job_for_session(request, job_id)
    if request.method == "POST":
        if job.status != AuditJob.STATUS_AWAITING_CONFIRMATION:
            raise Http404("Audit job is not awaiting confirmation.")
        if not job.has_baseline:
            return render(request, "audits/estimate.html", {"job": job, "cannot_run": True, "baseline_info": baseline_info(job)})
        job.confirmed_at = timezone.now()
        job.save(update_fields=["confirmed_at"])
        return redirect("status", job_id=job.id)
    return render(request, "audits/estimate.html", {"job": job, "cannot_run": not job.has_baseline, "baseline_info": baseline_info(job)})


def status(request, job_id):
    job = _job_for_session(request, job_id)
    return render(request, "audits/status.html", {"job": job})


def report(request, job_id):
    job = _job_for_session(request, job_id)
    if job.status != AuditJob.STATUS_COMPLETED:
        return redirect("status", job_id=job.id)
    results = list(AuditResult.objects.filter(job=job).select_related("test_case"))
    findings = AuditFinding.objects.filter(job=job).order_by("-confidence", "id")
    rows = representative_rows(job, results)
    baseline_ref = resolve_job_baseline(job)
    baseline_count = baseline_result_count(baseline_ref)
    return render(
        request,
        "audits/report.html",
        {
            "job": job,
            "results": results,
            "rows": rows,
            "findings": findings,
            "baseline_count": baseline_count,
            "dimension_rows": dimension_rows(job),
            "why": why_this_score(job),
            "masked_endpoint": mask_endpoint(job.endpoint.base_url if job.endpoint else ""),
            "baseline_info": baseline_info(job, baseline_ref),
        },
    )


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
