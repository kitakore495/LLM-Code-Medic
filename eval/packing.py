"""Paired offline coverage on synthetic failures. Gold spans are used only for scoring."""

import argparse
import json
from time import perf_counter_ns

from src.budget import estimate
from src.engine import locate
from src.packing import pack
from src.workspace import snapshot

from .cases import Task, tasks
from .dev import injected
from .paired import prepared


def halve(files, error, info, payload, provider, limit):
    while estimate(provider, payload)["reserved"] > limit:
        if info["code_chars"] < 2:
            return []
        info, blocks = locate(files, error, "focused", "", info["code_chars"] // 2)
        if not any(b["editable"] for b in blocks):
            return []
        payload = {**payload, "files": blocks}
    return payload["files"]


def benchmark(task):
    _, data = prepared(task)
    error = "\n" + data["failure"]
    info, blocks = locate(task.files, error, "focused", "")
    payload = {"failure": error[:6000], "files": blocks}
    for provider in ("deepseek", "gemini"):
        fixed = estimate(provider, {**payload, "files": []})["reserved"]
        full = estimate(provider, payload)["reserved"]
        for percent in (35, 55, 75):
            limit = fixed + (full - fixed) * percent // 100
            for method in ("halve", "rank", "density", "independent", "weak", "joint"):
                start = perf_counter_ns()
                if method == "halve":
                    selected = halve(task.files, error, info, payload, provider, limit)
                else:
                    selected = pack(task.files, info, payload, provider, limit, method)
                elapsed = perf_counter_ns() - start
                used = (
                    estimate(provider, {**payload, "files": selected})["reserved"]
                    if selected
                    else 0
                )
                assert used <= limit
                hits = sum(
                    any(b["path"] == e["path"] and e["old"] in b["text"] for b in selected)
                    for e in task.gold
                )
                yield {
                    "case": task.name,
                    "provider": provider,
                    "percent": percent,
                    "method": method,
                    "limit": limit,
                    "reserved": used,
                    "elapsed_ns": elapsed,
                    "hits": hits,
                    "targets": len(task.gold),
                    "complete": hits == len(task.gold),
                    "paths": [b["path"] for b in selected],
                }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--external", action="store_true")
    args = parser.parse_args()
    suite = (
        (
            Task(name, snapshot(root), replay["edits"], "")
            for name, root, target, broken, replay, version in injected()
        )
        if args.external
        else tasks()
    )
    for task in suite:
        for row in benchmark(task):
            print(json.dumps(row), flush=True)
