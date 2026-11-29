"""D4/D6/D7 caps applied in code after the label is derived (docs/rubric.md, rule 5).

v1.5: the v1.4 Poor floor is reverted; the Poor condition now lives in `labeling.poor_permitted`
(weak closure AND (AV/visual failure OR minimal personal rapport)). Caps only ever lower a label.
"""

from __future__ import annotations

from dataclasses import dataclass

from classq.assess.facts import Facts
from classq.assess.schema import LABEL_ORDER


@dataclass
class CapResult:
    label: str
    cap: str | None  # the ceiling that applied, if it lowered the label
    reason: str | None


def compute_cap(facts: Facts) -> tuple[str, str] | None:
    """Return (ceiling label, reason) or None if no cap applies."""
    fl = facts.flags
    d6_fail, d7_fail, d4_weak = fl.get("d6_fail"), fl.get("d7_fail"), fl.get("d4_weak")
    reasons: list[str] = []
    if d6_fail:
        reasons.append("visual failure (" + "; ".join(facts.d6_fail_reasons) + ")")
    if d7_fail:
        reasons.append(f"repeated tutor-side AV trouble after minute 5 ({len(facts.d7_times)} cues)")
    if (d6_fail and d7_fail) or ((d6_fail or d7_fail) and d4_weak):
        if d4_weak:
            reasons.append("weak closing (no homework, at most one of recap/preview/goodbye)")
        return "Poor", " + ".join(reasons)
    if d6_fail or d7_fail:
        return "Average", " + ".join(reasons)
    if fl.get("d6_issue"):
        # rubric rule 3 / findings signal 4: a single visual issue places a class at Average.
        return "Average", "visual issue (" + "; ".join(facts.d6_issue_reasons) + ")"
    return None


def apply_caps(label: str, facts: Facts) -> CapResult:
    cap = compute_cap(facts)
    if cap is not None:
        ceiling, reason = cap
        if LABEL_ORDER.index(label) > LABEL_ORDER.index(ceiling):
            return CapResult(ceiling, ceiling, reason)
    return CapResult(label, None, None)
