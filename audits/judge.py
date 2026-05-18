import json
import re

from .adapter import OpenAIChatAdapter, ProviderError
from .params import DEFAULT_CALL_PARAMS
from truetoken.settings import settings


class JudgeUnavailable(Exception):
    pass


JUDGE_CATEGORIES = {"coding", "reasoning", "instruction"}


def judge_is_configured():
    return bool(settings.JUDGE_API_KEY and settings.JUDGE_MODEL and settings.JUDGE_BASE_URL)


def should_judge(test_case):
    return test_case.category in JUDGE_CATEGORIES and (test_case.judge_config or {}).get("enabled", False)


def judge_response(test_case, response_text):
    if not judge_is_configured():
        raise JudgeUnavailable("Judge is not configured.")

    rubric = (test_case.judge_config or {}).get("rubric") or "Score task correctness."
    prompt = f"""You are grading an LLM audit response.

Return JSON only with keys score and reason.
score must be a number from 0 to 10.

Task:
{test_case.prompt_template}

Rubric:
{rubric}

Response:
{response_text}
"""
    params = dict(DEFAULT_CALL_PARAMS)
    params["max_tokens"] = 300
    try:
        result = OpenAIChatAdapter(settings.JUDGE_BASE_URL, settings.JUDGE_API_KEY, timeout=45).chat_completion(
            settings.JUDGE_MODEL,
            prompt,
            params,
        )
    except ProviderError as exc:
        raise JudgeUnavailable(str(exc)) from exc
    return parse_judge_score(result.response_text)


def parse_judge_score(text):
    try:
        payload = json.loads((text or "").strip())
        score = float(payload["score"])
        reason = str(payload.get("reason", ""))
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        match = re.search(r"(\d+(?:\.\d+)?)", text or "")
        if not match:
            raise JudgeUnavailable("Judge response did not contain a score.")
        score = float(match.group(1))
        reason = (text or "").strip()[:240]
    score = max(0.0, min(10.0, score))
    return score * 10.0, reason
