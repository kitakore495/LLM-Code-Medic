"""Post-hoc historical regression control, separate from the mutation benchmark."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from src.staged import git, staged
from src.verify import run_tests

from .review_trial import stage

FIX = "54bb00bfafe57582bc196ac92eda32cb942f0025"
TESTS = "e85aff4d878aa458d5c1e879bf475d8483647f71"


def tree(repo, commit):
    with TemporaryDirectory(prefix="medic-control-") as directory:
        root = Path(directory)
        stage(repo, root, commit, commit)
        files, _, _ = staged(root)
        return files


def control(repo):
    old = tree(repo, git(repo, "rev-parse", FIX + "^").decode().strip())
    fixed = tree(repo, FIX)
    later = tree(repo, TESTS)
    changed = {p for p in old.keys() | fixed.keys() if old.get(p) != fixed.get(p)}
    if changed != {"src/markupsafe/__init__.py"}:
        raise ValueError("Unexpected changes in reference fix")
    rows = []
    for suite, tests in (("contemporary", fixed), ("later", later)):
        for revision, code in (("parent", old), ("fixed", fixed)):
            trial = code | {p: v for p, v in tests.items() if p.startswith("tests/")}
            result = run_tests(trial, timeout=15)
            cases = result.get("cases", {})
            rows.append(
                {
                    "suite": suite,
                    "revision": revision,
                    "exit": result.get("exit"),
                    "error": result.get("error"),
                    "passed": list(cases.values()).count("passed"),
                    "skipped": list(cases.values()).count("skipped"),
                    "failed": [k for k, v in cases.items() if v not in ("passed", "skipped")],
                }
            )
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("--trusted", action="store_true", required=True)
    print(json.dumps(control(parser.parse_args().repo.resolve())))
