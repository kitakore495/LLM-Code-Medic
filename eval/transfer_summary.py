"""Recompute counts from the public results without wheels, credentials or model replies."""

import json
from pathlib import Path

from .transfer import summarize

if __name__ == "__main__":
    data = json.loads(Path(__file__).with_name("transfer_v102.json").read_text("utf8"))
    print(json.dumps(summarize(data), indent=2))
