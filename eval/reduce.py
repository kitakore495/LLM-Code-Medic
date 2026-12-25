"""Offline search comparison with deterministic in-process oracles."""

import json
from time import perf_counter_ns

from src.reduce import minimize

CASES = [
    ("separated", list(range(64)), lambda x: 5 in x and 51 in x),
    ("adjacent", "x" * 28 + "!?" + "y" * 34, lambda x: "!?" in x),
    ("dense", "abcdefgh", lambda x: len(x) >= 7),
    ("nonmonotone", "abc", lambda x: len(x) in (0, 3)),
]


def main():
    for name, value, trigger in CASES:
        for linear in (True, False):

            def oracle(x, trigger=trigger):
                return "target" if trigger(x) else "ok"

            start = perf_counter_ns()
            result = minimize(value, oracle, linear=linear)
            elapsed = perf_counter_ns() - start
            out = result["value"]
            assert trigger(out)
            single = all(not trigger(out[:i] + out[i + 1 :]) for i in range(len(out)))
            assert result["status"] != "minimal" or single
            print(
                json.dumps(
                    dict(
                        case=name,
                        method="linear" if linear else "blocks",
                        elapsed_ns=elapsed,
                        one_minimal=single,
                        length=len(out),
                        **result,
                    )
                )
            )


if __name__ == "__main__":
    main()
