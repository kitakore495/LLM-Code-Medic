"""Validate test examples against surviving changes and minimize their coverage matrix."""

import argparse
import json
import keyword
import sys
from itertools import combinations
from pathlib import Path

from .challenge import batch, classify, current, mutate, review
from .edit import contract
from .verify import run_tests
from .workspace import digest


def minimum_cover(hits):
    """Fewest rows covering every detected column. Preserve input order on ties."""
    target = set().union(*hits)
    for size in range(len(hits) + 1):
        for subset in combinations(range(len(hits)), size):
            if set().union(*(hits[i] for i in subset)) == target:
                return list(subset)
    raise ValueError("没有可用的测试组合")


def render(files, checks, chosen):
    modules = {}
    tests = []
    for number, i in enumerate(chosen):
        target, args, expected = checks[i]
        module, fn = target.rsplit(".", 1)
        if any(keyword.iskeyword(part) for part in target.split(".")):
            raise ValueError("模块或函数名不可用")
        alias = modules.setdefault(module, f"subject_{len(modules)}")
        call = f"{alias}.{fn}({', '.join(map(repr, args))})"
        tests.extend(
            [
                "",
                "",
                f"def test_{fn}_example_{number}():",
                f"    actual = {call}",
                f"    expected = {expected!r}",
                "    assert _json(actual) == _json(expected)",
            ]
        )
    lines = [
        '"""Regression examples selected by Code Medic. Save at repository root."""',
        "import json",
        "from pathlib import Path",
        "",
    ]
    lines.extend(f"import {module} as {alias}" for module, alias in modules.items())
    lines.append("")
    for module, alias in modules.items():
        path = module.replace(".", "/") + ".py"
        if path not in files:
            path = "src/" + path
        lines.extend(
            [
                f"if Path({alias}.__file__).resolve() != Path(__file__).resolve().parent / {path!r}:",
                "    raise ImportError('Unexpected module path')",
            ]
        )
    lines.extend(
        [
            "",
            "",
            "def _json(value):",
            "    return json.dumps(value, sort_keys=True, allow_nan=False)",
        ]
    )
    return "\n".join(lines + tests) + "\n"


def clean(report):
    return (
        not report.get("error")
        and report.get("exit") == 0
        and "passed" in report["cases"].values()
        and set(report["cases"].values()) <= {"passed", "skipped"}
    )


def matrix(files, original, probes, checks, chosen, filename):
    code = render(files, checks, chosen)
    suite = files | {filename: code}
    base = run_tests(suite, timeout=8)
    names = [
        f"{filename[:-3]}::test_{checks[idx][0].split('.')[-1]}_example_{i}"
        for i, idx in enumerate(chosen)
    ]
    expected = original["cases"] | dict.fromkeys(names, "passed")
    if not clean(base) or base["cases"] != expected or set(names) & original["cases"].keys():
        raise ValueError(
            "新增用例未在当前实现上完整通过，或测试未被收集。请核对预期值与 pytest 配置"
        )
    hits = [set() for _ in chosen]
    for col, probe in enumerate(probes):
        result = run_tests(mutate(suite, probe), timeout=8)
        status, failed = classify(base, result)
        if status == "UNKNOWN" or not set(failed) <= set(names):
            raise ValueError("变体执行异常或已有测试结果不稳定，本次不生成测试")
        for i, name in enumerate(names):
            if name in failed:
                hits[i].add(col)
    return hits, code


def amplify(root, request, *, trusted=False):
    if not trusted or not isinstance(request, dict):
        raise ValueError("需要先确认可信代码和样例")
    scope = request["scope"]
    candidate, sites, token, _ = review(root, scope)
    if token != request.get("reviewed"):
        raise ValueError("检查后的工作区已改变，请重新检查")
    _, selected = batch(candidate, sites, token, scope)
    checks = request["checks"]
    if not checks:
        raise ValueError("需要提供至少一条已确认预期值的样例")
    contract(candidate, checks)
    key = digest(json.dumps(checks, sort_keys=True))[:12]
    filename = f"test_medic_{key}.py"
    if any(p.casefold() == filename for p in candidate):
        raise ValueError("同名测试文件已存在，请先查看已有用例")
    original = run_tests(candidate, timeout=8)
    if not clean(original):
        raise ValueError("原测试未通过，不能生成回归用例")
    baseline_id = digest(json.dumps(original["cases"], sort_keys=True))
    if scope.get("baselineId", baseline_id) != baseline_id:
        raise ValueError("检查后原测试用例或状态改变，请重新检查")
    probes = []
    for site in selected:
        result = run_tests(mutate(candidate, site), timeout=8)
        status, _ = classify(original, result)
        if status == "UNKNOWN":
            raise ValueError("复查变体时结果异常，无法判断")
        if status == "SURVIVED":
            probes.append(site)
    if not probes:
        raise ValueError("复查时未发现仍通过的变体")
    if request.get("survivors") != [[p["path"], p["line"], p["col"]] for p in probes]:
        raise ValueError("复查与上次检查不一致，请排查不稳定测试")
    hits, _ = matrix(candidate, original, probes, checks, list(range(len(checks))), filename)
    chosen = minimum_cover(hits)
    if not chosen:
        raise ValueError("这些样例没有识别任何漏检改动，请调整输入")
    replay, code = matrix(candidate, original, probes, checks, chosen, filename)
    if replay != [hits[i] for i in chosen]:
        raise ValueError("精简后复测结果不一致，可能存在测试顺序依赖")
    if current(root, scope) != request["reviewed"]:
        raise ValueError("验证期间工作区已改变，请重试")
    covered = set().union(*hits)
    return {
        "status": "AMPLIFIED",
        "filename": filename,
        "code": code,
        "matrix": [sorted(h) for h in hits],
        "selected": chosen,
        "covered": len(covered),
        "uncovered": [i for i in range(len(probes)) if i not in covered],
        "targets": [[p["path"], p["line"], p["col"]] for p in probes],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["amplify"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--trusted", action="store_true")
    parser.add_argument("--stdin", action="store_true", required=True)
    args = parser.parse_args()
    try:
        answer = amplify(args.root, json.load(sys.stdin), trusted=args.trusted)
    except ValueError as exc:
        answer = {"status": "UNVERIFIED", "reason": str(exc)}
    except (TypeError, KeyError, SyntaxError, OSError, RecursionError):
        answer = {"status": "ERROR", "reason": "输入或项目结构异常，已停止"}
    print(json.dumps(answer))
