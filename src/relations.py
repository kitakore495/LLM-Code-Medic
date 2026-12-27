"""Check a user-approved invariant on two independent snapshot executions."""

import json

from .reduce import minimize


class RelationMatch(Exception):
    """No violation on this pair."""


def check_relation(value, relation, run):
    if relation not in ("reverse", "duplicate"):
        raise ValueError("请选择逆序或整份重复")
    if isinstance(value, list) and not all(type(x) in (int, str) for x in value):
        raise ValueError("仅支持字符串或整数、字符串组成的列表")
    if relation == "duplicate" and len(value) > 256:
        raise ValueError("重复前最多 256 项")

    def transform(x):
        return x[::-1] if relation == "reverse" else x + x

    if transform(value) == value:
        raise ValueError("关系不适用，变换后输入未改变")

    evidence = {}
    label = "逆序后输出不同" if relation == "reverse" else "整份重复后输出不同"

    def probe(x):
        other = transform(x)
        if x == other:
            return "ok"
        pair = run(x), run(other)
        key = json.dumps(x)
        if None in pair:
            if x == value:
                raise ValueError("执行不确定，请检查异常、超时或返回值格式与大小")
            return None
        if evidence.setdefault(key, pair) != pair:
            raise ValueError("同一输入的输出不稳定，无法确认反例")
        if pair[0] == pair[1]:
            if x == value:
                raise RelationMatch("本对输入输出一致，未发现违反关系的反例")
            return "ok"
        return label

    result = minimize(value, probe, limit=24)
    reduced = result["value"]
    left, right = evidence[json.dumps(reduced)]
    result.update(
        relation=relation, otherJson=json.dumps(transform(reduced)), leftJson=left, rightJson=right
    )
    return result
