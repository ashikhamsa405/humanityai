"""classq.assess: hybrid scoring of a ClassEvidence into an Assessment.

Pipeline: deterministic facts (code) -> one compact Groq verdict call -> pydantic-validated
verdict -> evidence verification -> D4/D6/D7 caps (code) -> Assessment.

Public API:
    assess(evidence, *, exclude_calibration_batch=None) -> Assessment
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from classq.assess import config as cfg
from classq.assess.caps import apply_caps
from classq.assess.client import AssessmentError, call_verdict
from classq.assess.facts import Facts, compute_facts, min_conf
from classq.assess.labeling import derive_label
from classq.assess.prompt import build_messages, estimate_tokens, load_calibration, select_calibration
from classq.assess.schema import LABEL_ORDER, Assessment, DimensionScore, Observation
from classq.assess.verify import EvidenceIndex, is_specific, verify_observations
from classq.evidence import ClassEvidence

__all__ = ["assess", "Assessment", "AssessmentError", "cache_key", "load_evidence"]


def load_evidence(path: str | Path) -> ClassEvidence:
    return ClassEvidence.model_validate_json(Path(path).read_text(encoding="utf-8"))


def cache_key(evidence: ClassEvidence, calibration_text: str, run: int = 0) -> str:
    h = hashlib.sha256()
    h.update(cfg.PROMPT_VERSION.encode())
    h.update("|".join(cfg.MODEL_CHAIN).encode())
    h.update(json.dumps(evidence.model_dump(mode="json"), sort_keys=True).encode())
    h.update(calibration_text.encode())
    h.update(str(run).encode())
    return h.hexdigest()[:24]


def _fact_observations(facts: Facts, existing: list[Observation]) -> list[Observation]:
    """Deterministic, evidence-anchored observations used only to top up to 5 after verification."""
    have = {o.dimension for o in existing}
    out: list[Observation] = []
    n = facts.numbers
    if "D7" not in have and facts.flags.get("d7_fail"):
        out.append(Observation(
            dimension="D7", polarity="weakness",
            evidence=f"{int(n.get('tutor_av_cues_after_5min', 0))} tutor-side AV-trouble cues after minute 5",
            timestamp=facts.d7_times[0] if facts.d7_times else None,
            suggestion="Run an audio/video check with a test call before class and use a wired headset so "
                       "teaching time is not lost to 'can you hear me?' interruptions.",
        ))
    if "D6" not in have and (facts.d6_fail_reasons or facts.d6_issue_reasons):
        reason = (facts.d6_fail_reasons or facts.d6_issue_reasons)[0]
        out.append(Observation(
            dimension="D6", polarity="weakness", evidence=f"Frame analysis: {reason}", timestamp=None,
            suggestion="Keep the camera on with the face front-lit (lamp or window in front, not behind) and "
                       "the branded virtual background enabled for the whole class, including during screen share.",
        ))
    if "D4" not in have and "closing_elements" in n:
        k = int(n["closing_elements"])
        out.append(Observation(
            dimension="D4", polarity="weakness" if k <= 2 else "strength",
            evidence=f"{k} of 4 closing elements (recap, homework, next-class preview, goodbye) found",
            timestamp=None,
            suggestion=None if k > 2 else "Reserve the last 5 minutes for a two-question recap, set a specific "
                                          "homework puzzle set, preview the next topic and say goodbye to the group.",
        ))
    return out


def assess(
    evidence: ClassEvidence,
    *,
    exclude_calibration_batch: str | None = None,
    use_cache: bool = True,
    run: int = 0,
    client=None,
) -> Assessment:
    """Assess one class.

    exclude_calibration_batch: leave-one-out key, e.g. "B491_2026-06-29" (the data/raw folder name);
        its calibration paragraph is removed from the prompt. A bare batch ("B435") removes all of its dates.
    use_cache / run: results are cached under data/cache/assess/ by evidence hash + prompt version +
        calibration set + run index; pass a different `run` to get an independent repeat.
    client: injectable Groq-compatible client (tests).
    """
    if isinstance(evidence, dict):
        evidence = ClassEvidence.model_validate(evidence)
    facts = compute_facts(evidence)
    calibration = select_calibration(load_calibration(), exclude_calibration_batch)
    messages = build_messages(evidence, facts, calibration)
    key = cache_key(evidence, messages[1]["content"].split("FACTS (")[0], run)
    cache_path = cfg.CACHE_DIR / f"{key}.json"
    if use_cache and cache_path.exists():
        return Assessment.model_validate_json(cache_path.read_text(encoding="utf-8"))

    est = estimate_tokens(messages)
    if est > cfg.MAX_INPUT_TOKENS:
        raise AssessmentError(f"prompt estimate {est} tokens exceeds the {cfg.MAX_INPUT_TOKENS} budget")
    result = call_verdict(
        messages, client=client, est_input_tokens=est,
        log_context={"cache_key": key, "exclude_calibration_batch": exclude_calibration_batch, "run": run,
                     "recording_id": evidence.recording_id},
    )
    v = result.verdict
    limitations: list[str] = list(v.limitations)
    if evidence.transcript_source == "vtt":  # drop model claims that contradict the evidence source
        limitations = [lim for lim in limitations if not re.search(r"\b(ASR|speech recognition)\b", lim, re.I)]

    # ---- evidence verification
    index = EvidenceIndex(evidence, facts)
    observations, notes = verify_observations(v.observations, index)
    if notes:
        limitations.append(f"Evidence check: {len(v.observations) - len(observations)} of {len(v.observations)} "
                           "model observations dropped and some details removed because they could not be "
                           "matched to the evidence.")
    if len(observations) < 5:
        observations += _fact_observations(facts, observations)[: 5 - len(observations)]
    observations = observations[:10]

    # ---- label: derived in code from the dimension scores, then caps (code)
    scores = {d.dimension: d.score for d in v.dimension_scores}
    derived, why = derive_label(scores, facts)
    capped = apply_caps(derived, facts)
    summary = f"{capped.label}: {why}." if not capped.cap else f"{capped.label}:"
    if capped.cap:
        summary += f" Dimension scores point to {derived}, capped to {capped.label} by rule: {capped.reason}."
    summary += " " + v.summary.strip()

    # ---- confidence
    confidence = min_conf(v.confidence, facts.confidence_ceiling)
    gap = abs(LABEL_ORDER.index(v.label) - LABEL_ORDER.index(derived))
    if gap >= 2:
        confidence = min_conf(confidence, "low")
        limitations.append(f"The model's holistic impression ({v.label}) differs by {gap} levels from the label "
                           f"derived from its own dimension scores ({derived}); treat the verdict with caution.")
    elif gap == 1:
        confidence = min_conf(confidence, "medium")
    for note in facts.reliability_notes:
        if note not in limitations:
            limitations.append(note)
    if result.fell_back:
        limitations.append(f"Primary model unavailable (rate limit/outage); fallback model {result.model} was used.")
        confidence = min_conf(confidence, "medium")
    specific = sum(is_specific(o) for o in observations)
    if observations and specific / len(observations) < 0.8:
        confidence = min_conf(confidence, "medium")

    dims: list[DimensionScore] = list(v.dimension_scores)
    assessment = Assessment(
        label=capped.label,  # type: ignore[arg-type]
        confidence=confidence,  # type: ignore[arg-type]
        summary=summary,
        dimension_scores=dims,
        observations=observations,
        limitations=limitations,
        model_used=(f"{result.model} (FALLBACK: primary {cfg.PRIMARY_MODEL} unavailable)"
                    if result.fell_back else result.model),
    )
    # Fallback results are never cached: a later call should get the primary model's verdict.
    if use_cache and not result.fell_back:
        cfg.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(assessment.model_dump_json(indent=2), encoding="utf-8")
    return assessment
