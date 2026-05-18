import json

import httpx
import pytest
from fastapi.testclient import TestClient

from audits.adapter import AdapterResponse, OpenAIChatAdapter, ProviderError
from audits.baseline_store import build_baseline_payload, save_baseline_payload
from audits.cli import main as cli_main
from audits.crypto import decrypt_api_key, encrypt_api_key
from audits.fastapi_app import create_app
from audits.fixtures import MVP_TEST_SET_VERSION
from audits.fixtures_loader import load_alpha_fixtures
from audits.models import AuditJob, now_utc
from audits.params import DEFAULT_CALL_PARAMS, params_hash
from audits.runner import estimate_job, run_next_job
from audits.scoring import metadata_score, score_job
from audits.store import (
    active_test_case_count,
    active_test_cases,
    count_baseline_snapshots,
    count_results_for_job,
    create_audit_result,
    create_endpoint,
    create_job,
    create_test_case,
    finding_exists,
    first_result_for_job,
    get_job,
    save_endpoint,
    save_job,
)


def test_params_hash_is_stable_and_sensitive():
    assert params_hash({"temperature": 0, "top_p": 1}) == params_hash({"top_p": 1, "temperature": 0})
    assert params_hash({"temperature": 0, "top_p": 1}) != params_hash({"temperature": 0.2, "top_p": 1})


def test_api_key_encryption_and_destruction():
    encrypted = encrypt_api_key("sk-test")
    assert encrypted != "sk-test"
    assert decrypt_api_key(encrypted) == "sk-test"

    endpoint = create_endpoint("s1", "https://api.example.com/v1", encrypted)
    endpoint.destroy_key()
    endpoint = save_endpoint(endpoint)
    assert endpoint.encrypted_api_key == ""
    assert endpoint.key_destroyed_at is not None


def test_status_transitions_reject_invalid_jump():
    job = AuditJob(session_key="s1", claimed_model="m", status=AuditJob.STATUS_PENDING)
    with pytest.raises(ValueError):
        job.transition_to(AuditJob.STATUS_COMPLETED)


def test_metadata_score_detects_missing_and_mismatched_fields():
    case = create_test_case(
        name="metadata",
        category="metadata",
        prompt_template="p",
        assertion_config={"exact": "ok"},
        judge_config={},
    )
    endpoint = create_endpoint("s1", "https://api.example.com/v1", "")
    job = create_job(session_key="s1", endpoint_id=endpoint.id, claimed_model="openai/gpt-5.5")
    result = create_audit_result(
        job_id=job.id,
        test_case_id=case.id,
        prompt_rendered="p",
        params_hash=params_hash(DEFAULT_CALL_PARAMS),
        response_text="ok",
        usage={},
        finish_reason="",
        model_returned="z-ai/glm-5",
        assertion_score=100,
    )

    assert metadata_score(result, job.claimed_model) < 50
    score_job(get_job(job.id))
    job = get_job(job.id)
    assert finding_exists(job.id, "returned_model_mismatch")
    assert "High Risk" in job.risk_level


