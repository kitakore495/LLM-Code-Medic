"""Run a fixed staged pytest suite against HEAD and the staged implementation."""

import argparse
import json
import sys
from pathlib import Path

from .origins import attribute
from .staged import StageError, git, identity, read_files, stamp
from .verify import run_tests


def suite_path(name):
    p = Path(name)
    return (
        p.suffix != ".py"
        or any(x.lower() in {"test", "tests"} for x in p.parts[:-1])
        or p.name in {"conftest.py", "test.py"}
        or p.name.startswith("test_")
        or p.name.endswith("_test.py")
    )


def prepare(root):
    state = identity(root)
    head, index = state
    if not head.strip():
        raise StageError("没有上次提交，请先建立基准版本")
    tree = git(root, "ls-tree", "-r", "-z", head.decode().strip())
    entries = []
    for record in tree.split(b"\0")[:-1]:
        meta, name = record.split(b"\t", 1)
        mode, _, oid = meta.split()
        entries.append(mode + b" " + oid + b" 0\t" + name + b"\0")
    base = read_files(root, b"".join(entries))
    new = read_files(root, index)
    changed = sorted(k for k in base.keys() | new.keys() if base.get(k) != new.get(k))
    sources = [k for k in changed if not suite_path(k)]
    if not sources:
        raise StageError("没有已暂存的 Python 实现改动，无法比较")
    old = {k: v for k, v in base.items() if not suite_path(k)}
    old.update({k: v for k, v in new.items() if suite_path(k)})
    if len({p.casefold() for p in old}) != len(old):
        raise StageError("混合快照路径冲突，无法比较")
    if state != identity(root):
        raise StageError("暂存区或基准已变化，请重新预览")
    return (
        base,
        old,
        new,
        {
            "token": stamp(state),
            "base": head.decode().strip()[:10],
            "sources": sources,
            "suite": [k for k in changed if suite_path(k)],
        },
    )


ERRORS = {
    "no_tests": "没有收集到测试",
    "fixture_error": "测试准备或清理失败",
    "timeout": "运行超时",
    "collection_or_environment": "导入、收集或环境异常",
    "invalid_report": "测试报告不完整或用例重名",
}


def validate(report, label):
    if report.get("error"):
        raise StageError(label + " · " + ERRORS.get(report["error"], "执行异常"))
    cases = report.get("cases", {})
    if (
        not cases
        or set(cases.values()) - {"passed", "skipped", "failure"}
        or report.get("exit") != int("failure" in cases.values())
    ):
        raise StageError(label + " · 报告状态不一致")


def compare(before, after):
    validate(after, "暂存版")
    validate(before, "旧版")
    a, b = before["cases"], after["cases"]
    if set(a) != set(b):
        raise StageError("两版收集到的测试不同，无法逐项比较")
    if "failure" in b.values() or "passed" not in b.values():
        raise StageError("暂存版没有可用的通过基线")
    hits = []
    others = []
    skipped = 0
    for case in sorted(a):
        if "skipped" in (a[case], b[case]):
            skipped += 1
        elif a[case] == "failure":
            detail = before.get("details", {}).get(case, {})
            item = {
                "case": case,
                "kind": detail.get("kind") or "unknown",
                "type": detail.get("class") or "unknown",
                "site": detail.get("site") or "unknown",
            }
            (hits if item["kind"] == "assertion" else others).append(item)
    return {
        "status": "COMPARED",
        "assertions": hits,
        "others": others,
        "skipped": skipped,
        "both": len(a) - skipped - len(hits) - len(others),
    }


def add_drafts(old, new, batches):
    """Rebuild confirmed examples, never accept executable source from the client."""
    from .amplify import render
    from .edit import contract
    from .workspace import digest

    if not isinstance(batches, list) or len(batches) > 8:
        raise StageError("一次最多对照 8 批草稿")
    cases = set()
    reserved = {p.casefold() for p in old.keys() | new.keys()}
    for batch in batches:
        checks, chosen = batch["checks"], batch["selected"]
        contract(new, checks)
        if (
            not isinstance(chosen, list)
            or not chosen
            or any(type(i) is not int or not 0 <= i < len(checks) for i in chosen)
            or chosen != sorted(set(chosen))
        ):
            raise StageError("草稿样例编号无效")
        key = digest(json.dumps(checks, sort_keys=True))[:12]
        stem = f"test_medic_{key}"
        name = stem + ".py"
        if name in reserved:
            raise StageError("草稿文件名重复，请核对各批样例")
        reserved.add(name)
        old[name] = new[name] = render(new, checks, chosen)
        for number, i in enumerate(chosen):
            fn = checks[i][0].split(".")[-1]
            cases.add(f"{stem}::test_{fn}_example_{number}")
    return cases


def draft_outcomes(cases, before, after, report):
    assertions = {item["case"] for item in report["assertions"]}
    counts = {"assertions": 0, "others": 0, "both": 0, "skipped": 0}
    for case in cases:
        if after["cases"].get(case) != "passed":
            raise StageError("草稿未完整收集或未在暂存版通过")
        state = before["cases"][case]
        if case in assertions:
            counts["assertions"] += 1
        elif state == "failure":
            counts["others"] += 1
        elif state == "skipped":
            counts["skipped"] += 1
        else:
            counts["both"] += 1
    return counts


def replay(root, request, *, trusted=False):
    if not trusted or not isinstance(request, dict):
        raise StageError("请先确认可信仓库")
    if request.get("identity") is True:
        return {"status": "SNAPSHOT", "reviewed": stamp(identity(root))}
    base, old, new, info = prepare(root)
    if request.get("preview") is True:
        return {"status": "PREVIEW", "replay": info}
    if request.get("token") != info["token"]:
        raise StageError("预览已过期，请重新检查")
    drafts = add_drafts(old, new, request.get("drafts", []))
    results = {}
    for label, files in [("暂存版", new), ("旧版", old)] * 2:
        result = run_tests(files, timeout=20, evidence=True)
        if stamp(identity(root)) != info["token"]:
            raise StageError("运行期间基准或暂存内容改变，请重新检查")
        validate(result, label)
        if label == "暂存版" and (
            "failure" in result["cases"].values() or "passed" not in result["cases"].values()
        ):
            raise StageError("暂存版的测试未通过或全部跳过，请先检查测试")
        if label in results and any(
            result.get(k) != results[label].get(k) for k in ("cases", "details", "origins")
        ):
            raise StageError(label + " · 两次运行结果不稳定，无法确认")
        results[label] = result
    before, after = results["旧版"], results["暂存版"]
    report = compare(before, after)
    if drafts:
        report["draftOutcomes"] = draft_outcomes(drafts, before, after, report)
    if before.get("origins", {}) != after.get("origins", {}):
        raise StageError("两版测试来源不一致，请检查动态收集或导入路径")
    return attribute(
        report,
        {k: v for k, v in base.items() if suite_path(k)},
        {k: v for k, v in new.items() if suite_path(k)},
        before,
        after,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["replay"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--trusted", action="store_true", required=True)
    parser.add_argument("--stdin", action="store_true", required=True)
    args = parser.parse_args()
    try:
        answer = replay(args.root, json.load(sys.stdin), trusted=args.trusted)
    except StageError as exc:
        answer = {"status": "UNVERIFIED", "reason": str(exc)}
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        answer = {"status": "ERROR", "reason": "无法读取当前版本，请检查 Git、文件路径和编码"}
    print(json.dumps(answer))
