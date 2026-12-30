"""Exact bounded search over the retrieved evidence, never over new source text."""

import ast
from collections import defaultdict
from dataclasses import dataclass
from itertools import product

from .budget import estimate, units
from .models import OUTPUT_LIMIT, serialize
from .retrieval import bind_edges, modules


@dataclass
class Option:
    path: str
    blocks: list
    cost: int
    gain: int
    compact: bool
    calls: set


def call_links(files, paths):
    namespace = defaultdict(list)
    for path in files:
        if path.endswith(".py"):
            namespace[modules(path)].append(path)
    links = defaultdict(set)

    def record(source, target, line):
        if target in paths and target != source:
            links[source].add((target, line))

    for path in paths:
        try:
            tree = ast.parse(files[path].lstrip("\ufeff"))
            bind_edges(path, tree, namespace, "graph", lambda *_: None, record_call=record)
        except (SyntaxError, RecursionError):
            continue
    return links


def window(group, line):
    anchor = next((b for b in group if b["start"] <= line <= b["end"]), group[0])
    lines = anchor["text"].splitlines(keepends=True)
    start = max(0, min(len(lines) - 5, line - anchor["start"] - 2))
    part = lines[start : start + 5]
    first = anchor["start"] + start
    return [{**anchor, "start": first, "end": first + len(part) - 1, "text": "".join(part)}]


def options(files, info, blocks, provider):
    groups = defaultdict(list)
    for block in blocks:
        groups[block["path"]].append(block)
    rows = {r["path"]: r for r in info["ranking"]}
    # The focused retriever normally returns at most eight paths.
    paths = list(groups)[:8]
    links = call_links(files, paths)
    for path in paths:
        row = rows.get(path, {})
        group = groups[path]
        score = max(1, round(10000 * row.get("score", 0)))
        small = window(group, row.get("line", group[0]["start"]))
        variants = []
        for compact, items in [(False, group), (True, small)]:
            if compact and small == group:
                continue
            # Every group pays one separator. The first is refunded once per selection.
            cost = units(provider, serialize(items)[1:-1] + ", ", "files")
            calls = {
                dest for dest, n in links[path] if any(b["start"] <= n <= b["end"] for b in items)
            }
            variants.append(
                Option(path, items, cost, score * 7 // 10 if compact else score, compact, calls)
            )
        yield variants


def covers(blocks, edit):
    if "line" in edit:
        return any(
            b["path"] == edit["path"] and b["start"] <= edit["line"] <= b["end"] for b in blocks
        )
    old = edit["old"].replace("\r\n", "\n")
    return any(
        block["path"] == edit["path"] and old in block["text"].replace("\r\n", "\n")
        for block in blocks
    )


def choose(groups, capacity, strategy, required=()):
    if required and strategy != "joint":
        raise ValueError("Required edits need joint selection")
    if strategy in ("rank", "density"):
        selected = {}
        choices = [item for group in groups for item in group]
        choices.sort(key=lambda x: -x.gain / (x.cost if strategy == "density" else 1))
        # Require at least one editable option, including for greedy baselines.
        first = next((x for x in choices if x.cost <= capacity and x.blocks[0]["editable"]), None)
        if first:
            for item in [first, *choices]:
                if item.path not in selected and item.cost <= capacity:
                    selected[item.path] = item
                    capacity -= item.cost
        return list(selected.values())
    if strategy not in ("joint", "weak", "independent"):
        raise ValueError("未知策略")
    best = (0, 0)
    winner = []
    # A previously edited file cannot be dropped or reduced past its edit anchors.
    if not {e["path"] for e in required}.issubset({g[0].path for g in groups}):
        return []
    menus = []
    for g in groups:
        edits = [e for e in required if e["path"] == g[0].path]
        menus.append(
            [item for item in g if all(covers(item.blocks, e) for e in edits)]
            if edits
            else [None, *g]
        )
    for choices in product(*menus):
        selected = [x for x in choices if x]
        cost = sum(x.cost for x in selected)
        if cost > capacity or not any(x.blocks[0]["editable"] for x in selected):
            continue
        gain = sum(x.gain for x in selected)
        if strategy == "joint":
            # A caller can share half its weight across all visible candidate callees.
            included = {x.path for x in selected}
            gain += sum(
                x.gain * len(x.calls & included) // (2 * len(x.calls)) for x in selected if x.calls
            )
        elif strategy == "weak":
            for i, x in enumerate(selected):
                for y in selected[:i]:
                    if y.path in x.calls or x.path in y.calls:
                        gain += min(x.gain, y.gain) // 4
        if (gain, -cost) > best:
            best = (gain, -cost)
            winner = selected
    return winner


def pack(files, info, payload, provider, limit, strategy="joint", *, required=()):
    """Reserve output and the 20% input margin before solving."""
    blocks = payload["files"]
    if any(not covers(blocks, e) for e in required):
        return []
    if estimate(provider, payload)["reserved"] <= limit:
        return blocks
    base = estimate(provider, {**payload, "files": []})
    fixed = base["input"] - base["parts"]["files"]
    available = (limit - OUTPUT_LIMIT) * 5 // 6 - fixed
    capacity = (
        available * 100 - units(provider, ', "files": []', "files") + units(provider, ", ", "files")
    )
    if capacity <= 0:
        return []
    groups = list(options(files, info, blocks, provider))
    selected = choose(groups, capacity, strategy, required)
    paths = {x.path: x.blocks for x in selected}
    result = [block for g in groups for block in paths.get(g[0].path, [])]
    if not result or estimate(provider, {**payload, "files": result})["reserved"] > limit:
        return []
    return result
