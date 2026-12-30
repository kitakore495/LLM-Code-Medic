from eval.decision_trial import prepare
from eval.second_round import compare, fingerprint, summarize
from src.agent import additional_ranges, references_candidate
from src.engine import repair


def block(path, start, end):
    return {"path": path, "start": start, "end": end}


def test_new_ranges_subtract_disjoint_and_overlapping_windows():
    sent = [block("a", 7, 9), block("a", 2, 4), block("a", 3, 5), block("b", 1, 8)]
    now = [block("a", 1, 12), block("b", 3, 4), block("c", 2, 7)]
    assert additional_ranges(sent, now) == ["a:1-1", "a:6-6", "a:10-12", "c:2-7"]
    assert additional_ranges(sent, [block("a", 2, 3)]) == []


def test_original_coordinates_only(scratch):
    answers = prepare(scratch, "insert")
    first = answers[0]["edits"][0]
    answers[1] = {"edits": [{"path": "gate.py", "old": first["new"], "new": first["old"]}]}
    result = repair(scratch, "open_gate", agent=True, trusted=True, replay=answers, attempts=2)
    assert result["status"] == "REJECTED"
    assert result["attempts"][1]["rejection"] == "candidate_base"
    assert "check" not in result["attempts"][1]
    assert not result["changes"]
    assert first["old"] in (scratch / "gate.py").read_text()


def test_wrong_snapshot_diagnostic_ignores_shared_or_invalid_text():
    original = {"p": "a\r\nb"}
    candidate = {"p": "a\r\nc"}
    for edits in (None, ["x"], [{"path": [], "old": "a"}], [{"path": "p", "old": "a"}]):
        assert not references_candidate(original, candidate, edits)
    assert references_candidate(original, candidate, [{"path": "p", "old": "a\nc"}])


def test_relocation_consent_matches_actual_payload(scratch):
    answers = prepare(scratch, "cross")
    calls = []
    quotes = []

    def approve(q):
        quotes.append(q)
        return "send" if len(quotes) == 1 else "cancel"

    def generate(provider, payload):
        calls.append(payload)
        return answers[0], {"usage": {"total_tokens": 100}}

    result = repair(
        scratch,
        "open_gate",
        agent=True,
        trusted=True,
        attempts=2,
        provider="deepseek",
        budget=120,
        approve=approve,
        generator=generate,
    )
    assert result["status"] == "CANCELLED" and len(calls) == 1
    assert "tariff.py:2-2" in quotes[1]["additional_ranges"]
    assert "additional_ranges" not in quotes[0]


def test_fingerprint_ignores_scope_and_time_but_not_failure():
    message = {"files": [], "failure": "a in 1.42s\n", "feedback": {"result": "b in 0.5s\n"}}
    assert fingerprint(message) == fingerprint({**message, "files": [1], "failure": "a in 5s\n"})
    assert fingerprint(message) != fingerprint({**message, "failure": "another failure"})


def test_only_second_round_uses_model_and_unseen_checks_are_absent(scratch):
    answers = prepare(scratch, "cross")

    class Fake:
        def __init__(self):
            self.requests = []
            self.received = []

        def __call__(self, provider, payload):
            assert "feedback" in payload
            assert "test_unseen" not in str(payload)
            self.received.append(payload)
            self.requests.append(str(len(self.received)))
            return answers[1], {"usage": {"total_tokens": 12}}

    fake = Fake()
    row = compare("cross", 120, scratch, fake)
    assert row["paired"] and len(fake.received) == 2
    assert row["fixed"]["scope"] != row["agent"]["scope"]
    assert row["fixed"]["status"] == "REJECTED"
    assert row["agent"]["accepted"] is True


def test_shared_response_counted_once_and_missing_pair_retained():
    arm = {"request": "same", "tokens": 93, "accepted": True, "tested": True}
    result = summarize([{"paired": True, "fixed": arm, "agent": arm}, {"paired": False}])
    assert result["unique_known_tokens"] == 93
    assert result["totals"]["fixed"]["tasks"] == 2
    assert result["totals"]["agent"]["accepted"] == 1
