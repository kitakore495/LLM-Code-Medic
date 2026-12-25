"""Offline description search across named Python functions and their callers."""

import math
from collections import Counter, defaultdict
from dataclasses import dataclass

from .retrieval import words

STOP = {
    "a",
    "an",
    "the",
    "to",
    "from",
    "with",
    "and",
    "or",
    "of",
    "at",
    "for",
    "by",
    "if",
    "when",
    "in",
    "on",
    "as",
    "how",
    "is",
    "are",
    "this",
    "that",
    "while",
    "under",
    "before",
    "after",
    "whether",
    "during",
}


def terms(text):
    return {w for w in words(text) if len(w) > 1 and w not in STOP}


@dataclass
class Function:
    name: str
    line: int
    header: set[str]
    body: Counter


def functions(text, spans):
    """Assign each line to the innermost function, without duplicating nested bodies."""
    starts = {i: (end, name) for i, end, name in spans}
    stack = []
    for i, line in enumerate(text.splitlines(), 1):
        while stack and stack[-1][0] < i:
            stack.pop()
        if i in starts:
            end, name = starts[i]
            fn = Function(name, i, terms(name.split(".")[-1]), Counter())
            stack.append((end, fn))
            yield fn
        if stack:
            stack[-1][1].body.update(terms(line))


class FunctionSearch:
    def __init__(self, entries):
        self.postings = defaultdict(list)
        self.neighbours = defaultdict(set)
        lengths = []
        for path in sorted(entries):
            entry = entries[path]
            by_line = {fn.line: fn for fn in entry.functions}
            for owner, callee, site in entry.direct_calls:
                defs = entry.definitions.get(callee.lower(), [])
                if len(defs) != 1 or defs[0][1] != callee or owner not in by_line:
                    continue
                target = defs[0][0]
                if owner == target or target not in by_line:
                    continue
                self.neighbours[path, owner].add((target, callee, site))
                self.neighbours[path, target].add((owner, by_line[owner].name, site))
            for fn in entry.functions:
                size = fn.body.total()
                lengths.append(size)
                for token in fn.body.keys() | fn.header:
                    self.postings[token].append((path, fn, size))
        self.count = len(lengths)
        self.average = sum(lengths) / max(1, self.count) or 1

    def search(self, query, entries, local_calls=True):
        scores = Counter()
        matched = defaultdict(list)
        for token in sorted(terms(query)):
            posting = self.postings.get(token, ())
            idf = math.log((self.count + 1) / (len(posting) + 0.5))
            for path, fn, size in posting:
                tf = fn.body[token]
                value = tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * size / self.average))
                key = (path, fn.line, fn.name)
                scores[key] += idf * (value + 2 * (token in fn.header))
                matched[key].append(token)
        best = max(scores.values(), default=1)
        points = defaultdict(list)
        strengths = Counter()
        for (path, line, name), score in scores.most_common(12):
            strength = score / best
            label = name + " [" + ", ".join(matched[path, line, name][:6]) + "]"
            points[path].append((-strength, line, "function " + label))
            strengths[path] = max(strengths[path], strength)
            if local_calls:
                # Bounded one-hop expansion. Prefer neighbours matching more
                # of the query, then source order. Do not recurse through cycles.
                nearby = sorted(
                    self.neighbours.get((path, line), ()),
                    key=lambda nb: (-scores[path, nb[0], nb[1]], nb),
                )
                seen = set()
                for other, other_name, site in nearby:
                    if other in seen:
                        continue
                    seen.add(other)
                    points[path].append((-0.72 * strength, other, "related " + other_name))
                    points[path].append((-0.45 * strength, site, "possible local call"))
                    if len(seen) == 2:
                        break
            # Resolve only direct import neighbours. A same-name call alone
            # cannot establish that it invokes this particular implementation.
            short = name.rsplit(".", 1)[-1].lower()
            for caller, item in entries.items():
                if caller == path or item.excluded or not item.calls.get(short):
                    continue
                if not any(a == caller and b == path for a, b, _, _ in item.links):
                    continue
                for n in item.calls[short][:3]:
                    points[caller].append((-0.8 * strength, n, "possible call " + name))
                    strengths[caller] = max(strengths[caller], 0.8 * strength)
        return points, strengths
