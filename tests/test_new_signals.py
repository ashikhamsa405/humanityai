"""Closing elements, personal questions, video-through-mic, student wpm, batch-code redaction.

All dialogue below is SYNTHETIC.
"""

from classq.ingest.vtt import parse_vtt_text
from classq.signals.pseudonym import Pseudonymiser, build_label_map
from classq.signals.transcript import (
    AnonCue,
    closing_elements,
    personal_questions,
    student_wpm,
    transcript_signals,
    video_through_mic_spans,
)


def _anon(vtt: str, tutor: str = "Coach Vell") -> list[AnonCue]:
    from classq.signals.transcript import anonymise_cues

    cues = parse_vtt_text(vtt)
    students = sorted({c.speaker for c in cues if c.speaker and c.speaker != tutor})
    return anonymise_cues(cues, Pseudonymiser(build_label_map(tutor, students)))


def _vtt(lines: list[tuple[str, str, str]]) -> str:
    out = ["WEBVTT", ""]
    for start, end, text in lines:
        out += [f"{start} --> {end}", text, ""]
    return "\n".join(out)


# ---------------------------------------------------------------- batch codes


def test_batch_codes_are_redacted():
    pz = Pseudonymiser({"Coach Vell": "TUTOR"})
    text, _ = pz.redact("Welcome to batch B504 and b 612, not the b4 square.")
    assert "504" not in text and "612" not in text
    assert text.count("[BATCH]") == 2 and "b4" in text


# ---------------------------------------------------------------- closing elements


CLOSE_ALL = _vtt([
    ("00:00:05.000", "00:00:08.000", "Coach Vell: Good evening everyone."),
    ("00:40:00.000", "00:40:05.000", "Coach Vell: So today we learned about the skewer."),
    ("00:40:10.000", "00:40:15.000", "Coach Vell: For homework, solve the three puzzles I shared."),
    ("00:40:20.000", "00:40:25.000", "Coach Vell: Next class we will learn the discovered attack."),
    ("00:40:30.000", "00:40:35.000", "Coach Vell: Okay, that's it for today. Bye everyone!"),
])

CLOSE_NONE = _vtt([
    ("00:00:05.000", "00:00:08.000", "Coach Vell: Good evening."),
    ("00:20:00.000", "00:20:05.000", "Coach Vell: Today we learned forks."),  # outside final 10 min
    ("00:40:00.000", "00:40:05.000", "Coach Vell: Move your knight to f3."),
    ("00:40:10.000", "00:40:12.000", "Pell Arno: Bye sir, see you next class."),
    ("00:40:13.000", "00:40:15.000", "Coach Vell: Yeah, bye."),  # reply to one child, not a group goodbye
    ("00:40:20.000", "00:40:25.000", "Coach Vell: We'll see you next week."),  # goodbye wording, not a preview
])


def test_all_four_closing_elements_detected():
    ce = closing_elements(_anon(CLOSE_ALL))
    assert ce["count"] == 4
    assert [ce[k][0].t for k in ("recap", "homework", "preview", "goodbye")] == ["40:00", "40:10", "40:20", "40:30"]
    assert ce["window_start"] == "30:35"


def test_closing_elements_are_strict():
    ce = closing_elements(_anon(CLOSE_NONE))
    assert ce["recap"] == []  # only counted inside the final 10 minutes
    assert ce["preview"] == []
    assert ce["goodbye"] == []
    assert ce["count"] == 0


# ---------------------------------------------------------------- personal questions


def test_personal_questions_first_ten_minutes_only():
    vtt = _vtt([
        ("00:01:00.000", "00:01:03.000", "Coach Vell: Hi Pell, how was your day?"),
        ("00:01:05.000", "00:01:08.000", "Coach Vell: Did you enjoy your holidays?"),
        ("00:01:10.000", "00:01:12.000", "Coach Vell: How did you move your knight there?"),  # chess
        ("00:01:15.000", "00:01:18.000", "Coach Vell: Did you complete the homework?"),  # not rapport
        ("00:01:20.000", "00:01:23.000", "Coach Vell: What's your name again?"),  # roll call
        ("00:02:00.000", "00:02:03.000", "Pell Arno: How are you, sir?"),  # student asking
        ("00:15:00.000", "00:15:03.000", "Coach Vell: Which school do you go to?"),  # after 10 min
    ])
    pq = personal_questions(_anon(vtt))
    assert pq["count"] == 2
    assert [i.t for i in pq["items"]] == ["01:00", "01:05"]


