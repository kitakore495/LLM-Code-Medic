"""In-memory sparse search and budgeted evidence selection for Python repositories."""

import ast
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from heapq import heappop, heappush
from threading import RLock
from time import perf_counter

from .retrieval import bind_edges, modules, propagate, words
from .symptoms import FunctionSearch, functions
from .workspace import SECRET, digest, editable

DEFAULT_BUDGET = 12000
MAX_BUDGET = 48000
FILE_LIMIT = 8
FRAME = re.compile(r'(?:File\s+"([^"]+)",\s*line\s+|(?:^|\s)([^\s"]+?\.py):)(\d+)', re.MULTILINE)


@dataclass
class Entry:
    sha: str
    frequencies: Counter
    definitions: dict = field(default_factory=lambda: defaultdict(list))
    calls: dict = field(default_factory=lambda: defaultdict(list))
    links: list = field(default_factory=list)
    spans: list = field(default_factory=list)
    functions: list | None = None
    parsed: bool = True
    excluded: bool = False


def analyze(path, text, sha, namespace):
    if SECRET.search(text):
        return Entry(sha, Counter(), excluded=True)
    entry = Entry(sha, Counter(words(path + "\n" + text)))
    try:
        tree = ast.parse(text.lstrip("\ufeff"))
    except (SyntaxError, RecursionError):
        entry.parsed = False
        return entry
    bind_edges(path, tree, namespace, "graph", lambda *args: entry.links.append(args))

    spans = []
    stack = [(tree, ())]
    while stack:
        node, scope = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = (*scope, node.name)
            entry.definitions[node.name.lower()].append((node.lineno, ".".join(scope)))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            spans.append((node.lineno, node.end_lineno, ".".join(scope)))
        if isinstance(node, ast.Call):
            func = node.func
            name = getattr(func, "id", None) or getattr(func, "attr", None)
            if name:
                entry.calls[name.lower()].append(node.lineno)
        stack.extend((child, scope) for child in ast.iter_child_nodes(node))
    entry.spans = spans
    return entry


def frames(error, paths):
    """Prefer the longest matching suffix and reject ambiguous short names."""
    out = defaultdict(list)
    for m in FRAME.finditer(error.replace("\\", "/")):
        raw = m[1] or m[2]
        if len(m[3]) > 8:
            continue
        parts = raw.split("/")
        for i in range(len(parts)):
            suffix = "/".join(parts[i:])
            if suffix in paths:
                out[suffix].append(int(m[3]))
                break
        else:
            candidates = [p for p in paths if p.endswith("/" + raw)]
            if len(candidates) == 1:
                out[candidates[0]].append(int(m[3]))
    return out


