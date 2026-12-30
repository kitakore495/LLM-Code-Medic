"""Offline controls for the repair policy. Run with python -m eval.agent_trial."""

import argparse
import json
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.engine import repair
from src.verify import run_tests
from src.workspace import snapshot

BASE = {
    "gate.py": """def open_gate(n):
    assert n > 10
    from tariff import compute
    return compute(n)
""",
    "tariff.py": """def compute(value):
    assert value > 10
    return value * 2
""",
    "test_order.py": """from gate import open_gate

def test_boundary():
    assert open_gate(10) == 20

def test_regular():
    assert open_gate(11) == 22
""",
}
FIRST = {"path": "gate.py", "old": "n > 10", "new": "n >= 10"}
NEXT = {"path": "tariff.py", "old": "value > 10", "new": "value >= 10"}


def fixture(root, scenario):
    files = BASE.copy()
    first = FIRST
    complete = [FIRST, NEXT]
    if scenario != "cascade":
        files["tariff.py"] = files["tariff.py"].replace("value > 10", "value >= 10")
        complete = [FIRST]
        first = {**FIRST, "new": "n >= 11" if scenario == "stall" else "n > 11"}
    for path, content in files.items():
        (root / path).write_text(content, encoding="utf8")
    return [{"edits": [first]}, {"edits": complete}]


def trial(root, answers, mode, cap=120):
    def freeze(files, info, blocks, *args):
        return {"action": "freeze", "reason": "固定首轮范围"}, info, blocks

    with patch("src.engine.decide", freeze) if mode == "frozen" else nullcontext():
        result = repair(
            root,
            "open_gate",
            trusted=True,
            replay=answers,
            agent=mode in ("frozen", "agent"),
            attempts=1 if mode == "single" else 2,
            budget=cap,
        )
    hidden = None
    if result["status"] == "VERIFIED":
        files = snapshot(root)
        files.update({c["path"]: c["text"] for c in result["changes"]})
        files["test_unseen.py"] = """import pytest
from gate import open_gate
from tariff import compute

def test_lower():
    with pytest.raises(AssertionError):
        open_gate(9)
    with pytest.raises(AssertionError):
        compute(9)

def test_upper():
    assert open_gate(42) == 84
"""
        check = run_tests(files)
        hidden = (
            not check.get("error")
            and check["exit"] == 0
            and sum(v == "passed" for v in check["cases"].values()) == 4
        )
    return {
        "mode": mode,
        "hidden": hidden,
        "status": result["status"],
        "reason": result.get("reason"),
        "attempts": len(result["attempts"]),
        "decisions": result.get("decisions", []),
        "scopes": [a.get("ranges") for a in result["attempts"]],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sweep", action="store_true")
    if parser.parse_args().sweep:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            answers = fixture(root, "cascade")
            for cap in (60, 90, 120, 180, 300, 12000):
                for mode in ("fixed", "frozen", "agent"):
                    print(
                        json.dumps(
                            dict(cap=cap, **trial(root, answers, mode, cap)), ensure_ascii=False
                        )
                    )
        return
    for scenario in ("cascade", "stall", "regression"):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            answers = fixture(root, scenario)
            for mode in ("single", "fixed", "frozen", "agent"):
                print(
                    json.dumps(
                        dict(scenario=scenario, **trial(root, answers, mode)), ensure_ascii=False
                    )
                )


if __name__ == "__main__":
    main()
