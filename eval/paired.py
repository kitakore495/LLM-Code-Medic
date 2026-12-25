"""A small paired benchmark. Generation and execution require separate commands."""

import argparse
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv

from eval.cases import tasks
from src.engine import checked_candidate, locate
from src.index import RepositoryIndex
from src.models import DEFAULTS, SYSTEM, InvalidAnswer, generate
from src.retrieval import rank
from src.verify import run_tests, verdict
from src.workspace import SECRET, apply_edits, digest

MODELS = tuple(DEFAULTS)
VARIANTS = ("lexical", "imports", "graph", "focused", "symptom")
ONLINE = ("checkout", "pagination", "inventory")
HIDDEN = "tests/test_private.py"


def fingerprint(data):
    return digest(json.dumps(data, ensure_ascii=False, sort_keys=True))


def prepared(task, variant="focused"):
    baseline = run_tests(task.files)
    if baseline.get("error") or "failure" not in baseline["cases"].values():
        raise ValueError("Failed to reproduce " + task.name)
    error = re.sub(r" in \d+(\.\d+)?s\b", "", baseline["trace"]).replace("\r\n", "\n")
    _, blocks = locate(task.files, error, variant, "")
    return baseline, {"failure": error, "files": blocks}


def metrics(task, trace):
    wanted = {e["path"] for e in task.gold}
    results = {}
    for variant in VARIANTS:
        rows = (
            RepositoryIndex().retrieve(task.files, trace, description=variant == "symptom")[0]
            if variant in ("focused", "symptom")
            else rank(task.files, trace, variant)
        )
        order = [r["path"] for r in rows if r["editable"]]
        positions = sorted(order.index(p) + 1 for p in wanted if p in order)
        info, blocks = locate(task.files, trace, variant, "")
        hit = all(
            any(e["path"] == b["path"] and e["old"] in b["text"] for b in blocks) for e in task.gold
        )
        results[variant] = {
            "ranks": positions,
            "all_top3": len(positions) == len(wanted) and max(positions) <= 3,
            "covered": hit,
            "chars": info["code_chars"],
        }
    return results


def audit(task):
    before, payload = prepared(task)
    original = task.files | {HIDDEN: task.hidden}
    gold = apply_edits(task.files, set(task.files), task.gold)
    checked = run_tests(gold | {HIDDEN: task.hidden})
    if verdict(run_tests(original), checked) != "VERIFIED" or not any(
        "test_private" in k for k in checked["cases"]
    ):
        raise ValueError("Invalid reference " + task.name)
    return {
        "case": task.name,
        "snapshot": fingerprint(task.files),
        "hidden_hash": digest(task.hidden),
        "visible": before["cases"],
        "reference": "VERIFIED",
        "retrieval": metrics(task, payload["failure"]),
    }


def capture(task, provider, payload, variant="focused"):
    record = {
        "case": task.name,
        "provider": provider,
        "variant": variant,
        "snapshot": fingerprint(task.files),
        "hidden_hash": digest(task.hidden),
        "prompt_hash": fingerprint([SYSTEM, payload]),
        "payload": payload,
        "requested_model": os.getenv("MEDIC_" + provider.upper() + "_MODEL")
        or DEFAULTS[provider][1],
        "effort": os.getenv("MEDIC_GEMINI_EFFORT", "default")
        if provider == "gemini"
        else "default",
    }
    try:
        answer, meta = generate(provider, payload)
        if SECRET.search(json.dumps(answer)):
            raise ValueError("blocked sensitive response")
        record.update(answer=answer, meta=meta)
    except InvalidAnswer as exc:
        record.update(error=str(exc), meta=exc.meta)
    except ValueError as exc:
        record.update(error=str(exc))
    return record


