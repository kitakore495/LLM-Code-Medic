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


def replay_control(repo):
    """Use the production staging path on the same two upstream test suites."""
    from src.replay import replay

    base = git(repo, "rev-parse", FIX + "^").decode().strip()
    rows = {}
    for label, tip in (("contemporary", FIX), ("later", TESTS)):
        with TemporaryDirectory(prefix="medic-replay-") as tmp:
            root = Path(tmp)
            stage(repo, root, base, tip)
            plan = replay(root, {"preview": True}, trusted=True)["replay"]
            if plan["sources"] != ["src/markupsafe/__init__.py"]:
                raise ValueError("Unexpected implementation changes")
            rows[label] = replay(root, {"token": plan["token"]}, trusted=True)
    return rows


def more_control(repo):
    """One implementation-detail assertion and one incompatible API addition."""
    from src.replay import replay

    rows = {}
    for name, tip in [
        ("iteration", "35f8e41dc6cad3310d8fbe9a618c121a2b8d379c"),
        ("new_parameter", "2ff5c5a2df0ba40f4ec44cd91b9ffeef8ae67014"),
    ]:
        base = git(repo, "rev-parse", tip + "^").decode().strip()
        with TemporaryDirectory(prefix="medic-replay-") as tmp:
            root = Path(tmp)
            stage(repo, root, base, tip)
            plan = replay(root, {"preview": True}, trusted=True)["replay"]
            rows[name] = replay(root, {"token": plan["token"]}, trusted=True)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("--trusted", action="store_true", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", action="store_true")
    mode.add_argument("--more", action="store_true")
    args = parser.parse_args()
    run = more_control if args.more else replay_control if args.replay else control
    print(json.dumps(run(args.repo.resolve())))
