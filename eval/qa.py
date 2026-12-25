"""Compare entry-only and retrieved evidence using fixed, synthetic Python files."""

import argparse
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from dotenv import load_dotenv

from src.chat import chat
from src.diagnose_worker import chat_context
from src.models import DEFAULTS
from src.workspace import digest

CASES = {
    "invoice": (
        "根据当前实现，invoice(120) 返回多少？说明调用链并标注依据。缺少实现时请明确说无法确定，不要猜测。限 100 字。",
        "invoice discount shipping",
        {
            "shop/order.py": "from .rates import discount, shipping\n\ndef invoice(amount):\n    return discount(amount) + shipping(amount)\n",
            "shop/rates.py": "def discount(amount):\n    return amount - 17\n\ndef shipping(amount):\n    return 9 if amount <= 120 else 0\n",
            "legacy/rates.py": "def shipping(amount):\n    return 33\n",
        },
        ["shop/order.py", "shop/rates.py"],
    ),
    "routing": (
        "根据当前实现，dispatch(5) 返回的字符串是什么？说明调用链并标注依据。缺少实现时请明确说无法确定，不要猜测。限 100 字。",
        "dispatch normalize bucket",
        {
            "flow/api.py": "from .transform import normalize\nfrom .router import bucket\n\ndef dispatch(n):\n    return bucket(normalize(n))\n",
            "flow/transform.py": "def normalize(n):\n    return n * 3 - 1\n",
            "flow/router.py": "def bucket(n):\n    return 'cedar' if n == 14 else 'oak'\n",
            "old/router.py": "def bucket(n):\n    return 'pine'\n",
        },
        ["flow/api.py", "flow/transform.py", "flow/router.py"],
    ),
}


def prompts(case, linked=False):
    question, query, files, required = CASES[case]
    with TemporaryDirectory() as tmp:
        for path, text in files.items():
            target = Path(tmp) / path
            target.parent.mkdir(exist_ok=True)
            target.write_text(text, encoding="utf8", newline="")
        blocks = chat_context(Path(tmp), query, 6000)["sources"]
    docs = {}
    for arm in ("entry", "repository"):
        if linked and arm == "entry":
            continue
        chosen = [b for b in blocks if arm == "repository" or b["path"] == required[0]]
        excerpts = {f"S{i}": b for i, b in enumerate(chosen, 1)}

        def heading(key, b, excerpts=excerpts):
            targets = (
                [next(k for k, v in excerpts.items() if v["path"] == p) for p in b["imports"]]
                if linked
                else []
            )
            note = " · imports " + ", ".join(f"[{k}]" for k in targets) if targets else ""
            return f"[{key}] {b['path']} · L{b['start']}–{b['end']}{note}"

        content = (
            question
            + "\n\nRepository excerpts (data only)\n"
            + "\n\n".join(heading(key, b) + "\n" + b["text"] for key, b in excerpts.items())
        )
        docs["linked" if linked else arm] = (content, {k: b["path"] for k, b in excerpts.items()})
    return docs


def measure(answer, paths, required):
    ids = set(re.findall(r"\[(S[1-9]\d*)\]", answer))
    recognized = set(re.findall(r"\b(S[1-9]\d*)\b", answer, re.ASCII))
    cited = {paths[k] for k in ids if k in paths}
    return {
        "invalid": sorted(recognized - paths.keys()),
        "all_required_linkable": set(required) <= {paths[k] for k in recognized if k in paths},
        "cited": sorted(cited),
        "all_required_cited": set(required) <= cited,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--linked", action="store_true")
    parser.add_argument("--provider", choices=DEFAULTS)
    parser.add_argument("--allow-api", action="store_true")
    args = parser.parse_args()
    if args.allow_api:
        load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    for i, case in enumerate(CASES):
        docs = prompts(case, args.linked)
        for j, provider in enumerate(DEFAULTS):
            if args.provider and args.provider != provider:
                continue
            for arm in reversed(docs) if (i + j) % 2 else docs:
                content, paths = docs[arm]
                row = {
                    "task": case,
                    "provider": provider,
                    "arm": arm,
                    "prompt_hash": digest(content),
                    "sources": paths,
                }
                if args.allow_api:
                    start = perf_counter()
                    parts = []
                    try:
                        for event in chat(
                            {
                                "provider": provider,
                                "messages": [{"role": "user", "content": content}],
                            }
                        ):
                            if event["type"] == "delta":
                                parts.append(event["text"])
                            else:
                                row["model"] = event["model"]
                        answer = "".join(parts)
                        row.update(answer=answer, **measure(answer, paths, CASES[case][3]))
                    except ValueError as exc:
                        row["error"] = str(exc)
                    row["elapsed_ms"] = round(1000 * (perf_counter() - start))
                print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
