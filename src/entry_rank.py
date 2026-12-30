"""Local candidate ranking. Editor hints are evidence, never part of the user's question."""

import math
import re
from collections import Counter, defaultdict

from .symbols import IDENT
from .symptoms import STOP, terms

IGNORE = STOP | {
    "not",
    "str",
    "int",
    "bool",
    "does",
    "do",
    "did",
    "what",
    "which",
    "where",
    "why",
    "who",
    "can",
    "should",
    "would",
    "could",
    "it",
    "its",
    "has",
    "have",
    "be",
    "been",
    "into",
    "through",
    "using",
    "use",
    "used",
    "during",
}


def explicit(text):
    """A word in a sentence is weaker evidence than a code-shaped identifier."""
    names = IDENT.findall(text)
    if len(names) <= 2:
        return text
    return " ".join(
        word
        for i, word in enumerate(names)
        if "_" in word
        or "." in word
        or re.search("[a-z][A-Z]", word)
        or f"\u0060{word}\u0060" in text
        or (i == 0 and word.islower() and word not in IGNORE)
    )


def stem(word):
    # Small deterministic English inflection rules, not translation.
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    if len(word) > 5 and word.endswith("ing"):
        word = word[:-3]
        if len(word) > 2 and word[-1] == word[-2]:
            word = word[:-1]
    elif len(word) > 4 and word.endswith("ed"):
        word = word[:-2]
    if len(word) > 3 and word.endswith("e"):
        word = word[:-1]
    return word


def useful(word):
    return word not in IGNORE and len(word) > 2 and "_" not in word


class EntryRank:
    def __init__(self, entries):
        self.postings = defaultdict(list)
        self.size = 0
        for path in sorted(entries):
            for fn in entries[path].functions or ():
                self.size += 1
                header = {stem(w) for w in fn.header if useful(w)}
                freq = Counter()
                for word, n in fn.body.items():
                    if useful(word):
                        freq[stem(word)] += n
                for word in freq.keys() | header:
                    self.postings[word].append(
                        ((path, fn.line, fn.name), word in header, freq[word], len(freq))
                    )

    def rank(self, question, hints):
        query = {stem(w) for w in terms(question) if useful(w)}
        matched = defaultdict(list)
        scores = Counter()
        for token in sorted(query):
            posting = self.postings.get(token, ())
            idf = math.log1p(self.size / (1 + len(posting)))
            for key, header, count, length in posting:
                scores[key] += idf * (2 * header + count / (count + 0.6 + length / 100))
                matched[key].append(token)
        # No lexical support (for instance Chinese text against English names).
        # Prefer a local fallback only if the user did not spell an identifier.
        if (
            not scores
            and hints
            and not any("_" in word or "." in word for word in IDENT.findall(question))
        ):
            return None, "fallback"
        eligible = []
        for key, score in scores.items():
            if len(matched[key]) < 2:
                continue
            bonus = 1 if key[2].split(".")[-1] in hints else 0
            eligible.append(((bonus, score), key))
        eligible.sort(reverse=True)
        if not eligible or (len(eligible) > 1 and eligible[0][0] == eligible[1][0]):
            return None, "weak" if hints else "none"
        path, line, name = eligible[0][1]
        return (path, line, name, matched[path, line, name]), (
            "supported" if name.split(".")[-1] in hints else "weak" if hints else "none"
        )


def promote(candidate, entries, rows, anchors, reserve):
    path, line, name, tokens = candidate
    row = next(r for r in rows if r["path"] == path)
    entry = entries[path]
    end = next(end for start, end, label in entry.spans if (start, label) == (line, name))
    why = "候选入口 " + name + " · " + ", ".join(tokens[:5])
    anchors[path] = [(1, line, why)] + [a for a in anchors[path] if a[1] != line]
    row.update(definition=True, score=max(row["score"], rows[0]["score"], 0.01))
    rows.sort(key=lambda r: r["path"] != path)
    if reserve:
        row["symbols"] = [
            {
                "name": name,
                "line": line,
                "start": entry.decorators.get(line, line),
                "end": end,
                "inferred": True,
            }
        ]
    return {"path": path, "line": line, "name": name, "terms": tokens[:5]}
