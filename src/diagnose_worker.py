"""Private stdin/stdout adapter for repeated read-only editor queries."""

import json
import sys
from pathlib import Path

from .engine import diagnose


def handle(line):
    try:
        query = json.loads(line)
        if not isinstance(query, dict):
            raise TypeError("Invalid request")
        root = Path(query["root"])
        error = query.get("error", "")
        focus = query.get("focus", "")
        budget = query.get("budget", 12000)
        if not isinstance(error, str) or not isinstance(focus, str) or type(budget) is not int:
            raise TypeError("Invalid request type")
        variant = query.get("variant", "focused")
        if variant not in ("focused", "symptom"):
            raise ValueError("Invalid search mode")
        return diagnose(root, error[:12000], variant=variant, focus=focus, budget=budget)
    except (TypeError, ValueError, KeyError, OSError) as exc:
        return {"status": "ERROR", "reason": str(exc)}


def main():
    for line in sys.stdin.buffer:
        print(json.dumps(handle(line)), flush=True)


if __name__ == "__main__":
    main()
