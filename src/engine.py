import re
from difflib import unified_diff
from pathlib import Path
from uuid import uuid4

from .models import DEFAULTS, generate
from .retrieval import context, rank
from .verify import run_tests, verdict
from .workspace import SECRET, apply_edits, digest, snapshot


def locate(files, error, variant, focus):
    rows = rank(files, error, variant, focus)
    blocks = context(files, rows, error)
    evidence = [{k: v for k, v in b.items() if k != "text"} for b in blocks]
    return {
        "ranking": rows[:5],
        "evidence": evidence,
        "code_chars": sum(len(b["text"]) for b in blocks),
    }, blocks


def diagnose(root: Path, error: str, variant="graph", focus=""):
    if not error.strip() and not focus:
        raise ValueError("请提供错误信息或焦点文件")
    info, _ = locate(snapshot(root), error, variant, focus)
    return {"status": "LOCATED", "variant": variant, **info}


def changes(files, candidate):
    out = []
    for p, old in files.items():
        new = candidate[p]
        if old == new:
            continue
        lines = list(unified_diff(old.splitlines(True), new.splitlines(True), "a/" + p, "b/" + p))
        warnings = []
        if re.search(r"(?m)^\+.*(?:except\b|return (?:None|0|False)\b|#\s*type:)", "".join(lines)):
            warnings.append("请检查新增异常处理或默认值")
        out.append(
            {
                "path": p,
                "before": digest(old),
                "after": digest(new),
                "text": new,
                "diff": "".join(lines),
                "warnings": warnings,
                "count": sum(l.startswith(("+", "-")) for l in lines[2:]),
            }
        )
    if sum(c["count"] for c in out) > 120:
        raise ValueError("累计增删超过 120 行")
    return out


def repair(
    root,
    error="",
    *,
    trusted=False,
    provider=None,
    replay=None,
    variant="graph",
    focus="",
    attempts=1,
):
    if not trusted:
        raise ValueError("需要明确确认可信项目")
    if (provider is None) == (replay is None) or (
        provider is not None and provider not in DEFAULTS
    ):
        raise ValueError("请指定一个供应商或离线响应")
    files = snapshot(root)
    before = run_tests(files)
    result = {
        "run_id": uuid4().hex,
        "variant": variant,
        "mode": provider or "replay",
        "status": "UNVERIFIED",
        "baseline": before,
        "attempts": [],
        "changes": [],
    }
    if before.get("error") or before["exit"] != 1 or "failure" not in before["cases"].values():
        result["reason"] = before.get("error", "没有复现失败断言")
        return result
    failure = error[:1500] + "\n" + before["trace"]
    info, blocks = locate(files, failure, variant, focus)
    result.update(info)
    allowed = {b["path"] for b in blocks if b["editable"]}
    if not allowed:
        return {**result, "status": "NEEDS_INPUT", "reason": "没有找到可编辑证据"}
    payload = {"failure": failure[:6000], "files": blocks}
    for i in range(1 if replay is not None else min(2, max(1, attempts))):
        if replay is None:
            if SECRET.search(payload["failure"]) or SECRET.search(str(payload.get("feedback", ""))):
                raise ValueError("报错中可能有密钥，已阻止发送")
            answer, usage = generate(provider, payload)
        else:
            answer, usage = replay, {"provider": "replay"}
        result["attempts"].append(usage)
        if not isinstance(answer, dict) or not answer.get("edits"):
            return {**result, "status": "NEEDS_INPUT", "reason": "缺少可用修复依据", "changes": []}
        try:
            candidate = apply_edits(files, allowed, answer["edits"])
            for edit in answer["edits"]:
                if not any(
                    block["path"] == edit["path"]
                    and edit["old"].replace("\r\n", "\n") in block["text"].replace("\r\n", "\n")
                    for block in blocks
                ):
                    raise ValueError("补丁超出已提供的上下文片段")
            change = changes(files, candidate)
        except ValueError as exc:
            return {**result, "status": "REJECTED", "reason": str(exc), "changes": []}
        if change == result["changes"]:
            break
        after = run_tests(candidate)
        usage["check"] = after
        result.update(status=verdict(before, after), changes=change)
        if result["status"] != "REJECTED":
            break
        payload["feedback"] = {
            "failed_patch": [c["diff"][:1200] for c in change],
            "result": after["trace"][:2000],
        }
    return result
