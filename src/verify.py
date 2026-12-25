"""Only for trusted projects. Temp directories are not security sandboxes."""

import os
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from time import monotonic
from xml.etree import ElementTree


def run_tests(files, timeout=30):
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
        start = monotonic()
        with (base / "trace").open("w+b") as log:
            try:
                proc = subprocess.run(
                    [sys.executable, "-m", "pytest", "-q", "--tb=short", "--junitxml", str(report)],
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
                if status == "error":
                    result["error"] = "fixture_error"
        except (OSError, ElementTree.ParseError, ValueError):
            result["error"] = "invalid_report"
        if not result["cases"]:
            result["error"] = "no_tests"
        result["snapshot"] = sha256(repr(sorted(files.items())).encode()).hexdigest()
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
