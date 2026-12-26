"""Local estimates only. No credentials, network, prompt logging or tokenizers."""

import os
from math import ceil

from .models import DEFAULTS, OUTPUT_LIMIT, SYSTEM, serialize


def units(provider, text, field):
    """Unrounded hundredths of estimated tokens, additive across JSON segments."""
    deepseek = provider == "deepseek"
    ascii_chars = sum(c.isascii() for c in text)
    cjk = sum("\u4e00" <= c <= "\u9fff" for c in text)
    rest = len(text) - ascii_chars - cjk
    weight = {
        "system": 30 if deepseek else 25,
        "files": 38 if deepseek else 40,
        "feedback": 36,
        "failure": 33,
    }.get(field, 35)
    return ascii_chars * weight + cjk * 60 + rest * 200


def estimate(provider, payload):
    def count(text, field):
        return ceil(units(provider, text, field) / 100)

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


def reconcile(quote, attempt):
    """Compare reported and forecast usage without confusing a reservation with a prediction."""
    total = actual_total(attempt)
    usage = attempt.get("usage")
    if not isinstance(usage, dict):
        return {}
    forecast = quote.get("forecast", {}).get("total")
    output = usage.get("completion_tokens")
    return {
        "forecast_delta": total - forecast if total is not None and forecast is not None else None,
        "reserve_delta": total - quote["reserved"] if total is not None else None,
        "at_output_limit": type(output) is int and output >= quote["output_limit"],
    }


def meter(attempts, limit):
    """Only generation attempts count. Local composition and unsent quotes do not."""
    totals = [actual_total(a) for a in attempts if a.get("generation_started")]
    known = sum(t for t in totals if t is not None)
    missing = totals.count(None)
    over = None
    if limit and (not missing or known > limit):
        over = known > limit
    return {"known": known, "missing": missing, "limit": limit or None, "over": over}
