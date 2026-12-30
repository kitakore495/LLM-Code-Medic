"""Offline paired audit. The reference is applied only AFTER model replay."""

import argparse
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv

from src.engine import checked_candidate
from src.verify import run_tests
from src.workspace import EditError, snapshot

from . import second_round as second
from . import upstream_trial as upstream
from .decision_trial import prepare
from .upstream_cases import CASES, expected, qualify


class Replay(upstream.Responses):
    """Hold the exact model-visible blocks locally, never alter the payload."""

    def __init__(self, directory):
        super().__init__(directory, collect=False)
        self.scopes = []

    def __call__(self, provider, payload):
        self.scopes.append(payload["files"])
        return super().__call__(provider, payload)


def wheel_patch(case, directory):
    """Extract a narrow replacement from the two pinned wheels, no vendored source."""
    path, start, end = {
        "counts": (
            "more_itertools/more.py",
            "            reservoir.append(feed(0))",
            "        W = 1.0",
        ),
        "bounds": ("packaging/specifiers.py", 'if operator in ["=="', "\n"),
        "crlf": ("dotenv/parser.py", "_rest_of_line =", "\n"),
    }[case.name]

    def fragment(version):
        text = case.files(directory, version)[path]
        pos = text.index(start)
        return text[pos : text.index(end, pos + len(start))]

    return {"edits": [{"path": path, "old": fragment(0), "new": fragment(1)}]}


def reference(name, directory):
    for case in CASES:
        if case.name == name:
            return wheel_patch(case, directory)
    with TemporaryDirectory() as tmp:
        return prepare(Path(tmp), name)[1]


def verify_reference(files, answer, hidden, names):
    complete = [
        {"path": e["path"], "editable": True, "text": files[e["path"]]} for e in answer["edits"]
    ]
    candidate, _ = checked_candidate(files, complete, answer)
    check = run_tests({**candidate, "test_unseen.py": hidden})
    if check.get("error") or check["exit"] != 0 or check["cases"] != dict.fromkeys(names, "passed"):
        raise ValueError("Reference failed independent acceptance")


def fits(files, blocks, answer):
    try:
        checked_candidate(files, blocks, answer)
    except EditError as exc:
        if exc.code in {"file_scope", "line_scope"}:
            return False
        raise
    return True


def classify(row):
    if row.get("error") or row["status"] in {"INVALID_CASE", "ERROR", "UNVERIFIED"}:
        return "unavailable"
    if row["status"] == "VERIFIED":
        if row.get("accepted") is None:
            return "unavailable"
        return "accepted" if row["accepted"] else "held_out_failure"
    if row.get("action") == "stop":
        return "stopped"
    if row.get("rejection"):
        return row["rejection"]
    if row.get("tested"):
        return "visible_failure"
    return "no_patch"


def measure(mode, row, scopes, files, answer):
    return {
        "mode": mode,
        **({"posthoc_iterator": row["posthoc_iterator"]} if "posthoc_iterator" in row else {}),
        "outcome": classify(row),
        "tested": bool(row.get("tested")),
        "visible": row["status"] == "VERIFIED",
        "fit": [fits(files, blocks, answer) for blocks in scopes],
    }


def upstream_case(case, directory):
    files = qualify(case, directory)
    cache = Replay(directory)
    rows = {}
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for path, content in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(content.encode())
        for mode in upstream.MODES:
            cache.scopes.clear()
            row = upstream.evaluate(case, files, root, mode, "deepseek", cache)
            rows[mode] = (row, cache.scopes.copy())
    for a, b in (("single", "fixed"), ("frozen", "agent")):
        left, right = (rows[m][0]["requests"] for m in (a, b))
        if not left or left[:1] != right[:1]:
            raise ValueError("First requests were not paired")
    answer = reference(case.name, directory)
    verify_reference(files, answer, case.tests(case.hidden), expected(case))
    return [measure(mode, row, blocks, files, answer) for mode, (row, blocks) in rows.items()]


def second_case(name, directory):
    cache = Replay(directory)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        task = second.materialize(name, root, directory)
        files = snapshot(root)
        cap = second.CASES_AND_CAPS[name]
        control = second.attempt(root, task, cap, "fixed", cache)
        first = cache.scopes.copy()
        cache.scopes.clear()
        agent = second.attempt(root, task, cap, "agent", cache, control)
        if not control["first_delta"] or any(
            control.get(k) != agent.get(k) for k in ("snapshot", "seed", "initial", "first_delta")
        ):
            raise ValueError("Second-round inputs were not paired")
        if agent.get("signal") and agent["signal"] != control.get("signal"):
            raise ValueError("Feedback differs")
        answer = reference(name, directory)
        verify_reference(files, answer, task[2], task[3])
        return [
            measure("fixed", control, first, files, answer),
            measure("agent", agent, cache.scopes, files, answer),
        ]


def aggregate(cases, modes):
    totals = {}
    for mode in modes:
        rows = [next(r for r in group if r["mode"] == mode) for group in cases.values()]
        totals[mode] = {
            "tasks": len(rows),
            "tested": sum(r["tested"] for r in rows),
            "visible": sum(r["visible"] for r in rows),
            "scoped": sum(bool(r["fit"]) for r in rows),
            "fit": sum(any(r["fit"]) for r in rows),
            "outcomes": dict(Counter(r["outcome"] for r in rows)),
        }
    return {"cases": cases, "summary": totals}


def audit(directory, second_directory):
    result = {}
    for label, items, modes in (
        ("end_to_end", [(c.name, c) for c in CASES], upstream.MODES),
        ("second_round", [(n, n) for n in second.CASES_AND_CAPS], ("fixed", "agent")),
    ):
        cases = {}
        for name, item in items:
            try:
                cases[name] = (
                    upstream_case(item, directory)
                    if label == "end_to_end"
                    else second_case(item, second_directory)
                )
            except (OSError, ValueError, KeyError) as exc:
                cases[name] = [
                    {
                        "mode": mode,
                        "outcome": "unavailable",
                        "tested": False,
                        "visible": False,
                        "fit": [],
                        "error": type(exc).__name__,
                    }
                    for mode in modes
                ]
        result[label] = aggregate(cases, modes)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("upstream", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("--trusted", required=True, action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    result = audit(args.upstream, args.second)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if any(
        "unavailable" in arm["outcomes"]
        for group in result.values()
        for arm in group["summary"].values()
    ):
        raise SystemExit("Incomplete audit: check pinned wheels and reviewed responses")
    if (
        args.check
        and json.loads(Path(__file__).with_name("audit_v94.json").read_text("utf8")) != result
    ):
        raise SystemExit("Audit outcomes changed")


if __name__ == "__main__":
    main()
