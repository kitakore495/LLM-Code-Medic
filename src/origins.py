"""Relate collected pytest instances to definitions, without inferring causality."""

import ast
from collections import Counter, defaultdict


def definitions(text):
    """Index unambiguous module functions and class methods, including decorators."""
    try:
        tree = ast.parse(text.lstrip("\ufeff"))
        result = {}

        def walk(nodes, prefix):
            for node in nodes:
                if isinstance(node, ast.ClassDef):
                    walk(node.body, prefix + node.name + ".")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    key = prefix + node.name
                    start = min([node.lineno] + [deco.lineno for deco in node.decorator_list])
                    result[key] = None if key in result else (start, node.lineno, ast.dump(node))

        walk(tree.body, "")
        return result
    except (SyntaxError, ValueError, RecursionError):
        return None


def source_map(previous, current, origins):
    """Match the recorded code object by path, qualified name and first line."""
    by_path = defaultdict(list)
    for case, origin in origins.items():
        path = origin["path"]
        if path in current and path.endswith(".py"):
            by_path[path].append((case, origin))
    mapped = {}
    for path, items in by_path.items():
        new = definitions(current[path])
        old = new if previous.get(path) == current[path] else definitions(previous.get(path, ""))
        if old is None or new is None:
            continue
        for case, origin in items:
            name = origin["name"]
            found = new.get(name)
            if not found or not found[0] <= origin["line"] <= found[1]:
                continue
            if name not in old:
                status = "added"
            elif old[name] is None:
                continue
            elif old[name][2] != found[2]:
                status = "modified"
            else:
                status = "unchanged"
            mapped[case] = (path, name, found[1], status)
    return mapped


def attribute(report, previous, current, before, after):
    origins = after.get("origins", {})
    mapped = source_map(previous, current, origins)
    outcomes = {}
    for key in ("assertions", "others"):
        for item in report[key]:
            case = item["case"]
            outcomes[case] = key
            location = mapped.get(case)
            item["origin"] = location[-1] if location else "unknown"

    groups = defaultdict(Counter)
    unknown = 0
    for case, state in after["cases"].items():
        if case not in mapped:
            unknown += 1
            continue
        status = (
            "skipped" if "skipped" in (state, before["cases"][case]) else outcomes.get(case, "both")
        )
        groups[mapped[case]][status] += 1
    report["unmapped"] = unknown
    report["definitions"] = [
        {
            "path": path,
            "name": name,
            "line": line,
            "origin": origin,
            "assertions": counts["assertions"],
            "others": counts["others"],
            "both": counts["both"],
            "skipped": counts["skipped"],
        }
        for (path, name, line, origin), counts in sorted(groups.items())
        if origin != "unchanged" or counts["assertions"] or counts["others"]
    ]
    return report
