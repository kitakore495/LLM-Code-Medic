from unittest.mock import Mock

import pytest

from src import inline

REQUEST = {"provider": "deepseek", "prefix": "def f(x):\n    return x", "suffix": "\n"}


def test_completion_budget_and_payload(monkeypatch):
    call = Mock(return_value=({"insert": " + 1 "}, {"model": "fixture"}))
    monkeypatch.setattr(inline, "request_json", call)
    assert inline.complete(REQUEST)["insert"] == " + 1"
    assert call.call_args.args[1] == {"prefix": REQUEST["prefix"], "suffix": "\n"}
    assert call.call_args.kwargs == {"max_tokens": 384, "timeout": 15}


@pytest.mark.parametrize(
    "changes",
    [
        {"provider": "unknown"},
        {"prefix": "a" * 1801},
        {"suffix": "\n" * 601},
        {"prefix": "password = example\nx"},
        {"suffix": "\nAPI_KEY='example'"},
        {"prefix": "x\n    "},
        {"suffix": "rest"},
        {"file": "a.py"},
    ],
)
def test_reject_before_send(monkeypatch, changes):
    call = Mock()
    monkeypatch.setattr(inline, "request_json", call)
    with pytest.raises(ValueError):
        inline.complete({**REQUEST, **changes})
    call.assert_not_called()


@pytest.mark.parametrize("text", ["x\ny", "x; y", "a" * 161, "return x + 1", "\u202e", None])
def test_invalid_suggestions(monkeypatch, text):
    monkeypatch.setattr(inline, "request_json", Mock(return_value=({"insert": text}, {})))
    with pytest.raises(ValueError):
        inline.complete(REQUEST)
