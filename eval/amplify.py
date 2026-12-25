"""Paired mutation detection with manually specified expectations and fixed code."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from src.amplify import amplify
from src.challenge import challenge
from src.workspace import digest

from .challenge import CODE, TESTS

CHECKS = [
    ["fees.fee", [60], 8],
    ["fees.fee", [100], 0],
    ["fees.fee", [120], 0],
    ["fees.fee", [60, True], 15],
    ["fees.fee", [120, True], 15],
]


def experiment(root):
    (root / "fees.py").write_bytes(CODE.encode())
    (root / "test_fees.py").write_bytes(TESTS.encode())
    scope = {"path": "fees.py", "sha": digest(CODE), "start": 1, "end": 4}
    report = challenge(root, scope, trusted=True)
    survivors = [
        [p["path"], p["line"], p["col"]] for p in report["probes"] if p["status"] == "SURVIVED"
    ]
    request = {
        "scope": scope,
        "checks": CHECKS,
        "survivors": survivors,
        "reviewed": report["reviewed"],
    }
    result = amplify(root, request, trusted=True)
    (root / result["filename"]).write_bytes(result["code"].encode())
    after = challenge(root, scope, trusted=True)
    return {"before": report, "examples": CHECKS, "generated": result, "after": after}


if __name__ == "__main__":
    with TemporaryDirectory(prefix="medic-amplify-") as folder:
        print(json.dumps(experiment(Path(folder))))
