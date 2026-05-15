import statistics
from collections import defaultdict

from .baseline_store import baseline_key, baseline_result_rows, candidate_baselines, resolve_job_baseline
from .fixtures import MVP_TEST_SET_VERSION
from .features import feature_distance
from .models import AuditResult


def model_family(model_id):
    model_id = model_id or ""
    if "/" in model_id:
        return model_id.split("/", 1)[0].lower()
    lowered = model_id.lower()
    for family in ["openai", "anthropic", "google", "z-ai", "qwen", "moonshotai", "deepseek", "x-ai", "siliconflow"]:
        if family in lowered:
            return family
    return lowered.split("-", 1)[0]


def returned_model_mismatches(job, results):
    mismatches = []
    expected = {job.claimed_model, job.effective_request_model}
    for result in results:
        returned = result.model_returned or ""
        if returned and returned not in expected:
            mismatches.append(
                {
                    "test_case_id": result.test_case_id,
                    "returned_model": returned,
                    "claimed_model": job.claimed_model,
                    "request_model": job.effective_request_model,
                    "family_mismatch": model_family(returned) not in {model_family(job.claimed_model), model_family(job.effective_request_model)},
                }
            )
    return mismatches


def compute_similarity_summary(job):
    results = list(AuditResult.objects.filter(job=job).select_related("test_case"))
    if not results:
        return {}
    candidates = candidate_baselines(required_runs_per_case=job.runs_per_case, test_set_version=MVP_TEST_SET_VERSION)
    claimed_ref = resolve_job_baseline(job)
    claimed_key = baseline_key(claimed_ref) if claimed_ref else ""
    scores = []
    for candidate in candidates:
        similarity = similarity_to_snapshot(job, results, candidate)
        if similarity is not None:
            scores.append(
                {
                    "model": candidate["model_id"],
                    "baseline_key": baseline_key(candidate),
                    "similarity": round(similarity, 2),
                }
            )
    if not scores:
        return {}
    claimed = next((item for item in scores if item["baseline_key"] == claimed_key), None)
    nearest = max(scores, key=lambda item: item["similarity"])
    claimed_similarity = claimed["similarity"] if claimed else None
    return {
        "claimed_model": job.claimed_model,
        "claimed_baseline_key": claimed_key,
        "claimed_similarity": claimed_similarity,
        "nearest_model": nearest["model"] if nearest["baseline_key"] != claimed_key else "",
        "nearest_baseline_key": nearest["baseline_key"] if nearest["baseline_key"] != claimed_key else None,
        "nearest_similarity": nearest["similarity"] if nearest["baseline_key"] != claimed_key else None,
        "nearest_gap": round((nearest["similarity"] - claimed_similarity), 2) if claimed_similarity is not None and nearest["baseline_key"] != claimed_key else 0,
        "candidates": scores,
    }


def similarity_to_snapshot(job, results, snapshot):
    by_case = defaultdict(list)
    for result in results:
        if not result.error_message:
            by_case[result.test_case_id].append(result)
    case_scores = []
    for test_case_id, case_results in by_case.items():
        baselines = baseline_result_rows(snapshot, test_case=case_results[0].test_case, params_hash=case_results[0].params_hash)
        if not baselines:
            continue
        result_score = statistics.mean(result_quality_score(result) for result in case_results)
        baseline_scores = [item.get("score") for item in baselines if item.get("score") is not None]
        baseline_score = statistics.mean(baseline_scores) if baseline_scores else 0.0
        score_similarity = max(0.0, 100.0 - abs(result_score - baseline_score))
        behavior_similarity = behavior_similarity_for_case(case_results, baselines)
        case_scores.append((score_similarity * 0.75) + (behavior_similarity * 0.25))
    if not case_scores:
        return None
    return statistics.mean(case_scores)


def result_quality_score(result):
    scores = []
    if result.assertion_score is not None:
        scores.append(result.assertion_score)
    if result.judge_score is not None:
        scores.append(result.judge_score)
    if not scores:
        return 0.0
    return statistics.mean(scores)


def behavior_similarity_for_case(results, baselines):
    result_features = [r.behavior_features for r in results if r.behavior_features]
    baseline_features = [item.get("behavior_features") for item in baselines if item.get("behavior_features")]
    if not result_features or not baseline_features:
        return 70.0
    result_avg = average_feature_dicts(result_features)
    baseline_avg = average_feature_dicts(baseline_features)
    return max(0.0, min(100.0, 100.0 - feature_distance(result_avg, baseline_avg) * 100.0))


def average_feature_dicts(feature_dicts):
    keys = sorted(set().union(*(d.keys() for d in feature_dicts)))
    return {key: statistics.mean(float(d.get(key) or 0) for d in feature_dicts) for key in keys}
