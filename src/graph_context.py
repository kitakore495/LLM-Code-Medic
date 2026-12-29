"""Budgeted, prefix-closed call paths for local repository previews."""

from math import sqrt

from .bindings import Site

LIMIT = 12


def candidates(index, roots, rows, hops):
    """Best witness per site. Never turn a callee into an unrelated sibling via a shared hub."""
    lexical = {r["path"]: r["lexical"] for r in rows}
    seen = set(roots)
    frontier = [(s, direction, 1.0) for s in sorted(roots) for direction in ("out", "in")]
    for depth in range(1, hops + 1):
        best = {}
        for site, direction, weight in frontier:
            if direction == "out":
                neighbours = {
                    edge.target for edge in index.calls.forward[site.path] if edge.caller == site
                }
            else:
                neighbours = {e.caller for e in index.calls.reverse.get(site, ())}
            if not neighbours:
                continue
            strength = weight * (0.72 if direction == "out" else 0.55) / sqrt(len(neighbours))
            for target in sorted(neighbours - seen):
                if target.name == "<module>":
                    continue
                score = strength * (1 + lexical.get(target.path, 0) / 4)
                # Maximum contribution, not a sum over duplicate calls.
                if target not in best or score > best[target][0]:
                    best[target] = (score, site, direction, strength)
        frontier = []
        for target in sorted(best, key=lambda s: (-best[s][0], s)):
            score, parent, direction, weight = best[target]
            yield target, parent, direction, depth, score
            seen.add(target)
            frontier.append((target, direction, weight))
        if not frontier:
            break


def choose(options, capacity, paths, file_limit):
    """Exact on the small witness forest. Children require their selected parent."""
    best = (0, 0, 0)
    for mask in range(1, 1 << len(options)):
        cost = value = 0
        files = set(paths)
        for i, (site, _, price, gain, dependency) in enumerate(options):
            if not mask & (1 << i):
                continue
            files.add(site.path)
            cost += price
            if cost > capacity or len(files) > file_limit or (dependency and not mask & dependency):
                break
            value += gain
        else:
            if (value, -cost) > best[:2]:
                best = value, -cost, mask
    return best[2]


def expand(index, files, rows, anchors, budget, file_limit, hops=2):
    """Only add affordable complete definitions. Leave the old allocator for surrounding lines."""
    roots = {}
    by_path = {r["path"]: r for r in rows}
    lines = {}

    def cost(site, span):
        if site.path not in lines:
            lines[site.path] = files[site.path].splitlines(keepends=True)
        return sum(map(len, lines[site.path][span["start"] - 1 : span["end"]]))

    for row in rows:
        for span in row.get("symbols", ()):
            site = Site(row["path"], span["line"], span["name"])
            if index.entries[site.path].facts.exports.get(site.name) != site:
                return []
            roots[site] = span
    if not roots:
        return []
    capacity = budget * 3 // 4 - sum(cost(s, span) for s, span in roots.items())
    if capacity <= 0:
        return []
    positions = {s: 0 for s in roots}
    options = []
    for site, parent, direction, depth, score in candidates(index, roots, rows, hops):
        if parent not in positions:
            continue
        entry = index.entries[site.path]
        end = next(
            (end for line, end, name in entry.spans if (line, name) == (site.line, site.name)), None
        )
        if end is None:
            continue
        span = {
            "name": site.name,
            "line": site.line,
            "start": entry.decorators.get(site.line, site.line),
            "end": end,
        }
        price = cost(site, span)
        if price > capacity:
            continue
        relation = "调用" if direction == "out" else "被调用于"
        span["route"] = f"{depth} 跳 · {parent.name} {relation} {site.name}"
        positions[site] = 1 << len(options)
        options.append((site, span, price, round(score * 100000), positions[parent]))
        if len(options) == min(LIMIT, 12 - len(roots)):
            break
    mask = choose(options, capacity, {s.path for s in roots}, file_limit)
    selected = []
    for i, (site, span, _, _, _) in enumerate(options):
        if not mask & (1 << i):
            continue
        row = by_path[site.path]
        row.setdefault("symbols", []).append(span)
        row["definition"] = True
        selected.append(span["route"])
    if selected:
        for row in rows:
            if spans := row.get("symbols"):
                path = row["path"]
                points = [(1, s["line"], s.get("route", "def " + s["name"])) for s in spans]
                reserved = {n for _, n, _ in points}
                anchors[path] = points + [a for a in anchors[path] if a[1] not in reserved]
        root_files = {s.path for s in roots}
        rows.sort(key=lambda r: 0 if r["path"] in root_files else 1 if r.get("symbols") else 2)
    return selected
