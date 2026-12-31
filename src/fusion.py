"""Fuse complete definitions within the union of locally retrieved ranges."""

from dataclasses import dataclass, field
from itertools import pairwise, zip_longest

from .index import FILE_LIMIT
from .line_origins import union_blocks
from .workspace import editable

LIMIT = 10


@dataclass
class Candidate:
    path: str
    start: int
    end: int
    votes: dict[str, int] = field(default_factory=dict)

    @property
    def key(self):
        return self.path, self.start, self.end


def nominate(streams):
    """Round robin before truncation. Merge votes even after the pool has filled."""
    lists = []
    for channel, (info, blocks) in streams.items():
        items = {}
        for row in info["ranking"]:
            path = row["path"]
            for s in row.get("symbols", []):
                if not any(
                    b["path"] == path and b["start"] <= s["start"] and b["end"] >= s["end"]
                    for b in blocks
                ):
                    continue
                key = path, s["start"], s["end"]
                items.setdefault(key, (channel, key, 120 // (len(items) + 1)))
        lists.append(items.values())
    pool = {}
    for group in zip_longest(*lists):
        for vote in group:
            if vote is None:
                continue
            channel, key, score = vote
            if key in pool or len(pool) < LIMIT:
                pool.setdefault(key, Candidate(*key)).votes[channel] = score
    return list(pool.values())


def choose(files, pool, cap, *, mode="balanced", file_limit=FILE_LIMIT):
    """Optimize over at most 2**LIMIT subsets. Atomic segments carry union cost."""
    if cap < 0 or file_limit < 0 or len(pool) > LIMIT or mode not in ("balanced", "sum", "greedy"):
        raise ValueError("Invalid fusion pool or mode")
    prices = []
    segments = [0] * len(pool)
    for path in sorted({c.path for c in pool}):
        lines = files[path].splitlines(keepends=True)
        points = sorted({v for c in pool if c.path == path for v in (c.start, c.end + 1)})
        for a, b in pairwise(points):
            for i, c in enumerate(pool):
                if c.path == path and c.start <= a and b <= c.end + 1:
                    segments[i] |= 1 << len(prices)
            prices.append(sum(map(len, lines[a - 1 : b - 1])))

    def evaluate(mask):
        union = total = 0
        peaks = {}
        paths = set()
        for i, c in enumerate(pool):
            if mask & (1 << i):
                paths.add(c.path)
                union |= segments[i]
                for channel, score in c.votes.items():
                    total += score
                    peaks[channel] = max(peaks.get(channel, 0), score)
        cost = sum(p for i, p in enumerate(prices) if union & (1 << i))
        if cost > cap or len(paths) > file_limit:
            return None
        return total + (0 if mode == "sum" else sum(peaks.values())), -cost, -mask

    if mode == "greedy":
        mask = 0
        while True:
            options = [evaluate(mask | 1 << i) for i in range(len(pool)) if not mask & (1 << i)]
            best = max(filter(None, options), default=None)
            if best is None:
                return mask
            mask = -best[2]
    return -max(filter(None, (evaluate(m) for m in range(1 << len(pool)))))[2]


def fuse(files, streams, cap, *, mode="balanced"):
    info, baseline = streams["joint"]
    pool = nominate(streams)
    mask = choose(files, pool, cap, mode=mode)
    selected = [c for i, c in enumerate(pool) if mask & (1 << i)]
    # A read-only selection must not displace the only editable evidence.
    if not any(editable(c.path) for c in selected):
        return {**info, "fusion": {"fallback": True, "pool": len(pool)}}, baseline
    lines = {}
    for c in selected:
        if c.path not in lines:
            lines[c.path] = files[c.path].splitlines(keepends=True)

    def block(path, a, b):
        return {
            "path": path,
            "start": a,
            "end": b,
            "editable": editable(path),
            "text": "".join(lines[path][a - 1 : b]),
        }

    core = union_blocks(files, [block(*c.key) for c in selected])
    cost = sum(len(b["text"]) for b in core)
    remaining = cap - cost
    seen = {(b["path"], n) for b in core for n in range(b["start"], b["end"] + 1)}
    extra = []
    used_paths = set(lines)
    # Retain joint evidence first. Grow each uncovered run around its midpoint.
    for _, blocks in streams.values():
        for b in blocks:
            path = b["path"]
            if not remaining or (path not in used_paths and len(used_paths) >= FILE_LIMIT):
                continue
            if path not in lines:
                lines[path] = files[path].splitlines(keepends=True)
            start = None
            for n in range(b["start"], b["end"] + 2):
                if n <= b["end"] and (path, n) not in seen:
                    if start is None:
                        start = n
                    continue
                if start is None:
                    continue
                a, z = start, n - 1
                price = sum(map(len, lines[path][a - 1 : z]))
                while a <= z and price > remaining:
                    if (a - start) < (n - z):
                        price -= len(lines[path][a - 1])
                        a += 1
                    else:
                        price -= len(lines[path][z - 1])
                        z -= 1
                if a <= z:
                    used_paths.add(path)
                    extra.append(block(path, a, z))
                    remaining -= price
                    seen.update((path, i) for i in range(a, z + 1))
                start = None
    result = union_blocks(files, core + extra)
    if sum(len(b["text"]) for b in result) != cap - remaining:
        raise ValueError("Fusion accounting mismatch")
    evidence = [{k: v for k, v in b.items() if k != "text"} for b in result]
    stats = {
        "fallback": False,
        "pool": len(pool),
        "mode": mode,
        "core_chars": cost,
        "selected": [
            {"path": c.path, "start": c.start, "end": c.end, "votes": c.votes} for c in selected
        ],
    }
    return {**info, "fusion": stats, "evidence": evidence, "code_chars": cap - remaining}, result
