"""Bounded complement-based delta debugging for trusted Python projects."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from .workspace import digest, editable, snapshot


def minimize(value, probe, *, limit=48, linear=False):
    """probe returns 'ok', a failure signature or None (inconclusive)."""
    if limit < 3:
        raise ValueError("至少需要三次执行")
    calls = 0
    cache = {}

    def run(candidate):
        nonlocal calls
        calls += 1
        return probe(candidate)

    target = run(value)
    if target is None:
        raise ValueError("执行不确定，请检查导入、函数签名、依赖或超时")
    if target == "ok":
        raise ValueError("原输入没有触发异常")
    if run(value) != target:
        raise ValueError("两次执行结果不一致，停止缩减")

    current = value
    parts = 2
    status = "minimal"
    while current:
        count = len(current) if linear else min(parts, len(current))
        unknown = False
        for i in range(count):
            start, end = i * len(current) // count, (i + 1) * len(current) // count
            candidate = current[:start] + current[end:]
            key = json.dumps(candidate)
            if key not in cache:
                if calls >= limit - 1:
                    status = "budget"
                    break
                cache[key] = run(candidate)
            result = cache[key]
            if result == target:
                current = candidate
                parts = max(2, count - 1)
                break
            unknown |= result is None
        else:
            if count == len(current):
                if unknown:
                    status = "inconclusive"
                break
            parts = min(len(current), 2 * count)
            continue
        if status == "budget":
            break
    if run(current) != target:
        raise ValueError("最终复验不一致或超时，无法确认结果")
    return {
        "original": len(value),
        "value": current,
        "calls": calls,
        "status": status,
        "failure": target,
    }


def reduce_input(root, request):
    path, name, value = (request.get(k) for k in ("path", "name", "value"))
    if (
        not isinstance(value, (str, list))
        or len(value) > 512
        or len(json.dumps(value, allow_nan=False)) > 16384
    ):
        raise ValueError("请提供最多 512 项的 JSON 列表或字符串，转义后不超过 16 KiB")
    files = snapshot(root)
    if (
        not isinstance(path, str)
        or path not in files
        or not editable(path)
        or not all(p.isidentifier() for p in Path(path).with_suffix("").parts)
        or not isinstance(name, str)
        or not name.isidentifier()
        or name.startswith("_")
    ):
        raise ValueError("请选择普通 Python 模块中的公开函数")
    if request.get("sha", digest(files[path])) != digest(files[path]):
        raise ValueError("文件已更改，请重新选择")
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "LANG", "COMSPEC", "PATHEXT"}
    }
    worker = Path(__file__).with_name("_reduce_worker.py").resolve()

    def probe(candidate, capture=False):
        with tempfile.TemporaryDirectory(prefix="medic-reduce-") as tmp:
            repo = Path(tmp) / "repo"
            for key, code in files.items():
                dest = repo / key
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(code.encode())
            report = Path(tmp) / "result"
            try:
                proc = subprocess.run(
                    [sys.executable, "-I", "-B", "-X", "utf8", str(worker), str(report)],
                    input=json.dumps([path, name, candidate, capture]).encode(),
                    cwd=repo,
                    check=False,
                    env=dict(env, HOME=tmp, USERPROFILE=tmp),
                    timeout=2,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except subprocess.TimeoutExpired:
                return None
            if proc.returncode or not report.is_file() or report.stat().st_size > 4096:
                return None
            return report.read_text("utf8")

    if "relation" in request:
        from .relations import check_relation

        return check_relation(value, request["relation"], lambda x: probe(x, True))
    return minimize(value, probe)


if __name__ == "__main__":
    from .relations import RelationMatch

    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["reduce"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--trusted", action="store_true", required=True)
    parser.add_argument("--stdin", action="store_true", required=True)
    args = parser.parse_args()
    try:
        payload = json.loads(sys.stdin.buffer.read(65537).decode("utf8"))
        if not isinstance(payload, dict):
            raise TypeError("需要 JSON 对象")
        if isinstance(payload.get("inputJson"), str):
            payload["value"] = json.loads(payload["inputJson"])
        result = reduce_input(args.root, payload)
        result["valueJson"] = json.dumps(result["value"])
        print(json.dumps({"reduction": result}))
    except RelationMatch as exc:
        print(json.dumps({"status": "matched", "reason": str(exc)}))
    except (TypeError, ValueError, OSError, RecursionError) as exc:
        print(json.dumps({"reason": str(exc)}))
