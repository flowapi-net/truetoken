from decimal import Decimal
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from audits.adapter import AdapterResponse, OpenAIChatAdapter, ProviderError
from audits.baseline_store import build_baseline_payload, save_baseline_payload
from audits.crypto import decrypt_api_key, encrypt_api_key
from audits.features import extract_behavior_features
from audits.fixtures import MVP_TEST_SET_VERSION
from audits.judge import JudgeUnavailable, parse_judge_score
from audits.models import (
    AuditFinding,
    AuditJob,
    AuditResult,
    BaselineResult,
    BaselineSnapshot,
    TestCase as AuditTestCase,
    UserEndpoint,
)
from audits.params import DEFAULT_CALL_PARAMS, params_hash
from audits.runner import estimate_job, run_job
from audits.scoring import metadata_score, score_assertion, score_job


def create_test_case(name="metadata", category="metadata", assertion_config=None, judge_config=None):
    return AuditTestCase.objects.create(
        name=name,
        category=category,
        prompt_template="Reply exactly: metadata-ok",
        assertion_config=assertion_config or {"exact": "metadata-ok", "max_score": 100},
        judge_config=judge_config or {},
        is_active=True,
    )


def create_baseline(model="m", runs_per_case=1, params=None):
    params = params or DEFAULT_CALL_PARAMS
    phash = params_hash(params)
    snapshot = BaselineSnapshot.objects.create(
        official_provider="openai",
        model_id=model,
        model_version_label=f"openai {model}",
        test_set_version=MVP_TEST_SET_VERSION,
        runs_per_case=runs_per_case,
        is_active=True,
    )
    for test_case in AuditTestCase.objects.filter(is_active=True):
        for run_index in range(runs_per_case):
            BaselineResult.objects.create(
                snapshot=snapshot,
                test_case=test_case,
                run_index=run_index,
                params_hash=phash,
                response_text="metadata-ok",
                usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                ttft_ms=100,
                tokens_per_second=20,
                behavior_features=extract_behavior_features("metadata-ok"),
                score=score_assertion("metadata-ok", test_case.assertion_config),
            )
    return snapshot


def create_file_baseline(model="file-model", runs_per_case=1, params=None):
    params = params or DEFAULT_CALL_PARAMS
    phash = params_hash(params)
    results = []
    for test_case in AuditTestCase.objects.filter(is_active=True):
        for run_index in range(runs_per_case):
            results.append(
                {
                    "test_case_name": test_case.name,
                    "test_case_id": test_case.id,
                    "run_index": run_index,
                    "params_hash": phash,
                    "response_text": "metadata-ok",
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                    "ttft_ms": 100,
                    "tokens_per_second": 20,
                    "behavior_features": extract_behavior_features("metadata-ok"),
                    "score": score_assertion("metadata-ok", test_case.assertion_config),
                }
            )
    payload = build_baseline_payload(
        provider="openai",
        model_id=model,
        test_set_version=MVP_TEST_SET_VERSION,
        runs_per_case=runs_per_case,
        params_hash=phash,
        results=results,
    )
    payload["is_active"] = True
    payload["created_at"] = "2026-01-01T00:00:00+00:00"
    save_baseline_payload(payload)
    return payload


@pytest.mark.django_db
def test_params_hash_is_stable_and_sensitive():
    first = params_hash({"temperature": 0, "top_p": 1, "max_tokens": 700})
    second = params_hash({"max_tokens": 700, "top_p": 1, "temperature": 0})
    changed = params_hash({"temperature": 0.7, "top_p": 1, "max_tokens": 700})
    assert first == second
    assert first != changed


@pytest.mark.django_db
def test_api_key_encryption_and_destruction():
    endpoint = UserEndpoint.objects.create(
        session_key="s1",
        base_url="https://api.example.com/v1",
        encrypted_api_key=encrypt_api_key("secret-key"),
    )
    assert endpoint.encrypted_api_key != "secret-key"
    assert decrypt_api_key(endpoint.encrypted_api_key) == "secret-key"
    endpoint.destroy_key()
    endpoint.refresh_from_db()
    assert endpoint.encrypted_api_key == ""
    assert endpoint.key_destroyed_at is not None


