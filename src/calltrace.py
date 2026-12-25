"""On-demand, bounded static call tracing. Never import the target repository."""

import ast
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import PurePosixPath

from .workspace import SECRET, digest, editable

FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)


def module_names(path):
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    yield ".".join(parts)
    if parts and parts[0] == "src":
        yield ".".join(parts[1:])


def imports(node, path, namespace):
    """Yield local name, target file, and original symbol (None for module aliases)."""
    if isinstance(node, ast.Import):
        for a in node.names:
            if "." not in a.name or a.asname:
                yield a.asname or a.name, namespace.get(a.name), None
        return
    base = node.module or ""
    if node.level:
        package = list(PurePosixPath(path).parent.parts)
        if len(package) < node.level:
            return
        base = ".".join(filter(None, [*package[: len(package) + 1 - node.level], base]))
    for a in node.names:
        child = (base + "." + a.name).strip(".")
        if child in namespace:
            yield a.asname or a.name, namespace[child], None
        else:
            yield a.asname or a.name, namespace.get(base), a.name


def assigned(nodes):
    """Conservatively reject rebinding, including arguments and local imports."""
    names = set()
    for root in nodes:
        for n in ast.walk(root):
            if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
                names.add(n.id)
            elif isinstance(n, ast.arg):
                names.add(n.arg)
            elif isinstance(n, ast.alias):
                names.add(n.asname or n.name.split(".")[0])
            elif isinstance(n, (*FUNCTION, ast.ClassDef, ast.ExceptHandler, ast.MatchAs)):
                names.add(n.name)
    return names


