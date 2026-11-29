import json

import numpy as np

from classq.ingest.vtt import parse_vtt
from classq.signals.pseudonym import Pseudonymiser, build_label_map, name_tokens, phonetic_key
from classq.signals.speakers import identify_tutor
from classq.signals.transcript import (
    anonymise_cues,
    count_questions,
    gap_spans,
    merge_segments,
    transcript_signals,
)

REAL_LIKE = ["Brindlewood", "Quillon", "Pemberfax", "Zephyrine", "Marlowe", "Kwillon"]


def _evidence_parts(path):
    cues = parse_vtt(path)
    pick = identify_tutor(cues)
    students = []
    for c in cues:
        if c.speaker and not c.shared and c.speaker != pick.tutor and c.speaker not in students:
            students.append(c.speaker)
    pz = Pseudonymiser(build_label_map(pick.tutor, students))
    anon = anonymise_cues(cues, pz)
    return pick, pz, anon, transcript_signals(anon, [pz.label_map[s] for s in students])


# ---------------------------------------------------------------- tutor identification


def test_tutor_is_identified(class_vtt):
    pick, *_ = _evidence_parts(class_vtt)
    assert pick.tutor == "Coach Brindlewood"
    assert pick.confidence > 0.3


def test_tutor_found_even_when_a_student_talks_more(chatty_vtt):
    pick, *_ = _evidence_parts(chatty_vtt)
    by_time = max(pick.stats, key=lambda s: s.speech_s)
    assert by_time.label == "Orrin Valcourt"  # the chatty child out-talks the tutor
    assert pick.tutor == "Tavish Oonaghly"


# ---------------------------------------------------------------- pseudonymisation


def test_phonetic_key_matches_spelling_variants():
    assert phonetic_key("Zahra") == phonetic_key("Zara")
    assert phonetic_key("Philip") == phonetic_key("Filip")
    pz = Pseudonymiser({"Quillon Pemberfax": "S1"})
    assert pz.match_known("Kwillon", capitalised_mid=True) == "S1"
    assert pz.match_known("Question", capitalised_mid=True) is None


def test_name_tokens_drop_device_words():
    assert name_tokens("Marlowe's iPhone") == ["Marlowe"]
    assert name_tokens("__ZEPHYRINE__OSK__") == ["ZEPHYRINE", "OSK"]


def test_no_name_leaks_into_anonymised_output(class_vtt, chatty_vtt):
    for path in (class_vtt, chatty_vtt):
        _, _, anon, ts = _evidence_parts(path)
        blob = json.dumps([a.text for a in anon] + [a.speaker for a in anon]) + ts.opening_excerpt
        blob += ts.closing_excerpt + json.dumps([m.model_dump() for m in ts.key_moments])
        blob += json.dumps(ts.metrics, default=str)
        for name in REAL_LIKE + ["Tavish", "Oonaghly", "Orrin", "Bexley", "Valcourt"]:
            assert name.lower() not in blob.lower(), name


def test_spelling_variant_in_speech_maps_to_the_same_pseudonym(class_vtt):
    _, pz, anon, _ = _evidence_parts(class_vtt)
    quillon = pz.label_map["Quillon Pemberfax"]
    greeting = next(a for a in anon if "how was your day" in a.text)
    assert quillon in greeting.mentions


def test_common_words_are_not_treated_as_names():
    pz = Pseudonymiser({"Will Good": "S1"})
    text, hits = pz.redact("I will show a good move.")
    assert text == "I will show a good move." and hits == []
    text, hits = pz.redact("Great move, Will.")
    assert "S1" in text


def test_unknown_capitalised_names_are_redacted():
    pz = Pseudonymiser({"Coach Alpha": "TUTOR"})
    text, _ = pz.redact("Good job, everyone. Let us ask Yorvanelle about the King.")
    assert "Yorvanelle" not in text and "[NAME]" in text
    assert "King" in text


