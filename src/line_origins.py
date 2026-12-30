"""Translate candidate traceback coordinates through validated, unique literal edits."""

from .index import FRAME, frames


def intervals(source, edits):
    """Yield (candidate first, exclusive stop, original minus candidate) for intact lines."""
    source = source.replace("\r\n", "\n")
    if "\r" in source or any(c in source for c in "\v\f\x1c\x1d\x1e\x85\u2028\u2029"):
        # Index snippets use splitlines(), which may disagree with Python line numbers.
        return
    spans = []
    for edit in edits:
        old, new = (edit[k].replace("\r\n", "\n") for k in ("old", "new"))
        if "\r" in new:
            return
        spans.append((source.index(old), old, new))

    cursor = 0
    original = candidate = 1
    aligned = True
    for start, old, new in sorted(spans):
        gap = source[cursor:start]
        lines = gap.count("\n")
        if lines > int(not aligned):
            yield candidate + int(not aligned), candidate + lines, original - candidate
        original += lines + old.count("\n")
        candidate += lines + new.count("\n")
        cursor = start + len(old)
        at_start = gap.endswith("\n") or (not gap and aligned)
        aligned = old.endswith("\n") and (new.endswith("\n") or (not new and at_start))
    tail = source[cursor:]
    stop = candidate + tail.count("\n") + int(bool(tail) and not tail.endswith("\n"))
    first = candidate + int(not aligned)
    if first < stop:
        yield first, stop, original - candidate


def original_trace(files, edits, trace):
    """Map only whole unchanged lines. Omit ambiguous frames from the retrieval query."""
    maps = {
        path: list(intervals(files[path], [e for e in edits if e["path"] == path]))
        for path in {e["path"] for e in edits}
    }
    origins = []

    def translate(match):
        raw = match[0]
        path = next(iter(frames(raw, files)), None)
        if path not in maps:
            return raw
        line = int(match[3])
        for first, stop, offset in maps[path]:
            if first <= line < stop:
                origins.append({"path": path, "candidate": line, "original": line + offset})
                return raw[: -len(match[3])] + str(line + offset)
        return " "

    return FRAME.sub(translate, trace.replace("\\", "/")), origins


def union_blocks(files, blocks):
    """Deduplicate overlaps when a file contains both previous edits and new frames."""
    merged = []
    by_path = {}
    for block in blocks:
        by_path.setdefault(block["path"], []).append(block)
    for path, group in by_path.items():
        lines = files[path].splitlines(keepends=True)
        for block in sorted(group, key=lambda b: b["start"]):
            if merged and merged[-1]["path"] == path and block["start"] <= merged[-1]["end"] + 1:
                prior = merged[-1]
                prior["end"] = max(prior["end"], block["end"])
                prior["text"] = "".join(lines[prior["start"] - 1 : prior["end"]])
            else:
                merged.append(block.copy())
    return merged
