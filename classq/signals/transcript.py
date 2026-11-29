"""Deterministic transcript metrics on an anonymised cue list.

Everything here operates on :class:`AnonCue` objects, i.e. *after* pseudonymisation,
so no function in this module can leak a real name into the evidence.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field, replace

from classq.evidence import KeyMoment, Segment, TimedText
from classq.ingest.vtt import Cue, fmt_ts
from classq.signals.lexicon import (
    AV_ISSUE_RE,
    CHESS_RE,
    CLOSING_RECAP_RE,
    COMMON_WORDS,
    GOODBYE_WORD_RE,
    GREETING_RE,
    GROUP_RE,
    HOMEWORK_RE,
    NEXT_SESSION_RE,
    PERSONAL_EXCLUDE_RE,
    PERSONAL_RE,
    PREVIEW_CONTENT_RE,
    SEE_YOU_NEXT_RE,
    WRAP_UP_RE,
    PRAISE_RE,
    RECAP_GOODBYE_RE,
    SELF_INTRO_RE,
    UNDERSTANDING_RE,
)
from classq.signals.pseudonym import Pseudonymiser

TUTOR = "TUTOR"
UNLABELLED = "SPK"  # ASR segments have no speaker label
GAP_S = 300.0  # >5 min without any cue = game play / independent practice
WINDOW_S = 480.0  # opening / closing window (8 min of speech)
SHARE_MERGE_S = 60.0


@dataclass(frozen=True)
class AnonCue:
    start: float
    end: float
    speaker: str  # TUTOR / S<n> / SPK / [NAME]
    text: str
    shared: bool = False
    mentions: tuple[str, ...] = field(default_factory=tuple)

    @property
    def t(self) -> str:
        return fmt_ts(self.start)

    def is_tutorish(self) -> bool:
        """Tutor speech; in ASR mode (no labels) every segment counts as tutor-ish."""
        return not self.shared and self.speaker in (TUTOR, UNLABELLED)


def anonymise_cues(cues: list[Cue], pz: Pseudonymiser) -> list[AnonCue]:
    out = []
    for c in cues:
        text, mentions = pz.redact(c.text)
        speaker = pz.speaker(c.speaker) if c.speaker else UNLABELLED
        out.append(AnonCue(c.start, c.end, speaker or UNLABELLED, text, c.shared, tuple(mentions)))
    return out


# ---------------------------------------------------------------- small helpers


def count_questions(text: str) -> int:
    return len(re.findall(r"\?+", text))


def _clip(text: str, n: int = 160) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _timed(c: AnonCue) -> TimedText:
    return TimedText(t=c.t, text=_clip(c.text), speaker=c.speaker)


def _speech(cues: list[AnonCue]) -> list[AnonCue]:
    return [c for c in cues if not c.shared]


def merge_segments(spans: list[tuple[float, float]], join_gap: float) -> list[tuple[float, float]]:
    merged: list[list[float]] = []
    for s, e in sorted(spans):
        if merged and s - merged[-1][1] <= join_gap:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged]


def to_segment(s: float, e: float) -> Segment:
    return Segment(start=fmt_ts(s), end=fmt_ts(e), duration_s=round(e - s, 1))


# ---------------------------------------------------------------- segments


def video_share_spans(cues: list[AnonCue]) -> list[tuple[float, float]]:
    return merge_segments([(c.start, c.end) for c in cues if c.shared], SHARE_MERGE_S)


def gap_spans(cues: list[AnonCue], min_gap: float = GAP_S) -> list[tuple[float, float]]:
    """Silences between consecutive cues longer than ``min_gap`` (game play / practice)."""
    out = []
    ordered = sorted(cues, key=lambda c: c.start)
    end_so_far = ordered[0].end if ordered else 0.0
    for c in ordered[1:]:
        if c.start - end_so_far > min_gap:
            out.append((end_so_far, c.start))
        end_so_far = max(end_so_far, c.end)
    return out


# ---------------------------------------------------------------- excerpts


def excerpt(cues: list[AnonCue], t0: float, t1: float, max_chars: int = 6000) -> str:
    """Anonymised transcript lines in [t0, t1] with ``[mm:ss]`` markers.

    Runs of shared-video audio are collapsed to a single marker line.
    """
    lines: list[str] = []
    share_open: AnonCue | None = None
    share_end = 0.0
    for c in cues:
        if c.end < t0 or c.start > t1:
            continue
        if c.shared:
            share_open = share_open or c
            share_end = c.end
            continue
        if share_open is not None:
            lines.append(f"[{share_open.t}] (shared video playing until {fmt_ts(share_end)})")
            share_open = None
        lines.append(f"[{c.t}] {c.speaker}: {' '.join(c.text.split())}")
    if share_open is not None:
        lines.append(f"[{share_open.t}] (shared video playing until {fmt_ts(share_end)})")
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[:max_chars].rsplit("\n", 1)[0] + "\n[… truncated]"
    return text


def opening_closing(cues: list[AnonCue], window_s: float = WINDOW_S) -> tuple[str, str]:
    speech = _speech(cues)
    if not speech:
        return "", ""
    t0, t1 = speech[0].start, max(c.end for c in speech)
    return excerpt(cues, t0, t0 + window_s), excerpt(cues, t1 - window_s, t1)


# ---------------------------------------------------------------- coherence


def coherence(text: str) -> float | None:
    """Share of word tokens found in a small common-English vocabulary (None if too short)."""
    words = [w.casefold() for w in re.findall(r"[A-Za-z']+", text)]
    words = [w for w in words if len(w) > 1]
    if len(words) < 5:
        return None
    return sum(w in COMMON_WORDS for w in words) / len(words)


def low_coherence_ratio(cues: list[AnonCue], threshold: float = 0.35) -> float | None:
    scores = [s for s in (coherence(c.text) for c in _speech(cues)) if s is not None]
    if not scores:
        return None
    return round(sum(s < threshold for s in scores) / len(scores), 3)


# ---------------------------------------------------------------- turn-taking


def turn_counts(cues: list[AnonCue]) -> dict[str, int]:
    """Turns per speaker: consecutive non-shared cues by the same speaker = one turn."""
    counts: Counter[str] = Counter()
    prev = None
    for c in _speech(cues):
        if c.speaker != prev:
            counts[c.speaker] += 1
        prev = c.speaker
    return dict(counts)


def _matches(cues: list[AnonCue], pattern: re.Pattern[str]) -> list[AnonCue]:
    return [c for c in cues if pattern.search(c.text)]


def _spread(items: list[AnonCue], k: int) -> list[AnonCue]:
    """Pick up to k items spread evenly over the list."""
    if len(items) <= k:
        return items
    step = len(items) / k
    return [items[int(i * step)] for i in range(k)]


# ---------------------------------------------------------------- video through the tutor's mic

MIC_WINDOW_S = 120.0
MIC_MIN_TOTAL_S = 180.0


def _mic_window_flag(win: list[AnonCue]) -> bool:
    """Narration-like window: near-continuous speech, fast, long cues, (almost) no questions."""
    span = win[-1].end - win[0].start
    if span < MIC_WINDOW_S * 0.75:
        return False
    talk = sum(c.end - c.start for c in win)
    words = sum(len(c.text.split()) for c in win)
    questions = sum(count_questions(c.text) for c in win)
    return (talk / span >= 0.85 and words / span * 60 >= 150 and questions / span * 60 <= 0.5
            and talk / len(win) >= 6.0)


def video_through_mic_spans(cues: list[AnonCue]) -> list[tuple[float, float]]:
    """Stretches labelled as tutor speech that look like played video audio.

    Zoom labels video audio as the tutor's speech when it is played through the microphone
    instead of "Share sound". Such stretches are long, continuous, fast and question-free,
    unlike live teaching. Only meaningful for speaker-labelled transcripts.
    """
    tutor = [c for c in cues if c.speaker == TUTOR and not c.shared]
    flagged: list[tuple[float, float]] = []
    for i, first in enumerate(tutor):
        win = [c for c in tutor[i:] if c.start < first.start + MIC_WINDOW_S]
        if len(win) >= 3 and _mic_window_flag(win):
            flagged.append((win[0].start, win[-1].end))
    merged = merge_segments(flagged, join_gap=30.0)
    return [(s, e) for s, e in merged if e - s >= MIC_MIN_TOTAL_S]


def _within(c: AnonCue, spans: list[tuple[float, float]]) -> bool:
    mid = (c.start + c.end) / 2
    return any(s <= mid <= e for s, e in spans)


# ---------------------------------------------------------------- closing / rapport / student talk

CLOSING_WINDOW_S = 600.0
PERSONAL_WINDOW_S = 600.0


def closing_elements(cues: list[AnonCue], window_s: float = CLOSING_WINDOW_S) -> dict:
    """Recap, homework, next-class preview and tutor-led group goodbye in the last ``window_s``
    of tutor speech. Each element needs explicit wording; a reply "bye" to one student does not count."""
    tutor = [c for c in cues if c.is_tutorish()]
    if not tutor:
        return {"count": 0, "window_start": None, "recap": [], "homework": [], "preview": [], "goodbye": []}
    t_end = max(c.end for c in tutor)
    t0 = t_end - window_s
    close = [c for c in tutor if c.start >= t0]
    recap = [c for c in close if CLOSING_RECAP_RE.search(c.text)]
    homework = [c for c in close if HOMEWORK_RE.search(c.text)]
    preview = []
    for c in close:
        if HOMEWORK_RE.search(c.text):
            continue  # "solve these before the next class" is homework, not a preview
        text = SEE_YOU_NEXT_RE.sub(" ", c.text)
        if NEXT_SESSION_RE.search(text) and PREVIEW_CONTENT_RE.search(text):
            preview.append(c)
    goodbye = []
    for i, c in enumerate(close):
        if not GOODBYE_WORD_RE.search(c.text):
            continue
        near = [n for n in close[max(0, i - 1) : i + 2] if abs(n.start - c.start) <= 20]
        if any(GROUP_RE.search(n.text) or WRAP_UP_RE.search(n.text) for n in near):
            goodbye.append(c)
    elements = {"recap": recap, "homework": homework, "preview": preview, "goodbye": goodbye}
    out: dict = {k: [_timed(c) for c in v[:5]] for k, v in elements.items()}
    out["count"] = sum(bool(v) for v in elements.values())
    out["window_start"] = fmt_ts(t0)
    return out


def personal_questions(cues: list[AnonCue], window_s: float = PERSONAL_WINDOW_S) -> dict:
    """Tutor questions about the student personally (day, school, food, feelings, holidays,
    self-introduction) in the first ``window_s`` of speech; chess questions are excluded."""
    speech = _speech(cues)
    if not speech:
        return {"count": 0, "items": []}
    t0 = speech[0].start
    hits = [
        c for c in speech
        if c.is_tutorish() and c.start <= t0 + window_s and "?" in c.text
        and PERSONAL_RE.search(c.text) and not CHESS_RE.search(c.text)
        and not PERSONAL_EXCLUDE_RE.search(c.text)
    ]
    return {"count": len(hits), "items": [_timed(c) for c in hits]}


def student_wpm(cues: list[AnonCue]) -> float | None:
    """Student words per minute of class time (first to last speech cue)."""
    speech = _speech(cues)
    if not speech:
        return None
    minutes = (max(c.end for c in speech) - speech[0].start) / 60.0
    if minutes <= 0:
        return None
    words = sum(len(c.text.split()) for c in speech if re.fullmatch(r"S\d+", c.speaker))
    return round(words / minutes, 2)


# ---------------------------------------------------------------- main entry


@dataclass(frozen=True)
class TranscriptSignals:
    metrics: dict
    opening_excerpt: str
    closing_excerpt: str
    key_moments: list[KeyMoment]
    students: list[str]
    tutor_spans: list[tuple[float, float]]
    gap_spans: list[tuple[float, float]]


def _sorted_pseudos(items: set[str]) -> list[str]:
    return sorted((p for p in items if re.fullmatch(r"S\d+", p)), key=lambda p: int(p[1:]))


def transcript_signals(cues: list[AnonCue], students: list[str]) -> TranscriptSignals:
    labelled = any(c.speaker != UNLABELLED for c in cues if not c.shared)
    gaps = gap_spans(cues) if cues else []
    shares = video_share_spans(cues)
    # video played through the tutor's mic: treat like shared playback from here on
    mic = video_through_mic_spans(cues) if labelled else []
    if mic:
        cues = [replace(c, shared=True) if c.speaker == TUTOR and _within(c, mic) else c for c in cues]

    speech = _speech(cues)
    tutor = [c for c in speech if c.is_tutorish()]
    t_first = speech[0].start if speech else 0.0
    t_last = max((c.end for c in speech), default=0.0)
    addressed = {m for c in tutor for m in c.mentions}
    named_q = [c for c in tutor if c.mentions and "?" in c.text]
    questions = sum(count_questions(c.text) for c in tutor)
    active_min = max(1e-6, (t_last - t_first - sum(e - s for s, e in gaps)) / 60.0)
    turns = turn_counts(cues)
    spoke = {c.speaker for c in speech if re.fullmatch(r"S\d+", c.speaker)}

    greet = [c for c in _matches(speech, GREETING_RE) if c.start <= t_first + 600]
    intro = _matches(speech, SELF_INTRO_RE)
    recap = [c for c in _matches(speech, RECAP_GOODBYE_RE) if c.end >= t_last - 600]
    checks = _matches(tutor, UNDERSTANDING_RE)
    praise = _matches(tutor, PRAISE_RE)
    homework = _matches(speech, HOMEWORK_RE)
    av = _matches(speech, AV_ISSUE_RE)

    metrics = {
        "tutor_questions": questions,
        "named_questions": len(named_q),
        "students_addressed": len(_sorted_pseudos(addressed)),
        "students_spoke": len(spoke),
        "homework_mentions": [_timed(c) for c in homework],
        "video_share_segments": [to_segment(s, e) for s, e in shares],
        "game_play_gaps": [to_segment(s, e) for s, e in gaps],
        "av_issue_cues": [_timed(c) for c in av],
        "tutor_question_rate_per_min": round(questions / active_min, 3),
        "student_turns": {k: v for k, v in sorted(turns.items()) if k.startswith("S")},
        "students_addressed_by_tutor": _sorted_pseudos(addressed),
        "greeting_cues": [_timed(c) for c in greet[:10]],
        "self_intro_cues": [_timed(c) for c in intro[:10]],
        "recap_goodbye_cues": [_timed(c) for c in recap[:10]],
        "understanding_checks": [_timed(c) for c in _spread(checks, 10)],
        "praise_count": sum(len(PRAISE_RE.findall(c.text)) for c in tutor),
        "tutor_speech_s": round(sum(c.end - c.start for c in tutor), 1),
        "low_coherence_ratio": low_coherence_ratio(cues),
        "closing_elements": closing_elements(cues),
        "personal_questions_first10": personal_questions(cues),
        "video_through_mic_segments": [to_segment(s, e) for s, e in mic],
        "student_wpm": student_wpm(cues),
    }
    closing_el = metrics["closing_elements"]
    personal = metrics["personal_questions_first10"]

    moments: list[KeyMoment] = []

    def add(items: list[AnonCue], dim: str, label: str, k: int) -> None:
        for c in _spread(items, k):
            moments.append(KeyMoment(t=c.t, dimension=dim, text=f"{label}: {c.speaker}: {_clip(c.text, 140)}"))

    for item in personal["items"][:3]:
        moments.append(KeyMoment(t=item.t, dimension="D1", text=f"personal question: {item.speaker}: {item.text}"))
    for name in ("recap", "homework", "preview", "goodbye"):
        for item in closing_el[name][:1]:
            moments.append(KeyMoment(t=item.t, dimension="D4", text=f"closing {name}: {item.speaker}: {item.text}"))
    for s, e in mic:
        moments.append(KeyMoment(t=fmt_ts(s), dimension="D7",
                                 text=f"video audio played through the tutor's mic {fmt_ts(s)}-{fmt_ts(e)}"))
    add(greet, "D1", "greeting", 2)
    add(intro, "D1", "introduction", 2)
    add(named_q, "D2", "named question", 5)
    add(checks, "D3", "understanding check", 3)
    for s, e in shares[:3]:
        moments.append(KeyMoment(t=fmt_ts(s), dimension="D3", text=f"shared video playback {fmt_ts(s)}-{fmt_ts(e)}"))
    add(homework, "D4", "homework", 3)
    add(recap, "D4", "recap/goodbye", 3)
    add(praise, "D5", "praise", 3)
    add(av, "D7", "AV issue", 4)
    for s, e in gaps[:3]:
        moments.append(KeyMoment(t=fmt_ts(s), dimension="D3", text=f"no speech {fmt_ts(s)}-{fmt_ts(e)} (likely game play/practice)"))
    moments.sort(key=lambda m: (int(m.t.split(":")[0]), int(m.t.split(":")[1])))

    opening, closing = opening_closing(cues)
    if not labelled:
        students = _sorted_pseudos(addressed)
    return TranscriptSignals(
        metrics=metrics,
        opening_excerpt=opening,
        closing_excerpt=closing,
        key_moments=moments,
        students=students,
        tutor_spans=[(c.start, c.end) for c in tutor],
        gap_spans=gaps,
    )