@pytest.mark.django_db
def test_status_transition_rejects_invalid_jump():
    endpoint = UserEndpoint.objects.create(session_key="s1", base_url="https://api.example.com/v1")
    job = AuditJob.objects.create(session_key="s1", endpoint=endpoint, claimed_model="m")
    with pytest.raises(ValueError):
        job.transition_to(AuditJob.STATUS_COMPLETED)


@pytest.mark.django_db
def test_metadata_scoring_penalizes_missing_and_mismatch():
    endpoint = UserEndpoint.objects.create(session_key="s1", base_url="https://api.example.com/v1")
    job = AuditJob.objects.create(session_key="s1", endpoint=endpoint, claimed_model="claimed")
    test_case = create_test_case()
    result = AuditResult.objects.create(
        job=job,
        test_case=test_case,
        prompt_rendered="p",
        params_hash="h",
        usage={"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 99},
        finish_reason="",
        model_returned="other",
    )
    assert metadata_score(result, "claimed") == 35


def test_adapter_success_response():
    payload = {
        "model": "m",
        "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
    }
    with patch("audits.adapter.httpx.Client.post") as post:
        post.return_value.raise_for_status.return_value = None
        post.return_value.json.return_value = payload
        response = OpenAIChatAdapter("https://api.example.com/v1", "k").chat_completion("m", "prompt", DEFAULT_CALL_PARAMS)
    assert response.response_text == "ok"
    assert response.model_returned == "m"
    assert response.finish_reason == "stop"


def test_adapter_list_models():
    payload = {"data": [{"id": "gpt-b"}, {"id": "gpt-a"}, {"id": "gpt-a"}]}
    with patch("audits.adapter.httpx.get") as get:
        get.return_value.raise_for_status.return_value = None
        get.return_value.json.return_value = payload
        models = OpenAIChatAdapter("https://api.example.com/v1", "k").list_models()
    assert models == ["gpt-a", "gpt-b"]


def test_adapter_malformed_response():
    with patch("audits.adapter.httpx.Client.post") as post:
        post.return_value.raise_for_status.return_value = None
        post.return_value.json.return_value = {"choices": []}
        with pytest.raises(ProviderError):
            OpenAIChatAdapter("https://api.example.com/v1", "k").chat_completion("m", "prompt", DEFAULT_CALL_PARAMS)


def test_adapter_provider_error():
    with patch("audits.adapter.httpx.post", side_effect=__import__("httpx").TimeoutException("timeout")):
        with pytest.raises(ProviderError):
            OpenAIChatAdapter("https://api.example.com/v1", "k").chat_completion("m", "prompt", DEFAULT_CALL_PARAMS)


def test_parse_judge_score_json_and_text():
    assert parse_judge_score('{"score": 8, "reason": "good"}')[0] == 80
    assert parse_judge_score("score: 6")[0] == 60


@pytest.mark.django_db
def test_load_alpha_fixtures_loads_48_cases_without_formal_baseline():
    call_command("load_alpha_fixtures")
    assert AuditTestCase.objects.filter(is_active=True).count() == 48
    assert BaselineSnapshot.objects.count() == 0


@pytest.mark.django_db
def test_estimate_requires_matching_real_baseline():
    endpoint = UserEndpoint.objects.create(session_key="s1", base_url="https://api.example.com/v1")
    job = AuditJob.objects.create(session_key="s1", endpoint=endpoint, claimed_model="m", audit_mode="quick")
    create_test_case()
    estimate_job(job)
    job.refresh_from_db()
    assert job.baseline_snapshot is None
    assert "No active real baseline" in job.error_message


@pytest.mark.django_db
def test_estimate_matches_model_and_sets_standard_counts():
    create_test_case()
    snapshot = create_baseline(model="m", runs_per_case=5)
    endpoint = UserEndpoint.objects.create(session_key="s1", base_url="https://api.example.com/v1")
    job = AuditJob.objects.create(session_key="s1", endpoint=endpoint, claimed_model="m", audit_mode="standard")
    estimate_job(job)
    job.refresh_from_db()
    assert job.baseline_snapshot == snapshot
    assert job.runs_per_case == 5
    assert job.total_tests == 5


@pytest.mark.django_db
def test_estimate_matches_file_baseline_and_records_metadata():
    create_test_case()
    create_file_baseline(model="file-model", runs_per_case=5)
    endpoint = UserEndpoint.objects.create(session_key="s1", base_url="https://api.example.com/v1")
    job = AuditJob.objects.create(session_key="s1", endpoint=endpoint, claimed_model="file-model", audit_mode="standard")
    estimate_job(job)
    job.refresh_from_db()
    assert job.baseline_snapshot is None
    assert job.baseline_metadata["source"] == "file"
    assert job.baseline_metadata["model_id"] == "file-model"
    assert job.runs_per_case == 5


@pytest.mark.django_db
def test_worker_quick_runs_once_and_completes():
    test_case = create_test_case()
    snapshot = create_baseline(model="m", runs_per_case=1)
    endpoint = UserEndpoint.objects.create(
        session_key="s1",
        base_url="https://api.example.com/v1",
        encrypted_api_key=encrypt_api_key("secret-key"),
    )
    job = AuditJob.objects.create(
        session_key="s1",
        endpoint=endpoint,
        claimed_model="m",
        audit_mode="quick",
        status=AuditJob.STATUS_AWAITING_CONFIRMATION,
        confirmed_at=timezone.now(),
        request_budget=1,
        cost_budget_usd=Decimal("1.00"),
        runs_per_case=1,
        total_tests=1,
        baseline_snapshot=snapshot,
    )
    with patch("audits.runner.OpenAIChatAdapter.chat_completion") as chat:
        chat.return_value = AdapterResponse(
            response_text="metadata-ok",
            model_returned="m",
            usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            finish_reason="stop",
            ttft_ms=100,
            tokens_per_second=20,
            raw_response={"ok": True},
        )
        run_job(job.id)
    job.refresh_from_db()
    endpoint.refresh_from_db()
    assert AuditResult.objects.filter(job=job, test_case=test_case).count() == 1
    assert job.status == AuditJob.STATUS_COMPLETED
    assert job.final_score is not None
    assert endpoint.encrypted_api_key == ""


@pytest.mark.django_db
def test_runner_sends_request_model_when_different():
    create_test_case()
    snapshot = create_baseline(model="claimed", runs_per_case=1)
    endpoint = UserEndpoint.objects.create(
        session_key="s1",
        base_url="https://api.example.com/v1",
        encrypted_api_key=encrypt_api_key("secret-key"),
    )
    job = AuditJob.objects.create(
        session_key="s1",
        endpoint=endpoint,
        claimed_model="claimed",
        request_model="actual",
        status=AuditJob.STATUS_AWAITING_CONFIRMATION,
        confirmed_at=timezone.now(),
        request_budget=1,
        runs_per_case=1,
        baseline_snapshot=snapshot,
    )
    with patch("audits.runner.OpenAIChatAdapter.chat_completion") as chat:
        chat.return_value = AdapterResponse(
            response_text="metadata-ok",
            model_returned="actual",
            usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            finish_reason="stop",
            ttft_ms=100,
            tokens_per_second=20,
        )
        run_job(job.id)
    assert chat.call_args.args[0] == "actual"


@pytest.mark.django_db
def test_worker_standard_runs_five_times():
    create_test_case()
    snapshot = create_baseline(model="m", runs_per_case=5)
    endpoint = UserEndpoint.objects.create(
        session_key="s1",
        base_url="https://api.example.com/v1",
        encrypted_api_key=encrypt_api_key("secret-key"),
    )
    job = AuditJob.objects.create(
        session_key="s1",
        endpoint=endpoint,
        claimed_model="m",
        audit_mode="standard",
        status=AuditJob.STATUS_AWAITING_CONFIRMATION,
        confirmed_at=timezone.now(),
        request_budget=5,
        runs_per_case=5,
        total_tests=5,
        baseline_snapshot=snapshot,
    )
    with patch("audits.runner.OpenAIChatAdapter.chat_completion") as chat:
        chat.return_value = AdapterResponse(
            response_text="metadata-ok",
            model_returned="m",
            usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            finish_reason="stop",
            ttft_ms=100,
            tokens_per_second=20,
        )
        run_job(job.id)
    assert AuditResult.objects.filter(job=job).count() == 5


@pytest.mark.django_db
def test_worker_stops_at_budget_and_records_finding():
    create_test_case()
    create_test_case(name="metadata2")
    snapshot = create_baseline(model="m", runs_per_case=1)
    endpoint = UserEndpoint.objects.create(
        session_key="s1",
        base_url="https://api.example.com/v1",
        encrypted_api_key=encrypt_api_key("secret-key"),
    )
    job = AuditJob.objects.create(
        session_key="s1",
        endpoint=endpoint,
        claimed_model="m",
        audit_mode="quick",
        status=AuditJob.STATUS_AWAITING_CONFIRMATION,
        confirmed_at=timezone.now(),
        request_budget=1,
        runs_per_case=1,
        total_tests=2,
        baseline_snapshot=snapshot,
    )
    with patch("audits.runner.OpenAIChatAdapter.chat_completion") as chat:
        chat.return_value = AdapterResponse(response_text="metadata-ok", model_returned="m", finish_reason="stop")
        run_job(job.id)
    assert AuditResult.objects.filter(job=job).count() == 1
    assert AuditFinding.objects.filter(job=job, finding_type="budget_limit_reached").exists()


@pytest.mark.django_db
def test_worker_records_provider_failure():
    create_test_case()
    snapshot = create_baseline(model="m", runs_per_case=1)
    endpoint = UserEndpoint.objects.create(
        session_key="s1",
        base_url="https://api.example.com/v1",
        encrypted_api_key=encrypt_api_key("secret-key"),
    )
    job = AuditJob.objects.create(
        session_key="s1",
        endpoint=endpoint,
        claimed_model="m",
        status=AuditJob.STATUS_AWAITING_CONFIRMATION,
        confirmed_at=timezone.now(),
        request_budget=1,
        runs_per_case=1,
        baseline_snapshot=snapshot,
    )
    with patch("audits.runner.OpenAIChatAdapter.chat_completion", side_effect=ProviderError("boom")):
        run_job(job.id)
    result = AuditResult.objects.get(job=job)
    assert result.error_message == "boom"


@pytest.mark.django_db
def test_judge_success_and_unavailable_paths(settings):
    test_case = create_test_case(
        name="coding",
        category="coding",
        assertion_config={"keywords": ["ok"], "max_score": 100},
        judge_config={"enabled": True, "rubric": "score correctness"},
    )
    snapshot = create_baseline(model="m", runs_per_case=1)
    settings.JUDGE_API_KEY = "judge-key"
    settings.JUDGE_MODEL = "judge-model"
    settings.JUDGE_BASE_URL = "https://judge.example.com/v1"
    endpoint = UserEndpoint.objects.create(
        session_key="s1",
        base_url="https://api.example.com/v1",
        encrypted_api_key=encrypt_api_key("secret-key"),
    )
    job = AuditJob.objects.create(
        session_key="s1",
        endpoint=endpoint,
        claimed_model="m",
        status=AuditJob.STATUS_AWAITING_CONFIRMATION,
        confirmed_at=timezone.now(),
        request_budget=1,
        runs_per_case=1,
        baseline_snapshot=snapshot,
        judge_enabled=True,
    )
    with patch("audits.runner.OpenAIChatAdapter.chat_completion") as chat, patch("audits.runner.judge_response", return_value=(80, "good")):
        chat.return_value = AdapterResponse(response_text="ok", model_returned="m", finish_reason="stop")
        run_job(job.id)
    result = AuditResult.objects.get(job=job, test_case=test_case)
    assert result.judge_score == 80

    endpoint2 = UserEndpoint.objects.create(
        session_key="s1",
        base_url="https://api.example.com/v1",
        encrypted_api_key=encrypt_api_key("secret-key"),
    )
    job2 = AuditJob.objects.create(
        session_key="s1",
        endpoint=endpoint2,
        claimed_model="m",
        status=AuditJob.STATUS_AWAITING_CONFIRMATION,
        confirmed_at=timezone.now(),
        request_budget=1,
        runs_per_case=1,
        baseline_snapshot=snapshot,
        judge_enabled=True,
    )
    with patch("audits.runner.OpenAIChatAdapter.chat_completion") as chat, patch("audits.runner.judge_response", side_effect=JudgeUnavailable("down")):
        chat.return_value = AdapterResponse(response_text="ok", model_returned="m", finish_reason="stop")
        run_job(job2.id)
    job2.refresh_from_db()
    assert job2.judge_unavailable is True
    assert AuditFinding.objects.filter(job=job2, finding_type="judge_unavailable").exists()


@pytest.mark.django_db
def test_scoring_generates_seven_dimensions_and_risk_types():
    cases = [
        create_test_case(name="long", category="long_context", assertion_config={"keywords": ["needle"], "max_score": 100}),
        create_test_case(name="json", category="json", assertion_config={"json_required": True, "max_score": 100}),
        create_test_case(name="meta", category="metadata"),
    ]
    snapshot = create_baseline(model="m", runs_per_case=5)
    endpoint = UserEndpoint.objects.create(session_key="s1", base_url="https://api.example.com/v1")
    job = AuditJob.objects.create(
        session_key="s1",
        endpoint=endpoint,
        claimed_model="m",
        audit_mode="standard",
        baseline_snapshot=snapshot,
        runs_per_case=5,
    )
    for run_index in range(5):
        AuditResult.objects.create(job=job, test_case=cases[0], run_index=run_index, prompt_rendered="p", params_hash=params_hash(DEFAULT_CALL_PARAMS), response_text="miss", assertion_score=0, finish_reason="stop", usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})
        AuditResult.objects.create(job=job, test_case=cases[1], run_index=run_index, prompt_rendered="p", params_hash=params_hash(DEFAULT_CALL_PARAMS), response_text="{}", assertion_score=100, finish_reason="stop", usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})
        AuditResult.objects.create(job=job, test_case=cases[2], run_index=run_index, prompt_rendered="p", params_hash=params_hash(DEFAULT_CALL_PARAMS), response_text="metadata-ok", assertion_score=100, finish_reason="stop", usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})
    score_job(job)
    job.refresh_from_db()
    assert job.capability_score is not None
    assert job.behavioral_score is not None
    assert job.long_context_score == 0
    assert job.json_score == 100
    assert job.consistency_score is not None
    assert job.latency_score is not None
    assert job.metadata_score == 100
    assert job.suspected_risk_type == "R5"


