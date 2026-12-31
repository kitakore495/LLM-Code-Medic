"""Paired, offline-only comparison on reviewed second-round responses."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv

from .second_round import CASES_AND_CAPS, Responses, attempt, materialize


def pair(name, directory):
    responses = Responses(directory, collect=False)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        task = materialize(name, root, directory)
        args = root, task, CASES_AND_CAPS[name], "agent", responses
        before = attempt(*args)
        after = attempt(*args, control=before, normalize_undo=True)
    for key in (
        "snapshot",
        "seed",
        "initial",
        "first_delta",
        "signal",
        "scope",
        "request",
        "action",
    ):
        if before.get(key) != after.get(key):
            raise ValueError(f"{name}: mismatch in {key}")
    if not before.get("first_delta") or responses.calls:
        raise ValueError(f"{name}: invalid first round")
    result = {"case": name, "requested": bool(before.get("request"))}
    for label, row in (("strict", before), ("normalized", after)):
        if row.get("error") or row["status"] not in ("VERIFIED", "REJECTED", "FAILED", "STOPPED"):
            raise ValueError(f"{name}: unavailable ({row['status']})")
        if not row.get("request") and row["action"] != "stop":
            raise ValueError(f"{name}: missing response")
        result[label] = {key: row.get(key) for key in ("status", "rejection", "tested", "accepted")}
    result["converted"] = after.get("normalized_revert", False)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--trusted", required=True, action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    rows = [pair(name, args.directory) for name in CASES_AND_CAPS]
    print(json.dumps(rows, indent=2))
    if args.check and rows != json.loads(
        Path(__file__).with_name("revert_v101.json").read_text("utf8")
    ):
        raise SystemExit("Replay differs from published results")


if __name__ == "__main__":
    main()
