import json

import pytest

from src import doctor


@pytest.fixture
def clean(scratch, monkeypatch):
    monkeypatch.setattr(doctor, "ROOT", scratch)
    for p in ("DEEPSEEK", "GEMINI"):
        monkeypatch.delenv(p + "_API_KEY", raising=False)
        monkeypatch.delenv("MEDIC_" + p + "_MODEL", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_BASE", raising=False)
    monkeypatch.delenv("MEDIC_GEMINI_EFFORT", raising=False)


def test_offline_ready(clean):
    report = doctor.inspect_engine()
    assert report["ready"]
    assert all(item["state"] == "missing" for item in report["providers"].values())


def test_doctor_never_echoes_environment(clean, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "private-example")
    monkeypatch.setenv("MEDIC_DEEPSEEK_MODEL", "private-model")
    report = doctor.inspect_engine()
    assert "private" not in json.dumps(report)
    assert report["providers"]["deepseek"] == {"state": "configured", "model": "custom"}
    monkeypatch.setenv("DEEPSEEK_API_BASE", "https://example.invalid")
    assert doctor.inspect_engine()["providers"]["deepseek"]["state"] == "invalid"


def test_missing_dependencies(clean, monkeypatch):
    monkeypatch.setattr(doctor, "find_spec", lambda name: name != "pytest" or None)
    report = doctor.inspect_engine()
    assert report["missing"] == ["pytest"]
    assert not report["ready"]


def test_packaged_self_test_is_offline(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("self-test must not request a model")

    monkeypatch.setattr("src.engine.generate", unexpected)
    assert doctor.self_test(doctor.ROOT) == {
        "ok": True,
        "rounds": 2,
        "failed_before": 2,
        "passed_after": 4,
        "files": 2,
        "intact": True,
    }


def test_failed_self_test_never_rebinds(clean, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["doctor", "--bind", "--self-test"])
    monkeypatch.setattr(doctor, "bind", lambda *_: pytest.fail("must preserve binding"))
    with pytest.raises(SystemExit) as stopped:
        doctor.main()
    assert stopped.value.code == 1
    assert not json.loads(capsys.readouterr().out)["ready"]


def test_rebind(scratch):
    home = scratch / "user"
    for name in ["first", "路径 with spaces"]:
        root = scratch / name
        doctor.bind(root, home)
        data = json.loads((home / ".llm-code-medic/engine.json").read_text("utf8"))
        assert data == {"version": doctor.VERSION, "engine": str(root.resolve())}