@pytest.mark.django_db
def test_returned_model_mismatch_forces_high_risk_and_finding():
    test_case = create_test_case(name="json", category="json", assertion_config={"json_required": True, "max_score": 100})
    snapshot = create_baseline(model="openai/gpt-5.5", runs_per_case=1)
    endpoint = UserEndpoint.objects.create(session_key="s1", base_url="https://api.example.com/v1")
    job = AuditJob.objects.create(
        session_key="s1",
        endpoint=endpoint,
        claimed_model="openai/gpt-5.5",
        request_model="z-ai/glm-5.1",
        audit_mode="quick",
        baseline_snapshot=snapshot,
        runs_per_case=1,
    )
    AuditResult.objects.create(
        job=job,
        test_case=test_case,
        run_index=0,
        prompt_rendered="p",
        params_hash=params_hash(DEFAULT_CALL_PARAMS),
        response_text="```json\n{}\n```",
        assertion_score=0,
        finish_reason="stop",
        model_returned="Pro/zai-org/GLM-5",
        usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        behavior_features=extract_behavior_features("```json\n{}\n```"),
    )
    score_job(job)
    job.refresh_from_db()
    assert job.risk_level == "High Risk (Low Confidence)"
    assert job.suspected_risk_type in {"R1", "R7"}
    assert job.final_score <= 69
    assert AuditFinding.objects.filter(job=job, finding_type="returned_model_mismatch").exists()


