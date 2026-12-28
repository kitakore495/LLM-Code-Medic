"""Replay pinned changes via disposable Git indexes. Preview never runs project code."""

import argparse
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from src.challenge import challenge
from src.staged import git

# Repository folder, release tip and additional wide comparison base.
SAMPLE = {
    "more": (
        "4998a257373f36e91edef7324572ed8df10f39d1",
        "e2f2d06366a33666c5e97194ad4d5d43e11b8dd9",
    ),
    "markup": (
        "28ace20b140d15c083e1cbc163ee6b7778ba098c",
        "fbba4acd0312826cec9cfe18371c7df07962cb65",
    ),
}


def pairs(repo, tip, wide):
    commits = git(repo, "rev-list", "--first-parent", "--max-count=11", tip).decode().splitlines()
    if len(commits) != 11 or commits[0] != tip:
        raise ValueError("Need the pinned release and ten first parents")
    for base, end in zip(commits[1:], commits[:-1], strict=True):
        yield "commit", base, end
    yield "wide", wide, tip


def stage(repo, root, base, end):
    # Refer to immutable objects without writing to the supplied clone.
    objects = (
        git(repo, "rev-parse", "--path-format=absolute", "--git-path", "objects").decode().strip()
    )
    if "\n" in objects:
        raise ValueError("Invalid objects path")
    git(root, "init", "--quiet", "--template=")
    (root / ".git/objects/info/alternates").write_bytes(Path(objects).as_posix().encode() + b"\n")
    git(root, "update-ref", "HEAD", base)
    git(root, "read-tree", end)


def measure(root, preview):
    size = preview["batchSize"]
    scope = {"staged": True, "token": preview["stage"]["token"], "planId": preview["planId"]}
    pages = []
    for offset in range(0, preview["total"], size):
        start = monotonic()
        result = challenge(root, scope | {"offset": offset}, trusted=True)
        page = {
            "seconds": round(monotonic() - start, 3),
            "offset": offset,
            "status": result["status"],
        }
        pages.append(page)
        if result["status"] != "CHECKED":
            page["reason"] = result.get("reason")
            break
        scope["baselineId"] = result["baselineId"]
        page["passed"] = result["passed"]
        page["outcomes"] = [r["status"] for r in result["probes"]]
    return pages


def summarize(rows):
    counts = Counter()
    for row in rows:
        counts["changes"] += 1
        if row.get("error"):
            counts["error"] += 1
            continue
        total = len(row["locations"])
        counts["sites"] += total
        counts["eligible"] += int(total > 0)
        counts["multiple"] += int(total > row["batchSize"])
        for page in row.get("pages", []):
            group = "extra" if page["offset"] else "first"
            counts[group + "_seconds"] += page["seconds"]
            if page["status"] != "CHECKED":
                counts["aborted"] += 1
            for status in page.get("outcomes", []):
                counts[group + "_" + status] += 1
                counts["checked"] += 1
    return dict(counts)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("repos", type=Path, nargs="?")
    parser.add_argument("--summary", type=Path, help="Summarize JSON lines without running tests")
    parser.add_argument(
        "--trusted", action="store_true", help="Run pytest only after reviewing these revisions"
    )
    parser.add_argument("--only", choices=list(SAMPLE))
    args = parser.parse_args()
    if args.summary:
        rows = [
            json.loads(line)
            for line in args.summary.read_text("utf-8-sig").splitlines()
            if line.strip()
        ]
        for project in SAMPLE:
            for kind in ("commit", "wide"):
                subset = [r for r in rows if r["project"] == project and r["kind"] == kind]
                if subset:
                    print(json.dumps({"project": project, "kind": kind, **summarize(subset)}))
        return
    if not args.repos:
        parser.error("provide repos or --summary")
    for name, (tip, wide) in SAMPLE.items():
        if args.only and name != args.only:
            continue
        repo = args.repos.resolve() / name
        for kind, base, end in pairs(repo, tip, wide):
            row = {"project": name, "kind": kind, "base": base, "end": end}
            try:
                with TemporaryDirectory(prefix="medic-trial-") as tmp:
                    root = Path(tmp)
                    stage(repo, root, base, end)
                    start = monotonic()
                    preview = challenge(root, {"staged": True, "preview": True}, trusted=True)
                    row.update(
                        locations=preview["stage"]["locations"],
                        batchSize=preview["batchSize"],
                        previewSeconds=round(monotonic() - start, 3),
                    )
                    if args.trusted:
                        row["pages"] = measure(root, preview)
            except (ValueError, OSError, SyntaxError) as exc:
                row["error"] = type(exc).__name__ + ": " + str(exc)
            print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