def test_asr_mode_gives_stable_pseudonyms():
    pz = Pseudonymiser({}, asr_mode=True)
    a, _ = pz.redact("Hello Ferolind, good evening.")
    b, _ = pz.redact("What do you think, Ferolind?")
    assert "Ferolind" not in a + b
    assert a.split()[1].rstrip(",") == b.split()[-1].rstrip("?")
    assert pz.heuristic_names(min_count=2) == ["S1"]


# ---------------------------------------------------------------- transcript metrics


def test_transcript_metrics(class_vtt):
    _, pz, _, ts = _evidence_parts(class_vtt)
    m = ts.metrics
    assert m["students_spoke"] == 3
    assert m["students_addressed"] == 3
    assert m["named_questions"] == 3  # "Hi <S>, how was...?", "<S>, can you...?", "Yes <S>... Did you...?"
    assert m["tutor_questions"] == 3
    assert len(m["homework_mentions"]) == 1 and m["homework_mentions"][0].t == "07:05"
    assert [(s.start, s.end) for s in m["video_share_segments"]] == [("00:32", "00:50")]
    assert [(g.start, g.end) for g in m["game_play_gaps"]] == [("00:59", "07:00")]
    assert len(m["av_issue_cues"]) == 1 and m["av_issue_cues"][0].t == "00:52"
    assert m["praise_count"] >= 2
    assert any(c.t == "00:05" for c in m["greeting_cues"])
    assert any("Bye" in c.text for c in m["recap_goodbye_cues"])
    assert m["student_turns"][pz.label_map["Quillon Pemberfax"]] == 3


def test_excerpts_have_markers_and_collapse_shared_video(class_vtt):
    _, _, _, ts = _evidence_parts(class_vtt)
    assert ts.opening_excerpt.startswith("[00:05] TUTOR: Good evening everyone")
    assert "(shared video playing until 00:50)" in ts.opening_excerpt
    assert "In this video" not in ts.opening_excerpt
    assert "[07:14] TUTOR: Bye everyone" in ts.closing_excerpt


def test_key_moments_cover_dimensions(class_vtt):
    _, _, _, ts = _evidence_parts(class_vtt)
    dims = {k.dimension for k in ts.key_moments}
    assert {"D1", "D2", "D3", "D4", "D5", "D7"} <= dims
    times = [tuple(map(int, k.t.split(":"))) for k in ts.key_moments]
    assert times == sorted(times)


def test_small_helpers():
    assert count_questions("Why?? Really? ok") == 2
    assert merge_segments([(0, 5), (30, 40), (200, 210)], 60) == [(0, 40), (200, 210)]


def test_gap_spans_uses_running_end():
    from classq.signals.transcript import AnonCue

    cues = [AnonCue(0, 400, "TUTOR", "long"), AnonCue(100, 110, "S1", "x"), AnonCue(800, 805, "TUTOR", "y")]
    assert gap_spans(cues) == [(400, 800)]


# ---------------------------------------------------------------- prosody


def test_prosody_on_synthetic_tone():
    from classq.signals.prosody import frame_rms_db, prosody

    sr = 16000
    t = np.arange(0, 6.0, 1 / sr)
    f0 = 180 + 40 * np.sin(2 * np.pi * 0.5 * t)  # gliding pitch
    tone = 0.3 * np.sin(2 * np.pi * np.cumsum(f0) / sr)
    audio = np.concatenate([tone, np.zeros(sr * 4)]).astype(np.float32)
    db = frame_rms_db(audio, sr)
    assert db.max() > -15 and db.min() < -100
    p = prosody(audio, sr, tutor_spans=[(0, 6)], gap_spans=[])
    assert p.pitch_median_hz is not None and 150 < p.pitch_median_hz < 210
    assert p.pitch_std_hz is not None and p.pitch_std_hz > 15
    assert p.rms_db_mean is not None and -15 < p.rms_db_mean < -8
    assert p.silence_ratio is not None and 0.35 < p.silence_ratio < 0.45
    p2 = prosody(audio, sr, tutor_spans=[(0, 6)], gap_spans=[(6, 10)])
    assert p2.silence_ratio is not None and p2.silence_ratio < 0.05
