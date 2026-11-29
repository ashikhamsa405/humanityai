"""Deterministic overall label from the model's dimension scores (v1.5).

The model scores D1-D7 (1-4) and writes rationales/observations; the final label is derived here
so that small wording changes between runs do not flip the label. The model's own holistic label is
kept only as a consistency check (a 2+ level disagreement lowers confidence).

Rule (docs/rubric.md combination rules + docs/findings.md signals; evaluated top-down). S is the
unweighted mean of D1..D5 (teaching dimensions; D6/D7 act only through caps). A mean is used rather than
all-must-pass gates because a single dimension moving by one point between runs should move the label
by at most one level. Thresholds follow the score anchors (3 = adequate/good):

1. Poor      if `poor_permitted` (code facts: weak closure AND (D6/D7 failure OR <= 1 personal question
             in the first 10 min)) and S < 2.5.
2. Excellent if D1 = 4 (strong personal rapport: findings signal 1) and S >= 3.0.
3. Good      if S >= 2.6 (mostly adequate-or-better: e.g. a transactional but structured opening D1 = 3,
             solid teaching and closing) and D5 >= 2.
4. Average   otherwise.
Then D6/D7 caps (caps.py) apply on top (a single visual issue caps at Average).

One-to-one classes: group-inclusion requirements on D2 are treated as met (D2 is judged on the single
student's turns by the model, and the table does not penalise a low D2 there).
"""

from __future__ import annotations

from classq.assess.facts import Facts


def _mean(xs: list[int]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def poor_permitted(facts: Facts) -> bool:
    """Poor needs weak closure (no homework, <= 1 of recap/preview/goodbye) AND either an AV/visual
    failure or minimal personal rapport (findings signals 1-4). Low warmth alone never qualifies."""
    fl = facts.flags
    return bool(fl.get("d4_weak")) and bool(fl.get("d6_fail") or fl.get("d7_fail") or fl.get("d1_weak_rapport"))


def derive_label(scores: dict[str, int], facts: Facts) -> tuple[str, str]:
    """Return (label, short reason) from D1..D7 scores and code facts."""
    d = {k: int(scores.get(k, 2)) for k in ("D1", "D2", "D3", "D4", "D5", "D6", "D7")}
    one_to_one = bool(facts.flags.get("one_to_one"))
    d2_eff = max(d["D2"], 3) if one_to_one else d["D2"]
    teach_mean = _mean([d["D1"], d2_eff, d["D3"], d["D4"], d["D5"]])

    s = f"mean D1-D5 score {teach_mean:.1f}/4"
    if poor_permitted(facts) and teach_mean < 2.5:
        return "Poor", f"weak closing together with minimal rapport or an AV/visual failure ({s})"
    if d["D1"] == 4 and teach_mean >= 3.0:
        return "Excellent", f"strong personal rapport and consistently good teaching ({s})"
    if teach_mean >= 2.6 and d["D5"] >= 2:
        return "Good", f"mostly solid opening, inclusion, teaching and closing ({s})"
    return "Average", f"competent class with gaps in opening, inclusion, closing or warmth ({s})"