@pytest.mark.django_db
def test_candidate_similarity_records_nearest_baseline():
    test_case = create_test_case()
    claimed = create_baseline(model="claimed", runs_per_case=1)
    candidate = BaselineSnapshot.objects.create(
        official_provider="openai",
        model_id="candidate",
        model_version_label="candidate",
        test_set_version=MVP_TEST_SET_VERSION,
        runs_per_case=1,
        is_active=True,
    )
    BaselineResult.objects.create(
        snapshot=candidate,
        test_case=test_case,
        run_index=0,
        params_hash=params_hash(DEFAULT_CALL_PARAMS),
        response_text="candidate-style",
        behavior_features=extract_behavior_features("candidate-style"),
        score=100,
    )
    endpoint = UserEndpoint.objects.create(session_key="s1", base_url="https://api.example.com/v1")
    job = AuditJob.objects.create(
        session_key="s1",
        endpoint=endpoint,
        claimed_model="claimed",
        baseline_snapshot=claimed,
        runs_per_case=1,
    )
    AuditResult.objects.create(
        job=job,
        test_case=test_case,
        run_index=0,
        prompt_rendered="p",
        params_hash=params_hash(DEFAULT_CALL_PARAMS),
        response_text="candidate-style",
        assertion_score=100,
        finish_reason="stop",
        behavior_features=extract_behavior_features("candidate-style"),
    )
    score_job(job)
    job.refresh_from_db()
    assert job.similarity_summary["nearest_model"] == "candidate"


