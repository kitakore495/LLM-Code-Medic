"""Conservative exact-name boosts for user-reviewed repository previews."""

import re
from collections import Counter, defaultdict

from .symptoms import STOP

IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_][A-Za-z_0-9]*)*")


def prioritize(query, entries, rows, anchors):
    """Prefer a unique AST definition. Ambiguous names keep their original ranking."""
    requested = {
        name: pos
        for pos, name in enumerate(dict.fromkeys(IDENT.findall(query)))
        if name.lower() not in STOP and len(name) > 1
    }
    if not requested:
        return []
    leaves = {key.rsplit(".", 1)[-1] for key in requested}
    matches = defaultdict(list)
    for path, entry in entries.items():
        if entry.excluded:
            continue
        module = path[:-3].replace("/", ".")
        for start, end, name in entry.spans:
            if name.rsplit(".", 1)[-1] not in leaves:
                continue
            full = module + "." + name
            parts = full.split(".")
            for i in range(len(parts)):
                key = ".".join(parts[i:])
                if key in requested:
                    matches[key].append((path, start, end, name))
    by_path = {row["path"]: row for row in rows}
    choices = []
    for key in sorted(matches, key=requested.get):
        if len(matches[key]) < 2:
            continue
        names = Counter(
            path[:-3].replace("/", ".") + "." + name for path, _, _, name in matches[key]
        )
        for candidate in sorted(names):
            if (
                names[candidate] == 1
                and len(candidate) <= 300
                and IDENT.fullmatch(candidate)
                and candidate not in choices
                and len(choices) < 6
            ):
                choices.append(candidate)
    count = 0
    for key in sorted(matches, key=requested.get):
        if len(matches[key]) != 1:
            continue
        path, start, end, name = matches[key][0]
        row = by_path[path]
        spans = row.setdefault("symbols", [])
        if any(s["line"] == start for s in spans):
            continue
        spans.append(
            {
                "name": name,
                "line": start,
                "start": entries[path].decorators.get(start, start),
                "end": end,
            }
        )
        row["definition"] = True
        count += 1
        if count == 4:
            break
    if not count:
        return choices
    for row in rows:
        if spans := row.get("symbols"):
            path = row["path"]
            lines = {s["line"] for s in spans}
            anchors[path] = [(1, s["line"], "def " + s["name"]) for s in spans] + [
                a for a in anchors[path] if a[1] not in lines
            ]
    rows.sort(key=lambda r: not bool(r.get("symbols")))
    return choices


def reserve(rows, lines, selected, budget):
    """Cover small definitions before growing context. Charge overlapping lines once."""
    allowance = budget * 3 // 4
    for row in rows:
        path = row["path"]
        if path not in lines:
            continue
        for span in row.get("symbols", ()):
            indices = range(span["start"] - 1, span["end"])
            cost = sum(len(lines[path][i]) for i in indices if i not in selected[path])
            if cost <= allowance:
                selected[path].update(indices)
                allowance -= cost
                budget -= cost
    return budget
