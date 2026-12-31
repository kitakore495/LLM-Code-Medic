"""Conservative local comparison of a single failed literal equality."""

import ast
import re

from .workspace import editable

FRAME = re.compile(r"^(.+\.py):(\d{1,7}): in (\w+)$", re.MULTILINE)


def edit_distance(left, right):
    row = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        previous, row = row, [i]
        for j, b in enumerate(right, 1):
            row.append(min(previous[j] + 1, row[-1] + 1, previous[j - 1] + (a != b)))
    return row[-1]


def equality(text):
    if len(text) > 512:
        return None
    module = ast.parse(text)
    if len(module.body) != 1 or not isinstance(module.body[0], ast.Assert):
        return None
    node = module.body[0]
    expr = node.test
    if (
        node.msg is None
        and isinstance(expr, ast.Compare)
        and len(expr.ops) == 1
        and isinstance(expr.ops[0], ast.Eq)
    ):
        return expr
    return None


def measure(files, failure):
    """Use a single immutable test line as the target. Never evaluate repository code."""
    text = failure.text or ""
    if len(text) > 16000:
        return None
    matches = FRAME.findall(text)
    if len(matches) != 1:
        return None
    path, number, name = matches[0]
    path = path.replace("\\", "/")
    line = int(number)
    if path not in files or editable(path) or line < 1 or not name.startswith("test"):
        return None
    message = (failure.get("message") or "").partition("\n")[0]
    try:
        source = equality(files[path].splitlines()[line - 1].strip())
        shown = equality(message.removeprefix("AssertionError: "))
        if source is None or shown is None:
            return None
        target = ast.literal_eval(source.comparators[0])
        expected = ast.literal_eval(shown.comparators[0])
        actual = ast.literal_eval(shown.left)
    except (SyntaxError, ValueError, IndexError, TypeError, RecursionError):
        return None
    if (
        type(target) not in (str, int)
        or type(expected) is not type(target)
        or type(actual) is not type(target)
    ):
        return None
    if expected != target or actual == target:
        return None
    if type(target) is int:
        if max(abs(actual), abs(target)) > 10**15:
            return None
        distance = abs(actual - target)
        metric = "absolute"
    else:
        if max(len(actual), len(target)) > 128 or any(
            "..." in s or "…" in s for s in (actual, target)
        ):
            return None
        distance = edit_distance(actual, target)
        metric = "levenshtein"
    return {"site": (path, line, name), "metric": metric, "distance": distance}


def compare(before, after, delta):
    if len(delta["remaining"]) != 1 or any(
        delta[k] for k in ("fixed", "regressions", "missing", "added", "new_skips")
    ):
        return None
    key = delta["remaining"][0]
    a, b = before.get(key), after.get(key)
    if not a or not b or a["site"] != b["site"] or a["metric"] != b["metric"]:
        return None
    old, new = a["distance"], b["distance"]
    return {"metric": a["metric"], "before": old, "after": new, "closer": new < old}
