"""Paired second-round model calls after an identical, locally supplied partial repair."""

import argparse
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv

from src.agent import decide
from src.budget import actual_total
from src.engine import repair
from src.models import serialize
from src.verify import run_tests, snapshot_id
from src.workspace import digest, snapshot

from .decision_trial import prepare
from .upstream_cases import CASES, expected, qualify
from .upstream_trial import Responses, normalize

CASES_AND_CAPS = {
    "insert": 120,
    "delete": 240,
    "cross": 120,
    "stall": 240,
    "counts": 6000,
    "bounds": 6000,
}
MAX_RESERVED = 8000
QUERY = "open_gate should accept 10 and larger, reject smaller inputs with AssertionError and double the accepted input."
EXTRA = """import pytest
from gate import open_gate

@pytest.mark.parametrize('n', [-1, 0, 9])
def test_lower(n):
    with pytest.raises(AssertionError):
        open_gate(n)

@pytest.mark.parametrize('n', [12, 37, 100])
def test_upper(n):
    assert open_gate(n) == 2 * n
"""


def materialize(name, root, directory):
    if name in ("counts", "bounds"):
        if name == "counts":
            case = replace(
                CASES[0],
                visible=(
                    *CASES[0].visible,
                    "with pytest.raises(ValueError): sample([], 2, counts=[], strict=True)",
                ),
                hidden=(
                    *CASES[0].hidden,
                    "assert sorted(sample(iter('ab'),2,counts=iter([1,1]),strict=True)) == ['a','b']",
                ),
            )
            path = "more_itertools/more.py"
            old = "    elif counts is not None:\n        counts = iter(counts)"
            new = "    elif counts is not None:\n        if strict and not counts:\n            raise ValueError('Insufficient items')\n        counts = iter(counts)"
        else:
            case = replace(
                CASES[1],
                query="packaging/specifiers.py:259 Specifier.prereleases " + CASES[1].query,
                visible=(*CASES[1].visible, "assert Specifier('<3rc2').contains('3rc1')"),
            )
            path = "packaging/specifiers.py"
            old = 'if operator in ["==", ">=", "<=", "~=", "==="]:'
            new = old.replace("]:", ', ">"]:')
        files = qualify(case, directory)
        for key, text in files.items():
            target = root / key
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(text.encode())
        return (
            case.query,
            {"edits": [{"path": path, "old": old, "new": new}]},
            case.tests(case.hidden),
            expected(case),
        )
    first = prepare(root, name)[0]
    names = {
        "test_order::test_regular",
        "test_order::test_limit" if name in ("insert", "delete") else "test_order::test_boundary",
    }
    names.update(
        f"test_unseen::test_{group}[{n}]"
        for group, values in (("lower", [-1, 0, 9]), ("upper", [12, 37, 100]))
        for n in values
    )
    return QUERY, first, EXTRA, names


def fixed(files, info, blocks, *args):
    # Retain the very same line mappings and test feedback; change only selected source.
    decision, _, _ = decide(files, info, blocks, *args)
    return (
        {"action": "fixed", "reason": "固定首轮范围", "origins": decision.get("origins", [])},
        info,
        blocks,
    )


def fingerprint(payload):
    message = normalize(payload)
    return digest(serialize({k: v for k, v in message.items() if k != "files"}))


