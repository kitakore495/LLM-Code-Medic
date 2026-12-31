"""Offline decision probes. Historical runs require reviewed v10.2 responses."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv

from src.engine import repair

from .transfer_cases import CASES
from .upstream_cases import passed, qualify
from .upstream_trial import CAP, TOKENS, Responses, freeze

# Baseline, first, expected, second. Include misleading progress and missed opportunities.
PROBES = {
    "near": (0, 99, 100, 100),
    "misleading": (0, 99, 100, 101),
    "overshoot": (9, 15, 10, 10),
    "format": ("1", "1.0", "1.00", "1.00"),
    "label": ("bad", "opem", "open", "oops"),
    "tie": ("b", "c", "a", "a"),
}


def outcome(result):
    first = result["attempts"][0]
    return {
        "signal": first.get("assertion_progress"),
        "rounds": len(result["attempts"]),
        "action": result["decisions"][-1]["action"],
        "status": result["status"],
    }


def probe(values):
    base, partial, goal, final = values
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        original = f"return {base!r}"
        (root / "value.py").write_text(f"def value():\n    {original}\n", encoding="utf8")
        (root / "test_value.py").write_text(
            f"from value import value\n\ndef test_value():\n    assert value() == {goal!r}\n",
            encoding="utf8",
        )
        answers = [
            {"edits": [{"path": "value.py", "old": original, "new": f"return {x!r}"}]}
            for x in (partial, final)
        ]
        return {
            mode: outcome(
                repair(
                    root,
                    "value",
                    agent=True,
                    trusted=True,
                    replay=answers,
                    attempts=2,
                    retry_progress=mode == "distance",
                    policy=freeze if mode == "fixed" else None,
                )
            )
            for mode in ("agent", "fixed", "distance")
        }


def historical(case, directory):
    files = qualify(case, directory)
    cache = Responses(directory, collect=False)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, text in files.items():
            target = root / name
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(text.encode())
        pair = {}
        calls = []
        for enabled in (False, True):
            cache.requests.clear()
            result = repair(
                root,
                case.query,
                agent=True,
                trusted=True,
                provider="deepseek",
                generator=cache,
                attempts=2,
                budget=CAP,
                token_budget=TOKENS,
                retry_progress=enabled,
            )
            if result["status"] not in {"VERIFIED", "REJECTED"} or not cache.requests:
                raise ValueError(f"Unavailable replay for {case.name}")
            calls.append(cache.requests[0])
            row = outcome(result)
            row["accepted"] = None
            if result["status"] == "VERIFIED":
                check = case.accept({**files, **{c["path"]: c["text"] for c in result["changes"]}})
                if check.get("error"):
                    raise ValueError("Acceptance failed to run")
                row["accepted"] = passed(check, case)
            pair["distance" if enabled else "agent"] = row
        if calls[0] != calls[1]:
            raise ValueError("First request changed")
        return pair


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reviewed-root", type=Path)
    parser.add_argument("--trusted", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.reviewed_root:
        if not args.trusted:
            parser.error("Historical packages require --trusted")
        load_dotenv(Path(__file__).resolve().parents[1] / ".env")
        group = "historical"
        rows = {c.name: historical(c, args.reviewed_root) for c in CASES}
    else:
        group = "probes"
        rows = {name: probe(v) for name, v in PROBES.items()}
    print(json.dumps(rows, indent=2))
    if (
        args.check
        and rows
        != json.loads(Path(__file__).with_name("progress_v103.json").read_text("utf8"))[group]
    ):
        raise SystemExit("Replay differs")


if __name__ == "__main__":
    main()
