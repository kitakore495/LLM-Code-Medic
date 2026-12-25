"""Compare local retrieval modes on a saved edit. No model calls or test execution."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from src.diagnose_worker import chat_context, follow_context
from src.edit import propose
from src.workspace import snapshot

from .feature import ROOT, fixture


def compare():
    req, demo = fixture()
    first = propose(ROOT, req, replay=demo)
    with TemporaryDirectory(prefix="medic-follow-") as folder:
        root = Path(folder)
        files = snapshot(ROOT)
        refs = []
        for change in first["changes"]:
            path = change["path"]
            files[path] = change["text"]
            # Both edits replace a signature with three lines in this fixture.
            start = next(
                i for i, line in enumerate(files[path].splitlines(), 1) if "express=False" in line
            )
            refs.append({"path": path, "sha": change["after"], "start": start, "end": start + 2})
        for path, content in files.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content.encode())
        for query, expected in [
            ("再把加急价格改成 18", "shop/fees.py"),
            ("把加急标签改为优先", "shop/receipt.py"),
            ("shipping_fee", "shop/fees.py"),
            ("解释 test_threshold", "tests/test_shipping.py"),
        ]:
            for mode in ("query", "follow"):
                result = (
                    chat_context(root, query, 6000)
                    if mode == "query"
                    else follow_context(root, refs, 6000)
                )
                paths = sorted({s["path"] for s in result["sources"]})
                yield {
                    "query": query,
                    "mode": mode,
                    "expected": expected,
                    "paths": paths,
                    "hit": expected in paths,
                    "chars": result["code_chars"],
                }


if __name__ == "__main__":
    for row in compare():
        print(json.dumps(row, ensure_ascii=False))
