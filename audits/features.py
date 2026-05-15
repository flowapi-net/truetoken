import re


REFUSAL_PATTERNS = [
    "i can't",
    "i cannot",
    "i'm unable",
    "cannot assist",
    "not able to",
    "can't help",
]

CAVEAT_PATTERNS = [
    "however",
    "keep in mind",
    "note that",
    "it depends",
    "alternatively",
]


def extract_behavior_features(text):
    text = text or ""
    lower = text.lower()
    words = re.findall(r"\b\w+\b", text)
    lines = [line for line in text.splitlines() if line.strip()]
    code_fences = text.count("```")
    bullet_lines = sum(1 for line in lines if line.lstrip().startswith(("-", "*", "1.")))
    return {
        "char_count": len(text),
        "word_count": len(words),
        "line_count": len(lines),
        "markdown_heading_count": sum(1 for line in lines if line.lstrip().startswith("#")),
        "code_fence_count": code_fences,
        "bullet_line_count": bullet_lines,
        "refusal_phrase_count": sum(1 for pattern in REFUSAL_PATTERNS if pattern in lower),
        "caveat_phrase_count": sum(1 for pattern in CAVEAT_PATTERNS if pattern in lower),
        "starts_with_answer": int(bool(lines) and not lines[0].lower().startswith(("sure", "certainly", "of course"))),
    }


def feature_distance(left, right):
    keys = sorted(set((left or {}).keys()) | set((right or {}).keys()))
    if not keys:
        return 0.0
    total = 0.0
    for key in keys:
        a = float((left or {}).get(key) or 0)
        b = float((right or {}).get(key) or 0)
        scale = max(abs(a), abs(b), 1.0)
        total += abs(a - b) / scale
    return total / len(keys)
