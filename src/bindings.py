"""Static call-site index. Never execute imports or guess a receiver's type."""

import ast
from collections import defaultdict
from dataclasses import dataclass, field

from .calltrace import module_names

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
DEFINITIONS = (*FUNCTIONS, ast.ClassDef)
NESTED = (*DEFINITIONS, ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


@dataclass(frozen=True)
class Import:
    module: str
    name: str | None
    prefix: tuple = ()


@dataclass(frozen=True, order=True)
class Site:
    path: str
    line: int
    name: str


@dataclass(frozen=True, order=True)
class Reference:
    caller: Site
    line: int
    column: int
    spelling: str
    target: Site


@dataclass
class Facts:
    # None marks a known but non-unique or unsupported binding.
    exports: dict = field(default_factory=dict)
    calls: list = field(default_factory=list)
    wildcard: bool = False


def imported(path, node):
    if isinstance(node, ast.Import):
        for alias in node.names:
            head, *tail = alias.name.split(".")
            yield (
                alias.asname or head,
                Import(alias.name, None, () if alias.asname else tuple(tail)),
            )
        return
    base = node.module or ""
    if node.level:
        parts = next(module_names(path)).split(".")
        if path.split("/")[-1] != "__init__.py":
            parts.pop()
        if len(parts) < node.level or not parts[0]:
            for alias in node.names:
                yield alias.asname or alias.name, None
            return
        base = ".".join(filter(None, parts[: len(parts) + 1 - node.level] + [base]))
    for alias in node.names:
        yield alias.asname or alias.name, Import(base, alias.name)


def blocked(nodes):
    """Collect potential writes, including writes after a call (lexical shadowing)."""
    for root in nodes:
        for node in ast.walk(root):
            if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                yield node.id
            elif isinstance(node, ast.alias):
                yield node.asname or node.name.split(".")[0]
            elif isinstance(node, (*DEFINITIONS, ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
                yield node.name
            elif isinstance(node, ast.MatchMapping):
                yield node.rest
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                yield from node.names


def scan(owner, nodes, facts, hidden):
    todo = list(nodes)
    while todo:
        node = todo.pop()
        if isinstance(node, NESTED):
            continue
        if isinstance(node, ast.Call):
            parts = []
            value = node.func
            while isinstance(value, ast.Attribute) and len(parts) < 8:
                parts.append(value.attr)
                value = value.value
            if isinstance(value, ast.Name) and value.id not in hidden:
                facts.calls.append(
                    (owner, node.lineno, node.col_offset, (value.id, *reversed(parts)))
                )
        todo.extend(ast.iter_child_nodes(node))


def extract(path, tree):
    facts = Facts()

    def bind(name, value):
        facts.exports[name] = value if name not in facts.exports else None

    def function(fn, name):
        owner = Site(path, fn.lineno, name)
        bind(name, owner)
        hidden = set(blocked(fn.body))
        hidden.update(n.arg for n in ast.walk(fn.args) if isinstance(n, ast.arg))
        scan(owner, fn.body, facts, hidden)

    others = []
    for node in tree.body:
        if isinstance(node, FUNCTIONS):
            function(node, node.name)
        elif isinstance(node, ast.ClassDef):
            bind(node.name, Site(path, node.lineno, node.name))
            for child in node.body:
                if isinstance(child, FUNCTIONS):
                    function(child, node.name + "." + child.name)
                else:
                    for key in blocked([child]):
                        if key:
                            bind(node.name + "." + key, None)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for name, value in imported(path, node):
                bind(name, value)
        else:
            others.append(node)
    for name in blocked(others):
        bind(name, None)
    facts.wildcard = "*" in facts.exports
    scan(Site(path, 1, "<module>"), others, facts, set())
    return facts


def resolve(path, parts, entries, namespace, watched):
    """Record every lookup, including missing modules, ambiguities and re-exports."""
    seen = set()
    for _ in range(12):
        if (path, parts) in seen or not parts:
            return None
        seen.add((path, parts))
        facts = entries[path].facts
        if facts.wildcard:
            return None
        value = facts.exports.get(parts[0])
        rest = parts[1:]
        if isinstance(value, Site):
            return facts.exports.get(".".join(parts)) if rest else value
        if not isinstance(value, Import) or rest[: len(value.prefix)] != value.prefix:
            return None
        rest = rest[len(value.prefix) :]
        module = value.module
        watched.add(module)
        if value.name:
            child = module + "." + value.name
            watched.add(child)
            if child in namespace:
                # A package attribute and a same-named submodule can disagree.
                parents = namespace.get(module, ())
                if len(parents) > 1 or any(
                    entries[p].facts.wildcard
                    or value.name in entries[p].facts.exports
                    or not entries[p].parsed
                    or entries[p].excluded
                    for p in parents
                ):
                    return None
                module = child
            else:
                rest = (value.name, *rest)
        paths = namespace.get(module, ())
        if len(paths) != 1:
            return None
        path, parts = paths[0], rest
    return None


class CallIndex:
    """Per-file outputs plus reverse dependencies on the complete resolution chain."""

    def __init__(self):
        self.forward = {}
        self.reverse = defaultdict(set)
        self.watches = {}
        self.users = defaultdict(set)

    def refresh(self, entries, namespace, changed):
        affected = set(changed)
        for path in changed:
            for module in module_names(path):
                affected.update(self.users.get(module, ()))
        for path in sorted(affected):
            for edge in self.forward.pop(path, ()):
                callers = self.reverse[edge.target]
                callers.remove(edge)
                if not callers:
                    del self.reverse[edge.target]
            for module in self.watches.pop(path, ()):
                self.users[module].remove(path)
                if not self.users[module]:
                    del self.users[module]
            if path not in entries:
                continue
            watched = set()
            edges = set()
            for owner, line, col, parts in entries[path].facts.calls:
                target = resolve(path, parts, entries, namespace, watched)
                if isinstance(target, Site):
                    edges.add(Reference(owner, line, col, ".".join(parts), target))
            self.forward[path] = tuple(sorted(edges))
            for edge in edges:
                self.reverse[edge.target].add(edge)
            self.watches[path] = watched
            for module in watched:
                self.users[module].add(path)
        return len(affected & entries.keys())

    def links(self, path, entries):
        for ref in self.forward[path]:
            yield ref.line, "definition", ref.target, ref.spelling
        for site in entries[path].facts.exports.values():
            if isinstance(site, Site):
                for ref in sorted(self.reverse.get(site, ())):
                    yield (
                        site.line,
                        "caller",
                        Site(ref.caller.path, ref.line, ref.caller.name),
                        ref.spelling,
                    )
