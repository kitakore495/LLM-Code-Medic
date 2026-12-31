"""Fixed query and trace controls for the six v10.2 tasks."""

import re

from .scope_trial import TARGETS

# Delete only the leading API identifier in the paired descriptions.
# Separately evaluate natural paraphrases with no traceback.
SYMPTOMS = {
    "fraction": "A value extremely close to two is printed as a mixed number ending in one over one.",
    "metric": "Formatting a measurement keeps an extra trailing zero when rounding across a power of ten.",
    "intword": "Spelling out very large quantities sometimes produces a thousand of the lower unit instead of one of the next.",
    "replace": "Changing one component of a release identifier loses its derived Python class.",
    "build": "Incrementing a textual build label leaves the label unchanged.",
    "legacy": "Advancing an old release candidate resets its counter and adds a dot.",
}
ARMS = ("base", "exact", "entry", "full")
CONDITIONS = (
    "named_trace",
    "blind_trace",
    "named_mask",
    "blind_mask",
    "named_only",
    "blind_only",
    "symptom",
    "source_only",
)


def inputs(case, trace):
    target = TARGETS[case.name][0]
    identifier, rest = case.query.split(" ", 1)
    if identifier.split(".")[-1] != target:
        raise ValueError("Expected one leading identifier")
    pattern = re.compile(r"\b" + re.escape(target) + r"\b", re.IGNORECASE)
    if pattern.search(rest) or pattern.search(SYMPTOMS[case.name]):
        raise ValueError("Unexpected target name in a blind query")
    trace = re.sub(r" in \d+(?:\.\d+)?s(?=\s*$)", " in 0.00s", trace)
    masked, count = pattern.subn(" ", trace)
    data = {}
    for suffix, evidence in (("trace", trace), ("mask", masked), ("only", "")):
        for prefix, query in (("named", case.query), ("blind", rest)):
            data[f"{prefix}_{suffix}"] = (query + "\n" + evidence)[:6000]
    data["symptom"] = data["source_only"] = SYMPTOMS[case.name]
    return data, count
