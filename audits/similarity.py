import statistics
from collections import defaultdict

from .fixtures import MVP_TEST_SET_VERSION
from .features import feature_distance
from .models import AuditResult, BaselineResult, BaselineSnapshot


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
    candidates = (
        BaselineSnapshot.objects.filter(is_active=True, test_set_version=MVP_TEST_SET_VERSION, runs_per_case__gte=job.runs_per_case)
        .exclude(official_provider="fixture")
        .order_by("model_id")
    )
    scores = []
    for snapshot in candidates:
        similarity = similarity_to_snapshot(job, results, snapshot)
        if similarity is not None:
            scores.append({"model": snapshot.model_id, "snapshot_id": snapshot.id, "similarity": round(similarity, 2)})
    if not scores:
        return {}
    claimed = next((item for item in scores if item["snapshot_id"] == job.baseline_snapshot_id), None)
    nearest = max(scores, key=lambda item: item["similarity"])
    claimed_similarity = claimed["similarity"] if claimed else None
    return {
        "claimed_model": job.claimed_model,
        "claimed_snapshot_id": job.baseline_snapshot_id,
        "claimed_similarity": claimed_similarity,
        "nearest_model": nearest["model"] if nearest["snapshot_id"] != job.baseline_snapshot_id else "",
        "nearest_snapshot_id": nearest["snapshot_id"] if nearest["snapshot_id"] != job.baseline_snapshot_id else None,
        "nearest_similarity": nearest["similarity"] if nearest["snapshot_id"] != job.baseline_snapshot_id else None,
        "nearest_gap": round((nearest["similarity"] - claimed_similarity), 2) if claimed_similarity is not None and nearest["snapshot_id"] != job.baseline_snapshot_id else 0,
        "candidates": scores,
    }


def similarity_to_snapshot(job, results, snapshot):
    by_case = defaultdict(list)
    for result in results:
        if not result.error_message:
            by_case[result.test_case_id].append(result)
    case_scores = []
    for test_case_id, case_results in by_case.items():
        baselines = list(
            BaselineResult.objects.filter(
                snapshot=snapshot,
                test_case_id=test_case_id,
                params_hash=case_results[0].params_hash,
            )
        )
        if not baselines:
            continue
        result_score = statistics.mean(result_quality_score(result) for result in case_results)
        baseline_scores = [b.score for b in baselines if b.score is not None]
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
    baseline_features = [b.behavior_features for b in baselines if b.behavior_features]
    if not result_features or not baseline_features:
        return 70.0
    result_avg = average_feature_dicts(result_features)
    baseline_avg = average_feature_dicts(baseline_features)
    return max(0.0, min(100.0, 100.0 - feature_distance(result_avg, baseline_avg) * 100.0))


def average_feature_dicts(feature_dicts):
    keys = sorted(set().union(*(d.keys() for d in feature_dicts)))
    return {key: statistics.mean(float(d.get(key) or 0) for d in feature_dicts) for key in keys}
