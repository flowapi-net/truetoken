import json
import math
import statistics
from collections import defaultdict

from .baseline_store import baseline_average as baseline_average_for_ref, baseline_result_rows, resolve_job_baseline
from .features import feature_distance
from .models import AuditFinding, AuditResult, BaselineResult
from .similarity import compute_similarity_summary, model_family, returned_model_mismatches


PROHIBITED_WORDS = ["fake", "fraud", "scam", "proven"]
DIMENSION_WEIGHTS = {
    "capability_score": 0.30,
    "behavioral_score": 0.15,
    "long_context_score": 0.15,
    "json_score": 0.10,
    "consistency_score": 0.15,
    "latency_score": 0.10,
    "metadata_score": 0.05,
}


def score_assertion(text, config):
    max_score = float(config.get("max_score", 100))
    cleaned = (text or "").strip()
    if config.get("exact"):
        return max_score if cleaned == config["exact"] else 0.0
    if config.get("json_required"):
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            return 0.0
        required_keys = config.get("required_keys") or []
        if required_keys and isinstance(parsed, dict):
            matched = sum(1 for key in required_keys if key in parsed)
            return max_score * (matched / len(required_keys))
        return max_score
    keywords = config.get("keywords") or []
    if keywords:
        matched = sum(1 for keyword in keywords if keyword.lower() in cleaned.lower())
        return max_score * (matched / len(keywords))
    return max_score if cleaned else 0.0


def result_quality_score(result):
    scores = []
    if result.assertion_score is not None:
        scores.append(result.assertion_score)
    if result.judge_score is not None:
        scores.append(result.judge_score)
    if not scores:
        return 0.0
    return statistics.mean(scores)


def metadata_score(result, claimed_model):
    score = 100.0
    usage = result.usage or {}
    if not usage:
        score -= 35
    else:
        total = usage.get("total_tokens")
        prompt = usage.get("prompt_tokens")
        completion = usage.get("completion_tokens")
        if all(isinstance(v, int) for v in [total, prompt, completion]) and total != prompt + completion:
            score -= 25
    if not result.finish_reason:
        score -= 25
    if result.model_returned and claimed_model and result.model_returned != claimed_model:
        score -= 15
    return max(score, 0.0)


def metadata_score_for_job(result, job):
    score = metadata_score(result, job.claimed_model)
    returned = result.model_returned or ""
    if returned and returned not in {job.claimed_model, job.effective_request_model}:
        score = min(score, 30.0)
    return score


def risk_level_from_score(score, confidence):
    if confidence == "Low":
        if score < 70:
            return "High Risk (Low Confidence)"
        return "Moderate Risk (Low Confidence)"
    if score >= 85:
        return "Low Risk"
    if score >= 70:
        return "Moderate Risk"
    if score >= 50:
        return "High Risk"
    return "Critical Risk"


def score_job(job):
    results = list(AuditResult.objects.filter(job=job).select_related("test_case"))
    if not results:
        apply_scores(job, empty_scores())
        job.confidence = "Low"
        job.risk_level = "High Risk (Low Confidence)"
        job.error_message = "No audit results were recorded."
        job.save()
        return job

    for result in results:
        if result.assertion_score is None and not result.error_message:
            result.assertion_score = score_assertion(result.response_text, result.test_case.assertion_config)
            result.save(update_fields=["assertion_score"])

    scores = compute_dimension_scores(job, results)
    mismatches = returned_model_mismatches(job, results)
    final = round(sum(scores[name] * weight for name, weight in DIMENSION_WEIGHTS.items()), 2)
    if mismatches:
        final = min(final, 69.0)
    scores["final_score"] = final
    apply_scores(job, scores)
    job.confidence = confidence_for_job(job, results)
    job.risk_level = risk_level_from_score(final, job.confidence)
    if mismatches and "High Risk" not in job.risk_level:
        job.risk_level = "High Risk (Low Confidence)" if job.confidence == "Low" else "High Risk"
    job.suspected_risk_type = infer_risk_type(job, scores)
    if mismatches:
        family_mismatch = any(item["family_mismatch"] for item in mismatches)
        job.suspected_risk_type = "R1" if family_mismatch and any_primary_dimension_low(scores) else "R7"
    job.similarity_summary = compute_similarity_summary(job)
    job.save()
    create_findings(job, results, scores, mismatches)
    return job


def empty_scores():
    return {
        "capability_score": 0.0,
        "behavioral_score": 0.0,
        "long_context_score": 0.0,
        "json_score": 0.0,
        "consistency_score": 0.0,
        "latency_score": 0.0,
        "metadata_score": 0.0,
        "final_score": 0.0,
    }


