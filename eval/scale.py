"""Offline, manually labelled symbol and call-site retrieval. No source upload."""

import argparse
import json
from importlib.metadata import distribution
from time import perf_counter

from src.index import RepositoryIndex
from src.retrieval import context, rank
from src.workspace import digest

# Fixed source lines in the dependency lock. Each target has a sanity check.
SUITES = {
    "fastapi": (
        "fastapi",
        "0.168.4",
        [
            (
                "serialize",
                "serialize_response validation error",
                [("routing", 336, "def serialize_response")],
            ),
            (
                "dependency",
                "routing.py:535 solve_dependencies failed",
                [
                    ("routing", 535, "await solve_dependencies"),
                    ("dependencies/utils", 742, "def solve_dependencies"),
                ],
            ),
            (
                "field",
                "analyze_param calling create_model_field",
                [
                    ("dependencies/utils", 656, "create_model_field"),
                    ("utils", 58, "def create_model_field"),
                ],
            ),
            (
                "body",
                "request_body_to_args missing field",
                [("dependencies/utils", 1297, "def request_body_to_args")],
            ),
        ],
    ),
    "httpx": (
        "httpx",
        "0.29.0",
        [
            (
                "url",
                "_urls.py:117 urlparse invalid port",
                [("_urls", 117, "urlparse("), ("_urlparse", 213, "def urlparse")],
            ),
            (
                "request",
                "_models.py:408 encode_request with files",
                [("_models", 408, "encode_request("), ("_content", 186, "def encode_request")],
            ),
            (
                "send",
                "AsyncClient._send_single_request transport",
                [("_client", 1717, "async def _send_single_request")],
            ),
            ("content", "encode_json non-ascii payload", [("_content", 176, "def encode_json")]),
        ],
    ),
    "pytest": (
        "_pytest",
        "9.2.0",
        [
            (
                "import",
                "python.py:528 import_path collection error",
                [("python", 528, "import_path("), ("pathlib", 546, "def import_path")],
            ),
            (
                "fixture",
                "pytest_fixture_setup call_fixture_func",
                [
                    ("fixtures", 1384, "def pytest_fixture_setup"),
                    ("fixtures", 1060, "def call_fixture_func"),
                ],
            ),
            (
                "protocol",
                "runtestprotocol call_and_report teardown",
                [("runner", 123, "def runtestprotocol"), ("runner", 236, "def call_and_report")],
            ),
            (
                "package",
                "resolve_pkg_root_and_module_name import mismatch",
                [("pathlib", 890, "def resolve_pkg_root_and_module_name")],
            ),
        ],
    ),
}


DESCRIPTIONS = {
    "serialize": "response validation fails while serializing output",
    "dependency": "resolve dependencies before calling endpoint",
    "field": "create model field for a parameter annotation",
    "body": "missing required field in request body arguments",
    "url": "invalid port when parsing a URL",
    "request": "encode multipart request with files and data",
    "send": "async client transport sending a single request",
    "content": "encode JSON payload with non ASCII characters",
    "import": "module import path mismatch during test collection",
    "fixture": "fixture setup fails when calling fixture function",
    "protocol": "test teardown report after setup and call",
    "package": "resolve package root and module name for imports",
}
# Harder paraphrases written after development. They use the same source
# targets, so this is a sensitivity check, not an independent test set.
PARAPHRASES = {
    "serialize": "the endpoint returned an object whose fields have the wrong types",
    "dependency": "how are injected services prepared for the handler",
    "field": "turn a typed argument into something pydantic can validate",
    "body": "posted data is missing a mandatory attribute",
    "url": "the number after the hostname is out of range",
    "request": "attach a local document to an outgoing post",
    "send": "which coroutine hands the outgoing message to the network layer",
    "content": "posting a dictionary containing accented characters",
    "import": "collecting two modules with identical filenames breaks discovery",
    "fixture": "what executes the user's setup callback before a test",
    "protocol": "where are cleanup failures recorded after a test finishes",
    "package": "infer the dotted name of a source file on disk",
    "cookie": "make the browser remember a session only over https",
    "disconnect": "has the peer closed the connection already",
    "static": "prevent access outside the directory of public assets",
    "socket": "read a string from an open bidirectional channel",
}
PRIMARY = tuple(SUITES)
SUITES["starlette"] = (
    "starlette",
    "1.11.2",
    [
        (
            "cookie",
            "how to set secure cookie expiration on response",
            [("responses", 92, "def set_cookie")],
        ),
        (
            "disconnect",
            "check whether request client disconnected",
            [("requests", 334, "def is_disconnected")],
        ),
        (
            "static",
            "look up file path under static directories",
            [("staticfiles", 160, "def lookup_path")],
        ),
        (
            "socket",
            "receive text message from websocket connection",
            [("websockets", 122, "def receive_text")],
        ),
    ],
)


