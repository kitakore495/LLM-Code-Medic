from pathlib import Path
from unittest.mock import Mock

import pytest

from src import engine
from src.budget import estimate
from src.packing import Option, choose, pack, window

ROOT = Path(__file__).resolve().parents[2] / "examples/checkout"
BASE = {"cases": {"a": "failure"}, "exit": 1, "trace": "delivery_fee receipt"}


def option(name, gain, cost, calls=(), editable=True):
    return Option(name, [{"editable": editable}], cost, gain, False, set(calls))


def test_joint_keeps_callee():
    groups = [
        [option("caller", 100, 5, ["callee"])],
        [option("callee", 10, 4)],
        [option("other", 40, 4)],
    ]
    assert [x.path for x in choose(groups, 9, "joint")] == ["caller", "callee"]
    assert [x.path for x in choose(groups, 9, "independent")] == ["caller", "other"]
    assert choose([[option("test", 100, 1, editable=False)]], 20, "joint") == []


def test_mutually_exclusive_and_ties():
    groups = [[option("a", 10, 10), option("a", 7, 3)], [option("b", 3, 5)]]
    selected = choose(groups, 13, "joint")
    assert len(selected) == 2 and sum(x.cost for x in selected) == 8


def test_window_preserves_positions():
    block = {"start": 11, "end": 18, "text": "a\nb\nc\nd\ne\nf\ng\nh\n"}
    assert window([block], 18) == [{"start": 14, "end": 18, "text": "d\ne\nf\ng\nh\n"}]


@pytest.mark.parametrize("provider", ["deepseek", "gemini"])
def test_exact_capacity_with_json_escaping(provider):
    files = {"a.py": 'x="汉字\\n💡"\n', "b.py": "x=1\n", "c.py": "x=9\n"}
    blocks = [
        {"path": p, "text": text, "editable": True, "start": 1, "end": 1}
        for p, text in files.items()
    ]
    info = {
        "ranking": [
            {"path": b["path"], "score": s} for b, s in zip(blocks, [10, 5, 1], strict=True)
        ]
    }
    payload = {"failure": "中文", "files": blocks}
    boundary = estimate(provider, {**payload, "files": blocks[:2]})["reserved"]
    assert pack(files, info, payload, provider, boundary) == blocks[:2]
    assert pack(files, info, payload, provider, boundary - 1) != blocks[:2]
    assert pack(files, info, payload, provider, 1) == []
    assert pack(files, info, payload, provider, 100000) == blocks


def test_requote_and_cancel(monkeypatch):
    model = Mock()
    monkeypatch.setattr(engine, "generate", model)
    monkeypatch.setattr(engine, "run_tests", Mock(return_value=BASE))
    quotes = []

    def decide(q):
        quotes.append(q)
        return "fit" if q["over"] else "cancel"

    result = engine.repair(
        ROOT, provider="deepseek", trusted=True, approve=decide, token_budget=3000
    )
    assert result["status"] == "CANCELLED"
    assert len(quotes) == 2
    assert quotes[0]["reserved"] > 3000 >= quotes[1]["reserved"]
    assert quotes[1]["packed"]["before"] == quotes[0]["reserved"]
    model.assert_not_called()


def test_no_fit_stops(monkeypatch):
    model = Mock()
    monkeypatch.setattr(engine, "generate", model)
    monkeypatch.setattr(engine, "run_tests", Mock(return_value=BASE))
    result = engine.repair(ROOT, provider="gemini", trusted=True, fit_context=True, token_budget=1)
    assert result["status"] == "BUDGET"
    model.assert_not_called()


def test_patch_outside_selected_context_rejected(monkeypatch):
    monkeypatch.setattr(engine, "run_tests", Mock(return_value=BASE))

    def respond(provider, payload):
        assert estimate(provider, payload)["reserved"] <= 2850
        path = next(
            p
            for p in ("shop/rates.py", "shop/receipt.py", "shop/quote.py")
            if not any(b["path"] == p for b in payload["files"])
        )
        text = (ROOT / path).read_text()
        return {"edits": [{"path": path, "old": text, "new": "pass\n"}]}, {}

    model = Mock(side_effect=respond)
    monkeypatch.setattr(engine, "generate", model)
    result = engine.repair(
        ROOT, provider="gemini", trusted=True, fit_context=True, token_budget=2850
    )
    assert result["status"] == "REJECTED"
    assert model.call_count == 1
