"""Only for trusted projects. Temp directories are not security sandboxes."""

import json
import os
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from time import monotonic
from xml.etree import ElementTree


def snapshot_id(files):
    return sha256(repr(sorted(files.items())).encode()).hexdigest()


def run_tests(files, timeout=30, *, test_file=None, evidence=False, distances=None):
    with tempfile.TemporaryDirectory(prefix="medic-") as tmp:
        base = Path(tmp)
        root = base / "repo"
        root.mkdir()
        for name, code in files.items():
            path = (root / name).resolve()
            if not path.is_relative_to(root):
                raise ValueError("非法路径")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(code.encode())
        report = base / "report.xml"
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "LANG", "COMSPEC", "PATHEXT"}
        }
        env.update(
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONUTF8="1",
            PYTHONPATH=str(root / "src"),
            HOME=tmp,
            USERPROFILE=tmp,
        )
        runner = ["-m", "pytest"]
        if evidence:
            runner = ["-c", Path(__file__).with_name("_replay_worker.py").read_text("utf8")]
        start = monotonic()
        with (base / "trace").open("w+b") as log:
            try:
                proc = subprocess.run(
                    [
                        sys.executable,
                        *runner,
                        "-q",
                        "--tb=short",
                        "--junitxml",
                        str(report),
                        *([test_file] if test_file else []),
                    ],
                    check=False,
                    cwd=root,
                    env=env,
                    timeout=timeout,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
            except subprocess.TimeoutExpired:
                return {"error": "timeout", "cases": {}}
            log.seek(0)
            trace = log.read(6000).decode("utf8", "replace").replace(str(base), "<tmp>")
        result = {
            "cases": {},
            "exit": proc.returncode,
            "seconds": round(monotonic() - start, 3),
            "trace": trace,
        }
        if proc.returncode not in (0, 1):
            result["error"] = "no_tests" if proc.returncode == 5 else "collection_or_environment"
            return result
        try:
            for case in ElementTree.parse(report).iter("testcase"):
                key = case.get("classname", "") + "::" + case.get("name", "")
                if key in result["cases"]:
                    raise ValueError
                status = next(
                    (s for s in ("error", "failure", "skipped") if case.find(s) is not None),
                    "passed",
                )
                result["cases"][key] = status
                if distances is not None and status == "failure":
                    from .assertion_progress import measure

                    observation = measure(files, case.find("failure"))
                    if observation:
                        distances[key] = observation
                if evidence:
                    props = {
                        p.get("name"): p.get("value") for p in case.findall("properties/property")
                    }
                    if "medic.origin" in props:
                        origin = json.loads(props["medic.origin"] or "null")
                        if (
                            isinstance(origin, dict)
                            and isinstance(origin.get("path"), str)
                            and isinstance(origin.get("name"), str)
                            and type(origin.get("line")) is int
                        ):
                            result.setdefault("origins", {})[key] = origin
                    if status == "failure":
                        result.setdefault("details", {})[key] = {
                            field: props.get("medic." + field)
                            for field in ("kind", "class", "site")
                        }
                if status == "error":
                    result["error"] = "fixture_error"
        except (OSError, ElementTree.ParseError, ValueError):
            result["error"] = "invalid_report"
        if not result["cases"]:
            result["error"] = "no_tests"
        result["snapshot"] = snapshot_id(files)
        return result


def verdict(before, after):
    a, b = before["cases"], after["cases"]
    if (
        before.get("error")
        or after.get("error")
        or "failure" not in a.values()
        or before.get("exit") != 1
    ):
        return "UNVERIFIED"
    if set(a) != set(b) or after["exit"] != 0:
        return "REJECTED"
    if any(b[k] != "passed" and not (a[k] == b[k] == "skipped") for k in a):
        return "REJECTED"
    return "VERIFIED"


def transitions(before, after):
    """Classify against the original baseline, never against a failed patch."""
    a, b = before["cases"], after["cases"]
    groups = {
        "fixed": [],
        "remaining": [],
        "regressions": [],
        "new_skips": [],
        "missing": sorted(a.keys() - b.keys()),
        "added": sorted(b.keys() - a.keys()),
    }
    for k in sorted(a.keys() & b.keys()):
        if b[k] == "skipped" and a[k] != "skipped":
            groups["new_skips"].append(k)
        elif b[k] in ("error", "failure"):
            groups["remaining" if a[k] == "failure" else "regressions"].append(k)
        elif a[k] == "failure" and b[k] == "passed":
            groups["fixed"].append(k)
    return groups


def consistent(first, second):
    return (
        not first.get("error")
        and not second.get("error")
        and first.get("exit") == second.get("exit")
        and first["cases"] == second["cases"]
    )


def retry_feedback(delta, edits, after):
    """Only previously supplied edit snippets. Unified diffs can expose unseen context."""
    return {
        "instruction": "Start over from the ORIGINAL files. Return the complete replacement edit list, retaining fixes and resolving remaining failures and regressions. Never modify or skip tests.",
        "cases": {k: [v[:180] for v in values[:8]] for k, values in delta.items() if values},
        "previous_edits": [{k: v[:400] for k, v in edit.items()} for edit in edits[:4]],
        "result": after.get("trace", "")[:1600],
    }
