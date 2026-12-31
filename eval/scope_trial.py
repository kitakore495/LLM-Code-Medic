"""Audit reference edit scope without sending prompts or disclosing upstream code."""

import argparse
import ast
import json
from difflib import SequenceMatcher
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv

from src.engine import checked_candidate, locate
from src.verify import run_tests
from src.workspace import EditError

from .audit import Replay, verify_reference
from .transfer_cases import CASES
from .upstream_cases import expected, qualify
from .upstream_trial import CAP, evaluate

# First line of each selected old-side diff hunk in the pinned release.
TARGETS = {
    "fraction": ("fractional", 364),
    "metric": ("metric", 551),
    "intword": ("intword", 258),
    "replace": ("replace", 673),
    "build": ("bump_build", 364),
    "legacy": ("next_version", 506),
}
BUDGETS = (1500, 3000, CAP)


def function_lines(text, name):
    nodes = [
        x for x in ast.walk(ast.parse(text)) if isinstance(x, ast.FunctionDef) and x.name == name
    ]
    if len(nodes) != 1:
        raise ValueError("Ambiguous target")
    node = nodes[0]
    return node.lineno, text.splitlines(keepends=True)[node.lineno - 1 : node.end_lineno]


def unique_span(text, lines, i, j):
    """Minimize added lines, then characters, preferring right context on ties."""
    for width in range(len(lines) - (j - i) + 1):
        choices = []
        for left in range(max(0, width - (len(lines) - j)), min(i, width) + 1):
            a, b = i - left, j + width - left
            snippet = "".join(lines[a:b])
            if snippet and text.find(snippet) >= 0 and text.find(snippet) == text.rfind(snippet):
                choices.append((len(snippet), left, a, b))
        if choices:
            return min(choices)[2:]
    raise ValueError("No unique reference within function")


def references(case, directory, files):
    name, line = TARGETS[case.name]
    path = "humanize/number.py" if case.module == "humanize" else "semver/version.py"
    start, old = function_lines(files[path], name)
    _, new = function_lines(case.files(directory, 1)[path], name)
    ops = SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
    [(i, j, k, l)] = [
        (a, b, c, d) for tag, a, b, c, d in ops if tag == "replace" and start + a == line
    ]
    replacement = new[k:l]
    if case.name == "legacy":
        # Isolate the legacy-counter branch. The entire new method requires new class helpers.
        begin = next(n for n, s in enumerate(replacement) if "# Handle old-style" in s)
        end = next(
            n
            for n, s in enumerate(replacement)
            if n > begin and s.startswith("                if not (")
        )
        replacement = old[i : i + 1] + replacement[begin:end] + old[i + 1 : j]

    def answer(before, after):
        return {"edits": [{"path": path, "old": "".join(before), "new": "".join(after)}]}

    a, b = unique_span(files[path], old, i, j)
    compact = answer(old[a:b], old[a:i] + replacement + old[j:b])
    whole = answer(old, old[:i] + replacement + old[j:])
    full = [{"path": path, "text": files[path], "editable": True}]
    if checked_candidate(files, full, compact)[0] != checked_candidate(files, full, whole)[0]:
        raise ValueError("Reference encodings differ")
    verify_reference(files, compact, case.tests(case.hidden), expected(case))
    return compact, whole, (start + i, start + j - 1)


def assess(files, blocks, answer):
    edit = answer["edits"][0]
    path, snippet = edit["path"], edit["old"]
    first = files[path][: files[path].index(snippet)].count("\n") + 1
    needed = set(range(first, first + len(snippet.splitlines())))
    seen = {
        n
        for b in blocks
        if b["path"] == path and b["editable"]
        for n in range(b["start"], b["end"] + 1)
    }
    reason = None
    try:
        checked_candidate(files, blocks, answer)
    except EditError as exc:
        if exc.code not in ("file_scope", "line_scope"):
            raise
        reason = exc.code
    return {
        "covered": len(needed & seen),
        "required": len(needed),
        "fit": reason is None,
        "reason": reason,
    }


