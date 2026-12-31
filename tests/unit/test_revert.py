import pytest

from src.engine import normalize_revert, repair
from src.workspace import apply_edits

PATH = "gate.py"
SOURCE = "def allowed(n):\n    return n >= 12\n"
FIRST = {
    "path": PATH,
    "old": "def allowed(n):",
    "new": "def allowed(n):\n    if n == 10: return True",
}
UNDO = {"path": PATH, "old": FIRST["new"], "new": FIRST["old"]}
REST = {"path": PATH, "old": "n >= 12", "new": "n >= 10"}


@pytest.mark.parametrize(
    "enable,limit,status", [(False, 10, "REJECTED"), (True, 10, "VERIFIED"), (True, 9, "REJECTED")]
)
def test_real_second_round(scratch, enable, limit, status):
    (scratch / PATH).write_text(SOURCE)
    (scratch / "test_gate.py").write_text(
        "from gate import allowed\n"
        "def test_lower(): assert allowed(10)\n"
        "def test_upper(): assert allowed(11)\n"
        "def test_negative(): assert not allowed(9)\n"
    )
    answers = [{"edits": [FIRST]}, {"edits": [UNDO, {**REST, "new": f"n >= {limit}"}]}]
    result = repair(
        scratch,
        "allowed",
        trusted=True,
        agent=True,
        replay=answers,
        attempts=2,
        normalize_undo=enable,
    )
    first, second = result["attempts"]
    assert len(first["delta"]["fixed"]) == 1
    assert result["status"] == status
    assert ("check" in second) == enable
    assert second.get("normalized_revert", False) == enable
    assert bool(result["changes"]) == (status == "VERIFIED")
    assert (scratch / PATH).read_text() == SOURCE
    if not enable:
        assert second["rejection"] == "candidate_base"
    elif limit == 9:
        assert second["delta"]["regressions"]
    else:
        assert result["changes"][0]["text"].splitlines() == SOURCE.replace("12", "10").splitlines()


def prove(edits, source=SOURCE, scope=None, first=None):
    files = {PATH: source}
    previous = apply_edits(files, {PATH}, [FIRST])
    blocks = [{"path": PATH, "text": scope or source, "editable": True}]
    return normalize_revert(files, blocks, first or [FIRST], previous, edits)


def test_crlf_and_reversed_order():
    answer, candidate, _ = prove([REST, UNDO], SOURCE.replace("\n", "\r\n"))
    assert answer == {"edits": [REST]}
    assert candidate[PATH] == "def allowed(n):\r\n    return n >= 10\r\n"


@pytest.mark.parametrize(
    "edits",
    [
        [UNDO],
        [UNDO, UNDO, REST],
        [UNDO, {**REST, "path": "test_gate.py"}],
        [UNDO, {**REST, "new": "!"}],
        [UNDO, REST, REST],
        [UNDO, None],
        [{**UNDO, "new": "def allowed(other):"}, REST],
        [UNDO, {**REST, "old": "n == 10"}],
        [UNDO, *([REST] * 12)],
        [UNDO, {**REST, "old": "def allowed(n):", "new": "def allowed(n=1):"}],
    ],
)
def test_refuse_ambiguous_or_invalid(edits):
    assert prove(edits) is None


def test_both_locations_must_be_visible_and_first_edit_single():
    assert prove([UNDO, REST], scope=FIRST["old"]) is None
    assert prove([UNDO, REST], scope=REST["old"]) is None
    assert prove([UNDO, REST], first=[FIRST, REST]) is None


def test_agent_required(scratch):
    with pytest.raises(ValueError, match="Agent"):
        repair(scratch, trusted=True, replay=[{}], normalize_undo=True)