def score(task, record):
    if (
        record["snapshot"] != fingerprint(task.files)
        or record["case"] != task.name
        or record["hidden_hash"] != digest(task.hidden)
    ):
        raise ValueError("Fixture changed")
    out = {k: record[k] for k in ("case", "provider", "prompt_hash")}
    variant = record.get("variant", "graph")
    if variant not in VARIANTS:
        raise ValueError("Unknown retrieval variant")
    out["variant"] = variant
    out["meta"] = record.get("meta")
    out["effort"] = record.get("effort", "default")
    out["model"] = record.get("requested_model") or (record.get("meta") or {}).get(
        "model", "unknown"
    )
    if "error" in record:
        return {**out, "status": "ERROR", "reason": record["error"]}
    answer = record["answer"]
    if not answer.get("edits"):
        return {**out, "status": "NEEDS_INPUT"}
    payload = record["payload"]
    if fingerprint([SYSTEM, payload]) != record["prompt_hash"]:
        raise ValueError("Prompt changed")
    before = run_tests(task.files)
    _, blocks = locate(task.files, payload["failure"], variant, "")
    if blocks != payload["files"]:
        raise ValueError("Context changed")
    return evaluate_patch(task, before, blocks, answer, out)


def evaluate_patch(task, before, blocks, answer, out):
    try:
        candidate, changes = checked_candidate(task.files, blocks, answer)
    except ValueError as exc:
        return {**out, "status": "REJECTED", "reason": str(exc)}
    after = run_tests(candidate)
    state = verdict(before, after)
    out.update(status=state, edited=[c["path"] for c in changes], visible_cases=after["cases"])
    out["warnings"] = {c["path"]: c["warnings"] for c in changes if c["warnings"]}
    if state == "VERIFIED":
        combined = run_tests(candidate | {HIDDEN: task.hidden})
        private = {k: v for k, v in combined["cases"].items() if "test_private" in k}
        out["hidden_cases"] = private
        if (
            combined.get("error")
            or combined.get("exit") != 0
            or not private
            or any(v != "passed" for v in private.values())
            or not all(combined["cases"].get(k) == v for k, v in after["cases"].items())
        ):
            out["status"] = "HIDDEN_FAILED"
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["audit", "generate", "score"])
    parser.add_argument("--folder", type=Path, default=Path("runs/paired"))
    parser.add_argument("--variant", choices=VARIANTS, default="focused")
    parser.add_argument("--case", choices=ONLINE)
    parser.add_argument("--provider", choices=MODELS)
    parser.add_argument("--reviewed", action="store_true")
    parser.add_argument("--allow-api", action="store_true")
    args = parser.parse_args()
    if args.action == "generate":
        if not args.allow_api:
            parser.error("Specify --allow-api to send synthetic tasks to both providers")
        load_dotenv(Path(__file__).resolve().parents[1] / ".env")
        args.folder.mkdir(exist_ok=True, parents=True)
    if args.action == "score" and not args.reviewed:
        parser.error("Review the candidate files, then specify --reviewed")
    for i, task in enumerate(tasks()):
        if args.case and args.case != task.name:
            continue
        if args.action == "audit":
            print(json.dumps(audit(task), ensure_ascii=False), flush=True)
            continue
        if task.name not in ONLINE:
            continue
        payload = None
        for name in MODELS[:: 1 if i % 2 == 0 else -1]:
            if args.provider and args.provider != name:
                continue
            path = args.folder / f"{task.name}-{name}.json"
            if args.action == "generate":
                if path.exists():
                    previous = json.loads(path.read_text("utf8"))
                    if previous.get("variant", "graph") != args.variant:
                        parser.error("Use a separate folder for each retrieval variant")
                    continue
                if payload is None:
                    _, payload = prepared(task, args.variant)
                record = capture(task, name, payload, args.variant)
                with path.open("x", encoding="utf8") as stream:
                    json.dump(record, stream, ensure_ascii=False, indent=2)
                print(path, record.get("error", "captured"), flush=True)
            else:
                row = (
                    score(task, json.loads(path.read_text("utf8")))
                    if path.exists()
                    else {"case": task.name, "provider": name, "status": "MISSING"}
                )
                print(json.dumps(row, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
