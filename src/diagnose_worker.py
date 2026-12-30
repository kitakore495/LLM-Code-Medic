"""Private stdin/stdout adapter for repeated read-only editor queries."""

import json
import sys
from pathlib import Path

from .calltrace import trace
from .engine import diagnose, locate
from .verify import snapshot_id
from .workspace import SECRET, digest, editable, snapshot


def chat_context(root, query, budget, *, exact=True, graph_hops=0):
    """Private editor preview only. Normal diagnosis never returns source text."""
    if not query.strip() or not 1 <= budget <= 6000:
        raise ValueError("请输入检索词，代码预算为 1 到 6000 字符")
    return preview(snapshot(root), query, budget, exact=exact, graph_hops=graph_hops)


def preview(files, query, budget, *, exact, graph_hops=0, strategy=None, hints=()):
    """Build the editor preview against one immutable snapshot."""
    info, blocks = locate(
        files,
        query,
        "symptom",
        "",
        budget,
        include_imports=True,
        exact=exact,
        graph_hops=graph_hops,
        strategy=strategy,
        hints=hints,
    )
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
            symbols = [
                {
                    "name": s["name"],
                    **({"route": s["route"]} if "route" in s else {}),
                    "line": s["line"],
                    "complete": block["start"] <= s["start"] and block["end"] >= s["end"],
                }
                for s in row.get("symbols", ())
                if block["start"] <= s["line"] <= block["end"]
            ]
            target.append(
                {
                    **block,
                    "sha": digest(files[path]),
                    "match": row["match"] if i == 0 else "",
                    "symbols": symbols,
                    "references": [
                        ref
                        for ref in row["references"]
                        if block["start"] <= ref["at"] <= block["end"]
                    ][:12],
                }
            )
    sources = selected + remaining
    if info["index"].get("routes") and len(sources) > 12:
        # Never trim a selected intermediate hop ahead of a non-symbol window.
        sources.sort(key=lambda item: not bool(item["symbols"]))
    sources = sources[:12]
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
        "snapshot": snapshot_id(files),
        "sources": sources,
        "index": info["index"],
        "code_chars": sum(len(b["text"]) for b in sources),
    }


def follow_context(root, refs, budget):
    """Re-read changed lines from a saved snapshot. Never reuse previous text."""
    if not isinstance(refs, list) or not 1 <= len(refs) <= 3 or not 1 <= budget <= 6000:
        raise ValueError("接续范围或预算无效")
    files = snapshot(root)
    windows = []
    seen = set()
    for ref in refs:
        if not isinstance(ref, dict):
            raise TypeError("接续引用无效")
        path = ref["path"]
        if (
            not isinstance(path, str)
            or path in seen
            or path not in files
            or not editable(path)
            or SECRET.search(files[path])
            or digest(files[path]) != ref["sha"]
        ):
            raise ValueError("上次修改已改变或撤销，请重新检索")
        seen.add(path)
        lines = files[path].splitlines(True)
        start, end = ref["start"], ref["end"]
        if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(lines):
            raise ValueError("接续行号无效，请重新检索")
        # Reserve both ends even when edits are far apart.
        for i in dict.fromkeys([start - 1, end - 1]):
            budget -= len(lines[i])
        anchors = {start - 1, end - 1}
        windows.append((path, lines, anchors, anchors.copy()))
    if budget < 0:
        raise ValueError("字符预算不足以覆盖改动位置，请手动检索")
    # One neighbouring line per boundary per round. Never jump across a long line.
    while True:
        grew = False
        for _, lines, selected, frontier in windows:
            adjacent = sorted({j for i in frontier for j in (i - 1, i + 1)} - selected)
            frontier.clear()
            for j in adjacent:
                if 0 <= j < len(lines) and len(lines[j]) <= budget:
                    frontier.add(j)
                    selected.add(j)
                    budget -= len(lines[j])
                    grew = True
        if not grew:
            break
    sources = []
    for path, lines, selected, _ in windows:
        for i in sorted(selected):
            if not sources or sources[-1]["path"] != path or sources[-1]["end"] != i:
                sources.append(
                    {
                        "path": path,
                        "sha": digest(files[path]),
                        "start": i + 1,
                        "match": "上次应用的修改附近",
                        "imports": [],
                        "text": "",
                    }
                )
            sources[-1]["end"] = i + 1
            sources[-1]["text"] += lines[i]
    return {
        "status": "CONTEXT",
        "sources": sources,
        "code_chars": sum(len(s["text"]) for s in sources),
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
        if variant == "trace":
            return trace(snapshot(root), query["entry"], budget)
        if variant == "follow":
            return follow_context(root, query["refs"], budget)
        if variant in ("entry_context", "entry_graph"):
            hints = query.get("hints", [])
            if (
                not isinstance(hints, list)
                or len(hints) > 6
                or any(not isinstance(h, str) or len(h) > 64 or not h.isidentifier() for h in hints)
                or not error.strip()
                or not 1 <= budget <= 6000
            ):
                raise ValueError("入口查询或自动线索无效")
            return preview(
                snapshot(root),
                error[:3000],
                budget,
                exact=True,
                graph_hops=2 if variant == "entry_graph" else 0,
                strategy="full",
                hints=hints,
            )
        if variant == "graph_context":
            return chat_context(root, error[:3000], budget, graph_hops=2)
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
