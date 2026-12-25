import json
from unittest.mock import MagicMock

import httpx
import pytest

from src import chat

REQ = {"provider": "deepseek", "messages": [{"role": "user", "content": "hello"}]}


def part(content):
    return "data: " + json.dumps({"choices": [{"delta": {"content": content}}]})


@pytest.fixture
def online(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sample-key")
    monkeypatch.delenv("DEEPSEEK_API_BASE", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "other-key")
    mock = MagicMock()
    monkeypatch.setattr(chat.httpx, "stream", mock)
    return mock


@pytest.mark.parametrize("provider", ["deepseek", "gemini"])
def test_stream(online, provider):
    response = online.return_value.__enter__.return_value
    response.status_code = 200
    response.iter_lines.return_value = [
        ": ready",
        "",
        part("中文"),
        'data: {"choices":[{"delta":{"reasoning_content":"ignored"}}]}',
        part("🚀"),
        'data: {"choices":[],"usage":{}}',
        "data: [DONE]",
    ]
    result = list(chat.chat({**REQ, "provider": provider}))
    assert [d["type"] for d in result] == ["delta", "delta", "done"]
    assert "".join(d.get("text", "") for d in result) == "中文🚀"
    options = online.call_args.kwargs["json"]
    assert options["stream"] and options["messages"][1:] == REQ["messages"]
    assert "response_format" not in options and "tools" not in options


@pytest.mark.parametrize(
    "bad",
    [
        [],
        [part("half")],
        ["data: [DONE]"],
        ["data: bad"],
        ["data: {}"],
        [part(3)],
        [part("x" * 12001)],
        ['data: {"choices":[{"finish_reason":"length"}]}'],
    ],
)
def test_no_silent_partial_success(bad):
    with pytest.raises(ValueError):
        list(chat.tokens(bad))


@pytest.mark.parametrize(
    "content",
    ["password='dummy'", "access_token=fake", "other-key", "sample-key", " ", "x" * 12001],
)
def test_reject_before_network(online, content):
    with pytest.raises(ValueError):
        list(chat.chat({**REQ, "messages": [{"role": "user", "content": content}]}))
    online.assert_not_called()


@pytest.mark.parametrize(
    "bad",
    [
        {"path": "repo"},
        {"provider": "unknown"},
        {"messages": []},
        {"messages": [{"role": "system", "content": "x"}]},
        {"messages": REQ["messages"] * 7},
    ],
)
def test_only_explicit_context(online, bad):
    with pytest.raises(ValueError):
        list(chat.chat({**REQ, **bad}))
    online.assert_not_called()


def test_history_budget(online):
    messages = [{"role": r, "content": "a" * 9000} for r in ("user", "assistant", "user")]
    with pytest.raises(ValueError):
        list(chat.chat({**REQ, "messages": messages}))
    online.assert_not_called()


def test_provider_failure_redacted(online):
    online.side_effect = httpx.ReadTimeout("credentials")
    with pytest.raises(ValueError) as err:
        list(chat.chat(REQ))
    assert "credentials" not in str(err.value)