class RepositoryIndex:
    """One latest snapshot. No code or index is persisted to disk."""

    def __init__(self):
        self.entries = {}
        self.postings = defaultdict(dict)
        self.edges = {}
        self.function_index = None
        self.lock = RLock()

    def _refresh(self, files):
        hashes = {p: digest(files[p]) for p in sorted(files) if p.endswith(".py")}
        rebuild = hashes.keys() != self.entries.keys()
        dirty = [p for p, h in hashes.items() if rebuild or self.entries[p].sha != h]
        if not dirty and not rebuild:
            return 0
        namespace = defaultdict(list)
        for path in hashes:
            namespace[modules(path)].append(path)
        # Parse before publishing any changes. A failed analysis leaves the old index intact.
        replacements = {p: analyze(p, files[p], hashes[p], namespace) for p in dirty}
        for p in (self.entries.keys() - hashes.keys()) | set(dirty):
            old = self.entries.pop(p, None)
            if old:
                for token in old.frequencies:
                    posting = self.postings[token]
                    del posting[p]
                    if not posting:
                        del self.postings[token]
        for p, entry in replacements.items():
            self.entries[p] = entry
            for token, count in entry.frequencies.items():
                self.postings[token][p] = count
        links = defaultdict(dict)
        for p in hashes:
            for a, b, weight, label in self.entries[p].links:
                if a != b and not self.entries[b].excluded and weight > links[a].get(b, (0,))[0]:
                    links[a][b] = (weight, label)
        self.function_index = None
        self.edges = links
        self.lengths = {p: self.entries[p].frequencies.total() for p in hashes}
        self.average = sum(self.lengths.values()) / max(1, len(hashes)) or 1
        return len(dirty)

    def _search(self, error, focus, description=False):
        extra, strengths = {}, {}
        if description:
            if self.function_index is None:
                self.function_index = FunctionSearch(self.entries)
            extra, strengths = self.function_index.search(error, self.entries)
        query = set(words(error))
        identifiers = {x.lower() for x in re.findall(r"[^\W\d]\w*", error)}
        msg = error.lower()
        hits = frames(error, self.entries)
        scores = Counter()
        for term in sorted(query):
            posting = self.postings.get(term, {})
            weight = math.log(1 + (len(self.entries) - len(posting) + 0.5) / (len(posting) + 0.5))
            for p, freq in posting.items():
                scores[p] += (
                    weight
                    * freq
                    * 2.2
                    / (freq + 1.2 * (0.25 + 0.75 * self.lengths[p] / self.average))
                )
        top = max(scores.values(), default=1)
        base = {}
        anchors = {}
        for p in sorted(self.entries):
            item = self.entries[p]
            if item.excluded:
                continue
            points = [(0, n, "frame") for n in hits.get(p, []) if n > 0]
            for term in identifiers & item.definitions.keys():
                for n, label in item.definitions[term]:
                    qualified = "." in label and label.lower() in msg
                    points.append((1 if qualified else 2, n, "def " + label))
            for term in identifiers & item.calls.keys():
                for n in item.calls[term]:
                    points.append((3, n, "call " + term))
            if description:
                points = [point for point in points if point[0] <= 1]
                points.extend((2 + weight, n, label) for weight, n, label in extra.get(p, []))
            if not points and p == focus:
                points = [(4, 1, "focus")]
            distinct = {}
            for point in sorted(points):
                distinct.setdefault(point[1], point)
            anchors[p] = list(distinct.values())
            evidence = max(
                (
                    1 if t == 0 else 0.95 if t == 1 else 0.76 if t == 2 else 0.25
                    for t, _, _ in points
                ),
                default=0,
            )
            base[p] = 0.5 * scores[p] / top + 0.4 * evidence + 0.1 * (p == focus)
            if description:
                base[p] = (
                    0.3 * scores[p] / top
                    + 0.6 * max(strengths.get(p, 0), float(p in hits))
                    + 0.1 * (p == focus)
                )
        gains = propagate(base, self.edges)
        rows = []
        for path, seed in base.items():
            gain, why = gains.get(path, (0, ""))
            points = anchors[path]
            rows.append(
                {
                    "path": path,
                    "score": round(0.75 * seed + 0.25 * gain, 6),
                    "lexical": round(scores[path] / top, 4),
                    "frame": path in hits,
                    "definition": any(
                        label.startswith(("def ", "function ")) for _, _, label in points
                    ),
                    "reason": why,
                    "editable": editable(path),
                    "line": points[0][1] if points else 1,
                    "match": points[0][2] if points else "dependency" if why else "lexical",
                }
            )
        return sorted(rows, key=lambda r: (-r["score"], r["path"])), anchors

    def retrieve(self, files, error, focus="", budget=DEFAULT_BUDGET, *, description=False):
        if not 1 <= budget <= MAX_BUDGET:
            raise ValueError(f"字符预算须在 1 到 {MAX_BUDGET} 之间")
        start = perf_counter()
        with self.lock:
            dirty = self._refresh(files)
            indexed = perf_counter()
            if description and self.function_index is None:
                for path, entry in self.entries.items():
                    if entry.functions is None:
                        entry.functions = (
                            list(functions(files[path], entry.spans)) if entry.spans else []
                        )
            rows, anchors = self._search(error, focus, description)
            stats = {
                "files": len(self.entries),
                "functions": sum(len(e.spans) for e in self.entries.values()),
                "reparsed": dirty,
                "excluded": sum(e.excluded for e in self.entries.values()),
                "syntax_fallbacks": sum(not e.parsed for e in self.entries.values()),
            }
        blocks = allocate(files, rows, anchors, error, budget)
        stats.update(
            index_ms=round((indexed - start) * 1000, 2),
            search_ms=round((perf_counter() - indexed) * 1000, 2),
        )
        return rows, blocks, stats


def allocate(files, rows, anchors, error, budget):
    """Seed evidence first. Grow contiguous ranges with diminishing distance priority."""
    lines = {}
    selected = defaultdict(set)
    queue = []
    terms = set(words(error))
    for row in rows:
        if row["score"] <= 0 or len(lines) >= FILE_LIMIT:
            break
        path = row["path"]
        content = files[path].splitlines(keepends=True)
        if not content:
            continue
        lines[path] = content
        points = [(t, n - 1, label) for t, n, label in anchors[path] if 1 <= n <= len(content)]
        if not points:
            best = max(
                range(len(content)), key=lambda i: len(terms.intersection(words(content[i])))
            )
            points = [(4, best, row["match"])]
        row["line"] = points[0][1] + 1
        row["match"] = points[0][2]
        # Choose distinct anchors before spending budget on neighbouring lines.
        for order, (kind, i, _) in enumerate(points[:6]):
            priority = row["score"] / (1 + 0.15 * order + 0.1 * kind)
            heappush(queue, (0, -priority, path, i, 0))
    while queue and budget:
        distance, neg, path, i, direction = heappop(queue)
        if i in selected[path] or not 0 <= i < len(lines[path]):
            continue
        cost = len(lines[path][i])
        if cost > budget:
            continue
        selected[path].add(i)
        budget -= cost
        for step in (-1, 1) if not direction else (direction,):
            heappush(queue, (distance + 1, neg, path, i + step, step))
    blocks = []
    for p, content in lines.items():
        spans = []
        for n in sorted(selected[p]):
            if spans and spans[-1][1] == n:
                spans[-1][1] += 1
            else:
                spans.append([n, n + 1])
        for i, j in spans:
            blocks.append(
                {
                    "path": p,
                    "start": i + 1,
                    "end": j,
                    "text": "".join(content[i:j]),
                    "editable": editable(p),
                }
            )
    return blocks
