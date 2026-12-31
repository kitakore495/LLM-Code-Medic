"""Offline by default. Collect candidates separately from executing reviewed code."""

import argparse
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv

from src.budget import actual_total, estimate
from src.engine import repair
from src.models import OUTPUT_LIMIT, SYSTEM, InvalidAnswer, request_json, serialize
from src.workspace import digest

from .upstream_cases import CASES, passed, qualify

MODES = ("single", "fixed", "frozen", "agent")
CAP = 6000
TOKENS = 14000


def normalize(payload):
    def stable(trace):
        return re.sub(r" in \d+(?:\.\d+)?s(?=\s*$)", " in <time>", trace)

    data = {**payload, "failure": stable(payload["failure"])}
    if "feedback" in data:
        feedback = data["feedback"]
        data["feedback"] = {**feedback, "result": stable(feedback["result"])}
    return data


def freeze(files, info, blocks, *args):
    return {"action": "freeze", "reason": "固定首轮范围"}, info, blocks


class Responses:
    def __init__(self, directory, collect=False):
        self.root = Path(directory)
        self.collect = collect
        self.calls = 0
        self.charged = 0
        self.requests = []

    def __call__(self, provider, payload):
        model = estimate(provider, payload)["model"]
        effort = (
            "disabled" if provider == "deepseek" else os.getenv("MEDIC_GEMINI_EFFORT", "default")
        )
        key = digest(serialize([SYSTEM, provider, model, effort, OUTPUT_LIMIT, normalize(payload)]))
        self.requests.append(key)
        approved = self.root / "reviewed" / f"{key}.json"
        pending = self.root / "pending" / approved.name
        if approved.is_file():
            record = json.loads(approved.read_text("utf8"))
            if record["key"] != key or record["meta"]["model"] != model:
                raise ValueError("录制结果与请求不匹配")
            if record["answer"] is None:
                raise InvalidAnswer(provider, record["meta"])
            return record["answer"], record["meta"]
        if self.collect and not pending.exists() and self.calls < 12:
            pending.parent.mkdir(exist_ok=True)
            self.calls += 1
            try:
                answer, meta = request_json(provider, payload, SYSTEM, disable_thinking=True)
            except InvalidAnswer as exc:
                answer, meta = None, exc.meta
            except ValueError:
                self.collect = False
                raise
            total = actual_total(meta)
            if total is None:
                self.collect = False
            else:
                self.charged += total
            with pending.open("x", encoding="utf8") as fh:
                json.dump(
                    {"key": key, "answer": answer, "meta": meta}, fh, ensure_ascii=False, indent=2
                )
        raise ValueError("候选尚未审核" if pending.exists() else "缺少已审核响应")


def evaluate(
    case,
    files,
    root,
    mode,
    provider,
    responses,
    correct_noop=False,
    *,
    normalize_undo=False,
    agent_single=False,
    trace_rounds=False,
):
    responses.requests.clear()
    result = repair(
        root,
        case.query,
        provider=provider,
        trusted=True,
        attempts=1 if mode == "single" else 2,
        budget=CAP,
        token_budget=TOKENS,
        agent=mode in ("frozen", "agent") or agent_single,
        normalize_undo=normalize_undo,
        policy=freeze if mode == "frozen" else None,
        generator=responses,
        correct_noop=correct_noop and mode == "agent",
    )
    attempts = result["attempts"]
    row = {
        "case": case.name,
        "mode": mode,
        "status": result["status"],
        "reason": result.get("reason"),
        "requests": responses.requests.copy(),
        "tested": any("check" in a for a in attempts),
        "rejection": attempts[-1].get("rejection") if attempts else None,
        "served": [a.get("served") for a in attempts if a.get("generation_started")],
        "tokens": [actual_total(a) for a in attempts if a.get("generation_started")],
        "actions": [d["action"] for d in result.get("decisions", [])],
        "accepted": None,
    }
    if trace_rounds:
        row["rounds"] = [
            {
                "tested": "check" in a,
                "rejection": a.get("rejection"),
                "delta": {
                    key: len(a["delta"][key]) for key in ("fixed", "remaining", "regressions")
                }
                if a.get("delta")
                else None,
            }
            for a in attempts
        ]
    if normalize_undo or agent_single:
        row["converted"] = any(a.get("normalized_revert") for a in attempts)
    if result["status"] == "VERIFIED":
        candidate = {**files, **{c["path"]: c["text"] for c in result["changes"]}}
        check = case.accept(candidate)
        row["accepted"] = passed(check, case)
        row["failed"] = [k for k, v in check["cases"].items() if v != "passed"]
        row["error"] = check.get("error")
        if case.name == "counts":
            # Found after inspecting the first runs. Never used for selection or scoring.
            extra = case.tests(
                (
                    "assert sorted(sample(iter('ab'), 2, counts=iter([1,1]), strict=True)) == ['a','b']",
                )
            )
            followup = case.accept({**candidate, "test_extra.py": extra})
            row["posthoc_iterator"] = (
                followup["cases"].get("test_extra::test_0") if not followup.get("error") else None
            )
    return row


def summarize(rows):
    totals = {}
    for mode in MODES:
        group = [r for r in rows if r["mode"] == mode]
        tokens = [t for r in group for t in r.get("tokens", [])]
        totals[mode] = {
            "tasks": len(group),
            "visible_pass": sum(r["status"] == "VERIFIED" for r in group),
            "accepted": sum(r["accepted"] is True for r in group),
            "not_evaluated": sum(r["accepted"] is None for r in group),
            "requests": sum(len(r.get("requests", [])) for r in group),
            "known_tokens": sum(t for t in tokens if t is not None),
            "unknown_usage": tokens.count(None),
        }
    return totals


def paired(rows):
    """Check shared first answers before attributing differences to a policy."""
    for case in CASES:
        by_mode = {r["mode"]: r.get("requests", []) for r in rows if r["case"] == case.name}
        for left, right in (("single", "fixed"), ("frozen", "agent")):
            if not by_mode.get(left) or by_mode[left][:1] != by_mode.get(right, [])[:1]:
                return False
    return True


def run(directory, provider, collect=False, correct_noop=False):
    responses = Responses(directory, collect)
    rows = []
    for case in CASES:
        try:
            files = qualify(case, directory)
        except (OSError, ValueError) as exc:
            rows.extend(
                {
                    "case": case.name,
                    "mode": mode,
                    "status": "INVALID_CASE",
                    "reason": str(exc),
                    "accepted": None,
                }
                for mode in MODES
            )
            continue
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, content in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content.encode())
            for mode in MODES:
                rows.append(evaluate(case, files, root, mode, provider, responses, correct_noop))
    return {
        "provider": provider,
        "correct_noop": correct_noop,
        "budget": CAP,
        "token_budget": TOKENS,
        "calls_this_run": responses.calls,
        "reported_tokens_this_run": responses.charged,
        "paired_inputs": paired(rows),
        "summary": summarize(rows),
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--trusted", action="store_true", required=True)
    parser.add_argument("--provider", choices=["deepseek", "gemini"], default="deepseek")
    parser.add_argument(
        "--collect",
        action="store_true",
        help="Send public tasks to provider for paid generation; never run new answers",
    )
    parser.add_argument("--correct-noop", action="store_true")
    args = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    report = run(args.directory, args.provider, args.collect, args.correct_noop)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["paired_inputs"] or any(
        r["status"] in {"ERROR", "INVALID_CASE"} or r.get("error") for r in report["rows"]
    ):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
