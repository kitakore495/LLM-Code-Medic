import ast
import re
from collections import Counter
from difflib import unified_diff
from pathlib import Path
from uuid import uuid4

from .agent import additional_ranges, decide, ranges, references_candidate, unchanged_answer
from .assertion_progress import compare as compare_assertions
from .budget import actual_total, estimate, meter, reconcile
from .fusion import fuse
from .index import DEFAULT_BUDGET, MAX_BUDGET, RepositoryIndex
from .models import DEFAULTS, InvalidAnswer, generate
from .packing import covers, pack
from .pricing import cost_summary, preview
from .retrieval import context, rank
from .verify import consistent, retry_feedback, run_tests, transitions, verdict
from .workspace import SECRET, EditError, apply_edits, digest, snapshot

_index = RepositoryIndex()


def locate(
    files,
    error,
    variant,
    focus,
    budget=DEFAULT_BUDGET,
    *,
    include_imports=False,
    exact=False,
    graph_hops=0,
    strategy=None,
    hints=(),
):
    if not 1 <= budget <= MAX_BUDGET:
        raise ValueError("字符预算超出范围")
    stats = {}
    if variant in ("focused", "symptom"):
        rows, blocks, stats = _index.retrieve(
            files,
            error,
            focus,
            budget,
            description=variant == "symptom",
            include_imports=include_imports,
            exact=exact,
            graph_hops=graph_hops,
            strategy=strategy,
            hints=hints,
        )
    else:
        rows = rank(files, error, variant, focus)
        blocks = context(files, rows, error, budget)
    evidence = [{k: v for k, v in b.items() if k != "text"} for b in blocks]
    return {
        "ranking": [r for r in rows if r["score"] > 0 or r.get("symbols")][:8],
        "budget": budget,
        "index": stats,
        "evidence": evidence,
        "code_chars": sum(len(b["text"]) for b in blocks),
    }, blocks


def retrieval_streams(files, description, trace, focus, cap):
    """Same workspace and character ceiling for each local view."""
    streams = {}
    for name, text, hops in (
        ("joint", description + "\n" + trace, 2),
        ("description", description, 0),
        ("trace", trace, 2),
    ):
        if name != "joint" and not text.strip():
            continue
        streams[name] = locate(
            files, text, "symptom", focus, cap, exact=True, graph_hops=hops, strategy="full"
        )
    return streams


def diagnose(root: Path, error: str, variant="focused", focus="", budget=DEFAULT_BUDGET):
    if not error.strip() and not focus:
        raise ValueError("请提供错误信息或焦点文件")
    info, _ = locate(snapshot(root), error, variant, focus, budget)
    if variant == "symptom" and not any(
        r["lexical"] or r["frame"] or r["definition"] for r in info["ranking"]
    ):
        return {
            "status": "NEEDS_INPUT",
            "variant": variant,
            "reason": "没有匹配到描述。请补充源码中的关键词、报错原文或文件行号。",
            **info,
            "ranking": [],
            "evidence": [],
            "code_chars": 0,
        }
    return {"status": "LOCATED", "variant": variant, **info}


def lost_comparison_cases(old, new):
    """Flag lost order relations on matching operands. Advisory only."""
    relations = {
        ast.Lt: {-1},
        ast.LtE: {-1, 0},
        ast.Eq: {0},
        ast.Gt: {1},
        ast.GtE: {0, 1},
        ast.NotEq: {-1, 1},
    }

    def comparisons(code):
        found = {}
        for node in ast.walk(ast.parse(code.lstrip("\ufeff"))):
            if not isinstance(node, ast.Compare) or len(node.ops) != 1:
                continue
            op = type(node.ops[0])
            if op not in relations:
                continue
            key = (ast.dump(node.left), ast.dump(node.comparators[0]))
            found.setdefault(key, []).append((relations[op], node.lineno))
        return found

    try:
        a, b = comparisons(old), comparisons(new)
    except SyntaxError:
        return []
    alerts = []
    for key in a.keys() & b.keys():
        if len(a[key]) != 1 or len(b[key]) != 1:
            continue
        removed = a[key][0][0] - b[key][0][0]
        if removed:
            labels = {-1: "小于", 0: "等于", 1: "大于"}
            lost = "、".join(labels[k] for k in sorted(removed))
            alerts.append(f"第 {b[key][0][1]} 行比较条件变化，请核对原先满足「{lost}」的输入")
    return sorted(alerts)


