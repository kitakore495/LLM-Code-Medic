"""Matched budget experiments. Capture distinct prompts only after deciding all replay steps."""

import argparse
import json
import os
import re
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import mean
from unittest.mock import patch

from dotenv import load_dotenv

from src import engine
from src.budget import actual_total, estimate
from src.forecast import predict
from src.models import DEFAULTS, OUTPUT_LIMIT, SYSTEM, InvalidAnswer
from src.pricing import cost_summary
from src.verify import run_tests, verdict
from src.workspace import apply_edits, digest

from .budget_tasks import tasks
from .forecast import examples
from .paired import HIDDEN, capture, fingerprint

POLICIES = ("fixed", "first", "dynamic")


class Pending(Exception):
    pass


def clean(files):
    check = run_tests(files)
    check["trace"] = re.sub(r" in \d+(\.\d+)?s\b", "", check.get("trace", "")).replace("\r\n", "\n")
    return check


def decide(policy, q):
    if q["over"] and (policy == "dynamic" or (policy == "first" and q["round"] == 1)):
        return "fit"
    return "send"


def reference(task, check):
    before = check(task.files)
    private = check(task.files | {HIDDEN: task.hidden})
    gold = apply_edits(task.files, set(task.files), task.gold)
    verified = check(gold | {HIDDEN: task.hidden})
    if (
        before.get("exit") != 1
        or verdict(private, verified) != "VERIFIED"
        or not any("test_private" in k and v == "failure" for k, v in private["cases"].items())
    ):
        raise ValueError("Invalid acceptance case " + task.name)
    return before, private


