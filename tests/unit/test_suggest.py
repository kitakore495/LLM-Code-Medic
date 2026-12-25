import json
import sys
from unittest.mock import Mock

import pytest

from src import main, models, suggest


@pytest.mark.parametrize(
    "value", ["", "x" * 501, "abc\ndef", "password=never-send", "api_key='example'"]
)
def test_denied_before_request(value, monkeypatch):
    request = Mock()
    monkeypatch.setattr(suggest, "request_json", request)
    with pytest.raises(ValueError):
        suggest.suggest("deepseek", [value])
    request.assert_not_called()


@pytest.mark.parametrize(
    "groups", [None, [], [[]], [["a/b"]], [["a;exit"]], [["a"] * 9], [[23]], ["str"]]
)
def test_untrusted_suggestions(groups):
    with pytest.raises(ValueError):
        suggest.validate(groups, 1)


def test_english_terms_only(monkeypatch):
    request = Mock(return_value=({"terms": [["fee", "delivery", "fee"]], "edits": [{}]}, {}))
    monkeypatch.setattr(suggest, "request_json", request)
    terms, _ = suggest.suggest("gemini", ["运费多收了"])
    assert terms == [["fee", "delivery"]]
    assert request.call_args.args[1] == {"descriptions": ["运费多收了"]}


def test_other_provider_key_never_sent(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "other-credential")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake-credential")
    post = Mock()
    monkeypatch.setattr(models.httpx, "post", post)
    with pytest.raises(ValueError):
        suggest.suggest("deepseek", ["other-credential"])
    post.assert_not_called()


def test_cli_consent_and_no_repository(monkeypatch, capsys):
    request = Mock(return_value=([["delivery", "fee"]], {}))
    monkeypatch.setattr(main, "suggest", request)
    monkeypatch.setattr(main, "load_dotenv", Mock())
    args = ["medic", "suggest", "--provider", "deepseek", "--error", "运费多收了"]
    for argv in (args, [*args[:2], "examples/checkout", *args[2:], "--send-description"]):
        monkeypatch.setattr(sys, "argv", argv)
        assert main.main() == 1
    request.assert_not_called()
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", [*args, "--send-description"])
    assert main.main() == 0
    assert json.loads(capsys.readouterr().out)["terms"] == ["delivery", "fee"]