@pytest.mark.django_db
def test_report_renders_without_prohibited_words(client):
    session = client.session
    session["initialized"] = True
    session.save()
    endpoint = UserEndpoint.objects.create(session_key=session.session_key, base_url="https://api.example.com/v1")
    test_case = create_test_case()
    snapshot = create_baseline(model="m", runs_per_case=1)
    job = AuditJob.objects.create(
        session_key=session.session_key,
        endpoint=endpoint,
        claimed_model="m",
        audit_mode="quick",
        status=AuditJob.STATUS_COMPLETED,
        final_score=90,
        capability_score=95,
        behavioral_score=80,
        long_context_score=90,
        json_score=85,
        consistency_score=80,
        latency_score=75,
        metadata_score=70,
        confidence="Low",
        risk_level="Moderate Risk (Low Confidence)",
        baseline_snapshot=snapshot,
        runs_per_case=1,
        similarity_summary={"claimed_similarity": 80.0, "nearest_model": "candidate", "nearest_gap": 10.0},
    )
    AuditResult.objects.create(
        job=job,
        test_case=test_case,
        prompt_rendered="p",
        params_hash=params_hash(DEFAULT_CALL_PARAMS),
        response_text="ok",
        assertion_score=100,
    )
    response = client.get(reverse("report", args=[job.id]))
    assert response.status_code == 200
    content = response.content.decode().lower()
    assert "why this score" in content
    assert "baseline output" in content
    assert "candidate similarity" in content
    for word in ["fake", "fraud", "scam", "proven"]:
        assert word not in content


