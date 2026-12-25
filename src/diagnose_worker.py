"""Private stdin/stdout adapter for repeated read-only editor queries."""

import json
import sys
from pathlib import Path

from .engine import diagnose, locate
from .workspace import digest, snapshot


def chat_context(root, query, budget):
    """Private editor preview only. Normal diagnosis never returns source text."""
    if not query.strip() or not 1 <= budget <= 6000:
        raise ValueError("请输入检索词，代码预算为 1 到 6000 字符")
    files = snapshot(root)
    info, blocks = locate(files, query, "symptom", "", budget, include_imports=True)
    # Give each leading file a slot before returning secondary ranges.
    selected = []
    remaining = []
    for row in info["ranking"]:
        path = row["path"]
        candidates = [b for b in blocks if b["path"] == path and b["text"].strip()]
        if not candidates:
            continue
        candidates.sort(key=lambda b: max(0, b["start"] - row["line"], row["line"] - b["end"]))
        for i, block in enumerate(candidates):
            target = selected if i == 0 else remaining
            target.append(
                {**block, "sha": digest(files[path]), "match": row["match"] if i == 0 else ""}
            )
    sources = (selected + remaining)[:12]
    paths = {s["path"] for s in sources}
    imports = {r["path"]: r["imports"] for r in info["ranking"]}
    for s in sources:
        s["imports"] = list(
            dict.fromkeys(
                p
                for n, p in imports[s["path"]]
                if s["start"] <= n <= s["end"] and p in paths and p != s["path"]
            )
        )
    return {
        "status": "CONTEXT" if sources else "NEEDS_INPUT",
        "sources": sources,
        "index": info["index"],
        "code_chars": sum(len(b["text"]) for b in sources),
    }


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
        if variant == "context":
            return chat_context(root, error[:3000], budget)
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
