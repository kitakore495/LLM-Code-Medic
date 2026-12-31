"""Offline checks for the VS Code engine. Never print credential values."""

import argparse
import json
import os
import sys
from importlib.util import find_spec
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "10.6"


def inspect_engine():
    missing = [p for p in ("httpx", "dotenv", "pytest") if find_spec(p) is None]
    report = {
        "version": VERSION,
        "python": ".".join(map(str, sys.version_info[:3])),
        "missing": missing,
        "providers": {},
        "ready": not missing and sys.version_info >= (3, 12),
    }
    if not missing:
        from dotenv import load_dotenv

        from .models import DEFAULTS, connection

        load_dotenv(ROOT / ".env")
        for name, (_, default) in DEFAULTS.items():
            model = os.getenv("MEDIC_" + name.upper() + "_MODEL") or default
            state = "missing"
            if os.getenv(name.upper() + "_API_KEY", "").strip():
                try:
                    connection(name, "")
                    state = "configured"
                except ValueError:
                    state = "invalid"
            # Never echo arbitrary environment text or custom model IDs.
            report["providers"][name] = {
                "model": default if model == default else "custom",
                "state": state,
            }
    return report


def self_test(root):
    """Run only the bundled checkout fixture, with no model request or workspace writes."""
    from .engine import repair
    from .workspace import snapshot

    sample = root / "examples" / "checkout"
    original = snapshot(sample)
    answers = json.loads((sample / "retry.json").read_text("utf-8-sig"))
    result = repair(sample, "delivery_fee", trusted=True, agent=True, attempts=2, replay=answers)
    attempts = result["attempts"]
    baseline = result["baseline"]["cases"]
    after = attempts[-1].get("check", {}).get("cases", {}) if attempts else {}
    changed = sorted(c["path"] for c in result["changes"])
    intact = original == snapshot(sample)
    ok = (
        result["status"] == "VERIFIED"
        and len(attempts) == 2
        and [d["action"] for d in result["decisions"]] == ["locate", "retry"]
        and list(baseline.values()).count("failure") == 2
        and len(baseline) == 4
        and after == dict.fromkeys(baseline, "passed")
        and changed == ["shop/rates.py", "shop/receipt.py"]
        and intact
    )
    return {
        "ok": ok,
        "rounds": len(attempts),
        "failed_before": list(baseline.values()).count("failure"),
        "passed_after": list(after.values()).count("passed"),
        "files": len(changed),
        "intact": intact,
    }


def bind(root, home):
    target = home / ".llm-code-medic" / "engine.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf8", dir=target.parent, delete=False) as f:
        json.dump({"version": VERSION, "engine": str(root.resolve())}, f)
    Path(f.name).replace(target)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--bind", action="store_true", help="Use this engine for the installed VSIX"
    )
    parser.add_argument(
        "--self-test", action="store_true", help="Execute the trusted bundled example offline"
    )
    args = parser.parse_args()
    report = inspect_engine()
    if args.self_test:
        if report["ready"]:
            try:
                report["sample"] = self_test(ROOT)
            except (OSError, ValueError, ImportError, KeyError, TypeError) as exc:
                report["sample"] = {"ok": False, "error": type(exc).__name__}
            report["ready"] = report["sample"]["ok"]
        if not report["ready"]:
            print(json.dumps(report))
            raise SystemExit(1)
    if args.bind:
        if not report["ready"] or Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
            parser.error("Run with the project's .venv Python 3.12+ after installing requirements")
        bind(ROOT, Path.home())
        report["bound"] = True
    print(json.dumps(report))


if __name__ == "__main__":
    main()