def apply_scores(job, scores):
    for field, value in scores.items():
        setattr(job, field, round(value, 2) if isinstance(value, float) else value)


def compute_dimension_scores(job, results):
    successful = [r for r in results if not r.error_message]
    quality = [result_quality_score(r) for r in successful]
    capability = mean_or_zero(quality)
    category_scores = defaultdict(list)
    for result in successful:
        category_scores[result.test_case.category].append(result_quality_score(result))

    long_context = mean_or_default(category_scores["long_context"], capability)
    json_score = mean_or_default(category_scores["json"], capability)
    metadata = mean_or_zero([metadata_score_for_job(result, job) for result in successful])
    consistency = consistency_score(successful)
    latency = latency_profile_score(successful, job)
    behavioral = behavioral_match_score(successful, job)
    return {
        "capability_score": capability,
        "behavioral_score": behavioral,
        "long_context_score": long_context,
        "json_score": json_score,
        "consistency_score": consistency,
        "latency_score": latency,
        "metadata_score": metadata,
    }


def mean_or_zero(values):
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else 0.0


def mean_or_default(values, default):
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else default


def consistency_score(results):
    by_case = defaultdict(list)
    for result in results:
        by_case[result.test_case_id].append(result_quality_score(result))
    penalties = []
    for scores in by_case.values():
        if len(scores) < 2:
            continue
        std = statistics.pstdev(scores)
        low_ratio = sum(1 for score in scores if score < 60) / len(scores)
        penalties.append(min(100.0, std * 1.5 + low_ratio * 45))
    if not penalties:
        return 80.0
    return max(0.0, 100.0 - statistics.mean(penalties))


def latency_profile_score(results, job):
    latencies = [r.ttft_ms for r in results if r.ttft_ms is not None]
    speeds = [r.tokens_per_second for r in results if r.tokens_per_second]
    if not latencies:
        return 70.0
    score = 100.0
    if len(latencies) >= 2:
        avg = statistics.mean(latencies)
        if avg:
            cv = statistics.pstdev(latencies) / avg
            score -= min(35.0, cv * 35)
    if percentile(latencies, 95) > 15000:
        score -= 20
    if speeds and statistics.mean(speeds) < 5:
        score -= 15
    return max(score, 0.0)


def behavioral_match_score(results, job):
    baseline_ref = resolve_job_baseline(job)
    if not baseline_ref:
        return 70.0
    distances = []
    for result in results:
        baselines = baseline_result_rows(baseline_ref, test_case=result.test_case, params_hash=result.params_hash)
        baseline_features = [item.get("behavior_features") for item in baselines if item.get("behavior_features")]
        if not baseline_features or not result.behavior_features:
            continue
        avg_baseline = average_feature_dicts(baseline_features)
        distances.append(feature_distance(result.behavior_features, avg_baseline))
    if not distances:
        return 70.0
    distance = statistics.mean(distances)
    return max(0.0, min(100.0, 100.0 - distance * 100.0))


def average_feature_dicts(feature_dicts):
    keys = sorted(set().union(*(d.keys() for d in feature_dicts)))
    return {key: statistics.mean(float(d.get(key) or 0) for d in feature_dicts) for key in keys}


def percentile(values, pct):
    if not values:
        return 0
    values = sorted(values)
    index = math.ceil((pct / 100) * len(values)) - 1
    return values[max(0, min(index, len(values) - 1))]


def confidence_for_job(job, results):
    successful = [r for r in results if not r.error_message]
    if job.audit_mode == "standard" and job.runs_per_case >= 5 and len(successful) >= 200 and not job.judge_unavailable:
        if mean_or_zero([metadata_score_for_job(r, job) for r in successful]) >= 70:
            return "Medium"
    return "Low"


def infer_risk_type(job, scores):
    if scores["metadata_score"] < 75:
        return "R7"
    if scores["long_context_score"] < 65 and scores["capability_score"] >= 65:
        return "R5"
    if scores["json_score"] < 70 and scores["capability_score"] >= 65:
        return "R6"
    if scores["consistency_score"] < 65:
        return "R3"
    if scores["behavioral_score"] < 60:
        return "R8"
    if scores["latency_score"] < 60 and scores["capability_score"] >= 70:
        return "R9"
    if scores["capability_score"] < 70:
        return "R1"
    return ""


def any_primary_dimension_low(scores):
    return (
        scores["capability_score"] < 75
        or scores["json_score"] < 70
        or scores["long_context_score"] < 70
        or scores["behavioral_score"] < 65
    )