def capture(case, directory, files):
    class Capture(Replay):
        def __call__(self, provider, payload):
            self.failure = payload["failure"]
            self.answer, usage = super().__call__(provider, payload)
            return self.answer, usage

    cache = Capture(directory)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, text in files.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text.encode())
        row = evaluate(case, files, root, "single", "deepseek", cache, agent_single=True)
    if len(cache.scopes) != 1 or row["status"] not in ("VERIFIED", "REJECTED") or row.get("error"):
        raise ValueError(f"{case.name}: unavailable replay")
    return cache, row


def touched(files, edits, path, interval):
    for edit in edits:
        if edit["path"] != path:
            continue
        old = edit["old"].replace("\r\n", "\n")
        text = files[path].replace("\r\n", "\n")
        pos = text.index(old)
        first = text[:pos].count("\n") + 1
        if first <= interval[1] and first + len(old.splitlines()) - 1 >= interval[0]:
            return True
    return False


def changed_lines(files, edits, path, interval):
    """Compare actual line deltas, excluding unchanged anchor lines and pure insertions."""
    old = files[path].splitlines()
    blocks = [{"path": p, "editable": True, "text": text} for p, text in files.items()]
    candidate, _ = checked_candidate(files, blocks, {"edits": edits})
    new = candidate[path].splitlines()
    return any(
        tag in ("delete", "replace") and i < interval[1] and j >= interval[0]
        for tag, i, j, _, _ in SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
    )


def inspect_case(case, directory, static=False):
    files = qualify(case, directory)
    if static:
        baseline = run_tests(files)
        if baseline.get("error") or baseline["exit"] != 1:
            raise ValueError("Missing baseline")
        failure = (case.query[:1500] + "\n" + baseline["trace"])[:6000]
    else:
        cache, row = capture(case, directory, files)
        failure = cache.failure
    compact, whole, interval = references(case, directory, files)

    def measure(blocks):
        return {
            "compact": assess(files, blocks, compact),
            "whole": assess(files, blocks, whole),
            "chars": sum(len(b["text"]) for b in blocks),
        }

    sweep = {}
    for cap in BUDGETS:
        for arm in ("base", "exact", "entry", "full"):
            _, blocks = locate(
                files,
                failure,
                "symptom",
                "",
                cap,
                exact=arm != "base",
                graph_hops=2 if arm == "full" else 0,
                strategy="full" if arm in ("entry", "full") else None,
            )
            if sum(len(b["text"]) for b in blocks) > cap:
                raise ValueError("Scope exceeds budget")
            if not static and arm == "full" and cap == CAP and blocks != cache.scopes[0]:
                raise ValueError("Reconstructed scope differs from reviewed request")
            sweep[f"{arm}-{cap}"] = measure(blocks)
    if static:
        return sweep
    observed = measure(cache.scopes[0])
    overlap = (
        touched(files, cache.answer["edits"], compact["edits"][0]["path"], interval)
        if row["tested"]
        else None
    )
    return {
        "overlap": overlap,
        "changed": changed_lines(
            files, cache.answer["edits"], compact["edits"][0]["path"], interval
        )
        if row["tested"]
        else None,
        "status": row["status"],
        "accepted": row["accepted"],
        "rejection": row["rejection"],
        "tested": row["tested"],
        "observed": observed,
        "sweep": sweep,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--trusted", action="store_true", required=True)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--static", action="store_true")
    args = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    rows = {case.name: inspect_case(case, args.directory, args.static) for case in CASES}
    print(json.dumps(rows, indent=2))
    if args.check:
        saved = json.loads(Path(__file__).with_name("scope_v104.json").read_text("utf8"))
        expected_rows = {k: v["sweep"] for k, v in saved.items()} if args.static else saved
        if rows != expected_rows:
            raise SystemExit("Replay differs")


if __name__ == "__main__":
    main()
