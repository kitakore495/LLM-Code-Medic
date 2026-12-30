"""Paired policy controls, with known first and second candidates and real pytest runs."""

import argparse
import json
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from src.agent import decide
from src.engine import repair
from src.verify import run_tests
from src.workspace import snapshot

from .agent_trial import fixture
from .upstream_trial import freeze

SCENARIOS = ("insert", "delete", "cross", "stall", "regression", "noop")
POLICIES = {"fixed": freeze, "ignore_changed": partial(decide, map_lines=False), "mapped": decide}


def prepare(root, scenario):
    if scenario not in ("insert", "delete"):
        answers = fixture(root, scenario if scenario != "cross" else "cascade")
        if scenario == "noop":
            edit = answers[0]["edits"][0]
            edit["new"] = edit["old"]
        return answers
    old = "    assert n > 10"
    new = "    threshold = 10\n    assert n >= threshold"
    if scenario == "delete":
        old, new = "    threshold = 10\n    assert n > threshold", "    assert n >= 10"
    source = (
        "def open_gate(n):\n"
        + old
        + "\n    return charge(n)\n\n"
        + "# unrelated configuration\n" * 18
        + "def charge(value):\n    assert value > 10\n    return value * 2\n"
    )
    (root / "gate.py").write_text(source, encoding="utf8")
    (root / "test_order.py").write_text(
        "from gate import open_gate\n\ndef test_limit():\n    assert open_gate(10)==20\n"
        "\ndef test_regular():\n    assert open_gate(11)==22\n",
        encoding="utf8",
    )
    first = {"path": "gate.py", "old": old, "new": new}
    second = {"path": "gate.py", "old": "value > 10", "new": "value >= 10"}
    return [{"edits": [first]}, {"edits": [first, second]}]


def trial(root, answers, mode, cap):
    result = repair(
        root,
        "open_gate",
        trusted=True,
        agent=True,
        attempts=2,
        replay=answers,
        budget=cap,
        policy=POLICIES[mode],
        correct_noop=mode == "mapped",
    )
    attempts = result["attempts"]
    accepted = None
    if result["status"] == "VERIFIED":
        files = snapshot(root)
        files.update({c["path"]: c["text"] for c in result["changes"]})
        files["test_unseen.py"] = """import pytest
from gate import open_gate

def test_low():
    with pytest.raises(AssertionError):
        open_gate(9)

def test_high():
    assert open_gate(55)==110
"""
        check = run_tests(files)
        expected = {
            "test_unseen::test_low",
            "test_unseen::test_high",
            "test_order::test_regular",
            "test_order::test_limit" if "tariff.py" not in files else "test_order::test_boundary",
        }
        accepted = (
            not check.get("error")
            and check["exit"] == 0
            and check["cases"] == dict.fromkeys(expected, "passed")
        )
    return {
        "mode": mode,
        "status": result["status"],
        "accepted": accepted,
        "first_executed": bool(attempts and "check" in attempts[0]),
        "steps": len(attempts),
        "decisions": result.get("decisions", [])[1:],
        "reason": result.get("reason"),
        "ranges": [a["ranges"] for a in attempts],
        "sizes": [a["code_chars"] for a in attempts],
    }


def compare(scenario, cap):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        answers = prepare(root, scenario)
        rows = [trial(root, answers, mode, cap) for mode in POLICIES]
        if len({tuple(row["ranges"][0]) for row in rows if row["ranges"]}) != 1 or any(
            not row["ranges"] for row in rows
        ):
            raise ValueError("Cannot compare different or missing initial scopes")
        return {"scenario": scenario, "budget": cap, "rows": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--budgets", nargs="+", type=int, default=[120, 240, 12000])
    for budget in parser.parse_args().budgets:
        for name in SCENARIOS:
            print(json.dumps(compare(name, budget), ensure_ascii=False), flush=True)