@pytest.mark.django_db
def test_list_models_view_returns_models(client):
    with patch("audits.views.OpenAIChatAdapter.list_models", return_value=["m1", "m2"]):
        response = client.post(
            reverse("list_models"),
            data={"base_url": "https://api.example.com/v1", "api_key": "secret"},
            content_type="application/json",
        )
    assert response.status_code == 200
    assert response.json() == {"models": ["m1", "m2"]}


@pytest.mark.django_db
def test_list_models_view_reports_provider_error(client):
    with patch("audits.views.OpenAIChatAdapter.list_models", side_effect=ProviderError("bad key")):
        response = client.post(
            reverse("list_models"),
            data={"base_url": "https://api.example.com/v1", "api_key": "secret"},
            content_type="application/json",
        )
    assert response.status_code == 502
    assert response.json()["error"] == "bad key"


@pytest.mark.django_db
def test_run_substitution_experiment_command_single():
    create_test_case()
    create_baseline(model="claimed", runs_per_case=1)
    with patch("audits.runner.OpenAIChatAdapter.chat_completion") as chat:
        chat.return_value = AdapterResponse(
            response_text="metadata-ok",
            model_returned="actual",
            usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            finish_reason="stop",
            ttft_ms=100,
            tokens_per_second=20,
        )
        call_command(
            "run_substitution_experiment",
            claimed_model="claimed",
            request_model="actual",
            base_url="https://api.example.com/v1",
            api_key="secret",
            mode="quick",
        )
    job = AuditJob.objects.latest("id")
    assert job.claimed_model == "claimed"
    assert job.request_model == "actual"
    assert job.status == AuditJob.STATUS_COMPLETED
