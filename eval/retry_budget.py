"""Offline decision replay. Test results are real, model responses and usage are simulated."""

import json
from pathlib import Path
from unittest.mock import patch

from src import engine
from src.verify import run_tests, snapshot_id

ROOT = Path(__file__).resolve().parents[1] / "examples/checkout"


def trial(limit, mode, check=run_tests, spent=1000):
    replies = iter(json.loads((ROOT / "retry.json").read_text(encoding="utf8")))
    requests = []

    def simulate(provider, payload):
        requests.append([b["path"] for b in payload["files"]])
        return next(replies), {"usage": {"total_tokens": spent if len(requests) == 1 else 900}}

    with patch.object(engine, "generate", simulate), patch.object(engine, "run_tests", check):
        result = engine.repair(
            ROOT,
            "threshold",
            focus="shop/rates.py",
            trusted=True,
            provider="deepseek",
            attempts=2,
            token_budget=limit,
            fit_context=mode != "stop",
            reserve_retry=mode == "split",
        )
    quotes = [a["estimate"] for a in result["attempts"] if "estimate" in a]
    return {
        "mode": mode,
        "limit": limit,
        "simulated_first": spent,
        "status": result["status"],
        "reserved": [q["reserved"] for q in quotes],
        "allowance": [q["allowance"] for q in quotes],
        "packed": [q["round"] for q in quotes if q["packed"]],
        "requests": requests,
        "reason": result.get("reason"),
    }


if __name__ == "__main__":
    cache = {}

    def check(files):
        key = snapshot_id(files)
        if key not in cache:
            cache[key] = run_tests(files)
        return cache[key]

    for budget in (4000, 4500, 4600, 4700, 4800, 4900, 5000, 6500, 7000, 7500):
        for mode in ("stop", "fit", "split"):
            print(json.dumps(trial(budget, mode, check), ensure_ascii=True))