def test_adapter_success_and_model_listing(monkeypatch):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def post(self, *args, **kwargs):
            return FakeResponse(
                {
                    "model": "test-model",
                    "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
            )

    monkeypatch.setattr("audits.adapter.httpx.Client", FakeClient)
    monkeypatch.setattr("audits.adapter.httpx.get", lambda *args, **kwargs: FakeResponse({"data": [{"id": "b"}, {"id": "a"}]}))

    adapter = OpenAIChatAdapter("https://api.example.com/v1", "sk")
    response = adapter.chat_completion("test-model", "hello", DEFAULT_CALL_PARAMS)
    assert response.response_text == "ok"
    assert response.model_returned == "test-model"
    assert adapter.list_models() == ["a", "b"]


def test_adapter_malformed_and_provider_errors(monkeypatch):
    class MalformedClient:
        def __init__(self, *args, **kwargs):
            pass

        def post(self, *args, **kwargs):
            return FakeResponse({"model": "m", "choices": []})

    monkeypatch.setattr("audits.adapter.httpx.Client", MalformedClient)
    with pytest.raises(ProviderError, match="choices"):
        OpenAIChatAdapter("https://api.example.com/v1", "sk").chat_completion("m", "p", DEFAULT_CALL_PARAMS)

    monkeypatch.setattr("audits.adapter.httpx.get", lambda *args, **kwargs: FakeResponse({}, status_code=429))
    with pytest.raises(ProviderError):
        OpenAIChatAdapter("https://api.example.com/v1", "sk").list_models()


def test_load_alpha_fixtures_loads_48_without_db_baseline():
    assert cli_main(["load-alpha-fixtures"]) == 0
    assert active_test_case_count() == 48
    assert count_baseline_snapshots() == 0


def test_worker_runs_quick_job_and_destroys_key(monkeypatch):
    load_alpha_fixtures()
    write_baseline("test-model", runs_per_case=1)

    def fake_completion(self, model, prompt, params):
        return AdapterResponse(
            response_text="metadata-ok",
            model_returned=model,
            usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            finish_reason="stop",
            ttft_ms=50,
            tokens_per_second=20,
            raw_response={"model": model},
        )

    monkeypatch.setattr(OpenAIChatAdapter, "chat_completion", fake_completion)

    endpoint = create_endpoint("s1", "https://api.example.com/v1", encrypt_api_key("sk"))
    job = create_job(
        session_key="s1",
        endpoint_id=endpoint.id,
        claimed_model="test-model",
        audit_mode="quick",
        status=AuditJob.STATUS_PENDING,
    )
    job = estimate_job(job)
    job.confirmed_at = now_utc()
    save_job(job)

    processed = run_next_job()
    assert processed.status == AuditJob.STATUS_COMPLETED
    assert count_results_for_job(processed.id) == 48
    assert get_job(processed.id).endpoint.encrypted_api_key == ""


def test_budget_cap_stops_execution(monkeypatch):
    load_alpha_fixtures()
    write_baseline("budget-model", runs_per_case=1)
    monkeypatch.setattr(
        OpenAIChatAdapter,
        "chat_completion",
        lambda self, model, prompt, params: AdapterResponse(
            response_text="ok",
            model_returned=model,
            usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            finish_reason="stop",
        ),
    )

    endpoint = create_endpoint("s1", "https://api.example.com/v1", encrypt_api_key("sk"))
    job = create_job(session_key="s1", endpoint_id=endpoint.id, claimed_model="budget-model", audit_mode="quick")
    job = estimate_job(job)
    job.request_budget = 1
    job.confirmed_at = now_utc()
    save_job(job)

    processed = run_next_job()
    assert processed.status == AuditJob.STATUS_COMPLETED
    assert count_results_for_job(processed.id) == 1
    assert finding_exists(processed.id, "budget_limit_reached")


def test_provider_error_records_result_and_does_not_leak_key(monkeypatch):
    load_alpha_fixtures()
    write_baseline("error-model", runs_per_case=1)

    def fail_completion(self, model, prompt, params):
        raise ProviderError("429 Too Many Requests")

    monkeypatch.setattr(OpenAIChatAdapter, "chat_completion", fail_completion)
    endpoint = create_endpoint("s1", "https://api.example.com/v1", encrypt_api_key("secret-key"))
    job = create_job(session_key="s1", endpoint_id=endpoint.id, claimed_model="error-model", audit_mode="quick")
    job = estimate_job(job)
    job.request_budget = 1
    job.confirmed_at = now_utc()
    save_job(job)

    processed = run_next_job()
    result = first_result_for_job(processed.id)
    assert result.error_message == "429 Too Many Requests"
    assert "secret-key" not in result.error_message
    assert get_job(processed.id).endpoint.encrypted_api_key == ""


def test_candidate_similarity_prefers_nearest_baseline():
    case = create_test_case(
        name="case",
        category="metadata",
        prompt_template="p",
        assertion_config={"exact": "ok"},
        judge_config={},
    )
    phash = params_hash(DEFAULT_CALL_PARAMS)
    write_baseline("claimed", runs_per_case=1, cases=[case], score=0, response_text="miss")
    write_baseline("candidate", runs_per_case=1, cases=[case], score=100, response_text="ok")
    endpoint = create_endpoint("s1", "https://api.example.com/v1", "")
    job = create_job(
        session_key="s1",
        endpoint_id=endpoint.id,
        claimed_model="claimed",
        audit_mode="quick",
        runs_per_case=1,
        test_set_version=MVP_TEST_SET_VERSION,
        baseline_metadata={"source": "file", "model_id": "claimed", "file": "misc/claimed.json", "test_set_version": MVP_TEST_SET_VERSION, "runs_per_case": 1},
    )
    create_audit_result(
        job_id=job.id,
        test_case_id=case.id,
        prompt_rendered="p",
        params_hash=phash,
        response_text="ok",
        usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        finish_reason="stop",
        model_returned="claimed",
        assertion_score=100,
    )

    job = score_job(get_job(job.id))
    assert job.similarity_summary["nearest_model"] == "candidate"
    assert job.similarity_summary["nearest_gap"] > 0


def test_fastapi_pages_render():
    load_alpha_fixtures()
    client = TestClient(create_app())
    assert client.get("/healthz").json() == {"ok": True}
    assert "Audit an OpenAI-compatible endpoint" in client.get("/").text
    assert "Get models" in client.get("/audits/new/").text


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code
        self.request = httpx.Request("GET", "https://api.example.com")

    def raise_for_status(self):
        if self.status_code >= 400:
            response = httpx.Response(self.status_code, request=self.request)
            raise httpx.HTTPStatusError(f"{self.status_code} error", request=self.request, response=response)

    def json(self):
        return self.payload


def write_baseline(model_id, runs_per_case=1, cases=None, score=100, response_text="ok"):
    cases = cases or active_test_cases()
    phash = params_hash(DEFAULT_CALL_PARAMS)
    results = []
    for case in cases:
        for run_index in range(runs_per_case):
            results.append(
                {
                    "test_case_name": case.name,
                    "test_case_id": case.id,
                    "run_index": run_index,
                    "params_hash": phash,
                    "response_text": response_text,
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                    "ttft_ms": 100,
                    "tokens_per_second": 20,
                    "behavior_features": {},
                    "score": score,
                }
            )
    payload = build_baseline_payload("test", model_id, MVP_TEST_SET_VERSION, runs_per_case, phash, results)
    payload["is_active"] = True
    payload["created_at"] = "2026-05-15T00:00:00+00:00"
    save_baseline_payload(payload)
    return payload
