"""In-memory sparse search and budgeted evidence selection for Python repositories."""

import ast
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from heapq import heappop, heappush
from threading import RLock
from time import perf_counter

from .bindings import CallIndex, Facts, extract
from .calltrace import module_names
from .entry_rank import EntryRank, explicit, promote
from .graph_context import expand
from .retrieval import call_names, connect, modules, propagate, words
from .symbols import prioritize, reserve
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
    imports: set = field(default_factory=set)
    links: list = field(default_factory=list)
    decorators: dict = field(default_factory=dict)
    direct_calls: list = field(default_factory=list)
    spans: list = field(default_factory=list)
    functions: list | None = None
    facts: Facts = field(default_factory=Facts)
    import_nodes: tuple = ()
    call_names: tuple = ()
    parsed: bool = True
    excluded: bool = False


def reconnect(path, entry, namespace):
    entry.links.clear()
    entry.imports.clear()
    connect(
        path,
        entry.import_nodes,
        entry.call_names,
        namespace,
        "graph",
        lambda *args: entry.links.append(args),
        lambda n, dest: entry.imports.add((n, dest)),
    )


def analyze(path, text, sha, namespace):
    if SECRET.search(text):
        return Entry(sha, Counter(), excluded=True)
    entry = Entry(sha, Counter(words(path + "\n" + text)))
    try:
        tree = ast.parse(text.lstrip("\ufeff"))
    except (SyntaxError, RecursionError):
        entry.parsed = False
        return entry
    entry.facts = extract(path, tree)
    entry.import_nodes = tuple(n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom)))
    entry.call_names = tuple(call_names(tree))
    reconnect(path, entry, namespace)

    spans = []
    stack = [(tree, (), None)]
    while stack:
        node, scope, owner = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = (*scope, node.name)
            entry.definitions[node.name.lower()].append((node.lineno, ".".join(scope)))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = node.lineno
            if node.decorator_list:
                entry.decorators[owner] = node.decorator_list[0].lineno
            spans.append((node.lineno, node.end_lineno, ".".join(scope)))
        if isinstance(node, ast.Call):
            func = node.func
            if owner and isinstance(func, ast.Name):
                entry.direct_calls.append((owner, func.id, node.lineno))
            name = getattr(func, "id", None) or getattr(func, "attr", None)
            if name:
                entry.calls[name.lower()].append(node.lineno)
        stack.extend((child, scope, owner) for child in ast.iter_child_nodes(node))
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
        self.entry_index = None
        self.calls = CallIndex()
        self.rebound = 0
        self.lock = RLock()

    def _refresh(self, files):
        hashes = {p: digest(files[p]) for p in sorted(files) if p.endswith(".py")}
        rebuild = hashes.keys() != self.entries.keys()
        self.rebound = 0
        removed = self.entries.keys() - hashes.keys()
        dirty = [p for p, h in hashes.items() if p not in self.entries or self.entries[p].sha != h]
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
        if rebuild:
            # Old file-level ranking also depends on the namespace. Relink cached facts only.
            for p in hashes.keys() - replacements.keys():
                reconnect(p, self.entries[p], namespace)
        symbols = defaultdict(list)
        for path in hashes:
            for module in module_names(path):
                symbols[module].append(path)
        self.rebound = self.calls.refresh(self.entries, symbols, removed | set(dirty))
        links = defaultdict(dict)
        for p in hashes:
            for a, b, weight, label in self.entries[p].links:
                if a != b and not self.entries[b].excluded and weight > links[a].get(b, (0,))[0]:
                    links[a][b] = (weight, label)
        self.function_index = None
        self.entry_index = None
        self.edges = links
        self.lengths = {p: self.entries[p].frequencies.total() for p in hashes}
        self.average = sum(self.lengths.values()) / max(1, len(hashes)) or 1
        return len(dirty)

    def _search(self, error, focus, description=False, local_calls=True):
        extra, strengths = {}, {}
        if description:
            extra, strengths = self.function_index.search(error, self.entries, local_calls)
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

    def retrieve(
        self,
        files,
        error,
        focus="",
        budget=DEFAULT_BUDGET,
        *,
        description=False,
        local_calls=True,
        adaptive=True,
        include_imports=False,
        exact=False,
        graph_hops=0,
        strategy=None,
        hints=(),
    ):
        if not 1 <= budget <= MAX_BUDGET:
            raise ValueError(f"字符预算须在 1 到 {MAX_BUDGET} 之间")
        start = perf_counter()
        with self.lock:
            dirty = self._refresh(files)
            if description and self.function_index is None:
                for path, entry in self.entries.items():
                    if entry.functions is None:
                        entry.functions = (
                            list(functions(files[path], entry.spans)) if entry.spans else []
                        )
                self.function_index = FunctionSearch(self.entries)
            indexed = perf_counter()
            rows, anchors = self._search(error, focus, description, local_calls)
            names = explicit(error) if strategy else error
            choices = prioritize(names, self.entries, rows, anchors) if exact else []
            entry_stats = {}
            if (
                exact
                and description
                and strategy
                and not choices
                and not any(r.get("symbols") for r in rows)
            ):
                if self.entry_index is None:
                    self.entry_index = EntryRank(self.entries)
                candidate, state = self.entry_index.rank(error, hints)
                entry_stats["hintState"] = state
                if state == "supported":
                    error = " ".join([candidate[2], error])[:3000]
                    rows, anchors = self._search(error, focus, description, local_calls)
                    choices = prioritize(candidate[2], self.entries, rows, anchors)
                elif state == "fallback":
                    error = " ".join([*hints, error])[:3000]
                    rows, anchors = self._search(error, focus, description, local_calls)
                    choices = prioritize(error, self.entries, rows, anchors)
                elif candidate and strategy in ("rank", "reserve", "full"):
                    entry_stats["entry"] = promote(
                        candidate, self.entries, rows, anchors, strategy != "rank"
                    )
                    if strategy == "reserve":
                        graph_hops = 0
            routes = []
            if exact and graph_hops in (1, 2) and not choices:
                routes = expand(self, files, rows, anchors, budget, FILE_LIMIT, graph_hops)
            if include_imports:
                for row in rows[:FILE_LIMIT]:
                    path = row["path"]
                    row["imports"] = sorted(self.entries[path].imports)
                    row["references"] = [
                        {
                            "at": at,
                            "kind": kind,
                            "path": site.path,
                            "line": site.line,
                            "name": site.name,
                            "via": via,
                            "sha": self.entries[site.path].sha,
                        }
                        for at, kind, site, via in self.calls.links(path, self.entries)
                    ]
            stats = {
                **entry_stats,
                "files": len(self.entries),
                "functions": sum(len(e.spans) for e in self.entries.values()),
                "reparsed": dirty,
                "rebound": self.rebound,
                "excluded": sum(e.excluded for e in self.entries.values()),
                "syntax_fallbacks": sum(not e.parsed for e in self.entries.values()),
            }
        if routes:
            stats["routes"] = routes
        if choices:
            stats["choices"] = choices
        blocks = allocate(files, rows, anchors, error, budget, adaptive=description and adaptive)
        stats.update(
            index_ms=round((indexed - start) * 1000, 2),
            search_ms=round((perf_counter() - indexed) * 1000, 2),
        )
        return rows, blocks, stats


