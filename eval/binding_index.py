"""Compare incremental and fresh repository queries on the same in-memory snapshots."""

import json
from collections import defaultdict
from pathlib import Path
from statistics import median
from time import perf_counter

from src.index import RepositoryIndex


def query(index, files):
    start = perf_counter()
    rows, blocks, stats = index.retrieve(
        files, "run_tests", description=True, include_imports=True, exact=True
    )
    return (rows, blocks), stats, (perf_counter() - start) * 1000


def trial(rounds=5):
    files = {p.as_posix(): p.read_text("utf8") for p in sorted(Path("src").glob("*.py"))}
    extra = "src/binding_trial_fixture.py"
    assert extra not in files
    altered = files | {"src/verify.py": "\n" + files["src/verify.py"]}
    added = altered | {extra: "from .verify import run_tests as run\ndef check(x): return run(x)"}
    steps = [("unchanged", files), ("line_shift", altered), ("add", added), ("delete", altered)]
    runs = defaultdict(list)
    for turn in range(rounds):
        index = RepositoryIndex()
        query(index, files)
        for stage, snapshot in steps:
            cold = RepositoryIndex()
            if turn % 2:
                a, stats, warm_ms = query(index, snapshot)
                b, _, cold_ms = query(cold, snapshot)
            else:
                b, _, cold_ms = query(cold, snapshot)
                a, stats, warm_ms = query(index, snapshot)
            assert a == b and index.edges == cold.edges
            if stage == "add":
                assert any(
                    edge.target.path == "src/verify.py" and edge.target.name == "run_tests"
                    for edge in index.calls.forward[extra]
                )
            assert any(
                edge.target.path == "src/verify.py" and edge.target.name == "run_tests"
                for edge in index.calls.forward["src/replay.py"]
            )
            assert index.calls.forward == cold.calls.forward
            assert index.calls.reverse == cold.calls.reverse
            assert index.calls.users == cold.calls.users
            runs[stage].append((warm_ms, cold_ms, stats["reparsed"], stats["rebound"]))
    return {
        "rounds": rounds,
        "files": len(files),
        "edges": sum(map(len, index.calls.forward.values())),
        "queries": {
            key: dict(
                zip(
                    ("warm_ms", "cold_ms", "parsed", "rebound"),
                    [round(median(xs), 2) for xs in zip(*values, strict=True)],
                    strict=True,
                )
            )
            for key, values in runs.items()
        },
    }


if __name__ == "__main__":
    print(json.dumps(trial(), indent=2))
