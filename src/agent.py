"""Bounded repair policy. Never use a failed candidate as the source of edits."""

from .index import FILE_LIMIT, FRAME, frames
from .line_origins import original_trace, union_blocks
from .packing import covers
from .workspace import editable


def ranges(blocks):
    return [f"{b['path']}:{b['start']}-{b['end']}" for b in blocks]


def additional_ranges(previous, current):
    """Subtract the first sent ranges from the current quote, in original coordinates."""
    covered = {}
    for block in previous:
        covered.setdefault(block["path"], []).append((block["start"], block["end"]))
    for spans in covered.values():
        spans.sort()
    result = []
    for block in current:
        path, start, end = block["path"], block["start"], block["end"]
        for left, right in covered.get(path, ()):
            if left > end or start > end:
                break
            if start < left:
                result.append(f"{path}:{start}-{left - 1}")
            start = max(start, right + 1)
        if start <= end:
            result.append(f"{path}:{start}-{end}")
    return result


def contains(blocks, path, line):
    return any(b["path"] == path and b["start"] <= line <= b["end"] for b in blocks)


def pinned(files, edits):
    """Validated, unique edits expressed as whole original lines, including CRLF."""
    spans = []
    for edit in edits:
        path = edit["path"]
        text = files[path].replace("\r\n", "\n")
        old = edit["old"].replace("\r\n", "\n")
        offset = text.index(old)
        start = 1 + text.count("\n", 0, offset)
        spans.append((path, start, start + old[:-1].count("\n")))
    result = []
    for path, start, end in sorted(spans):
        if result and result[-1]["path"] == path and result[-1]["end"] >= start - 1:
            start = result[-1]["start"]
            end = max(end, result.pop()["end"])
        text = "".join(files[path].splitlines(keepends=True)[start - 1 : end])
        result.append({"path": path, "start": start, "end": end, "text": text, "editable": True})
    return result


def references_candidate(files, previous, edits):
    """Explain a rejection without interpreting edits against a failed snapshot."""
    if not isinstance(edits, list) or len(edits) > 12:
        return False
    for edit in edits:
        if not isinstance(edit, dict):
            continue
        path, old = edit.get("path"), edit.get("old")
        if not isinstance(path, str) or not isinstance(old, str) or path not in previous:
            continue
        old = old.replace("\r\n", "\n")
        if (
            old.strip()
            and old not in files[path].replace("\r\n", "\n")
            and old in previous[path].replace("\r\n", "\n")
        ):
            return True
    return False


def unchanged_answer(files, blocks, edits):
    """Only an unambiguous, in-scope no-op is eligible for a protocol retry."""
    if not isinstance(edits, list) or len(edits) != 1:
        return False
    edit = edits[0]
    if not isinstance(edit, dict) or set(edit) != {"path", "old", "new"}:
        return False
    if not all(isinstance(v, str) for v in edit.values()):
        return False
    path = edit["path"]
    old = edit["old"].replace("\r\n", "\n")
    return bool(
        old.strip()
        and old == edit["new"].replace("\r\n", "\n")
        and path in files
        and editable(path)
        and files[path].replace("\r\n", "\n").count(old) == 1
        and covers([b for b in blocks if b["editable"]], edit)
    )


def decide(files, info, blocks, edits, delta, trace, locate, baseline, *, map_lines=True):
    """Return a local decision and its proposed evidence, before any network call."""
    counts = {key: len(delta[key]) for key in ("fixed", "remaining", "regressions")}

    trace, origins = original_trace(files, edits, trace) if map_lines else (trace, [])

    def decision(action, reason, context=info, selected=blocks):
        step = {"action": action, "reason": reason, **counts}
        if origins:
            step["origins"] = origins
        return step, context, selected

    if counts["regressions"] and not counts["fixed"]:
        return decision("stop", "没有修好原失败，且引入了新失败")

    changed = {e["path"] for e in edits}
    previous = frames(baseline, files)
    observed = [
        (path, line)
        for match in FRAME.finditer(trace.replace("\\", "/"))
        for path, lines in frames(match[0], files).items()
        if editable(path) and (map_lines or path not in changed)
        for line in lines
        if 1 <= line <= len(files[path].splitlines())
    ]
    sites = [(p, n) for p, n in observed if not contains(blocks, p, n)]
    if sites:
        keep = pinned(files, edits)
        free = info["budget"] - sum(len(b["text"]) for b in keep)
        # Give the innermost mapped frame priority over generic context growth.
        # Only pin directly inside a file already retrieved and edited this round.
        path, line = sites[-1]
        if path in changed:
            text = files[path].splitlines(keepends=True)[line - 1]
            if len(text) <= free:
                keep.append(
                    {"path": path, "start": line, "end": line, "editable": True, "text": text}
                )
                free -= len(text)
        if free >= 0:
            fresh, found = (
                locate(
                    files,
                    trace[:6000],
                    "symptom",
                    "",
                    free,
                    exact=True,
                    graph_hops=2,
                    strategy="full",
                )
                if free
                else (info, [])
            )
            selected = keep.copy()
            paths = changed.copy()
            for b in found:
                path = b["path"]
                if path not in paths and len(paths) >= FILE_LIMIT:
                    continue
                paths.add(path)
                selected.append(b)
            selected = union_blocks(files, selected)
            anchor = next(((p, n) for p, n in reversed(sites) if contains(selected, p, n)), None)
            if anchor and all(covers(selected, e) for e in edits):
                context = {
                    **fresh,
                    "budget": info["budget"],
                    "code_chars": sum(len(b["text"]) for b in selected),
                    "evidence": [{k: v for k, v in b.items() if k != "text"} for b in selected],
                }
                step, _, _ = decision(
                    "relocate", "新调用栈指向原片段之外，保留修改原文并重新定位", context, selected
                )
                step["anchor"] = {"path": anchor[0], "line": anchor[1]}
                return step, context, selected
    for path, line in reversed(observed):
        if line not in previous.get(path, ()) and contains(blocks, path, line):
            step, _, _ = decision("retry", "失败已推进到原范围内的新位置")
            step["anchor"] = {"path": path, "line": line}
            return step, info, blocks
    if counts["fixed"]:
        return decision("retry", "已有用例恢复，在原范围内处理剩余失败或回归")
    return decision("stop", "没有用例恢复，也未取得可用的新故障位置")
