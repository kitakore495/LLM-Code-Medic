"""Offline estimates by default. --live sends two or three synthetic requests per provider."""

import argparse
import json
from pathlib import Path

import httpx
from dotenv import load_dotenv

from src.budget import estimate
from src.models import SYSTEM, connection, serialize


def samples():
    code = "def fee(total):\n    return 0 if total > 100 else 5\n"
    for label, error, n in [
        ("short", "AssertionError: fee(100) == 5, expected 0", 1),
        ("code", "AssertionError: fee(100) == 5, expected 0", 30),
        ("mixed", "订单满一百元应免运费，但实际返回五元。\n" * 20, 10),
    ]:
        yield (
            label,
            {
                "failure": error,
                "files": [
                    {
                        "path": "shop.py",
                        "editable": True,
                        "text": "".join(code.replace("fee(", f"fee{i}(") for i in range(n)),
                    }
                ],
            },
        )


def validation():
    files = [
        {
            "path": "src/order.py",
            "editable": True,
            "text": "def normalize(values):\n    return sorted({v.strip().lower() for v in values if v})\n",
        },
        {
            "path": "tests/test_order.py",
            "editable": False,
            "text": "def test_blank():\n    assert normalize(['  ', 'A', 'a']) == ['a']\n",
        },
    ]
    data = {
        "failure": "tests/test_order.py:2: AssertionError: assert ['', 'a'] == ['a']\n空白行需要过滤",
        "files": files,
    }
    yield "two_files", data
    yield (
        "retry",
        {
            **data,
            "feedback": {
                "previous_edits": [{"path": "src/order.py", "old": "if v", "new": "if v != ''"}],
                "cases": {"remaining": ["tests/test_order.py::test_blank"]},
                "result": "AssertionError: unexpected empty string",
            },
        },
    )


def measure(provider, payload):
    prompt = serialize(payload)
    base, key, model, _, options = connection(provider, prompt)
    response = httpx.post(
        base + "/chat/completions",
        headers={"Authorization": "Bearer " + key},
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
            "max_tokens": 128,
            **options,
        },
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    return {
        "served": data.get("model"),
        "actual": data["usage"]["prompt_tokens"],
        "total": data["usage"].get("total_tokens"),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--validation", action="store_true")
    args = parser.parse_args()
    if args.live:
        load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    for provider in ("deepseek", "gemini"):
        for label, payload in validation() if args.validation else samples():
            quote = estimate(provider, payload)
            row = {
                "provider": provider,
                "case": label,
                "model": quote["model"],
                "predicted": quote["input"],
            }
            if args.live:
                try:
                    row.update(measure(provider, payload))
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                    row["error"] = type(exc).__name__
                    if isinstance(exc, httpx.HTTPStatusError):
                        row["status"] = exc.response.status_code
                    print(json.dumps(row), flush=True)
                    break
            print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