# ---------------------------------------------------------------- video through the mic


def _narration_vtt() -> str:
    lines = [("00:00:05.000", "00:00:08.000", "Coach Vell: Hello everyone, can you see my screen?")]
    sentence = ("In this lesson the knight jumps over pieces and lands on squares of the other colour "
                "so it can attack two targets at the same time which we call a fork")  # 30 words
    t = 60
    for _ in range(30):  # 30 x 10 s continuous, fast, no questions = 5 min of "narration"
        lines.append((f"00:{t // 60:02d}:{t % 60:02d}.000", f"00:{(t + 10) // 60:02d}:{(t + 10) % 60:02d}.000",
                      f"Coach Vell: {sentence}."))
        t += 10
    lines += [
        ("00:06:30.000", "00:06:33.000", "Coach Vell: Pell, what did you see in the video?"),
        ("00:06:35.000", "00:06:37.000", "Pell Arno: A fork."),
        ("00:06:40.000", "00:06:43.000", "Coach Vell: Very good! Why is it strong?"),
    ]
    return _vtt(lines)


def test_video_through_mic_detected_and_excluded():
    anon = _anon(_narration_vtt())
    spans = video_through_mic_spans(anon)
    assert len(spans) == 1
    s, e = spans[0]
    assert 55 <= s <= 65 and 355 <= e <= 365
    ts = transcript_signals(anon, ["S1"])
    m = ts.metrics
    assert len(m["video_through_mic_segments"]) == 1
    assert m["video_through_mic_segments"][0].start == "01:00"
    assert m["tutor_speech_s"] < 20  # the 5 min of narration is no longer tutor speech
    assert all(not (60 <= s0 <= 360) for s0, _ in ts.tutor_spans)
    assert m["tutor_questions"] == 3


def test_live_teaching_is_not_flagged_as_video():
    vtt = _vtt([
        (f"00:{m:02d}:{s:02d}.000", f"00:{m:02d}:{s + 8:02d}.000",
         f"Coach Vell: Look at this position, which piece can attack the king {m}{s}?")
        for m in range(1, 6) for s in (0, 10, 20, 30, 40, 50)
    ])
    assert video_through_mic_spans(_anon(vtt)) == []


# ---------------------------------------------------------------- student talk


def test_student_wpm():
    vtt = _vtt([
        ("00:00:00.000", "00:00:05.000", "Coach Vell: Hello, tell me about your weekend?"),
        ("00:00:10.000", "00:00:20.000", "Pell Arno: I went to the beach with my family and we swam"),  # 11 words
        ("00:01:50.000", "00:02:00.000", "Coach Vell: Lovely."),
    ])
    assert student_wpm(_anon(vtt)) == 5.5  # 11 words / 2 minutes
    assert student_wpm([]) is None


def test_synthetic_class_fixture_new_fields(class_vtt):
    from classq.ingest.vtt import parse_vtt
    from classq.signals.transcript import anonymise_cues

    cues = parse_vtt(class_vtt)
    labels = ["Quillon Pemberfax", "__ZEPHYRINE__OSK__", "Marlowe's iPhone"]
    anon = anonymise_cues(cues, Pseudonymiser(build_label_map("Coach Brindlewood", labels)))
    m = transcript_signals(anon, ["S1", "S2", "S3"]).metrics
    assert m["personal_questions_first10"]["count"] == 1  # "how was your day?"
    ce = m["closing_elements"]
    assert ce["count"] == 2 and ce["homework"] and ce["goodbye"] and not ce["preview"]
    assert m["video_through_mic_segments"] == []
    assert m["student_wpm"] and m["student_wpm"] > 0