def unreachable_after_return(old, new):
    """Only direct siblings in one suite. A conditional return does not end its parent."""

    def sites(code):
        root = ast.parse(code.lstrip("\ufeff"))
        stack = [(root, ())]
        while stack:
            node, scope = stack.pop()
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                scope = (*scope, node.name)
            stack.extend((child, scope) for child in ast.iter_child_nodes(node))
            for field in ("body", "orelse", "finalbody"):
                suite = getattr(node, field, None)
                if not isinstance(suite, list):
                    continue
                for i, stmt in enumerate(suite[:-1]):
                    if isinstance(stmt, ast.Return):
                        following = suite[i + 1]
                        yield (scope, ast.dump(following)), stmt.lineno, following.lineno
                        break

    alerts = []
    try:
        existing = Counter(key for key, _, _ in sites(old))
        for key, line, dead in sites(new):
            if existing[key]:
                existing[key] -= 1
            else:
                alerts.append(f"第 {line} 行 return 后的第 {dead} 行不可达，请核对是否绕过原逻辑")
    except (SyntaxError, RecursionError):
        return []
    return sorted(alerts)


def changes(files, candidate):
    out = []
    for p, old in files.items():
        new = candidate[p]
        if old == new:
            continue
        lines = list(unified_diff(old.splitlines(True), new.splitlines(True), "a/" + p, "b/" + p))
        warnings = lost_comparison_cases(old, new) + unreachable_after_return(old, new)
        # A comparison edit can leave both return values unchanged. Compare
        # conditional return prefixes within each diff hunk before warning.
        hunks = re.split(r"(?m)^@@ .*?@@.*$", "".join(lines[2:]))
        for hunk in hunks:
            removed = [line[1:].strip() for line in hunk.splitlines() if line.startswith("-")]
            added = [line[1:].strip() for line in hunk.splitlines() if line.startswith("+")]
            suspicious = False
            for line in added:
                if re.search(r"\bexcept\b|#\s*type:", line):
                    suspicious = True
                elif re.search(r"\breturn (?:None|0|False)\b", line):
                    prefix, cond, rest = line.partition(" if ")
                    tail = rest.partition(" else ")[2]
                    if not (
                        cond
                        and tail
                        and any(
                            old_line.startswith(prefix + " if ")
                            and old_line.partition(" else ")[2] == tail
                            for old_line in removed
                        )
                    ):
                        suspicious = True
            if suspicious:
                warnings.append("请检查新增异常处理或默认值")
                break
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


def checked_candidate(files, blocks, answer):
    """The exact same edit policy for production and benchmark candidates."""
    allowed = {b["path"] for b in blocks if b["editable"]}
    candidate = apply_edits(files, allowed, answer["edits"])
    for edit in answer["edits"]:
        if not covers(blocks, edit):
            raise EditError("line_scope", "补丁超出已提供的上下文片段")
    change = changes(files, candidate)
    return candidate, change


def normalize_revert(files, blocks, first, previous, edits):
    """Prove cancellation by two independent applications. Never execute the scratch result."""
    if len(first) != 1 or not isinstance(edits, list) or not 2 <= len(edits) <= 12:
        return None
    seed = first[0]
    path = seed["path"]
    if path not in previous or not covers([b for b in blocks if b["editable"]], seed):
        return None
    inverse = {"path": path, "old": seed["new"], "new": seed["old"]}
    if edits.count(inverse) != 1 or not references_candidate(files, previous, [inverse]):
        return None
    reduced = {"edits": [e for e in edits if e != inverse]}
    try:
        candidate, change = checked_candidate(files, blocks, reduced)
        allowed = {b["path"] for b in blocks if b["editable"]}
        scratch = apply_edits({**files, **previous}, allowed, edits)
    except ValueError:
        return None
    if scratch != candidate:
        return None
    return reduced, candidate, change


def complementary(first, second):
    """Both patches were checked against one immutable baseline."""
    if set(first["edited"]) & set(second["edited"]):
        return False
    a, b = first["delta"], second["delta"]
    if any(d[k] for d in (a, b) for k in ("regressions", "new_skips", "missing", "added")):
        return False
    return bool(
        a["remaining"]
        and b["remaining"]
        and set(a["remaining"]) <= set(b["fixed"])
        and set(b["remaining"]) <= set(a["fixed"])
    )


