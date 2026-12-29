from itertools import permutations

import pytest

from src.bindings import Site
from src.diagnose_worker import preview
from src.graph_context import choose

FILES = {
    "view.py": "from api import render as show\ndef ticket(): return show()\n",
    "api.py": "from calc import price\n@audit\ndef render(): return price()\n",
    "calc.py": "def price(): return 1\n",
    "alt.py": "from api import render\ndef unrelated(): return render()\n",
}


def search(files=FILES, query="ticket", budget=600, hops=2):
    return preview(files, query, budget, exact=True, graph_hops=hops)


def picked(result):
    return {
        s["name"]: s["route"]
        for block in result["sources"]
        for s in block["symbols"]
        if s.get("route")
    }


def test_paths_do_not_switch_direction_at_shared_targets():
    assert picked(search(hops=0)) == {}
    assert picked(search(hops=1)) == {"render": "1 跳 · ticket 调用 render"}
    assert picked(search()) == {
        "render": "1 跳 · ticket 调用 render",
        "price": "2 跳 · render 调用 price",
    }
    assert set(picked(search(query="price"))) == {"render", "ticket", "unrelated"}


@pytest.mark.parametrize("budget", [1, 10, 40, 65, 90, 110, 135, 160, 210, 600])
def test_output_budget_and_connected_complete_spans(budget):
    result = search(budget=budget)
    assert sum(len(s["text"]) for s in result["sources"]) == result["code_chars"] <= budget
    selected = picked(result)
    if "price" in selected:
        assert "render" in selected
    if selected:
        assert all(sym["complete"] for s in result["sources"] for sym in s["symbols"])
        assert any("@audit" in s["text"] for s in result["sources"])


def test_no_unverified_seed_or_sensitive_content():
    for files, query in [
        (FILES | {"duplicate.py": "def ticket(): pass"}, "ticket"),
        (FILES | {"api.py": "password='sample'\ndef render(): pass"}, "ticket"),
        (
            FILES | {"view.py": "from api import render\ndef ticket(render): return render()"},
            "ticket",
        ),
        (FILES, "no_such_symbol"),
    ]:
        assert search(files, query)["sources"] == search(files, query, hops=0)["sources"]


def test_reorder_cycle_and_rebinding():
    repo = FILES | {"calc.py": "from view import ticket\ndef price(): return ticket()"}
    expected = search(repo)["sources"]
    for paths in permutations(repo):
        assert search({p: repo[p] for p in paths})["sources"] == expected
    changed = FILES | {"api.py": "def render(): return 0"}
    assert set(picked(search(changed))) == {"render"}
    assert "price" in picked(search())


def test_dependency_constrained_packing_and_file_cap():
    # Greedy by total gain selects the expensive leaf, but two smaller nodes win.
    def option(path, price, value, required=0):
        return Site(path, 1, "f"), {}, price, value, required

    options = [option("a", 6, 9), option("b", 3, 6), option("c", 3, 6, 2)]
    assert choose(options, 6, {"root"}, 3) == 6
    assert choose(options, 6, {"root"}, 2) == 1
    assert choose([option("a", 10, 1), option("b", 1, 20, 1)], 5, set(), 3) == 0


def test_twelve_fragment_limit_and_fanout():
    files = {"main.py": "from ops import *\n"}
    names = [f"item{i}" for i in range(20)]
    files["main.py"] = (
        "from ops import "
        + ",".join(names)
        + "\ndef start_here():\n"
        + "".join(f"    {n}()\n" for n in names)
    )
    files["ops.py"] = ("# spacer\n" * 100).join(f"def {n}(): pass\n" for n in names)
    r = search(files, "start_here", 2000)
    assert len(r["sources"]) <= 12
    assert len(picked(r)) == 11
    assert len(r["index"]["routes"]) == 11