def attempt(root, task, cap, mode, responses, control=None, *, normalize_undo=False):
    query, first, hidden, names = task
    files = snapshot(root)
    row = {
        "mode": mode,
        "accepted": None,
        "tokens": None,
        "request": None,
        "scope": None,
        "snapshot": snapshot_id(files),
        "seed": digest(serialize(first)),
    }

    def generate(provider, payload):
        if "feedback" not in payload:
            row["initial"] = digest(serialize(normalize(payload)))
            return first, {}
        row["signal"] = fingerprint(payload)
        row["scope"] = digest(serialize(payload["files"]))
        if control and any(
            row.get(k) != control.get(k) for k in ("initial", "seed", "snapshot", "signal")
        ):
            raise ValueError("配对条件不一致，未发送")
        try:
            return responses(provider, payload)
        finally:
            if responses.requests:
                row["request"] = responses.requests[-1]

    def approve(quote):
        if quote["round"] == 2:
            row["reserved"] = quote["reserved"]
            if quote["reserved"] > MAX_RESERVED:
                return "cancel"
        return "send"

    responses.requests.clear()
    result = repair(
        root,
        query,
        agent=True,
        provider="deepseek",
        attempts=2,
        trusted=True,
        budget=cap,
        normalize_undo=normalize_undo,
        policy=fixed if mode == "fixed" else decide,
        generator=generate,
        approve=approve,
    )
    attempts = result["attempts"]
    row.update(
        status=result["status"],
        reason=result.get("reason"),
        action=result["decisions"][-1]["action"],
        ranges=[a.get("ranges") for a in attempts],
        first_delta=attempts[0].get("delta") if attempts else None,
    )
    if len(attempts) == 2:
        second = attempts[1]
        if second.get("normalized_revert"):
            row["normalized_revert"] = True
        row.update(
            tokens=actual_total(second),
            served=second.get("served"),
            tested="check" in second,
            rejection=second.get("rejection"),
            added=second.get("additional_ranges"),
        )
    if result["status"] == "VERIFIED" and len(attempts) == 2:
        files.update({c["path"]: c["text"] for c in result["changes"]})
        check = run_tests({**files, "test_unseen.py": hidden})
        row["failed"] = [k for k, v in check["cases"].items() if v != "passed"]
        row["error"] = check.get("error")
        row["accepted"] = (
            not check.get("error")
            and check["exit"] == 0
            and check["cases"] == dict.fromkeys(names, "passed")
        )
    return row


def compare(name, cap, directory, responses):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        task = materialize(name, root, directory)
        fixed_row = attempt(root, task, cap, "fixed", responses)
        agent_row = attempt(root, task, cap, "agent", responses, fixed_row)
        paired = bool(fixed_row["first_delta"]) and all(
            fixed_row.get(k) == agent_row.get(k)
            for k in ("snapshot", "seed", "initial", "first_delta")
        )
        if agent_row.get("signal"):
            paired = paired and agent_row["signal"] == fixed_row.get("signal")
        return {"case": name, "cap": cap, "paired": paired, "fixed": fixed_row, "agent": agent_row}


def summarize(rows):
    totals = {}
    for mode in ("fixed", "agent"):
        arms = [row.get(mode, {}) for row in rows]
        sent = [a for a in arms if a.get("request")]
        totals[mode] = {
            "tasks": len(rows),
            "requested": len(sent),
            "known_tokens": sum(a.get("tokens") or 0 for a in sent),
            "unknown_tokens": sum(a.get("tokens") is None for a in sent),
            "tested": sum(bool(a.get("tested")) for a in arms),
            "accepted": sum(a.get("accepted") is True for a in arms),
            "stopped": sum(a.get("action") == "stop" for a in arms),
        }
    unique = {}
    for row in rows:
        for mode in ("fixed", "agent"):
            arm = row.get(mode, {})
            if arm.get("request"):
                unique[arm["request"]] = arm.get("tokens")
    return {
        "totals": totals,
        "unique_requests": len(unique),
        "paired": sum(row["paired"] for row in rows),
        "unique_known_tokens": sum(t for t in unique.values() if t is not None),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--trusted", action="store_true", required=True)
    parser.add_argument("--collect", action="store_true")
    args = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    responses = Responses(args.directory, args.collect)
    rows = []
    for name, cap in CASES_AND_CAPS.items():
        try:
            row = compare(name, cap, args.directory, responses)
        except (ValueError, OSError) as exc:
            row = {"case": name, "paired": False, "error": str(exc)}
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    print(
        json.dumps(
            {"new_calls": responses.calls, "reported_tokens": responses.charged, **summarize(rows)}
        )
    )
    if any(
        not r["paired"]
        or any(r[m]["status"] == "ERROR" or r[m].get("error") for m in ("fixed", "agent"))
        for r in rows
    ):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
