import hashlib
import json


DEFAULT_CALL_PARAMS = {
    "temperature": 0,
    "top_p": 1,
    "max_tokens": 700,
    "stream": False,
    "system_prompt": "You are a careful assistant. Answer the user's task directly.",
}


def params_hash(params):
    normalized = json.dumps(params, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
