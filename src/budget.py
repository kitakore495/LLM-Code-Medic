"""Local estimates only. No credentials, network, prompt logging or tokenizers."""

import os
from math import ceil

from .models import DEFAULTS, OUTPUT_LIMIT, SYSTEM, serialize


def estimate(provider, payload):
    """Attribute each added JSON segment to a field, including escaping and metadata."""
    deepseek = provider == "deepseek"

    def count(text, field):
        ascii_chars = sum(c.isascii() for c in text)
        cjk = sum("\u4e00" <= c <= "\u9fff" for c in text)
        rest = len(text) - ascii_chars - cjk
        # Code-heavy JSON contains far more punctuation than the English instructions.
        weight = {
            "system": 0.30 if deepseek else 0.25,
            "files": 0.38 if deepseek else 0.40,
            "feedback": 0.36,
            "failure": 0.33,
        }.get(field, 0.35)
        return ceil(ascii_chars * weight + cjk * 0.60 + rest * 2)

    model = os.getenv(f"MEDIC_{provider.upper()}_MODEL") or DEFAULTS[provider][1]
    parts = {"system": count(SYSTEM, "system")}
    for i, (key, value) in enumerate(payload.items()):
        # json.dumps uses ", " between members. Reuse the closing brace from the first.
        member = serialize({key: value})
        parts[key] = count(member if not i else ", " + member[1:-1], key)
    size = sum(parts.values())
    margin = ceil(size / 5)
    return {
        "model": model,
        "parts": parts,
        "input": size,
        "output_limit": OUTPUT_LIMIT,
        "margin": margin,
        "reserved": size + margin + OUTPUT_LIMIT,
    }


def actual_total(attempt):
    usage = attempt.get("usage")
    total = usage.get("total_tokens") if isinstance(usage, dict) else None
    return total if type(total) is int and total > 0 else None
