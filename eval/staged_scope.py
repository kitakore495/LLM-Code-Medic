"""Offline feasibility check. Parse historical diffs without running historical code."""

import argparse
import json
from pathlib import Path

from src.challenge import LIMIT, sites
from src.staged import added_lines, git, supported
from src.workspace import editable


def inspect_change(root, commit):
    diff = [
        "diff",
        "--no-renames",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--unified=0",
        "--inter-hunk-context=0",
        commit + "^",
        commit,
    ]
    paths = git(root, *diff, "--name-only", "--diff-filter=AM", "-z", "--").decode().split("\0")
    paths = [p for p in paths if p and supported(p) and editable(p)]
    count = 0
    for path in paths:
        data = git(root, "show", commit + ":" + path).decode("utf8")
        changed = added_lines(git(root, *diff, "--", path))
        count += sum(line in changed for line, *_ in sites(data))
    return {"commit": commit[:10], "files": len(paths), "sites": count}


def scan(root, end, count):
    if not 1 <= count <= 100:
        raise ValueError("choose 1 to 100 commits")
    tip = git(root, "rev-parse", "--verify", "--end-of-options", end + "^{commit}").decode().strip()
    commits = (
        git(root, "rev-list", "--first-parent", "--min-parents=1", f"--max-count={count}", tip)
        .decode()
        .splitlines()
    )
    rows = [inspect_change(root, c) for c in commits]
    return {
        "total": len(rows),
        "source": sum(bool(r["files"]) for r in rows),
        "supported": sum(r["sites"] > 0 for r in rows),
        "over_limit": sum(r["sites"] > LIMIT for r in rows),
        "rows": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--end", default="a0b4a670c3cc65aa01bd3736673a8ce549414ffe")
    parser.add_argument("--count", type=int, default=20)
    args = parser.parse_args()
    print(json.dumps(scan(Path.cwd(), args.end, args.count)))
