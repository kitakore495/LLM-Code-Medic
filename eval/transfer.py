"""Offline by default. Send only public upstream snippets with explicit --collect."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv

from .transfer_cases import CASES
from .upstream_cases import qualify
from .upstream_trial import Responses, evaluate

MODES = ("single", "frozen", "agent", "normalized")


def paired(rows):
    if set(rows) != set(MODES):
        return False
    for row in rows.values():
        if (
            row.get("error")
            or not row["requests"]
            or row["status"] not in {"VERIFIED", "REJECTED", "NEEDS_INPUT", "BUDGET"}
        ):
            return False
        if row["status"] == "VERIFIED" and not isinstance(row["accepted"], bool):
            return False
    return (
        len({r["requests"][0] for r in rows.values()}) == 1
        and rows["agent"]["requests"] == rows["normalized"]["requests"]
    )


def public_result(rows):
    if not paired(rows):
        raise ValueError("Unavailable or unpaired results")
    result = {}
    for mode, row in rows.items():
        if None in row["tokens"] or len(row["tokens"]) != len(row["requests"]):
            raise ValueError("Missing usage")
        result[mode] = {
            "status": row["status"],
            "accepted": row["accepted"],
            "rounds": row["rounds"],
            "failed_checks": row.get("failed", []),
            "requests": len(row["requests"]),
            "tokens": sum(row["tokens"]),
            "actions": row["actions"],
            "rejection": row["rejection"],
            "converted": row.get("converted", False),
        }
    result["same_requests"] = rows["frozen"]["requests"] == rows["agent"]["requests"]
    return result


def run(directory, collect=False):
    cache = Responses(directory, collect)
    report = {}
    tasks = [(case, qualify(case, directory)) for case in CASES]
    for case, files in tasks:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, content in files.items():
                target = root / name
                target.parent.mkdir(exist_ok=True, parents=True)
                target.write_bytes(content.encode())
            rows = {}
            for mode in MODES:
                row = evaluate(
                    case,
                    files,
                    root,
                    "agent" if mode == "normalized" else mode,
                    "deepseek",
                    cache,
                    normalize_undo=mode == "normalized",
                    agent_single=mode == "single",
                    trace_rounds=True,
                )
                rows[mode] = row
                if collect and row["status"] == "ERROR":
                    print(case.name, mode, row.get("reason"), flush=True)
                    if mode == "single":
                        break
            if not collect:
                report[case.name] = public_result(rows)
    if collect:
        print(f"Collected {cache.calls} new calls, {cache.charged} reported tokens")
        return None
    return report


def summarize(report):
    if set(report) != {c.name for c in CASES}:
        raise ValueError("Missing or unexpected task")
    totals = {}
    for mode in MODES:
        group = [item[mode] for item in report.values()]
        totals[mode] = {
            "tasks": len(group),
            "visible": sum(r["status"] == "VERIFIED" for r in group),
            "accepted": sum(r["accepted"] is True for r in group),
            "not_evaluated": sum(r["accepted"] is None for r in group),
            "second_requested": sum(r["requests"] == 2 for r in group),
            "second_tested": sum(len(r["rounds"]) == 2 and r["rounds"][1]["tested"] for r in group),
            "conversions": sum(r["converted"] for r in group),
            "tokens": sum(r["tokens"] for r in group),
        }
    return totals


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--trusted", required=True, action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--collect", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    report = run(args.directory, args.collect)
    if report is not None:
        print(json.dumps(report, indent=2))
        if args.check and report != json.loads(
            Path(__file__).with_name("transfer_v102.json").read_text("utf8")
        ):
            raise SystemExit("Replay differs")


if __name__ == "__main__":
    main()
