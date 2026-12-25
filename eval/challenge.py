"""Offline controls: same implementation, different regression suites."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from src.challenge import challenge
from src.workspace import digest

CODE = """def fee(amount, express=False):
    if express:
        return 15
    return 0 if amount >= 100 else 8
"""
TESTS = """from fees import fee

def test_basic():
    assert fee(60) == 8
    assert fee(120) == 0
"""
EXTRA = {
    "basic": "",
    "boundary": "\ndef test_threshold():\n    assert fee(100) == 0\n",
    "express": "\ndef test_express():\n    assert fee(60, True) == 15\n",
}


def compare():
    with TemporaryDirectory(prefix="medic-challenge-") as tmp:
        root = Path(tmp)
        (root / "fees.py").write_bytes(CODE.encode())
        for name, extra in {**EXTRA, "both": EXTRA["boundary"] + EXTRA["express"]}.items():
            (root / "test_fees.py").write_bytes((TESTS + extra).encode())
            request = {"path": "fees.py", "sha": digest(CODE), "start": 1, "end": 4}
            yield {"suite": name, **challenge(root, request, trusted=True)}


if __name__ == "__main__":
    for result in compare():
        print(json.dumps(result))
