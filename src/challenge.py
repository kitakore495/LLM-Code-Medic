"""Probe saved regression tests with a few single-site changes in fresh copies."""

import argparse
import ast
import json
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

from .staged import StageError, identity, staged, stamp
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
    return collect(files, targets)


def collect(files, targets):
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


def seed(files, probe):
    """Suggest only a call, never infer the required answer from the implementation."""
    p = probe["path"]
    module = p.removeprefix("src/")[:-3].replace("/", ".")
    if not re.fullmatch(r"[A-Za-z]\w*(?:\.[A-Za-z]\w*)*", module):
        return None
    tree = ast.parse(files[p].lstrip("\ufeff"))
    fits = [
        f
        for f in tree.body
        if isinstance(f, ast.FunctionDef)
        and f.lineno <= probe["line"] <= f.end_lineno
        and not f.name.startswith("_")
    ]
    if len(fits) != 1:
        return None
    fn = fits[0]
    if fn.decorator_list or any(
        isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
        and n is not fn
        for n in ast.walk(fn)
    ):
        return None
    params = [a.arg for a in fn.args.posonlyargs + fn.args.args]
    if not params or any(v is None for v in fn.args.kw_defaults):
        return None
    if probe["old"] in FLIP:
        options = [
            node
            for node in ast.walk(fn)
            if isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and isinstance(node.left, ast.Name)
            and node.left.end_lineno == probe["line"]
            and node.left.end_col_offset <= probe["col"] < node.comparators[0].col_offset
            and isinstance(node.comparators[0], ast.Constant)
            and type(node.comparators[0].value) is int
        ]
        if len(options) != 1:
            return None
        param, value = options[0].left.id, options[0].comparators[0].value
        if abs(value) > 2**53 - 1:
            return None
    else:
        param, value = probe["old"], True
    if param not in params:
        return None
    index = params.index(param)
    required = len(params) - len(fn.args.defaults)
    if required > index + 1:
        return None
    prefix = []
    if index:
        # Reuse a literal positional prefix only from tests explicitly importing this function.
        for path, text in sorted(files.items()):
            if (
                not path.split("/")[-1].startswith("test_")
                or not path.endswith(".py")
                or SECRET.search(text)
            ):
                continue
            try:
                tests = ast.parse(text.lstrip("\ufeff"))
            except (SyntaxError, RecursionError):
                continue
            if not any(
                isinstance(n, ast.ImportFrom)
                and n.level == 0
                and n.module == module
                and any(a.name == fn.name and not a.asname for a in n.names)
                for n in tests.body
            ):
                continue
            for call in ast.walk(tests):
                if (
                    isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Name)
                    and call.func.id == fn.name
                    and len(call.args) >= index
                ):
                    args = call.args[:index]
                    if all(
                        isinstance(a, ast.Constant)
                        and type(a.value) in (int, bool)
                        and abs(a.value) <= 2**53 - 1
                        for a in args
                    ):
                        prefix = [a.value for a in args]
                        break
            if prefix:
                break
        if not prefix:
            return None
    return [module + "." + fn.name, [*prefix, value]]


def review(root, request):
    if not request.get("staged"):
        files = snapshot(root)
        candidate, probes = plan(files, request)
        return candidate, probes, snapshot_id(files), None
    files, targets, info = staged(root)
    token = info["token"]
    if not request.get("preview") and token != request.get("token"):
        raise StageError("暂存区或 HEAD 已变化，请重新预览")
    candidate, probes = collect(files, {p: (files[p], lines) for p, lines in targets.items()})
    found = {probe["path"] for probe in probes}
    info["notes"].extend(f"{p} · 改动行无支持的条件" for p in targets if p not in found)
    info["locations"] = [f"{r['path']}:{r['line']}" for r in probes]
    return candidate, probes, token, info


def current(root, request):
    if request.get("staged"):
        return stamp(identity(root))
    return snapshot_id(snapshot(root))


def batch(candidate, probes, token, request):
    # Lock both the source and the ordered list of sites across separate subprocesses.
    key = digest(json.dumps([token, snapshot_id(candidate), probes], sort_keys=True))
    offset = request.get("offset", 0)
    if type(offset) is not int or offset < 0 or offset % LIMIT or offset >= max(len(probes), 1):
        raise ValueError("检查批次无效")
    if (offset or "planId" in request) and key != request.get("planId"):
        raise StageError("代码或检查位置已变化，请重新预览")
    return key, probes[offset : offset + LIMIT]


def challenge(root, request, *, trusted=False):
    if not trusted or not isinstance(request, dict):
        raise ValueError("仅在确认可信后运行")
    candidate, probes, token, info = review(root, request)
    key, selected = batch(candidate, probes, token, request)
    if request.get("preview"):
        return {
            "status": "PREVIEW",
            "stage": info,
            "total": len(probes),
            "planId": key,
            "batchSize": LIMIT,
        }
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
    baseline_id = digest(json.dumps(base["cases"], sort_keys=True))
    if request.get("baselineId", baseline_id) != baseline_id:
        raise StageError("各批测试用例或状态发生变化，请检查测试稳定性")
    rows = []
    for probe in selected:
        result = run_tests(mutate(candidate, probe), timeout=15)
        status, failed = classify(base, result)
        rows.append(
            {
                **probe,
                "status": status,
                "failed": failed[:3],
                "error": result.get("error"),
                "seed": seed(candidate, probe) if status == "SURVIVED" else None,
            }
        )
    if current(root, request) != token:
        return {"status": "UNVERIFIED", "reason": "检查期间项目已改变，请重试"}
    return {
        "status": "CHECKED",
        "planId": key,
        "offset": request.get("offset", 0),
        "baselineId": baseline_id,
        "reviewed": token,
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
    except SyntaxError:
        answer = {"status": "ERROR", "reason": "无法解析选中的 Python 源码，请检查对应版本的语法"}
    except StageError as exc:
        answer = {"status": "UNVERIFIED", "reason": str(exc)}
    except (ValueError, TypeError, KeyError, OSError, RecursionError):
        answer = {
            "status": "ERROR",
            "reason": "无法生成检查，请确认文件已保存、语法正确且项目未改变",
        }
    print(json.dumps(answer))