def body_calls(fn):
    todo = list(fn.body)
    found = []
    while todo:
        node = todo.pop()
        if isinstance(node, (*FUNCTION, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Call):
            found.append(node)
        todo.extend(ast.iter_child_nodes(node))
    return sorted(found, key=lambda c: (c.lineno, c.col_offset))


def parse_module(path, text, namespace):
    tree = ast.parse(text.lstrip("\ufeff"))
    defs = defaultdict(list)
    bindings = defaultdict(list)
    others = []
    constants = defaultdict(list)
    lines = text.splitlines()
    for node in tree.body:
        if isinstance(node, FUNCTION):
            defs[node.name].append(node)
            bindings[node.name].append(([path], node.name))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for local, targets, symbol in imports(node, path, namespace):
                bindings[local].append((targets, symbol))
        elif (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id.isupper()
            and isinstance(node.value, ast.Constant)
            and node.lineno == node.end_lineno
            and ";" not in lines[node.lineno - 1]
        ):
            constants[node.targets[0].id].append(node.lineno)
        else:
            others.append(node)
    blocked = assigned(others)
    if "*" in bindings or "*" in blocked:
        return {}, {}, {}
    literals = {
        name: ns[0]
        for name, ns in constants.items()
        if len(ns) == 1 and name not in bindings and name not in blocked
    }
    blocked.update(constants)
    unique = {k: v[0] for k, v in bindings.items() if len(v) == 1 and k not in blocked}
    return {k: v[0] for k, v in defs.items() if k in unique}, unique, literals


def targets(fn, bindings):
    shadow = assigned([fn])
    for call in body_calls(fn):
        func = call.func
        obj = func.value if isinstance(func, ast.Attribute) else func
        if not isinstance(obj, ast.Name) or obj.id in shadow or obj.id not in bindings:
            continue
        paths, symbol = bindings[obj.id]
        if not paths or len(paths) != 1:
            continue
        if isinstance(func, ast.Attribute) and symbol is None:
            yield paths[0], func.attr, call.lineno
        elif isinstance(func, ast.Name) and symbol:
            yield paths[0], symbol, call.lineno


def trace(files, ref, budget, *, partial=True):
    if not isinstance(ref, dict) or not 1 <= budget <= 6000:
        raise ValueError("追踪请求无效")
    path, line = ref["path"], ref["line"]
    if (
        not isinstance(path, str)
        or type(line) is not int
        or path not in files
        or not path.endswith(".py")
        or digest(files[path]) != ref["sha"]
    ):
        raise ValueError("入口已改变，请重新检索")
    namespace = defaultdict(list)
    for p in files:
        if p.endswith(".py"):
            for name in module_names(p):
                namespace[name].append(p)

    @lru_cache(maxsize=32)
    def read(p):
        if not SECRET.search(files[p]):
            try:
                return parse_module(p, files[p], namespace)
            except (SyntaxError, RecursionError):
                pass
        return {}, {}, {}

    entry = next((f for f in read(path)[0].values() if f.lineno == line), None)
    if not entry:
        raise ValueError("只支持可唯一定位的模块顶层函数，请重新检索")
    pending = deque([(path, entry, 0)])
    seen = {(path, line)}
    sources = []
    needed = defaultdict(list)
    deferred = []
    limited = False
    while pending:
        p, fn, depth = pending.popleft()
        start = fn.decorator_list[0].lineno if fn.decorator_list else fn.lineno
        body = "".join(files[p].splitlines(True)[start - 1 : fn.end_lineno])
        if len(body) > budget:
            if not depth:
                raise ValueError("入口函数超过预算，请提高上下文预算或保留普通检索")
            deferred.append((p, fn))
            limited = True
            continue
        budget -= len(body)
        calls = []
        sources.append(
            {
                "path": p,
                "start": start,
                "end": fn.end_lineno,
                "sha": digest(files[p]),
                "text": body,
                "editable": editable(p),
                "imports": [],
                "calls": calls,
                "match": "入口函数" if not depth else f"第 {depth} 层调用",
                "symbols": [{"name": fn.name, "complete": True, "line": fn.lineno}],
            }
        )
        literals = read(p)[2]
        if literals:
            names = {
                n.id
                for stmt in fn.body
                for n in ast.walk(stmt)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
            }
            for name in sorted((names & literals.keys()) - assigned([fn])):
                needed[p, literals[name], name].append(sources[-1])
        if len(sources) == 12:
            limited = True
            break
        if depth == 2:
            continue
        for target, name, at in targets(fn, read(p)[1]):
            if read.cache_info().misses >= 32 or len(seen) >= 64:
                limited = True
                break
            dest = read(target)[0].get(name)
            if not dest:
                continue
            key = (target, dest.lineno)
            calls.append({"path": target, "line": dest.lineno, "at": at})
            if key not in seen:
                seen.add(key)
                pending.append((target, dest, depth + 1))
    # Never displace a complete function with optional module constants.
    for (p, line, name), users in needed.items():
        text = files[p].splitlines(True)[line - 1]
        if len(sources) >= 12 or len(text) > min(budget, 200):
            limited = True
            continue
        for user in users:
            user.setdefault("reads", []).append(line)
        sources.append(
            {
                "path": p,
                "start": line,
                "end": line,
                "sha": digest(files[p]),
                "text": text,
                "editable": editable(p),
                "imports": [],
                "calls": [],
                "match": "模块常量 " + name,
                "symbols": [],
            }
        )
        budget -= len(text)
    # Spend spare capacity on genuine source lines, never a generated summary.
    if partial and budget >= 100:
        for i, (p, fn) in enumerate(deferred):
            if len(sources) >= 12:
                break
            lines = files[p].splitlines(True)
            start = fn.decorator_list[0].lineno if fn.decorator_list else fn.lineno
            limit = budget // min(12 - len(sources), len(deferred) - i)
            body = ""
            end = start - 1
            for ln in range(start, fn.end_lineno + 1):
                if len(body) + len(lines[ln - 1]) > limit:
                    break
                body += lines[ln - 1]
                end = ln
            if end < fn.lineno:
                continue
            budget -= len(body)
            sources.append(
                {
                    "path": p,
                    "start": start,
                    "end": end,
                    "sha": digest(files[p]),
                    "text": body,
                    "editable": editable(p),
                    "imports": [],
                    "calls": [],
                    "match": "预算不足，仅显示开头，不继续追踪",
                    "symbols": [{"name": fn.name, "complete": False, "line": fn.lineno}],
                }
            )
    included = {(s["path"], s["symbols"][0]["line"]) for s in sources if s["symbols"]}
    for source in sources:
        source["calls"] = [c for c in source["calls"] if (c["path"], c["line"]) in included]
    return {
        "status": "CONTEXT",
        "sources": sources,
        "limited": limited,
        "code_chars": sum(len(s["text"]) for s in sources),
    }
