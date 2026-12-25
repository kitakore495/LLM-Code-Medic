"""CLI used by humans and the VS Code process adapter."""

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from .engine import diagnose, repair


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["diagnose", "repair"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--error", default="")
    parser.add_argument("--stdin", action="store_true")
    parser.add_argument("--focus", default="")
    parser.add_argument(
        "--variant",
        choices=["lexical", "imports", "graph", "focused", "symptom"],
        default="focused",
    )
    parser.add_argument(
        "--budget", type=int, default=12000, help="Maximum number of source characters"
    )
    parser.add_argument("--trusted", action="store_true")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--provider", choices=["deepseek", "gemini"])
    group.add_argument("--replay", type=Path)
    parser.add_argument("--attempts", type=int, choices=[1, 2], default=1)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        error = sys.stdin.buffer.read(12000).decode() if args.stdin else args.error
        if args.action == "diagnose":
            data = diagnose(args.root, error, args.variant, args.focus, args.budget)
        else:
            if args.provider:
                load_dotenv(Path(__file__).resolve().parents[1] / ".env")
            data = repair(
                args.root,
                error,
                trusted=args.trusted,
                provider=args.provider,
                replay=json.loads(args.replay.read_text("utf-8-sig")) if args.replay else None,
                attempts=args.attempts,
                variant=args.variant,
                budget=args.budget,
                focus=args.focus,
            )
        if args.report:
            if args.report.resolve().is_relative_to(args.root.resolve()):
                raise ValueError("报告请保存到目标项目之外")
            with args.report.open("x", encoding="utf8") as fp:
                json.dump(data, fp, ensure_ascii=False, indent=2)
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0 if data["status"] in {"LOCATED", "VERIFIED"} else 2
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "ERROR", "reason": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
