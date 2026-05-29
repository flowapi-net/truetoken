import json
import uuid
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from audits.adapter import OpenAIChatAdapter, ProviderError
from audits.baseline_store import list_file_baselines
from audits.db import init_db
from audits.forms import AuditStartForm
from audits.models import AuditJob, now_utc
from audits.services import baseline_info, build_report_context, create_audit_job
from audits.store import get_job_for_session, save_job
from truetoken.settings import settings


TEMPLATE_DIR = Path(settings.BASE_DIR) / "audits" / "templates"


def supported_models_context():
    quick_models = [ref.get("model_id") for ref in list_file_baselines(required_runs_per_case=1) if ref.get("model_id")]
    standard_models = [ref.get("model_id") for ref in list_file_baselines(required_runs_per_case=5) if ref.get("model_id")]
    standard_set = set(standard_models)
    quick_only_models = [model for model in quick_models if model not in standard_set]
    return {
        "supported_models": {
            "total": len(quick_models),
            "all": quick_models,
            "standard": standard_models,
            "quick_only": quick_only_models,
        }
    }


def create_app():
    init_db()
    app = FastAPI(title="TrueToken Audit API")
    app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY, same_site="lax", https_only=False)
    templates = Jinja2Templates(directory=str(TEMPLATE_DIR))

    def session_key(request: Request):
        if "session_key" not in request.session:
            request.session["session_key"] = uuid.uuid4().hex
        return request.session["session_key"]

    def job_for_session(request: Request, job_id: int):
        job = get_job_for_session(job_id, session_key(request))
        if not job:
            raise HTTPException(status_code=404, detail="Audit job not found.")
        return job

    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request):
        return templates.TemplateResponse(request, "audits/home.html", {})

    @app.get("/audits/new/", response_class=HTMLResponse)
    async def new_audit_form(request: Request):
        context = {"form": AuditStartForm()}
        context.update(supported_models_context())
        return templates.TemplateResponse(request, "audits/new.html", context)

    @app.post("/audits/new/")
    async def new_audit(
        request: Request,
        base_url: str = Form(...),
        api_key: str = Form(...),
        model: str = Form(...),
        request_model: str = Form(...),
        audit_mode: str = Form(...),
    ):
        payload = {
            "base_url": base_url,
            "api_key": api_key,
            "model": model,
            "request_model": request_model,
            "audit_mode": audit_mode,
        }
        job, form = create_audit_job(session_key(request), payload)
        if job:
            return RedirectResponse(url=f"/audits/{job.id}/estimate/", status_code=303)
        context = {"form": form}
        context.update(supported_models_context())
        return templates.TemplateResponse(request, "audits/new.html", context, status_code=400)

    @app.post("/audits/models/")
    async def list_models(request: Request):
        try:
            payload = await request.json()
        except json.JSONDecodeError:
            return JSONResponse({"error": "Invalid JSON payload."}, status_code=400)

        base_url = (payload.get("base_url") or "").strip()
        api_key = (payload.get("api_key") or "").strip()
        if not base_url or not api_key:
            return JSONResponse({"error": "Base URL and API key are required."}, status_code=400)

        try:
            models = OpenAIChatAdapter(base_url, api_key).list_models()
        except ProviderError as exc:
            return JSONResponse({"error": str(exc)}, status_code=502)
        return JSONResponse({"models": models})

    @app.get("/audits/{job_id}/estimate/", response_class=HTMLResponse)
    async def estimate_get(request: Request, job_id: int):
        job = job_for_session(request, job_id)
        return templates.TemplateResponse(
            request,
            "audits/estimate.html",
            {"job": job, "cannot_run": not job.has_baseline, "baseline_info": baseline_info(job)},
        )

    @app.post("/audits/{job_id}/estimate/")
    async def estimate_post(request: Request, job_id: int):
        job = job_for_session(request, job_id)
        if job.status != AuditJob.STATUS_AWAITING_CONFIRMATION:
            raise HTTPException(status_code=404, detail="Audit job is not awaiting confirmation.")
        if not job.has_baseline:
            return templates.TemplateResponse(
                request,
                "audits/estimate.html",
                {"job": job, "cannot_run": True, "baseline_info": baseline_info(job)},
                status_code=400,
            )
        job.confirmed_at = now_utc()
        save_job(job)
        return RedirectResponse(url=f"/audits/{job.id}/status/", status_code=303)

    @app.get("/audits/{job_id}/status/", response_class=HTMLResponse)
    async def status_html(request: Request, job_id: int):
        job = job_for_session(request, job_id)
        progress_pct = 0
        if job.total_tests:
            progress_pct = min(100, round((job.completed_tests + job.failed_tests) / job.total_tests * 100))
        return templates.TemplateResponse(request, "audits/status.html", {"job": job, "progress_pct": progress_pct})

    @app.get("/audits/{job_id}/status.json")
    async def status_json(request: Request, job_id: int):
        job = job_for_session(request, job_id)
        return {
            "id": job.id,
            "status": job.status,
            "completed_tests": job.completed_tests,
            "failed_tests": job.failed_tests,
            "total_tests": job.total_tests,
            "risk_level": job.risk_level,
            "final_score": job.final_score,
            "error_message": job.error_message,
        }

    @app.get("/audits/{job_id}/report/", response_class=HTMLResponse)
    async def report(request: Request, job_id: int):
        job = job_for_session(request, job_id)
        if job.status != AuditJob.STATUS_COMPLETED:
            return RedirectResponse(url=f"/audits/{job.id}/status/", status_code=303)
        return templates.TemplateResponse(request, "audits/report.html", build_report_context(job))

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    return app
