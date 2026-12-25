"""Standard text generation list rates. No account or billing lookup."""

from dataclasses import dataclass
from decimal import Decimal

AS_OF = "2026-12-25"


@dataclass(frozen=True)
class Tariff:
    currency: str
    # Hundredths of currency per million tokens: miss, hit, output.
    rates: tuple[tuple[int, int, int], ...]
    source: str


PRICES = {
    ("deepseek", "deepseek-flash"): Tariff(
        "CNY",
        ((100, 2, 400), (200, 4, 800)),
        "https://api-docs.deepseek.com/zh-cn/quick_start/pricing",
    ),
    ("gemini", "gemini-3.5-flash-lite"): Tariff(
        "USD",
        ((30, 3, 250),),
        "https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite",
    ),
}


def amount(card, inputs, outputs, cached):
    """Exact decimal endpoints. Unknown cache counts span all hits through all misses."""
    values = []
    for miss, hit, out in card.rates:
        for n in (0, inputs) if cached is None else (cached,):
            values.append((inputs - n) * miss + n * hit + outputs * out)
    return [format(Decimal(x).scaleb(-8), "f") for x in (min(values), max(values))]


def preview(provider, quote):
    card = PRICES.get((provider, quote["model"]))
    if not card:
        return None
    output = quote.get("forecast", {}).get("output")
    size = quote["input"]
    return {
        "currency": card.currency,
        "as_of": AS_OF,
        "source": card.source,
        "input": amount(card, size, 0, 0),
        "expected": amount(card, size, output, 0) if output is not None else None,
        "reserved": amount(card, size + quote["margin"], quote["output_limit"], 0),
    }


def billed_range(provider, attempt):
    """Reprice recorded usage. Missing or contradictory counters never mean free."""
    model = attempt.get("served") or attempt.get("model")
    card = PRICES.get((provider, model)) if isinstance(model, str) else None
    usage = attempt.get("usage")
    if not card or not isinstance(usage, dict):
        return None
    inputs, outputs, total = (
        usage.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens")
    )
    if any(type(v) is not int or not 0 <= v <= 10**9 for v in (inputs, outputs, total)):
        return None
    if not total or inputs + outputs != total:
        return None
    details = usage.get("prompt_tokens_details")
    hits = [usage.get("prompt_cache_hit_tokens")]
    if isinstance(details, dict):
        hits.append(details.get("cached_tokens"))
    misses = usage.get("prompt_cache_miss_tokens")
    if misses is not None:
        if type(misses) is not int:
            return None
        hits.append(inputs - misses)
    counts = [v for v in hits if v is not None]
    if any(type(v) is not int or not 0 <= v <= inputs for v in counts) or len(set(counts)) > 1:
        return None
    cached = counts[0] if counts else None
    return {
        "currency": card.currency,
        "cached": cached,
        "range": amount(card, inputs, outputs, cached),
    }


def cost_summary(provider, attempts):
    rows = [billed_range(provider, a) for a in attempts if a.get("generation_started")]
    if not rows or any(r is None for r in rows) or len({r["currency"] for r in rows}) != 1:
        return None
    return {
        "currency": rows[0]["currency"],
        "as_of": AS_OF,
        "cache_unknown": any(r["cached"] is None for r in rows),
        "range": [format(sum(Decimal(r["range"][i]) for r in rows), "f") for i in range(2)],
    }
