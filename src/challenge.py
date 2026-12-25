"""Probe saved regression tests with a few single-site changes in fresh copies."""

import argparse
import ast
import json
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

from .verify import run_tests, snapshot_id
from .workspace import SECRET, digest, editable, snapshot

FLIP = {">": ">=", ">=": ">", "<": "<=", "<=": "<"}
LIMIT = 4


def sites(text):
    """AST columns use UTF-8 byte offsets. Preserve line endings and all other bytes."""
    tree = ast.parse(text.lstrip("\ufeff"))
    lines = text.splitlines(True)
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            left, right = node.left, node.comparators[0]
            if left.end_lineno != right.lineno:
                continue
            line = right.lineno
            raw = lines[line - 1].removeprefix("\ufeff").encode()
            gap = raw[left.end_col_offset : right.col_offset]
            match = re.fullmatch(rb"\s*([<>]=?)\s*", gap)
            if not match:
                continue
            start = left.end_col_offset + match.start(1)
            old = match[1].decode()
            new = FLIP[old]
            hint = "补测两侧相等时的结果"
            if isinstance(left, ast.Name) and (
                isinstance(right, ast.Name)
                or (isinstance(right, ast.Constant) and type(right.value) in (int, float))
            ):
                hint = f"补测 {left.id} = {ast.unparse(right)} 时的结果"
        elif isinstance(node, (ast.If, ast.IfExp)) and isinstance(node.test, ast.Name):
            test = node.test
            line, start = test.lineno, test.col_offset
            raw = lines[line - 1].removeprefix("\ufeff").encode()
            old, new = raw[start : test.end_col_offset].decode(), "False"
            hint = f"补测 {old} 为真时的行为"
        else:
            continue
        yield line, start, old, new, hint


def plan(files, request):
    changes = request.get("changes", [])
    targets = {}
    if changes:
        if (
            not isinstance(changes, list)
            or len(changes) > 3
            or request.get("snapshot") != snapshot_id(files)
        ):
            raise ValueError("审查快照已过期或文件数不合法")
        for change in changes:
            if not isinstance(change, dict):
                raise TypeError("修改记录无效")
            p = change["path"]
            if not isinstance(p, str) or p not in files or not editable(p) or p in targets:
                raise ValueError("补丁文件不合法")
            text = change["text"]
            if (
                not isinstance(text, str)
                or len(text.encode()) > 512000
                or digest(text) != change["after"]
            ):
                raise ValueError("补丁内容不一致")
            matcher = SequenceMatcher(
                None, files[p].splitlines(), text.splitlines(), autojunk=False
            )
            targets[p] = (
                text,
                {
                    n + 1
                    for op, _, _, a, b in matcher.get_opcodes()
                    if op != "equal"
                    for n in range(a, b)
                },
            )
    else:
        p = request["path"]
        if (
            not isinstance(p, str)
            or p not in files
            or not editable(p)
            or digest(files[p]) != request["sha"]
        ):
            raise ValueError("请保存后选择项目内的 Python 源码")
        start, end = request["start"], request["end"]
        if (
            type(start) is not int
            or type(end) is not int
            or not 1 <= start <= end <= len(files[p].splitlines()) + 1
        ):
            raise ValueError("行号范围无效")
        targets[p] = (files[p], range(start, end + 1))
    candidate = files.copy()
    probes = []
    for path, (text, selected) in targets.items():
        if SECRET.search(text):
            raise ValueError("文件可能含凭证，已停止")
        candidate[path] = text
        for line, col, old, new, hint in sites(text):
            if line in selected:
                probes.append(
                    {"path": path, "line": line, "col": col, "old": old, "new": new, "hint": hint}
                )
    return candidate, sorted(probes, key=lambda s: (s["path"], s["line"], s["col"]))


def mutate(files, probe):
    path = probe["path"]
    lines = files[path].splitlines(True)
    i = probe["line"] - 1
    raw = lines[i].encode()
    start = probe["col"] + (3 if raw.startswith(b"\xef\xbb\xbf") else 0)
    end = start + len(probe["old"].encode())
    if raw[start:end] != probe["old"].encode():
        raise ValueError("条件位置不一致")
    lines[i] = (raw[:start] + probe["new"].encode() + raw[end:]).decode()
    return files | {path: "".join(lines)}


def classify(base, run):
    a, b = base["cases"], run["cases"]
    if (
        run.get("error")
        or a.keys() != b.keys()
        or any(not (v == b[k] or (v == "passed" and b[k] == "failure")) for k, v in a.items())
    ):
        return "UNKNOWN", []
    failed = [k for k in b if b[k] == "failure"]
    if run.get("exit") == 1 and failed:
        return "CAUGHT", failed
    if run.get("exit") == 0 and not failed:
        return "SURVIVED", []
    return "UNKNOWN", []


def challenge(root, request, *, trusted=False):
    if not trusted or not isinstance(request, dict):
        raise ValueError("仅在确认可信后运行")
    files = snapshot(root)
    candidate, probes = plan(files, request)
    if not probes:
        return {"status": "EMPTY", "reason": "所选行没有支持的比较或开关条件"}
    base = run_tests(candidate, timeout=15)
    if (
        base.get("error")
        or base.get("exit") != 0
        or "passed" not in base["cases"].values()
        or not set(base["cases"].values()) <= {"passed", "skipped"}
    ):
        return {"status": "UNVERIFIED", "reason": "当前版本的测试未正常通过，请先检查原测试"}
    rows = []
    for probe in probes[:LIMIT]:
        result = run_tests(mutate(candidate, probe), timeout=15)
        status, failed = classify(base, result)
        rows.append({**probe, "status": status, "failed": failed[:3], "error": result.get("error")})
    if snapshot_id(snapshot(root)) != snapshot_id(files):
        return {"status": "UNVERIFIED", "reason": "检查期间项目已改变，请重试"}
    return {
        "status": "CHECKED",
        "probes": rows,
        "total": len(probes),
        "passed": list(base["cases"].values()).count("passed"),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["challenge"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--trusted", action="store_true")
    parser.add_argument("--stdin", action="store_true", required=True)
    args = parser.parse_args()
    try:
        answer = challenge(args.root, json.load(sys.stdin), trusted=args.trusted)
    except (ValueError, TypeError, KeyError, SyntaxError, OSError, RecursionError):
        answer = {
            "status": "ERROR",
            "reason": "无法生成检查，请确认文件已保存、语法正确且项目未改变",
        }
    print(json.dumps(answer))
