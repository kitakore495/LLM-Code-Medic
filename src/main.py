"""CLI used by humans and the VS Code process adapter."""

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from .engine import diagnose, repair
from .forecast import History
from .suggest import suggest
from .verify import snapshot_id
from .workspace import snapshot


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=["diagnose", "repair", "suggest", "snapshot", "clear-usage"]
    )
    parser.add_argument("root", type=Path, nargs="?")
    parser.add_argument("--send-description", action="store_true")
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
    parser.add_argument(
        "--reserve-retry",
        action="store_true",
        help="Hold half the token budget for a second attempt",
    )
    parser.add_argument(
        "--usage-history",
        action="store_true",
        help="Use local anonymous repair counts for output forecasts",
    )
    parser.add_argument(
        "--fit-context",
        action="store_true",
        help="Select evidence under the current round Token budget",
    )
    parser.add_argument(
        "--token-budget",
        type=int,
        default=0,
        help="Estimated task token budget, 0 disables the gate",
    )
    parser.add_argument(
        "--preview", action="store_true", help="Offline repair quote after trusted baseline tests"
    )
    parser.add_argument("--confirm-tokens", action="store_true", help="VS Code JSON lines protocol")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--provider", choices=["deepseek", "gemini"])
    group.add_argument("--replay", type=Path)
    parser.add_argument(
        "--agent", action="store_true", help="Adapt repair context to test evidence"
    )
    parser.add_argument(
        "--fusion",
        action="store_true",
        help="Fuse Agent description and trace candidates locally",
    )
    parser.add_argument(
        "--retry-progress",
        action="store_true",
        help="Retry once when a single literal equality gets closer (experimental Agent option)",
    )
    parser.add_argument(
        "--normalize-undo",
        action="store_true",
        help="Allow a proven inverse of one first-round Agent edit before retesting",
    )
    parser.add_argument(
        "--correct-noop",
        action="store_true",
        help="Use a remaining Agent attempt to correct an unchanged edit",
    )
    parser.add_argument("--attempts", type=int, choices=[1, 2])
    parser.add_argument(
        "--repeat",
        action="store_true",
        help="Repeat baseline and passing candidate in fresh copies",
    )
    parser.add_argument(
        "--events", action="store_true", help="Write repair progress as JSON lines on stderr"
    )
    parser.add_argument(
        "--combine",
        action="store_true",
        help="Retest complementary disjoint edits after two rejected candidates",
    )
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.fusion and not args.agent:
            raise ValueError("--fusion 需要 --agent")
        if args.retry_progress and not args.agent:
            raise ValueError("--retry-progress 需要 --agent")
        if args.normalize_undo and not args.agent:
            raise ValueError("--normalize-undo 需要 --agent")
        if args.correct_noop and not args.agent:
            raise ValueError("--correct-noop 需要 --agent")
        if args.agent and args.action != "repair":
            raise ValueError("--agent 仅适用于 repair")
        if args.action == "clear-usage":
            if not History().clear():
                raise ValueError("无法清空本地修复统计")
            print(json.dumps({"status": "CLEARED"}))
            return 0
        if (args.confirm_tokens or args.preview) and (args.action != "repair" or not args.provider):
            raise ValueError("预估仅适用于在线修复模式")
        if args.confirm_tokens:
            if not args.stdin or args.preview:
                raise ValueError("确认模式需要独立的标准输入通道")
            line = sys.stdin.buffer.readline(65537)
            if not line.endswith(b"\n"):
                raise ValueError("请求过长或不完整")
            error = json.loads(line)
            if not isinstance(error, str) or len(error.encode()) > 12000:
                raise ValueError("报错必须为不超过 12000 字节的文本")
        else:
            error = sys.stdin.buffer.read(12000).decode() if args.stdin else args.error

        def confirm(quote):
            if args.preview:
                return "preview"
            print(json.dumps({"quote": quote}), file=sys.stderr, flush=True)
            return sys.stdin.buffer.readline(32).decode().strip()

        if args.action == "suggest":
            if (
                args.root
                or not args.send_description
                or not args.provider
                or args.report
                or args.focus
            ):
                raise ValueError(
                    "检索词建议仅接受描述，请指定 --provider 和 --send-description，省略项目路径"
                )
            load_dotenv(Path(__file__).resolve().parents[1] / ".env")
            groups, meta = suggest(args.provider, [error])
            print(json.dumps({"status": "SUGGESTED", "terms": groups[0], "meta": meta}))
            return 0
        if args.root is None:
            raise ValueError("需要项目目录")
        if args.action == "snapshot":
            print(json.dumps({"status": "SNAPSHOT", "snapshot": snapshot_id(snapshot(args.root))}))
            return 0
        if args.action == "diagnose":
            data = diagnose(args.root, error, args.variant, args.focus, args.budget)
        else:
            if args.provider:
                load_dotenv(Path(__file__).resolve().parents[1] / ".env")
            data = repair(
                args.root,
                error,
                trusted=args.trusted,
                token_budget=args.token_budget,
                usage_history=History() if args.usage_history else None,
                fit_context=args.fit_context,
                reserve_retry=args.reserve_retry,
                approve=confirm if args.confirm_tokens or args.preview else None,
                provider=args.provider,
                replay=json.loads(args.replay.read_text("utf-8-sig")) if args.replay else None,
                attempts=args.attempts or (2 if args.agent else 1),
                agent=args.agent,
                correct_noop=args.correct_noop,
                normalize_undo=args.normalize_undo,
                retry_progress=args.retry_progress,
                fusion=args.fusion,
                repeat=args.repeat,
                combine=args.combine,
                progress=(lambda event: print(json.dumps(event), file=sys.stderr, flush=True))
                if args.events
                else None,
                variant=args.variant,
                budget=args.budget,
                focus=args.focus,
            )
        if args.preview and data.get("attempts") and data["attempts"][0].get("estimate"):
            data = {
                "status": "PREVIEW",
                **({"fusion": data["fusion"]} if "fusion" in data else {}),
                "estimate": data["attempts"][0]["estimate"],
                **({"reason": data["reason"]} if data["status"] == "BUDGET" else {}),
            }
        if args.report:
            if args.report.resolve().is_relative_to(args.root.resolve()):
                raise ValueError("报告请保存到目标项目之外")
            with args.report.open("x", encoding="utf8") as fp:
                json.dump(data, fp, ensure_ascii=False, indent=2)
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0 if data["status"] in {"LOCATED", "VERIFIED", "PREVIEW"} else 2
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "ERROR", "reason": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
