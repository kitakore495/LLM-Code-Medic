"""Offline comparison of reviewed repairs. No model collection path."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv

from src.replay import validate
from src.staged import StageError
from src.verify import run_tests

from .fusion_live import CASES, SAVED, Responses, evaluate, qualify, repeat_toc
from .preservation_cases import PROBES, TIMEOUT

RESULT = SAVED.with_name("preservation_v108.json")
# Separate scoring inputs, written after freezing PROBES. Never used for selection.
AUDIT = {
    "url": """assert 'src="/icon?a=5&amp;b=6"' in mistune.html('![icon](/icon?a=5&b=6)')""",
    "toc": """assert render(iter([(1,'top','Top'),(2,'sub','Sub')])).count('<li>') == 2""",
    "stream": """assert load(io.BytesIO('title="茶"'.encode())) == {'title': '茶'}""",
    "types": """assert loads('flag=false # note') == {'flag': False}""",
}
MODES = ("joint", "fusion")
STATES = {"pass", "fail", "risk", "na", "timeout", "environment"}


def classify(report):
    if report.get("error") == "timeout":
        return "timeout"
    try:
        validate(report, "probe")
    except StageError:
        return "environment"
    key = "test_probe::test_0"
    if set(report["cases"]) != {key}:
        return "environment"
    status = report["cases"][key]
    if status != "failure":
        return "pass" if status == "passed" else "na"
    kind = report.get("details", {}).get(key, {}).get("kind")
    if kind == "assertion":
        return "fail"
    return "environment" if kind == "environment" else "risk"


def probe(case, files, expr):
    name = "test_probe.py"
    try:
        report = run_tests(
            {**files, name: case.tests([expr])}, TIMEOUT, test_file=name, evidence=True
        )
    except OSError:
        return "environment"
    state = classify(report)
    if state == "risk":
        detail = report.get("details", {}).get("test_probe::test_0", {})
        print(case.name, detail.get("class"), detail.get("site"), file=sys.stderr)
    return state


def baseline():
    return {
        "main": json.loads(SAVED.read_text("utf8")),
        "repeat": json.loads(SAVED.with_name("repeat_v107.json").read_text("utf8")),
    }


def run(directory):
    expected = baseline()
    rows = {"main": {}, "repeat": {}}
    controls = {}
    for i, case in enumerate(CASES):
        name = case.name
        files = qualify(case, directory)
        if name in PROBES:
            reference = case.files(directory, 1)
            controls[name] = [
                probe(case, files, PROBES[name]),
                probe(case, reference, PROBES[name]),
                probe(case, reference, AUDIT[name]),
            ]
            if controls[name] != ["pass"] * 3:
                raise ValueError(f"Invalid controls: {name} {controls[name]}")

        def observe(mode, candidate, name=name, case=case):
            rows["main"][f"{name}/{mode}"] = measure(case, candidate)

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path, code in files.items():
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(code.encode())
            pair = evaluate(case, files, root, Responses(directory), i % 2, observe)
            if pair != expected["main"][name]:
                raise ValueError(f"Baseline changed: {name}")

    def repeat(n, mode, candidate):
        toc = next(c for c in CASES if c.name == "toc")
        rows["repeat"][f"{n}/{mode}"] = measure(toc, candidate)

    if repeat_toc(directory, False, repeat) != expected["repeat"]:
        raise ValueError("Repeat changed")
    return rows


def measure(case, files):
    return {
        "probe": probe(case, files, PROBES[case.name]),
        "audit": probe(case, files, AUDIT[case.name]),
    }


def summarize(rows):
    if set(rows) != {"main", "repeat"}:
        raise ValueError("Missing group")
    for group, pairs in baseline().items():
        labels = {
            f"{task}/{mode}": pair[mode]["accepted"]
            for task, pair in pairs.items()
            for mode in MODES
            if pair[mode]["status"] == "VERIFIED"
        }
        data = rows[group]
        if set(data) != set(labels):
            raise ValueError("Candidate mismatch")
        counts = Counter()
        for key, accepted in labels.items():
            row = data[key]
            if set(row) != {"probe", "audit"} or not set(row.values()) <= STATES:
                raise ValueError("Invalid result")
            p, a = row["probe"], row["audit"]
            print(group, key, accepted, p, a)
            for source, label in (("original", "pass" if accepted else "fail"), ("audit", a)):
                if label not in ("pass", "fail") or p not in ("pass", "fail"):
                    outcome = "unscored"
                elif label == "fail":
                    outcome = "caught" if p == "fail" else "missed"
                else:
                    outcome = "false_reject" if p == "fail" else "retained"
                counts[source, outcome] += 1
        print(group, len(data), dict(counts))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", nargs="?", type=Path)
    parser.add_argument("--trusted", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.directory is None:
        if args.trusted or args.check:
            parser.error("Provide the reviewed cache directory")
        summarize(json.loads(RESULT.read_text("utf8")))
        return
    if not args.trusted:
        parser.error("Replay requires --trusted")
    load_dotenv(SAVED.parents[1] / ".env")
    rows = run(args.directory)
    if args.check:
        if rows != json.loads(RESULT.read_text("utf8")):
            raise SystemExit("Replay differs")
        summarize(rows)
    else:
        print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
