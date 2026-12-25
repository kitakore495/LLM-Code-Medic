"""Offline coverage of hand-selected call paths, using the same entry for each arm."""

import ast
import json

from src.calltrace import trace
from src.diagnose_worker import preview
from src.workspace import digest

from .symbols import corpus

# Explicitly named ground truth, independent of the resolver. One path per query.
PATHS = (
    ("models.generate", "models.request_json", "models.connection"),
    ("inline.complete", "models.request_json", "models.connection"),
    ("suggest.suggest", "models.request_json", "models.connection"),
    ("chat.chat", "chat.prepare", "models.connection"),
    ("diagnose_worker.chat_context", "diagnose_worker.preview", "engine.locate"),
    ("engine.checked_candidate", "engine.changes", "engine.lost_comparison_cases"),
    ("symptoms.functions", "symptoms.terms", "retrieval.words"),
    ("index.allocate", "symbols.reserve"),
)


def definition(files, target):
    module, name = target.split(".")
    path = f"src/{module}.py"
    (node,) = [
        n for n in ast.parse(files[path]).body if isinstance(n, ast.FunctionDef) and n.name == name
    ]
    return path, node.lineno, node.end_lineno


def compare(files, budget):
    for targets in PATHS:
        required = [definition(files, target) for target in targets]
        path, line, _ = required[0]
        baseline = preview(files, "src." + targets[0], budget, exact=True)
        ref = {"path": path, "line": line, "sha": digest(files[path])}
        try:
            previous = trace(files, ref, budget, partial=False)
            result = trace(files, ref, budget)
        except ValueError:
            previous = result = {"sources": [], "code_chars": 0, "limited": True}
        for mode, response in (("search", baseline), ("full_only", previous), ("trace", result)):
            blocks = response["sources"]
            covered = [
                any(s["path"] == p and s["start"] <= start and s["end"] >= end for s in blocks)
                for p, start, end in required
            ]
            yield {
                "budget": budget,
                "targets": targets,
                "mode": mode,
                "covered": covered,
                "headers": sum(
                    any(s["path"] == p and s["start"] <= start <= s["end"] for s in blocks)
                    for p, start, _ in required
                ),
                "all": all(covered),
                "chars": response["code_chars"],
                "blocks": len(blocks),
            }


if __name__ == "__main__":
    files = corpus()
    for limit in (3000, 6000):
        for row in compare(files, limit):
            print(json.dumps(row))