def create_findings(job, results, scores, mismatches=None):
    mismatches = mismatches or []
    existing_manual = list(AuditFinding.objects.filter(job=job, finding_type__in=["budget_limit_reached", "judge_unavailable"]))
    AuditFinding.objects.filter(job=job).exclude(finding_type__in=["budget_limit_reached", "judge_unavailable"]).delete()
    if mismatches:
        returned_models = sorted({item["returned_model"] for item in mismatches})
        family_mismatch = any(item["family_mismatch"] for item in mismatches)
        AuditFinding.objects.create(
            job=job,
            finding_type="returned_model_mismatch",
            severity="critical" if family_mismatch else "warning",
            risk_type_hint="R1" if family_mismatch and any_primary_dimension_low(scores) else "R7",
            description="Provider metadata returned a model identifier that differs from the claimed or requested model.",
            evidence={
                "claimed_model": job.claimed_model,
                "request_model": job.effective_request_model,
                "returned_models": returned_models,
                "mismatch_count": len(mismatches),
                "family_mismatch": family_mismatch,
            },
            confidence=0.95 if family_mismatch else 0.8,
        )
    finding_specs = [
        ("capability_drop", "R1", "Endpoint outputs showed measurable deviation from baseline capability checks.", scores["capability_score"], 75),
        ("long_context_failure", "R5", "Long-context checks were weaker than expected relative to the baseline.", scores["long_context_score"], 70),
        ("json_schema_error", "R6", "Structured output checks showed elevated JSON or schema-following failures.", scores["json_score"], 70),
        ("bimodal_distribution", "R3", "Repeated runs showed elevated variance or low-score clustering.", scores["consistency_score"], 70),
        ("behavioral_deviation", "R8", "Output behavior features differed from the active baseline.", scores["behavioral_score"], 65),
        ("latency_profile", "R9", "Latency profile showed elevated variance or slow throughput.", scores["latency_score"], 65),
        ("metadata_mismatch", "R7", "API metadata was incomplete or inconsistent in one or more responses.", scores["metadata_score"], 85),
    ]
    for finding_type, risk_type, description, score, threshold in finding_specs:
        if score < threshold:
            AuditFinding.objects.create(
                job=job,
                finding_type=finding_type,
                severity="warning",
                risk_type_hint=risk_type,
                description=description,
                evidence={"score": round(score, 2), "threshold": threshold},
                confidence=min(0.9, max(0.35, (threshold - score) / 100 + 0.45)),
            )
    failed = [r for r in results if r.error_message]
    if failed:
        AuditFinding.objects.create(
            job=job,
            finding_type="provider_errors",
            severity="warning",
            risk_type_hint="",
            description="Some provider calls failed during the audit run.",
            evidence={"failed_tests": len(failed)},
            confidence=0.6,
        )
    for manual in existing_manual:
        manual.pk = None
        manual.save()


def baseline_average(snapshot, test_case, params_hash=None):
    if isinstance(snapshot, dict):
        return baseline_average_for_ref(snapshot, test_case, params_hash=params_hash)
    scores = BaselineResult.objects.filter(snapshot=snapshot, test_case=test_case).values_list("score", flat=True)
    scores = [s for s in scores if s is not None]
    return statistics.mean(scores) if scores else None


def why_this_score(job):
    risk = job.suspected_risk_type or "No dominant risk pattern"
    explanations = {
        "R1": "The strongest signal is a broad capability drop across tested tasks.",
        "R3": "The strongest signal is inconsistent repeated performance, which is consistent with mixed routing.",
        "R5": "The strongest signal is weaker long-context retrieval compared with the matched baseline.",
        "R6": "The strongest signal is weaker JSON or structured-output fidelity.",
        "R7": "The strongest signal is incomplete or inconsistent API metadata.",
        "R8": "The strongest signal is behavioral deviation from the matched baseline.",
        "R9": "The strongest signal is an unusual latency profile; latency is only an auxiliary signal.",
    }
    main = explanations.get(job.suspected_risk_type, "No single risk pattern dominated this audit.")
    if (job.similarity_summary or {}).get("nearest_model"):
        main += f" Candidate comparison shows behavior closer to {(job.similarity_summary or {}).get('nearest_model')} than the claimed baseline."
    return {
        "risk": risk,
        "summary": main,
        "alternative": "Alternative explanations include provider-side system prompts, transient load, safety filtering, or model snapshot differences.",
        "recommendation": "Use Standard Audit results for action; rerun with a fresh official baseline before making production changes.",
    }
