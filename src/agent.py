"""Bounded repair policy. Never use a failed candidate as the source of edits."""

from .index import FILE_LIMIT, frames
from .packing import covers
from .workspace import editable


def ranges(blocks):
    return [f"{b['path']}:{b['start']}-{b['end']}" for b in blocks]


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


def decide(files, info, blocks, edits, delta, trace, locate, baseline):
    """Return a local decision and its proposed evidence, before any network call."""
    counts = {key: len(delta[key]) for key in ("fixed", "remaining", "regressions")}

    def decision(action, reason, context=info, selected=blocks):
        return dict(action=action, reason=reason, **counts), context, selected

    if counts["regressions"] and not counts["fixed"]:
        return decision("stop", "没有修好原失败，且引入了新失败")

    changed = {e["path"] for e in edits}
    # A line number in a modified file may no longer refer to the same original line.
    previous = frames(baseline, files)
    observed = [
        (path, line)
        for path, lines in frames(trace, files).items()
        if path not in changed and editable(path)
        for line in lines
        if 1 <= line <= len(files[path].splitlines())
    ]
    sites = [(p, n) for p, n in observed if not contains(blocks, p, n)]
    if sites:
        keep = pinned(files, edits)
        free = info["budget"] - sum(len(b["text"]) for b in keep)
        if free > 0:
            fresh, found = locate(
                files, trace[:6000], "symptom", "", free, exact=True, graph_hops=2, strategy="full"
            )
            selected = keep.copy()
            paths = changed.copy()
            for b in found:
                path = b["path"]
                if path in changed or (path not in paths and len(paths) >= FILE_LIMIT):
                    continue
                paths.add(path)
                selected.append(b)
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
