"""Offline tests for classq.assess (the Groq client is mocked; no network)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from classq.assess import assess
from classq.assess import config as cfg
from classq.assess.caps import apply_caps
from classq.assess.labeling import derive_label, poor_permitted
from classq.assess.client import call_verdict
from classq.assess.facts import compute_facts
from classq.assess.prompt import assert_clean, build_messages, load_calibration, select_calibration
from classq.assess.schema import LLMVerdict, Observation
from classq.assess.verify import EvidenceIndex, is_specific, verify_observations
from classq.evidence import ClassEvidence


# ----------------------------------------------------------------- fixtures / helpers
def make_evidence(**over) -> ClassEvidence:
    data = {
        "recording_id": "synthetic0001",
        "duration_s": 3000.0,
        "transcript_source": "vtt",
        "language_notes": "english",
        "participants": {"tutor": "TUTOR", "students": ["S1", "S2", "S3"]},
        "opening_excerpt": (
            "[00:30] TUTOR: Hello S1, how are you? How was your day at school?\n"
            "[00:50] S1: Good, we had a sports day.\n"
            "[01:10] TUTOR: Nice! S2, what did you do this weekend?\n"
            "[02:00] TUTOR: In the last class we learned forks.\n"
            "[03:00] TUTOR: Today we will learn about pins."
        ),
        "closing_excerpt": (
            "[46:00] TUTOR: So what did we learn today? S3?\n"
            "[46:20] S3: A pin stops the piece from moving.\n"
            "[47:00] TUTOR: Your homework is the three puzzles I shared.\n"
            "[48:00] TUTOR: Next class we do skewers. Bye everyone, take care!"
        ),
        "metrics": {
            "homework_mentions": [{"t": "47:00", "text": "Your homework is the three puzzles I shared.",
                                   "speaker": "TUTOR"}],
            "av_issue_cues": [],
            "closing_elements": {
                "count": 4, "window_start": "40:00",
                "recap": [{"t": "46:00", "text": "So what did we learn today? S3?", "speaker": "TUTOR"}],
                "homework": [{"t": "47:00", "text": "Your homework is the three puzzles I shared.",
                              "speaker": "TUTOR"}],
                "preview": [{"t": "48:00", "text": "Next class we do skewers.", "speaker": "TUTOR"}],
                "goodbye": [{"t": "48:00", "text": "Bye everyone, take care!", "speaker": "TUTOR"}],
            },
            "personal_questions_first10": {"count": 2, "items": [
                {"t": "00:30", "text": "How was your day at school?", "speaker": "TUTOR"},
                {"t": "01:10", "text": "S2, what did you do this weekend?", "speaker": "TUTOR"}]},
            "student_wpm": 25.0,
            "students_addressed_by_tutor": ["S1", "S2", "S3"],
            "student_turns": {"S1": 10, "S2": 8, "S3": 7},
            "pitch_std_semitones": 4.2,
        },
        "visual": {"frames_sampled": 40, "camera_on_ratio": 0.95, "face_visible_ratio": 0.9,
                   "branded_background_ratio": 0.9, "lighting_ok_ratio": 0.85},
        "key_moments": [{"t": "01:10", "dimension": "D1", "text": "personal question: TUTOR: S2, what did you do"}],
    }
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(data.get(k), dict):
            data[k] = {**data[k], **v}
        else:
            data[k] = v
    return ClassEvidence.model_validate(data)


DEFAULT_SCORES = {"D1": 4, "D2": 3, "D3": 3, "D4": 3, "D5": 3, "D6": 4, "D7": 4}


def verdict_json(label="Excellent", observations=None, scores=None) -> str:
    scores = {**DEFAULT_SCORES, **(scores or {})}
    obs = observations or [
        {"dimension": "D1", "polarity": "strength", "evidence": 'Tutor asks "How was your day at school?"',
         "timestamp": "00:30", "suggestion": None},
        {"dimension": "D1", "polarity": "strength", "evidence": "Links to the last class before the topic",
         "timestamp": "02:00", "suggestion": None},
        {"dimension": "D2", "polarity": "strength", "evidence": "Students addressed by name: 3/3",
         "timestamp": None, "suggestion": None},
        {"dimension": "D4", "polarity": "strength", "evidence": "Homework set", "timestamp": "47:00",
         "suggestion": None},
        {"dimension": "D5", "polarity": "weakness", "evidence": "Pitch variability 4.2 semitones",
         "timestamp": None,
         "suggestion": "Vary tone when revealing puzzle answers and praise the reasoning, not just the move."},
        {"dimension": "D3", "polarity": "strength", "evidence": 'Recap question "what did we learn today?"',
         "timestamp": "46:00", "suggestion": None},
    ]
    return json.dumps({
        "dimension_scores": [{"dimension": d, "score": s, "rationale": "r"} for d, s in scores.items()],
        "label": label, "confidence": "high", "summary": "A warm, well-structured class.",
        "observations": obs, "limitations": [],
    })


class FakeError(Exception):
    def __init__(self, status, headers=None):
        super().__init__(f"status {status}")
        self.status_code = status
        self.response = SimpleNamespace(status_code=status, headers=headers or {})


class FakeClient:
    """Mimics groq.Groq().chat.completions.create; `script` items are str (content) or Exception."""

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=item), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=4100, completion_tokens=900),
        )


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(cfg, "CALL_LOG_PATH", tmp_path / "llm_calls.jsonl")


# ----------------------------------------------------------------- parsing
def test_assess_end_to_end_with_mock_client():
    client = FakeClient([verdict_json()])
    a = assess(make_evidence(), client=client)
    assert a.label == "Excellent"
    assert a.model_used == cfg.PRIMARY_MODEL
    assert 5 <= len(a.observations) <= 10
    assert len(a.dimension_scores) == 7
    sent = client.calls[0]
    assert sent["response_format"]["type"] == "json_schema"
    assert sent["temperature"] == cfg.TEMPERATURE
    log = cfg.CALL_LOG_PATH.read_text(encoding="utf-8").strip().splitlines()
    entry = json.loads(log[-1])
    assert entry["prompt_tokens"] == 4100 and entry["prompt_version"] == cfg.PROMPT_VERSION
    assert "gsk_" not in cfg.CALL_LOG_PATH.read_text(encoding="utf-8")


def test_invalid_json_is_repaired_once():
    bad = json.loads(verdict_json())
    bad["dimension_scores"] = bad["dimension_scores"][:5]  # missing D6, D7
    client = FakeClient([json.dumps(bad), verdict_json(label="Good")])
    res = call_verdict([{"role": "user", "content": "x"}], client=client, sleep=lambda s: None)
    assert res.verdict.label == "Good"
    assert len(client.calls) == 2
    assert "failed validation" in client.calls[1]["messages"][-1]["content"]


def test_weakness_without_suggestion_rejected():
    data = json.loads(verdict_json())
    data["observations"][4]["suggestion"] = None
    with pytest.raises(Exception):
        LLMVerdict.model_validate(data)


# ----------------------------------------------------------------- 429 / fallback
def test_429_honours_retry_after_then_falls_back():
    sleeps: list[float] = []
    err = FakeError(429, {"retry-after": "3"})
    client = FakeClient([err, err, err, verdict_json(label="Average")])
    res = call_verdict([{"role": "user", "content": "x"}], client=client, sleep=sleeps.append)
    assert res.model == cfg.FALLBACK_MODELS[0] and res.fell_back
    assert [c["model"] for c in client.calls] == [cfg.PRIMARY_MODEL] * 3 + [cfg.FALLBACK_MODELS[0]]
    assert all(3 <= s <= 4 for s in sleeps)


def test_long_retry_after_falls_back_immediately():
    client = FakeClient([FakeError(429, {"retry-after": "3600"}), verdict_json()])
    res = call_verdict([{"role": "user", "content": "x"}], client=client, sleep=lambda s: None)
    assert res.fell_back and len(client.calls) == 2


def test_fallback_is_recorded_in_limitations():
    client = FakeClient([FakeError(429, {"retry-after": "9999"}), verdict_json()])
    a = assess(make_evidence(), client=client)
    assert a.model_used.startswith(cfg.FALLBACK_MODELS[0]) and "FALLBACK" in a.model_used
    assert any("fallback" in lim.lower() for lim in a.limitations)
    assert a.confidence != "high"
    # fallback results are not cached: the next call goes to the network again (primary this time)
    assert not list(cfg.CACHE_DIR.glob("*.json"))
    client2 = FakeClient([verdict_json()])
    a2 = assess(make_evidence(), client=client2)
    assert len(client2.calls) == 1 and a2.model_used == cfg.PRIMARY_MODEL


# ----------------------------------------------------------------- verification
def test_verification_drops_fabricated_quote_and_bad_timestamp():
    ev = make_evidence()
    facts = compute_facts(ev)
    idx = EvidenceIndex(ev, facts)
    obs = [
        Observation(dimension="D1", polarity="strength", evidence='Asks "How was your day at school?"',
                    timestamp="00:30"),
        Observation(dimension="D5", polarity="strength", evidence='Says "you are all chess champions today"',
                    timestamp="10:00"),
        Observation(dimension="D4", polarity="strength", evidence="Homework given", timestamp="33:33"),
        Observation(dimension="D2", polarity="strength", evidence="Good engagement overall", timestamp=None),
    ]
    kept, notes = verify_observations(obs, idx)
    assert [o.dimension for o in kept] == ["D1"]
    assert any("quote not found" in n for n in notes)
    assert any("33:33" in n for n in notes)


def test_verification_accepts_ranges_and_metrics():
    ev = make_evidence()
    idx = EvidenceIndex(ev, compute_facts(ev))
    obs = [
        Observation(dimension="D4", polarity="strength", evidence="Recap, homework, goodbye",
                    timestamp="46:00-48:00"),
        Observation(dimension="D6", polarity="strength", evidence="Face visible in 90% of frames"),
    ]
    kept, _ = verify_observations(obs, idx)
    assert len(kept) == 2


def test_specificity_check():
    assert is_specific(Observation(dimension="D1", polarity="weakness", evidence="No greeting before 04:00",
                                   timestamp="04:00",
                                   suggestion="Greet each student by name and ask about their day first."))
    assert not is_specific(Observation(dimension="D1", polarity="weakness", evidence="Weak opening",
                                       suggestion="Be more engaging."))


# ----------------------------------------------------------------- caps
def test_d7_fail_with_weak_closure_caps_to_poor():
    cues = [{"t": f"{m}:00", "text": "can you hear me?", "speaker": "TUTOR"} for m in (11, 12, 13, 14)]
    ev = make_evidence(metrics={"av_issue_cues": cues, "homework_mentions": [], "closing_elements": {"count": 0}},
                       closing_excerpt="[48:00] S1: ok\n[49:00] S2: checkmate")
    facts = compute_facts(ev)
    assert facts.flags["d7_fail"] and facts.flags["d4_weak"]
    r = apply_caps("Good", facts)
    assert r.label == "Poor" and r.cap == "Poor"


def test_d7_fail_alone_caps_to_average_and_early_cues_ignored():
    late = [{"t": f"{m}:00", "text": "can you hear me?", "speaker": "TUTOR"} for m in (11, 12, 13, 14)]
    early = [{"t": "01:00", "text": "can you hear me?", "speaker": "TUTOR"}] * 5
    assert not compute_facts(make_evidence(metrics={"av_issue_cues": early})).flags["d7_fail"]
    r = apply_caps("Excellent", compute_facts(make_evidence(metrics={"av_issue_cues": late})))
    assert r.label == "Average"


def test_d6_issue_caps_at_average():
    facts = compute_facts(make_evidence(visual={"lighting_ok_ratio": 0.1}))
    assert apply_caps("Excellent", facts).label == "Average"
    assert apply_caps("Good", facts).label == "Average"
    assert apply_caps("Poor", facts).label == "Poor"


def test_cap_reported_in_summary():
    cues = [{"t": f"{m}:00", "text": "can you hear me?", "speaker": "TUTOR"} for m in (11, 12, 13, 14)]
    a = assess(make_evidence(metrics={"av_issue_cues": cues}), client=FakeClient([verdict_json("Excellent")]))
    assert a.label == "Average"
    assert "point to Excellent, capped to Average" in a.summary


def test_thin_visual_evidence_does_not_cap():
    facts = compute_facts(make_evidence(visual={"frames_sampled": 3, "camera_on_ratio": 0.0}))
    assert not facts.flags["d6_fail"]
    assert apply_caps("Excellent", facts).label == "Excellent"


# ----------------------------------------------------------------- derived label (v1.5)
LOW = {"D1": 1, "D2": 2, "D3": 2, "D4": 1, "D5": 1, "D6": 4, "D7": 4}


def _weak_close(**metrics):
    return make_evidence(metrics={"homework_mentions": [], "closing_elements": {"count": 1}, **metrics})


def test_poor_needs_weak_closure_and_minimal_rapport_or_failure():
    # weak closure + <= 1 personal question + low scores -> Poor
    assert derive_label(LOW, compute_facts(_weak_close(personal_questions_first10={"count": 0})))[0] == "Poor"
    # weak closure but real personal rapport, no AV/visual failure -> not Poor
    assert derive_label(LOW, compute_facts(_weak_close(personal_questions_first10={"count": 3})))[0] == "Average"
    # proper closing, no rapport, low warmth -> never Poor (warmth alone is not grounds)
    assert derive_label(LOW, compute_facts(make_evidence(metrics={"personal_questions_first10": {"count": 0}})))[
        0] == "Average"
    # weak closure + rapport but D7 failure -> Poor permitted
    cues = [{"t": f"{m}:00", "text": "can you hear me?", "speaker": "TUTOR"} for m in (11, 12, 13, 14)]
    f = compute_facts(_weak_close(personal_questions_first10={"count": 3}, av_issue_cues=cues))
    assert poor_permitted(f) and derive_label(LOW, f)[0] == "Poor"


def test_model_poor_on_warmth_alone_is_not_poor():
    a = assess(make_evidence(), client=FakeClient([verdict_json("Poor", scores=LOW)]))
    assert a.label == "Average" and a.confidence == "medium"


def test_good_reachable_with_transactional_opening():
    facts = compute_facts(make_evidence(metrics={"personal_questions_first10": {"count": 0}}))
    scores = {"D1": 2, "D2": 2, "D3": 3, "D4": 4, "D5": 2, "D6": 4, "D7": 4}
    assert derive_label(scores, facts)[0] == "Good"
    # but a visual issue caps it at Average
    facts_dim = compute_facts(make_evidence(visual={"lighting_ok_ratio": 0.1}))
    assert apply_caps(derive_label(scores, facts_dim)[0], facts_dim).label == "Average"


def test_one_point_change_moves_label_at_most_one_level():
    facts = compute_facts(make_evidence())
    order = ["Poor", "Average", "Good", "Excellent"]
    base = {"D1": 4, "D2": 3, "D3": 3, "D4": 3, "D5": 3, "D6": 4, "D7": 4}
    for dim in ("D1", "D2", "D3", "D4", "D5"):
        for delta in (-1, 1):
            s = {**base, dim: min(4, max(1, base[dim] + delta))}
            a, b = derive_label(base, facts)[0], derive_label(s, facts)[0]
            assert abs(order.index(a) - order.index(b)) <= 1, (dim, delta, a, b)


def test_excellent_requires_strong_rapport():
    facts = compute_facts(make_evidence())
    assert derive_label(DEFAULT_SCORES, facts)[0] == "Excellent"
    assert derive_label({**DEFAULT_SCORES, "D1": 3}, facts)[0] == "Good"
    # weak closing allowed for Excellent only when inclusion is outstanding
    assert derive_label({**DEFAULT_SCORES, "D4": 1}, facts)[0] == "Good"
    assert derive_label({**DEFAULT_SCORES, "D4": 1, "D2": 4}, facts)[0] == "Excellent"


def test_label_is_deterministic_given_scores():
    # two runs with different holistic labels but the same scores give the same final label
    a1 = assess(make_evidence(), client=FakeClient([verdict_json("Good")]), use_cache=False)
    a2 = assess(make_evidence(), client=FakeClient([verdict_json("Excellent")]), use_cache=False)
    assert a1.label == a2.label == "Excellent"
    assert a1.confidence == "medium"  # 1-level disagreement with the model's holistic label


def test_one_to_one_not_penalised_on_inclusion():
    ev = make_evidence(participants={"tutor": "TUTOR", "students": ["S1"]},
                       metrics={"student_turns": {"S1": 20}, "students_addressed_by_tutor": ["S1"]})
    facts = compute_facts(ev)
    assert facts.flags["one_to_one"]
    scores = {**DEFAULT_SCORES, "D2": 1}
    assert derive_label(scores, facts)[0] == "Excellent"
    a = assess(ev, client=FakeClient([verdict_json(scores=scores)]))
    assert any("One-to-one" in lim for lim in a.limitations)
    assert "ONE-TO-ONE" in build_messages(ev, facts, load_calibration())[1]["content"]


def test_spliced_quote_rejected():
    ev = make_evidence()
    idx = EvidenceIndex(ev, compute_facts(ev))
    assert not idx.quote_ok("Hello S1 ... what did you do this weekend")
    assert idx.quote_ok("How was your day at school?")


def test_homework_anywhere_prevents_weak_closure():
    ev = make_evidence(metrics={"closing_elements": {"count": 0}})  # homework_mentions still at 47:00
    assert not compute_facts(ev).flags["d4_weak"]


def test_video_through_mic_excluded_from_prompt():
    ev = make_evidence(
        closing_excerpt=("[40:00] TUTOR: Let us watch this.\n[41:00] TUTOR: In this famous game white sacrifices "
                         "the queen\n[43:00] TUTOR: and the narrator explains\n[48:00] TUTOR: Bye everyone!"),
        metrics={"video_through_mic_segments": [{"start": "40:30", "end": "45:00", "duration_s": 270.0}]},
    )
    msgs = build_messages(ev, compute_facts(ev), load_calibration())
    user = msgs[1]["content"]
    assert "famous game" not in user and "narrator" not in user
    assert "video audio through tutor mic, omitted" in user and "Bye everyone" in user


@pytest.mark.parametrize("src", ["groq_whisper", "local_asr"])
def test_asr_sources_lower_confidence_and_add_limitation(src):
    a = assess(make_evidence(transcript_source=src), client=FakeClient([verdict_json()]))
    assert a.confidence != "high"
    assert any("speech recognition" in lim for lim in a.limitations)


# ----------------------------------------------------------------- LOO + privacy
def test_loo_excludes_exactly_one_example():
    cal = load_calibration()
    assert len(cal) >= 8
    src = cal[0].source
    kept = select_calibration(cal, src)
    assert len(kept) == len(cal) - 1 and all(e.source != src for e in kept)
    with pytest.raises(ValueError):
        select_calibration(cal, "B000_1999-01-01")


def test_loo_prompt_omits_heldout_paragraph():
    cal = load_calibration()
    held = cal[0]
    client = FakeClient([verdict_json()])
    assess(make_evidence(), exclude_calibration_batch=held.source, client=client)
    prompt = client.calls[0]["messages"][1]["content"]
    assert held.text[:80] not in prompt
    assert cal[1].text[:80] in prompt


def test_prompt_has_no_identifiers_and_fits_budget():
    ev = make_evidence()
    msgs = build_messages(ev, compute_facts(ev), load_calibration())
    text = "\n".join(m["content"] for m in msgs)
    import re

    assert not re.search(r"\bB\d{3}\b", text) and "<!--" not in text and ev.recording_id not in text
    assert sum(len(m["content"]) for m in msgs) / 3.6 < cfg.MAX_INPUT_TOKENS
    with pytest.raises(ValueError):
        assert_clean([{"role": "user", "content": "batch B491_2026-06-29"}])


def test_spoken_batch_code_is_redacted_not_sent():
    ev = make_evidence(closing_excerpt="[48:00] TUTOR: This is batch B504, bye everyone.")
    msgs = build_messages(ev, compute_facts(ev), load_calibration())
    assert "B504" not in msgs[1]["content"] and "[BATCH]" in msgs[1]["content"]


def test_cache_hit_skips_network():
    ev = make_evidence()
    client = FakeClient([verdict_json()])
    a1 = assess(ev, client=client)
    a2 = assess(ev, client=FakeClient([]))  # would raise IndexError if called
    assert a1 == a2 and len(client.calls) == 1
    # a different LOO exclusion is a different cache entry
    with pytest.raises(IndexError):  # non-API errors propagate (no retry loop)
        assess(ev, exclude_calibration_batch=load_calibration()[0].source, client=FakeClient([]))


def test_missing_key_fails_clearly(monkeypatch):
    from classq.assess.client import AssessmentError, get_client

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(AssessmentError, match="GROQ_API_KEY"):
        get_client()