def repair(
    root,
    error="",
    *,
    trusted=False,
    provider=None,
    replay=None,
    variant="focused",
    budget=DEFAULT_BUDGET,
    focus="",
    attempts=1,
    repeat=False,
    combine=False,
    progress=None,
    approve=None,
    token_budget=0,
    fit_context=False,
    reserve_retry=False,
    usage_history=None,
    agent=False,
    correct_noop=False,
    normalize_undo=False,
    retry_progress=False,
    fusion=False,
    generator=None,
    policy=None,
):
    if not 1 <= budget <= MAX_BUDGET:
        raise ValueError("字符预算超出范围")
    if type(token_budget) is not int or token_budget < 0:
        raise ValueError("Token 预算必须是非负整数")
    if not trusted:
        raise ValueError("需要明确确认可信项目")
    if (provider is None) == (replay is None) or (
        provider is not None and provider not in DEFAULTS
    ):
        raise ValueError("请指定一个供应商或离线响应")

    def emit(stage, number=0):
        if progress:
            progress({"stage": stage, "round": number})

    if fusion and not agent:
        raise ValueError("融合检索需要 Agent")
    if retry_progress and not agent:
        raise ValueError("断言距离仅适用于 Agent")
    if normalize_undo and not agent:
        raise ValueError("撤销归一化仅适用于 Agent")
    if correct_noop and not agent:
        raise ValueError("纠正无变化编辑仅适用于 Agent")
    if agent and (combine or variant != "focused"):
        raise ValueError("Agent 使用独立的检索策略，不支持组合或其他 variant")
    limit = min(2, max(1, attempts))
    if replay is not None:
        answers = replay if isinstance(replay, list) else [replay]
        if not 1 <= len(answers) <= 2:
            raise ValueError("回放需要一到两个候选")
        limit = min(limit, len(answers))
    emit("baseline")
    files = snapshot(root)
    initial_distances = {}
    before = run_tests(files, distances=initial_distances) if retry_progress else run_tests(files)
    result = {
        "run_id": uuid4().hex,
        "variant": variant,
        "mode": provider or "replay",
        "repeat": repeat,
        "limit": limit,
        "status": "UNVERIFIED",
        "baseline": before,
        "attempts": [],
        "changes": [],
    }
    if agent:
        result.update(variant="agent", decisions=[])
    if before.get("error") or before["exit"] != 1 or "failure" not in before["cases"].values():
        result["reason"] = before.get("error", "没有复现失败断言")
        return result
    if repeat:
        emit("baseline_repeat")
        result["baseline_repeat"] = run_tests(files)
        if not consistent(before, result["baseline_repeat"]):
            return {**result, "reason": "基线复测不一致或执行异常，已停止生成"}
    emit("locate")
    failure = error[:1500] + "\n" + before["trace"]

    def initial(cap):
        if fusion:
            return fuse(
                files, retrieval_streams(files, error[:1500], before["trace"], focus, cap), cap
            )
        if agent:
            return locate(
                files, failure, "symptom", focus, cap, exact=True, graph_hops=2, strategy="full"
            )
        return locate(files, failure, variant, focus, cap)

    info, blocks = initial(budget)
    if agent:
        result["decisions"].append(
            {"action": "locate", "reason": "根据基线失败、任务描述和调用关系定位"}
        )
    result.update(info)
    if not any(b["editable"] for b in blocks):
        return {**result, "status": "NEEDS_INPUT", "reason": "没有找到可编辑证据"}
    payload = {"failure": failure[:6000], "files": blocks}
    first_changes = {}
    sent_blocks = []
    seen = set()
    history = []
    for number in range(1, limit + 1 + int(bool(combine and limit == 2))):
        merging = number > limit
        emit("combine" if merging else "generate" if replay is None else "replay", number)
        attempt = {"round": number, "provider": "local" if merging else provider or "replay"}
        result["attempts"].append(attempt)

        def stop(status, reason, attempt=attempt):
            result.update(status=status, reason=reason)
            attempt.update(status=status, reason=reason)
            return result

        if merging:
            answer = {"edits": history[0] + history[1]}
        elif replay is None:
            if SECRET.search(payload["failure"]) or SECRET.search(str(payload.get("feedback", ""))):
                return stop("REJECTED", "报错中可能有密钥，已阻止发送")
            spent = actual_total(result["attempts"][0]) if number == 2 else 0
            if token_budget and spent is None:
                return stop("BUDGET", "首轮实际用量未知，已停止预算内重试")
            remaining = token_budget - spent if token_budget else None
            held = token_budget // 2 if reserve_retry and number == 1 and limit == 2 else 0
            required = history[0] if number == 2 and history else ()
            while True:
                allowance = remaining - held if remaining is not None else None
                quote = estimate(provider, payload)
                over = allowance is not None and quote["reserved"] > allowance
                quote.update(
                    round=number,
                    rounds=limit,
                    spent=spent,
                    remaining=remaining,
                    over=over,
                    can_fit=over and allowance > 0,
                    allowance=allowance,
                    held=held,
                    required_edits=len(required),
                    blocks=len(payload["files"]),
                    packed=attempt.get("packed"),
                    can_shrink=number == 1 and info["code_chars"] > 1,
                )
                if usage_history is not None:
                    quote["forecast"] = usage_history.forecast(provider, quote)
                quote["price"] = preview(provider, quote)
                if agent:
                    quote["decision"] = result["decisions"][-1]
                    quote["ranges"] = ranges(payload["files"])
                    if number == 2:
                        quote["additional_ranges"] = additional_ranges(
                            sent_blocks, payload["files"]
                        )
                attempt["estimate"] = quote
                if fit_context and quote["can_fit"]:
                    decision = "fit"
                else:
                    decision = approve(quote) if approve else "send"
                if decision == "release" and held:
                    held = 0
                    continue
                if decision == "fit" and quote["can_fit"]:
                    selection_info = info
                    if required:
                        # Re-rank only. The new retrieval must never widen the authorized snippets.
                        feedback = payload["feedback"]
                        signal = (
                            feedback["result"]
                            + "\n"
                            + "\n".join(
                                case
                                for key in ("remaining", "regressions")
                                for case in feedback["cases"].get(key, [])
                            )
                        )
                        if signal.strip():
                            refreshed, _ = locate(files, signal, variant, "", budget)
                            selection_info = {**info, "ranking": refreshed["ranking"]}
                    anchors = list(required)
                    if agent and (anchor := quote["decision"].get("anchor")):
                        anchors.append(anchor)
                    selected = pack(
                        files, selection_info, payload, provider, allowance, required=anchors
                    )
                    if not selected:
                        if required:
                            return stop("BUDGET", "剩余额度放不下必要源码与失败反馈，本轮未发送")
                        return stop("BUDGET", "没有能放入预算的可编辑片段，本轮未发送")
                    attempt["packed"] = {
                        "before": quote["reserved"],
                        "from_blocks": len(blocks),
                        "from_chars": info["code_chars"],
                        "strategy": "retry" if required else "joint",
                        "paths": list(dict.fromkeys(b["path"] for b in selected)),
                    }
                    blocks = selected
                    info = {
                        **info,
                        "code_chars": sum(len(b["text"]) for b in blocks),
                        "evidence": [{k: v for k, v in b.items() if k != "text"} for b in blocks],
                    }
                    result.update(info)
                    payload = {**payload, "files": blocks}
                    continue
                if decision == "shrink" and quote["can_shrink"]:
                    smaller, selected = initial(info["code_chars"] // 2)
                    if not any(b["editable"] for b in selected):
                        return stop("BUDGET", "缩减后没有可编辑的代码，已停止发送")
                    attempt.pop("packed", None)
                    info, blocks = smaller, selected
                    result.update(info)
                    payload = {**payload, "files": blocks}
                    continue
                if over:
                    return stop("BUDGET", "本轮预留（含输入余量和输出上限）超过本轮额度，未发送")
                if decision != "send":
                    return stop("CANCELLED", "已取消本轮请求，未发送")
                break
            attempt["generation_started"] = True
            try:
                answer, usage = (generator or generate)(provider, payload)
                attempt.update(usage)
            except InvalidAnswer as exc:
                attempt.update(exc.meta)
                return stop("ERROR", str(exc))
            except ValueError as exc:
                return stop("ERROR", str(exc))
            finally:
                attempt["comparison"] = reconcile(quote, attempt)
                result["meter"] = meter(result["attempts"], token_budget)
                result["cost"] = cost_summary(provider, result["attempts"])
                if usage_history is not None:
                    attempt["history_status"] = usage_history.record(provider, quote, attempt)
        else:
            answer = answers[number - 1]
        if agent:
            if number == 1:
                sent_blocks = blocks.copy()
            else:
                attempt["additional_ranges"] = additional_ranges(sent_blocks, blocks)
            attempt["ranges"] = ranges(blocks)
            attempt["code_chars"] = info["code_chars"]
        if not isinstance(answer, dict) or not answer.get("edits"):
            return stop("NEEDS_INPUT", "缺少可用修复依据")
        normalized = None
        if normalize_undo and number == 2 and history:
            normalized = normalize_revert(files, blocks, history[0], first_changes, answer["edits"])
        try:
            if normalized is None:
                candidate, change = checked_candidate(files, blocks, answer)
            else:
                answer, candidate, change = normalized
                attempt["normalized_revert"] = True
        except ValueError as exc:
            attempt["rejection"] = exc.code if isinstance(exc, EditError) else "patch"
            if correct_noop and number < limit and unchanged_answer(files, blocks, answer["edits"]):
                attempt.update(status="REJECTED", reason=str(exc))
                result["decisions"].append(
                    {
                        "action": "correct",
                        "reason": "首轮新旧文本相同，未执行补丁，在原范围纠正一次",
                    }
                )
                emit("correct", number)
                payload = {
                    **payload,
                    "feedback": {
                        "instruction": "Your previous edit had identical old and new text. No patch was run. Supply a real, minimal change in the given snippets, or return an empty edits list if insufficient.",
                        "cases": {},
                        "result": "unchanged_edit",
                    },
                }
                continue
            if (
                agent
                and number == 2
                and references_candidate(files, first_changes, answer["edits"])
            ):
                attempt["rejection"] = "candidate_base"
                return stop(
                    "REJECTED",
                    "第二轮引用了仅在首轮候选中存在的文本。请基于原始文件重新生成完整修改。",
                )
            return stop("REJECTED", str(exc))
        signature = tuple(sorted((c["path"], c["after"]) for c in change))
        attempt["edited"] = [p for p, _ in signature]
        if signature in seen:
            attempt["rejection"] = "duplicate"
            return stop("REJECTED", "候选内容重复，已跳过执行")
        seen.add(signature)
        emit("verify", number)
        distances = {}
        after = (
            run_tests(candidate, distances=distances)
            if retry_progress and number == 1
            else run_tests(candidate)
        )
        attempt["check"] = after
        state = verdict(before, after)
        attempt["status"] = state
        if state == "UNVERIFIED":
            return stop(state, after.get("error", "无法验证候选"))
        delta = transitions(before, after)
        attempt["delta"] = delta
        if state == "VERIFIED":
            if repeat:
                emit("verify_repeat", number)
                attempt["repeat_check"] = run_tests(candidate)
                if not consistent(after, attempt["repeat_check"]):
                    return stop("UNVERIFIED", "候选复测不一致或执行异常，已阻止应用")
            result.update(status=state, changes=change)
            return result
        if any(delta[k] for k in ("missing", "added", "new_skips")):
            return stop("REJECTED", "测试集合改变或出现新跳过，已阻止应用")
        if agent and number == 1:
            first_changes = {c["path"]: c["text"] for c in change}
        history.append(answer["edits"])
        if combine and number == limit == 2 and complementary(*result["attempts"]):
            continue
        if not (delta["remaining"] or delta["regressions"]) or number >= limit:
            return stop("REJECTED", "候选未通过验证，已停止")
        emit("feedback", number)
        if agent:
            decision, info, blocks = (policy or decide)(
                files,
                info,
                blocks,
                answer["edits"],
                delta,
                after.get("trace", ""),
                locate,
                before["trace"],
            )
            if retry_progress:
                signal = compare_assertions(initial_distances, distances, delta)
                attempt["assertion_progress"] = signal
                if signal and signal["closer"] and decision["action"] == "stop" and policy is None:
                    decision = {
                        **decision,
                        "action": "retry",
                        "reason": "同一断言误差缩小，在原范围重试一次",
                    }
            result["decisions"].append(decision)
            emit(decision["action"], number)
            if decision["action"] == "stop":
                return stop("REJECTED", decision["reason"])
            result.update(info)
        payload = {
            **payload,
            "files": blocks,
            "feedback": retry_feedback(delta, answer["edits"], after),
        }
        if agent and decision.get("origins"):
            payload["feedback"]["candidate_to_original_lines"] = decision["origins"][:12]
    return result
