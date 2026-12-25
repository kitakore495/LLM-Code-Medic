"""Offline checks for the VS Code engine. Never print credential values."""

import argparse
import json
import os
import sys
from importlib.util import find_spec
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "7.11"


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


def bind(root, home):
    target = home / ".llm-code-medic" / "engine.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf8", dir=target.parent, delete=False) as f:
        json.dump({"version": VERSION, "engine": str(root.resolve())}, f)
    Path(f.name).replace(target)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", action="store_true", help="Use this engine for the installed VSIX")
    args = parser.parse_args()
    report = inspect_engine()
    if args.bind:
        if not report["ready"] or Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
            parser.error("Run with the project's .venv Python 3.12+ after installing requirements")
        bind(ROOT, Path.home())
        report["bound"] = True
    print(json.dumps(report))


if __name__ == "__main__":
    main()
