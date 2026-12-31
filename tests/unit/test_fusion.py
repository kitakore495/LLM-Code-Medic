import json
import random
from pathlib import Path

import pytest

from eval.fusion_trial import ARMS, SAVED
from src.engine import repair
from src.fusion import LIMIT, Candidate, choose, fuse, nominate


def test_exact_can_beat_first_choice_and_reject_overflow():
    files = {"x.py": "12345\nab\ncd\n"}
    pool = [Candidate("x.py", i, i, {str(i): v}) for i, v in enumerate((100, 70, 70), 1)]
    assert choose(files, pool, 6, mode="greedy") == 1
    assert choose(files, pool, 6) == 6
    assert choose(files, pool, 2) == 0
    with pytest.raises(ValueError):
        choose(files, pool * (LIMIT + 1), 1)


def test_channel_bonus_and_overlapping_cost():
    files = {"x.py": "a\nb\nc\n"}
    pool = [
        Candidate("x.py", i, i, {c: v})
        for i, (c, v) in enumerate([("a", 120), ("a", 60), ("b", 50)], 1)
    ]
    assert choose(files, pool, 4, mode="sum") == 3
    assert choose(files, pool, 4) == 5
    pool[0].end = 2
    assert choose(files, pool, 4) == 3


def test_compressed_cost_matches_independent_line_set_oracle():
    rng = random.Random(106)
    files = {p: "a\r\nb\n汉字\nlonger\n" for p in ("a.py", "b.py", "c.py")}
    for _ in range(60):
        pool = []
        for _ in range(6):
            a = rng.randint(1, 4)
            pool.append(
                Candidate(
                    rng.choice(list(files)),
                    a,
                    rng.randint(a, 4),
                    {rng.choice("abc"): rng.randint(1, 120)},
                )
            )
        cap = rng.randint(1, 26)
        options = []
        for mask in range(1 << len(pool)):
            picked = [item for i, item in enumerate(pool) if mask >> i & 1]
            if len({x.path for x in picked}) > 2:
                continue
            positions = {(x.path, i) for x in picked for i in range(x.start - 1, x.end)}
            cost = sum(len(files[p].splitlines(True)[i]) for p, i in positions)
            if cost <= cap:
                score = sum(sum(x.votes.values()) for x in picked)
                score += sum(max([0] + [x.votes.get(c, 0) for x in picked]) for c in "abc")
                options.append((score, -cost, -mask))
        assert choose(files, pool, cap, file_limit=2) == -max(options)[2]


def stream(files, path, start, end, symbols):
    lines = files[path].splitlines(True)
    return {"ranking": [{"path": path, "symbols": [{"start": a, "end": b} for a, b in symbols]}]}, [
        {
            "path": path,
            "start": start,
            "end": end,
            "text": "".join(lines[start - 1 : end]),
            "editable": True,
        }
    ]


def test_votes_are_deduplicated_and_partial_symbols_excluded():
    files = {"a.py": "a\nb\nc\nd\ne\n"}
    streams = {
        "joint": stream(files, "a.py", 1, 3, [(2, 3), (2, 3), (1, 4)]),
        "trace": stream(files, "a.py", 2, 4, [(2, 3), (3, 4)]),
    }
    pool = nominate(streams)
    assert len(pool) == 2 and pool[0].votes == {"joint": 120, "trace": 120}
    info, blocks = fuse(files, streams, 6)
    assert info["fusion"]["core_chars"] == 6
    assert len(blocks) == 1 and blocks[0]["text"] == "b\nc\nd\n"
    assert info["code_chars"] == 6


def test_fallback_and_readonly():
    files = {"x.py": "a\nb\n", "test_x.py": "a\n"}
    joint = stream(files, "x.py", 1, 2, [])
    test = stream(files, "test_x.py", 1, 1, [(1, 1)])
    info, b = fuse(files, {"joint": joint, "trace": test}, 4)
    assert info["fusion"]["fallback"] and b == joint[1]
    info, b = fuse(files, {"joint": stream(files, "x.py", 1, 2, [(1, 1)]), "trace": test}, 4)
    assert not next(x for x in b if x["path"] == "test_x.py")["editable"]


def test_real_repair_and_offline_cancellation():
    root = Path("examples/checkout")
    answers = json.loads((root / "retry.json").read_text("utf8"))
    result = repair(
        root, "delivery_fee", trusted=True, agent=True, attempts=2, replay=answers, fusion=True
    )
    assert result["status"] == "VERIFIED"
    assert result["fusion"]["selected"]
    cancelled = repair(
        root,
        "delivery_fee",
        trusted=True,
        agent=True,
        provider="deepseek",
        fusion=True,
        approve=lambda _: "cancel",
        generator=lambda *_: pytest.fail("sent before approval"),
    )
    assert cancelled["status"] == "CANCELLED"


def test_agent_required(scratch):
    with pytest.raises(ValueError, match="Agent"):
        repair(scratch, trusted=True, replay=[{}], fusion=True)


def test_paired_results():
    data = json.loads(SAVED.read_text("utf8"))
    assert len(data) == 6
    for case in data.values():
        assert len(case) == 30
        for key, row in case.items():
            assert set(row) == set(ARMS)
            assert all(0 <= v[2] <= int(key.split("/")[1]) for v in row.values())
    assert sum(r["symptom_mask/6000"]["balanced"][0] for r in data.values()) == 5
