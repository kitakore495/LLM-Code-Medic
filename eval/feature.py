"""Review-first feature evaluation. The new acceptance checks stay local."""

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from src.diagnose_worker import chat_context
from src.edit import propose, verify
from src.models import DEFAULTS

ROOT = Path(__file__).resolve().parents[1] / "examples" / "feature"


def fixture():
    demo = json.loads((ROOT / "task.json").read_text("utf8"))
    blocks = chat_context(ROOT, "shipping_fee shipping_label", 6000)["sources"]
    refs = [{k: b[k] for k in ("path", "start", "end", "sha")} for b in blocks if b["editable"]]
    return {"task": demo["task"], "sources": refs, "checks": demo["checks"]}, demo


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["audit", "generate", "score"])
    parser.add_argument("--provider", choices=DEFAULTS)
    parser.add_argument("--folder", type=Path, default=Path("runs/feature"))
    parser.add_argument("--allow-api", action="store_true")
    parser.add_argument("--reviewed", action="store_true")
    args = parser.parse_args()
    req, demo = fixture()
    if args.action == "audit":
        for mode, edits in (("partial", demo["edits"][:1]), ("full", demo["edits"])):
            proposal = propose(ROOT, req, replay={"edits": edits})
            for checks in ([], req["checks"]):
                result = verify(ROOT, {**req, **proposal, "checks": checks}, trusted=True)
                print(
                    json.dumps(
                        {
                            "mode": mode,
                            "checks": len(checks),
                            "status": result["status"],
                            "acceptance": result.get("acceptance"),
                        }
                    )
                )
        return
    if args.action == "generate":
        if not args.allow_api:
            parser.error("Pass --allow-api to send the example task and selected sources")
        args.folder.mkdir(exist_ok=False, parents=True)
        load_dotenv(ROOT.parents[1] / ".env")
    elif not args.reviewed:
        parser.error("Inspect every edit and then pass --reviewed")
    for provider in DEFAULTS:
        if args.provider and args.provider != provider:
            continue
        file = args.folder / (provider + ".json")
        if args.action == "generate":
            try:
                proposal = propose(ROOT, req, provider=provider)
            except ValueError as exc:
                proposal = {"status": "ERROR", "reason": str(exc)}
            with file.open("x", encoding="utf8") as stream:
                json.dump(proposal, stream, indent=2, ensure_ascii=False)
            print(provider, proposal["status"], flush=True)
        else:
            proposal = json.loads(file.read_text("utf8"))
            if proposal["status"] != "PROPOSED":
                print(json.dumps({"provider": provider, "status": proposal["status"]}))
                continue
            result = verify(
                ROOT,
                {**req, "edits": proposal["edits"], "snapshot": proposal["snapshot"]},
                trusted=True,
            )
            print(
                json.dumps(
                    {
                        "provider": provider,
                        "meta": proposal["meta"],
                        "status": result["status"],
                        "baseline": result["baseline"]["cases"],
                        "candidate": result["attempts"][0]["check"]["cases"]
                        if result["attempts"]
                        else {},
                        "checks": result.get("acceptance"),
                        "reason": result.get("reason"),
                    }
                ),
                flush=True,
            )


if __name__ == "__main__":
    main()
