"""File BM25 + bounded propagation over explicit Python bindings."""

import ast
import math
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath

from .workspace import SECRET, editable


def words(text):
    for part in re.findall(r"[^\W\d]\w*", text):
        yield part.lower()
        chunks = re.sub("([a-z])([A-Z])", r"\1 \2", part).replace("_", " ").split()
        if len(chunks) > 1:
            yield from (x.lower() for x in chunks)


def modules(p):
    parts = list(PurePosixPath(p).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    if parts and parts[0] == "src":
        parts.pop(0)
    return ".".join(parts)


def graph(files, variant):
    edges = defaultdict(dict)
    paths = defaultdict(list)
    for p in files:
        paths[modules(p)].append(p)

    def link(a, b, w, why):
        if a != b and edges[a].get(b, (0, ""))[0] < w:
            edges[a][b] = (w, why)

    for p, src in files.items():
        try:
            tree = ast.parse(src.lstrip("\ufeff"))
        except SyntaxError:
            continue
        bind_edges(p, tree, paths, variant, link)
    return edges


def call_names(tree):
    shadow = {
        n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    }
    shadow.update(n.arg for n in ast.walk(tree) if isinstance(n, ast.arg))
    shadow.update(
        n.name
        for n in ast.walk(tree)
        if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
    )
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func.value if isinstance(n.func, ast.Attribute) else n.func
        if isinstance(f, ast.Name) and f.id not in shadow:
            yield f.id, n.lineno


def bind_edges(p, tree, paths, variant, link, record_import=None, *, record_call=None):
    """Resolve a single module against a fixed namespace."""
    connect(p, tree.body, call_names(tree), paths, variant, link, record_import, record_call)


def connect(p, imports, calls, paths, variant, link, record_import=None, record_call=None):
    bindings = defaultdict(set)
    for node in imports:
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for alias in node.names:
            if isinstance(node, ast.Import):
                module = alias.name
                local = alias.asname or module.split(".")[0]
                if "." in module and not alias.asname:
                    local = None
            else:
                module = node.module or ""
                if node.level:
                    package = modules(p).split(".")
                    if not p.endswith("__init__.py"):
                        package = package[:-1]
                    if len(package) < node.level:
                        continue
                    module = ".".join(
                        filter(None, package[: len(package) + 1 - node.level] + [module])
                    )
                child = (module + "." + alias.name).strip(".")
                if child in paths:
                    module = child
                local = alias.asname or alias.name
            if len(paths.get(module, [])) != 1:
                continue
            target = paths[module][0]
            if record_import is not None:
                record_import(node.lineno, target)
            link(p, target, 0.8, f"import L{node.lineno}")
            if variant == "graph":
                link(target, p, 0.6, f"imported by L{node.lineno}")
            if local and local != "*":
                bindings[local].add(target)
    if variant != "graph":
        return
    for name, line in calls:
        if len(bindings.get(name, ())) == 1:
            target = next(iter(bindings[name]))
            link(p, target, 1, f"call {name} L{line}")
            if record_call is not None:
                record_call(p, target, line)


def rank(files, error, variant="graph", focus=""):
    if variant not in {"lexical", "imports", "graph"}:
        raise ValueError("未知排序器")
    docs = {p: Counter(words(p + "\n" + v)) for p, v in files.items() if p.endswith(".py")}
    if not docs:
        return []
    df = Counter(k for d in docs.values() for k in d)
    lengths = {p: d.total() for p, d in docs.items()}
    avg = sum(lengths.values()) / len(docs)
    terms = set(words(error))
    scores = {}
    for p, d in docs.items():
        scores[p] = sum(
            math.log(1 + (len(docs) - df[k] + 0.5) / (df[k] + 0.5))
            * d[k]
            * 2.2
            / (d[k] + 1.2 * (0.25 + 0.75 * lengths[p] / avg))
            for k in sorted(d.keys() & terms)
        )
    top = max(scores.values()) or 1
    msg = error.replace("\\", "/")
    frames = {}
    for match in re.finditer(r"""(?:^|[\s"'])([^"'\s]+?\.py)(?=[:,"'\s]|$)""", msg):
        path = match.group(1)
        parts = path.split("/")
        for i in range(len(parts)):
            suffix = "/".join(parts[i:])
            if suffix in docs:
                frames[suffix] = match.start()
                break
    last = max(frames, key=frames.get, default=None)
    symbols = {
        p: bool(
            set(re.findall(r"(?m)^\s*(?:async\s+)?(?:class|def)\s+(\w+)", files[p].lower())) & terms
        )
        for p in docs
    }
    base = {
        p: 0.45 * s / top
        + 0.15 * symbols[p]
        + 0.4 * (1 if p == last else 0.6 if p in frames or p == focus else 0)
        for p, s in scores.items()
    }
    edges = graph(docs_to_files(files), variant) if variant != "lexical" else {}
    gains = propagate(base, edges, 2 if variant == "graph" else 1)
    rows = []
    for p, seed in base.items():
        gain, reason = gains.get(p, (0, ""))
        rows.append(
            {
                "path": p,
                "score": round(0.75 * seed + 0.25 * gain, 6),
                "lexical": round(scores[p] / top, 4),
                "frame": p in frames,
                "definition": symbols[p],
                "reason": reason,
                "editable": editable(p),
            }
        )
    return sorted(rows, key=lambda x: (-x["score"], x["path"]))


def docs_to_files(files):
    return {p: v for p, v in files.items() if p.endswith(".py")}


def anchors(path, lines, error, terms, strategy):
    lexical = max(range(len(lines)), key=lambda i: len(terms.intersection(words(lines[i]))))
    if strategy == "single":
        return [lexical]
    msg = error.replace("\\", "/")
    pattern = re.escape(path) + r'(?::|", line )(\d+)'
    frames = [int(m) - 1 for m in re.findall(pattern, msg) if 1 <= int(m) <= len(lines)]
    calls = set(re.findall(r"\b(\w+)\s*\(", error))
    defs = []
    try:
        tree = ast.parse("".join(lines).lstrip("\ufeff"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in calls:
                defs.append(node.lineno - 1)
    except SyntaxError:
        pass
    return list(dict.fromkeys([lexical, *frames, *defs]))[:8]


def context(files, rows, error, budget=12000, strategy="multi"):
    """Grow windows fairly across anchors, coalesce overlapping lines, charge once."""
    terms = set(words(error))
    blocks = []
    for row in rows:
        p = row["path"]
        if SECRET.search(files[p]) or row["score"] <= 0:
            continue
        lines = files[p].splitlines(keepends=True)
        if not lines:
            continue
        centers = anchors(p, lines, error, terms, strategy)
        remaining = min(budget, 4000)
        selected = set()
        for radius in range(len(lines)):
            added = False
            for center in centers:
                for idx in (center - radius, center + radius):
                    if (
                        0 <= idx < len(lines)
                        and idx not in selected
                        and len(lines[idx]) <= remaining
                    ):
                        remaining -= len(lines[idx])
                        selected.add(idx)
                        added = True
            if not added:
                break
        ranges = []
        for idx in sorted(selected):
            if ranges and ranges[-1][1] == idx:
                ranges[-1][1] += 1
            else:
                ranges.append([idx, idx + 1])
        for i, j in ranges:
            body = "".join(lines[i:j])
            blocks.append(
                {"path": p, "start": i + 1, "end": j, "text": body, "editable": row["editable"]}
            )
            budget -= len(body)
        if budget < 100:
            break
    return blocks


def propagate(base, edges, hops=2):
    front = {p: (base[p], p) for p in sorted(base, key=lambda p: (-base[p], p))[:5] if base[p] > 0}
    gains = {}
    for _ in range(hops):
        step = {}
        for p, (s, why) in front.items():
            for target, (weight, label) in edges.get(p, {}).items():
                if target == why.split(" → ")[0]:
                    continue
                val = s * weight * 0.7
                if val > step.get(target, (0,))[0]:
                    step[target] = (val, f"{why} → {label} → {target}")
        for p, pair in step.items():
            if pair[0] > gains.get(p, (0,))[0]:
                gains[p] = pair
        front = step
    return gains