def source(name):
    folder, version, queries = SUITES[name]
    dist = distribution(name)
    if dist.version != version:
        raise ValueError(f"Install {name}=={version}")
    root = dist.locate_file(folder)
    files = {
        f.relative_to(root.parent).as_posix(): f.read_text("utf8")
        for f in sorted(root.rglob("*.py"))
    }
    cases = []
    for task, query, lines in queries:
        gold = []
        for part, line, expected in lines:
            path = f"{folder}/{part}.py"
            if expected not in files[path].splitlines()[line - 1]:
                raise ValueError(f"Changed source: {task}")
            gold.append((path, line))
        cases.append((task, query, gold))
    return files, cases


def evaluate(name, budgets, variants, descriptions=False, paraphrases=False, suggestions=None):
    files, cases = source(name)
    revision = digest(json.dumps(files, sort_keys=True))
    for variant in variants:
        index = RepositoryIndex()
        for task, query, gold in cases:
            if suggestions is not None:
                query = " ".join(suggestions[task])
            elif paraphrases:
                query = PARAPHRASES[task]
            elif descriptions:
                query = DESCRIPTIONS.get(task, query)
            for budget in budgets:
                t = perf_counter()
                if variant in ("focused", "rerank", "symptom", "function", "expanded"):
                    rows, blocks, stats = index.retrieve(
                        files,
                        query,
                        budget=budget,
                        description=variant in ("symptom", "function", "expanded"),
                        local_calls=variant != "function",
                        adaptive=variant == "symptom",
                    )
                    if variant == "rerank":
                        blocks = context(files, rows, query, budget)
                else:
                    rows = rank(files, query, variant)
                    blocks = context(files, rows, query, budget)
                    stats = {"reparsed": len(files)}
                elapsed = perf_counter() - t
                paths = [r["path"] for r in rows]
                n = sum(len(b["text"]) for b in blocks)
                if n > budget:
                    raise AssertionError("Over budget")
                found = [
                    any(b["path"] == p and b["start"] <= line <= b["end"] for b in blocks)
                    for p, line in gold
                ]
                yield {
                    "package": name,
                    "version": SUITES[name][1],
                    "files": len(files),
                    "snapshot": revision,
                    "task": task,
                    "query": query,
                    "mode": "paraphrase"
                    if paraphrases
                    else "description"
                    if descriptions
                    else "symbol",
                    "variant": variant,
                    "budget": budget,
                    "chars": n,
                    "file_top3": all(p in paths[:3] for p, _ in gold),
                    "hits": sum(found),
                    "targets": len(gold),
                    "complete": all(found),
                    "surround": all(
                        any(
                            b["path"] == p
                            and b["start"] <= max(1, line - 2)
                            and b["end"] >= min(line + 2, len(files[p].splitlines()))
                            for b in blocks
                        )
                        for p, line in gold
                    ),
                    "elapsed_ms": round(1000 * elapsed, 2),
                    "reparsed": stats["reparsed"],
                }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--variants",
        nargs="+",
        choices=["graph", "rerank", "focused", "symptom", "function", "expanded"],
        default=["graph", "rerank", "focused"],
    )
    parser.add_argument("--budgets", type=int, nargs="+", default=[2000, 6000, 12000])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--descriptions", action="store_true")
    mode.add_argument("--paraphrases", action="store_true")
    args = parser.parse_args()
    for name in SUITES if args.descriptions or args.paraphrases else PRIMARY:
        for row in evaluate(name, args.budgets, args.variants, args.descriptions, args.paraphrases):
            print(json.dumps(row), flush=True)