def allocate(files, rows, anchors, error, budget, *, adaptive=False):
    """Seed evidence first. Grow contiguous ranges with diminishing distance priority."""
    lines = {}
    selected = defaultdict(set)
    queue = []
    terms = set(words(error))
    for row in rows:
        if (row["score"] <= 0 and not row.get("symbols")) or len(lines) >= FILE_LIMIT:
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
    budget = reserve(rows, lines, selected, budget)
    if adaptive and queue:
        # Reserve room around the strongest locations when the budget
        # cannot accommodate five typical lines around every anchor.
        sample = sorted(len(lines[p][i]) for _, _, p, i, _ in queue)
        width = max(20, sample[len(sample) // 2])
        capacity = max(3, budget // (5 * width))
        if capacity < len(queue):
            # Reserve one location in each of the three leading files.
            primary = []
            rest = []
            seen = set()
            leading = set(list(lines)[:3])
            for item in sorted(queue):
                if len(lines[item[2]][item[3]]) > budget:
                    continue
                if item[2] in seen or item[2] not in leading:
                    rest.append(item)
                else:
                    primary.append(item)
                    seen.add(item[2])
            queue = sorted((primary + rest)[:capacity])
    # Continue expansion from reserved boundaries, not from inside the function.
    for path, chosen in selected.items():
        for i in chosen:
            for step in (-1, 1):
                if i + step not in chosen:
                    heappush(queue, (1, -1, path, i + step, step))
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