def budgets(task, baseline, provider):
    error = "\n" + baseline["trace"]
    _, blocks = engine.locate(task.files, error, "focused", "")
    payload = {"failure": error[:6000], "files": blocks}
    base = estimate(provider, {**payload, "files": []})["reserved"]
    full = estimate(provider, payload)["reserved"]
    return {"tight": base + (full - base) * 80 // 100, "retry": full + 900}


def identity(task, provider, payload):
    model = os.getenv("MEDIC_" + provider.upper() + "_MODEL") or DEFAULTS[provider][1]
    effort = os.getenv("MEDIC_GEMINI_EFFORT", "default") if provider == "gemini" else "default"
    return fingerprint(
        [task.name, task.files, task.hidden, provider, model, effort, OUTPUT_LIMIT, SYSTEM, payload]
    )


def forecast_errors(training, task, provider, q, meta):
    effort = meta.get("effort", "default")
    prior = (
        [
            (t["input"], t["output"])
            for t in training
            if t["case"] != task.name
            and t["provider"] == provider
            and t["model"] == q["model"]
            and t["effort"] == effort
        ]
        if q["round"] == 1
        else []
    )
    pred = predict(prior, q["input"])
    total = actual_total(meta)
    return abs(pred["total"] - total) if total and "total" in pred else None


# Separate intervention: provide a partial first edit and a simulated debit.
# No scoring tests are used in these edits.
PARTIAL = {
    "calendar": {
        "path": "leave/work.py",
        "old": "while start < end:",
        "new": "while start <= end:",
    },
    "queue_order": {"path": "dispatch/api.py", "old": "ranked[:limit+1]", "new": "ranked[:limit]"},
}


def run_trial(task, provider, policy, limit, check, private, training, fetch, *, stress=False):
    keys = []

    def reply(service, payload):
        if stress and "feedback" not in payload:
            return {"edits": [PARTIAL[task.name]]}, {"usage": {"total_tokens": 1000}}
        key = identity(task, service, payload)
        keys.append(key)
        record = fetch(key, task, service, payload)
        if (
            record["payload"] != payload
            or record["provider"] != service
            or record["case"] != task.name
            or record["snapshot"] != fingerprint(task.files)
            or record["hidden_hash"] != digest(task.hidden)
            or record["prompt_hash"] != fingerprint([SYSTEM, payload])
            or record["requested_model"] != estimate(service, payload)["model"]
        ):
            # ValueError is a normal provider error to engine.repair. A stale
            # fixture must stop the entire run, not become a failed model trial.
            raise RuntimeError("Record mismatch")
        if "error" in record:
            if "meta" in record:
                raise InvalidAnswer(service, record["meta"])
            raise ValueError(record["error"])
        return record["answer"], record["meta"]

    with (
        patch.object(engine, "run_tests", check),
        patch.object(engine, "snapshot", lambda _: task.files),
        patch.object(engine, "generate", reply),
    ):
        result = engine.repair(
            None,
            trusted=True,
            provider=provider,
            attempts=2,
            token_budget=limit,
            approve=lambda q: decide(policy, q),
        )
    state = result["status"]
    queue_behavior = None
    if state == "VERIFIED":
        candidate = task.files | {c["path"]: c["text"] for c in result["changes"]}
        if task.name == "queue_order":
            # Post-hoc sensitivity check only. Keep the original scoring oracle intact.
            behavior = task.hidden.replace("    assert key(rows[0]) < key(rows[2])\n", "")
            assert behavior != task.hidden
            queue_behavior = verdict(private, check(candidate | {HIDDEN: behavior})) == "VERIFIED"
        if verdict(private, check(candidate | {HIDDEN: task.hidden})) != "VERIFIED":
            state = "HIDDEN_FAILED"
    attempts = [a for a in result["attempts"] if a.get("generation_started")]
    if stress:
        attempts = attempts[1:]
    totals = [actual_total(a) for a in attempts]
    used = sum(t for t in totals if t is not None)
    missing = totals.count(None)
    quotes = [a["estimate"] for a in attempts]
    assert all(q["reserved"] <= q["allowance"] for q in quotes)
    return {
        "case": task.name,
        "provider": provider,
        "policy": policy,
        "limit": limit,
        "simulated_debit": 1000 if stress else 0,
        "retry_requested": len(result["attempts"]) > 1,
        "status": state,
        "queue_behavior": queue_behavior,
        "keys": keys,
        "known": used,
        "totals": totals,
        "unknown": missing,
        "over": used > limit - (1000 if stress else 0)
        if not missing or used > limit - (1000 if stress else 0)
        else None,
        "packed": [q["round"] for q in quotes if q["packed"]],
        "errors": [
            forecast_errors(training, task, provider, q, a)
            for q, a in zip(quotes, attempts, strict=True)
        ],
        "cost": cost_summary(provider, attempts),
    }


def cost_per_success(group, wins):
    costs = [row["cost"] for row in group if row["keys"]]
    if not wins or not costs or any(c is None for c in costs):
        return None
    if len({c["currency"] for c in costs}) != 1:
        return None
    return {
        "currency": costs[0]["currency"],
        "range": [
            format(sum(Decimal(c["range"][i]) for c in costs) / wins, ".8f") for i in range(2)
        ],
    }


def summary(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["provider"], row["policy"]].append(row)
    for (provider, policy), group in groups.items():
        wins = sum(r["status"] == "VERIFIED" for r in group)
        errors = [e for r in group for e in r["errors"] if e is not None]
        known = sum(r["known"] for r in group)
        missing = sum(r["unknown"] for r in group)
        yield {
            "provider": provider,
            "policy": policy,
            "configs": len(group),
            "verified": wins,
            "hidden_failed": sum(r["status"] == "HIDDEN_FAILED" for r in group),
            "retry_considered": sum(r["retry_requested"] for r in group),
            "retries": sum(len(r["keys"]) > (0 if r["simulated_debit"] else 1) for r in group),
            "refitted": sum(2 in r["packed"] for r in group),
            "cost_per_success": cost_per_success(group, wins),
            "no_send": sum(not r["keys"] for r in group),
            "calls": sum(len(r["keys"]) for r in group),
            "known": known,
            "missing": missing,
            "over": sum(r["over"] is True for r in group),
            "uncertain": sum(r["over"] is None for r in group),
            "predicted": len(errors),
            "mae": round(mean(errors), 1) if errors else None,
            "tokens_per_success": round(known / wins, 1) if wins and not missing else None,
        }


def unique_usage(rows):
    unique = {}
    for row in rows:
        for key, total, error in zip(row["keys"], row["totals"], row["errors"], strict=True):
            if unique.setdefault(key, (total, error)) != (total, error):
                raise RuntimeError("Repeated request has inconsistent usage")
    errors = [e for _, e in unique.values() if e is not None]
    return {
        "distinct": len(unique),
        "known_tokens": sum(t or 0 for t, _ in unique.values()),
        "missing": sum(t is None for t, _ in unique.values()),
        "predicted": len(errors),
        "mae": round(mean(errors), 1) if errors else None,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--history", type=Path, help="Counts from v7.8 synthetic records only")
    p.add_argument("--capture", action="store_true")
    p.add_argument(
        "--stress",
        action="store_true",
        help="Separate partial first edit simulation, report only measured retry tokens",
    )
    p.add_argument("--reviewed", action="store_true")
    args = p.parse_args()
    if not args.reviewed and args.folder.exists() and any(args.folder.glob("*.json")):
        p.error("Review saved responses before using --reviewed")
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    training = list(examples(args.history)) if args.history else []
    pending = {}
    cache = {}
    rows = []

    def check(files):
        key = fingerprint(files)
        if key not in cache:
            cache[key] = clean(files)
        return cache[key]

    def fetch(key, task, provider, payload):
        path = args.folder / (key + ".json")
        if args.reviewed and path.is_file():
            return json.loads(path.read_text("utf8"))
        pending[key] = (task, provider, payload)
        raise Pending

    for task in tasks():
        if args.stress and task.name not in PARTIAL:
            continue
        baseline, private = reference(task, check)
        for provider in DEFAULTS:
            bands = budgets(task, baseline, provider)
            if args.stress:
                # Retry gets the full first-round reserve plus 300 tokens for feedback.
                bands = {"stress": bands["retry"] - 900 + 1000 + 300}
            for band, limit in bands.items():
                for policy in POLICIES:
                    try:
                        row = run_trial(
                            task,
                            provider,
                            policy,
                            limit,
                            check,
                            private,
                            training,
                            fetch,
                            stress=args.stress,
                        )
                    except Pending:
                        continue
                    rows.append({**row, "band": band})
    print(json.dumps({"pending": len(pending), "completed": len(rows)}), flush=True)
    if pending:
        for key, (task, provider, payload) in pending.items():
            print(
                json.dumps(
                    {
                        "id": key,
                        "task": task.name,
                        "provider": provider,
                        "round": 2 if "feedback" in payload else 1,
                        "paths": [b["path"] for b in payload["files"]],
                    }
                ),
                flush=True,
            )
        if not args.capture:
            return
        args.folder.mkdir(parents=True, exist_ok=True)
        for key, (task, provider, payload) in pending.items():
            with (args.folder / (key + ".json")).open("x", encoding="utf8") as f:
                json.dump(capture(task, provider, payload), f, indent=2, ensure_ascii=False)
        return
    for row in rows:
        print(json.dumps(row))
    print(json.dumps(unique_usage(rows)))
    for result in summary(rows):
        print(json.dumps(result))


if __name__ == "__main__":
    main()
