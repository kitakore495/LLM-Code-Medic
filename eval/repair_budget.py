"""Budget-matched, single-request repair trial. Keep all artifacts private."""

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from src.budget import actual_total, estimate
from src.engine import locate
from src.models import SYSTEM
from src.packing import pack
from src.workspace import digest

from .holdout import tasks
from .packing import halve
from .paired import MODELS, audit, capture, evaluate_patch, fingerprint, prepared

METHODS = ("halve", "joint")


def plan(task, trace, provider, method):
    error = "\n" + trace
    info, blocks = locate(task.files, error, "focused", "")
    payload = {"failure": error[:6000], "files": blocks}
    fixed = estimate(provider, {**payload, "files": []})["reserved"]
    full = estimate(provider, payload)["reserved"]
    limit = fixed + (full - fixed) * 75 // 100
    if method == "halve":
        selected = halve(task.files, error, info, payload, provider, limit)
    elif method == "joint":
        selected = pack(task.files, info, payload, provider, limit)
    else:
        raise ValueError("Unknown method")
    request = {**payload, "files": selected}
    reserved = estimate(provider, request)["reserved"] if selected else 0
    if reserved > limit:
        raise ValueError("Estimate over budget")
    return request, {
        "case": task.name,
        "method": method,
        "provider": provider,
        "limit": limit,
        "reserved": reserved,
        "snapshot": fingerprint(task.files),
        "hidden_hash": digest(task.hidden),
        "prompt_hash": fingerprint([SYSTEM, request]),
    }


def run_one(task, trace, provider, method, path, live):
    request, key = plan(task, trace, provider, method)
    if live:
        with path.open("x", encoding="utf8") as stream:
            row = capture(task, provider, request) if request["files"] else {"payload": request}
            json.dump({**row, **key}, stream, ensure_ascii=False, indent=2)
    return key


def score(task, baseline, trace, provider, method, record):
    request, key = plan(task, trace, provider, method)
    if any(record.get(k) != v for k, v in key.items()) or request != record.get("payload"):
        raise ValueError("Task, trace, model prompt or strategy changed")
    sent = bool(request["files"])
    meta = record.get("meta") or {}
    total = actual_total(meta) if sent else 0
    covered = all(
        any(b["path"] == e["path"] and e["old"] in b["text"] for b in request["files"])
        for e in task.gold
    )
    out = {
        **key,
        "sent": sent,
        "covered": covered,
        "total": total,
        "model": meta.get("served") or record.get("requested_model"),
        "over": total > key["limit"] if total is not None else None,
    }
    if not sent:
        return {**out, "status": "NO_FIT"}
    if "error" in record:
        return {**out, "status": "ERROR", "reason": record["error"]}
    if not record["answer"].get("edits"):
        return {**out, "status": "NEEDS_INPUT"}
    return evaluate_patch(task, baseline, request["files"], record["answer"], out)


def summarize(rows):
    for provider in MODELS:
        for method in METHODS:
            group = [r for r in rows if r["provider"] == provider and r["method"] == method]
            if not group:
                continue
            successes = sum(r["status"] == "VERIFIED" for r in group)
            missing = sum(r["total"] is None for r in group)
            total = sum(r["total"] or 0 for r in group)
            yield {
                "provider": provider,
                "method": method,
                "tasks": len(group),
                "covered": sum(r["covered"] for r in group),
                "sent": sum(r["sent"] for r in group),
                "visible": sum(r["status"] in ("VERIFIED", "HIDDEN_FAILED") for r in group),
                "verified": successes,
                "over": sum(r["over"] is True for r in group),
                "unknown": missing,
                "known_tokens": total,
                "per_success": round(total / successes, 1) if successes and not missing else None,
            }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["plan", "capture", "score"])
    parser.add_argument("--folder", type=Path, default=Path("runs/repair-budget"))
    parser.add_argument("--allow-api", action="store_true")
    parser.add_argument("--reviewed", action="store_true")
    args = parser.parse_args()
    live = args.action == "capture"
    if live:
        if not args.allow_api:
            parser.error("Use --allow-api for up to 16 synthetic requests")
        load_dotenv(Path(__file__).resolve().parents[1] / ".env")
        args.folder.mkdir(parents=True, exist_ok=True)
        if any(args.folder.glob("*.json")):
            parser.error("Use a new folder")
    if args.action == "score" and not args.reviewed:
        parser.error("Review the responses before --reviewed")
    rows = []
    for i, task in enumerate(tasks()):
        if args.action == "plan":
            audit(task)
        baseline, data = prepared(task)
        trace = data["failure"]
        for j, provider in enumerate(MODELS):
            for method in METHODS if (i + j) % 2 == 0 else reversed(METHODS):
                path = args.folder / f"{task.name}-{provider}-{method}.json"
                if args.action == "score":
                    row = score(
                        task, baseline, trace, provider, method, json.loads(path.read_text("utf8"))
                    )
                    rows.append(row)
                else:
                    row = run_one(task, trace, provider, method, path, live)
                print(json.dumps(row), flush=True)
    for result in summarize(rows):
        print(json.dumps(result))


if __name__ == "__main__":
    main()
