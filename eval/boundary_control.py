"""Post-hoc checks, written after inspecting the more-itertools survivors."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from src.challenge import classify, mutate, review
from src.verify import run_tests

from .review_trial import SAMPLE, stage

# One-based positions in the pinned wide comparison, not a held-out test set.
SURVIVORS = (3, 9, 11, 12, 13, 15, 19, 20, 21, 24, 25, 28, 37, 38, 40, 41)
NAME = "test_medic_boundaries.py"
CHECKS = """import random
import more_itertools as mi


def test_exact_block_size():
    assert list(mi.set_partitions([1,2], k=2, min_size=1, max_size=1)) == [[[1],[2]]]


def test_exact_sample():
    random.seed(42)
    assert mi.sample([7],1,strict=True)==[7]


def test_exact_weighted():
    random.seed(42)
    assert mi.sample([7],1,strict=True,weights=[1])==[7]


def test_exact_counted():
    random.seed(42)
    assert mi.sample([7],1,strict=True,counts=[1])==[7]


def test_choose_zero():
    assert mi.nth_combination_with_replacement([1,2],0,0)==()


def test_choose_length():
    assert mi.nth_combination_with_replacement([1,2],2,0)==(1,1)
"""


def control(repo):
    end, base = SAMPLE["more"]
    with TemporaryDirectory(prefix="medic-boundary-") as tmp:
        root = Path(tmp)
        stage(repo, root, base, end)
        files, probes, _, _ = review(root, {"staged": True, "preview": True})
    if len(probes) != 42 or NAME in files:
        raise ValueError("Expected the original 42-site plan")
    suite = files | {NAME: CHECKS}
    baseline = run_tests(suite, timeout=15, test_file=NAME)
    if baseline.get("exit") != 0 or list(baseline["cases"].values()).count("passed") != 6:
        raise ValueError("New checks did not pass on the unmodified release")
    rows = []
    for n in SURVIVORS:
        probe = probes[n - 1]
        result = run_tests(mutate(suite, probe), timeout=15, test_file=NAME)
        status, failed = classify(baseline, result)
        rows.append(
            {
                "number": n,
                "line": probe["line"],
                "col": probe["col"],
                "status": status,
                "failed": failed,
            }
        )
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("--trusted", action="store_true", required=True)
    print(json.dumps(control(parser.parse_args().repo.resolve())))
