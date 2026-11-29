"""Tutor identification from a speaker-labelled transcript.

Skill rule: the tutor is the speaker with the most non-shared speech time who also opens
and closes the class. Student-heavy classes break the pure talk-time rule (a chatty child
can out-talk the tutor), so we combine several cheap features:

- share of non-shared speech time
- how many *other* speakers' names this speaker says (tutors call children by name)
- questions asked and praise given
- opening / closing the class
- being the ``Audio shared by`` sharer (shared video playback comes from the tutor)
"""

from __future__ import annotations

from dataclasses import dataclass

from classq.ingest.vtt import Cue
from classq.signals.lexicon import PRAISE_RE
from classq.signals.pseudonym import Pseudonymiser


@dataclass(frozen=True)
class SpeakerStats:
    label: str
    speech_s: float
    cues: int
    questions: int
    praise: int
    others_named: int
    opens: bool
    closes: bool
    is_sharer: bool
    score: float = 0.0


@dataclass(frozen=True)
class TutorPick:
    tutor: str | None
    confidence: float
    stats: list[SpeakerStats]
    reason: str


def _edge_speakers(cues: list[Cue], window_s: float = 300.0) -> tuple[set[str], set[str]]:
    own = [c for c in cues if c.speaker and not c.shared]
    if not own:
        return set(), set()
    t0, t1 = own[0].start, own[-1].end
    first = {c.speaker for c in own if c.start <= t0 + window_s}
    last = {c.speaker for c in own if c.end >= t1 - window_s}
    return first, last  # type: ignore[return-value]


def _others_named(label: str, cues: list[Cue], labels: list[str]) -> int:
    others = [lab for lab in labels if lab != label]
    if not others:
        return 0
    finder = Pseudonymiser({lab: lab for lab in others})
    named: set[str] = set()
    for c in cues:
        if c.speaker == label and not c.shared:
            _, hits = finder.redact(c.text)
            named.update(hits)
    return len(named)


def speaker_stats(cues: list[Cue]) -> list[SpeakerStats]:
    labels = sorted({c.speaker for c in cues if c.speaker and not c.shared})
    sharers = {c.speaker for c in cues if c.shared and c.speaker}
    first, last = _edge_speakers(cues)
    out = []
    for lab in labels:
        own = [c for c in cues if c.speaker == lab and not c.shared]
        out.append(
            SpeakerStats(
                label=lab,
                speech_s=sum(c.duration for c in own),
                cues=len(own),
                questions=sum(c.text.count("?") for c in own),
                praise=sum(len(PRAISE_RE.findall(c.text)) for c in own),
                others_named=_others_named(lab, cues, labels),
                opens=lab in first,
                closes=lab in last,
                is_sharer=lab.casefold() in {s.casefold() for s in sharers},
            )
        )
    return out


def _norm(v: float, mx: float) -> float:
    return v / mx if mx > 0 else 0.0


def score_speakers(stats: list[SpeakerStats]) -> list[SpeakerStats]:
    if not stats:
        return []
    mx = {
        "speech": max(s.speech_s for s in stats),
        "named": max(s.others_named for s in stats),
        "q": max(s.questions for s in stats),
        "praise": max(s.praise for s in stats),
    }
    scored = []
    for s in stats:
        score = (
            0.35 * _norm(s.speech_s, mx["speech"])
            + 0.25 * _norm(s.others_named, mx["named"])
            + 0.15 * _norm(s.questions, mx["q"])
            + 0.10 * _norm(s.praise, mx["praise"])
            + 0.05 * s.opens
            + 0.05 * s.closes
            + 0.30 * s.is_sharer
        )
        scored.append(SpeakerStats(**{**s.__dict__, "score": round(score, 4)}))
    return sorted(scored, key=lambda s: s.score, reverse=True)


def identify_tutor(cues: list[Cue]) -> TutorPick:
    stats = score_speakers(speaker_stats(cues))
    if not stats:
        return TutorPick(None, 0.0, [], "no labelled speakers")
    top = stats[0]
    if len(stats) == 1:
        return TutorPick(top.label, 0.5, stats, "only one labelled speaker")
    second = stats[1]
    margin = (top.score - second.score) / top.score if top.score > 0 else 0.0
    by_time = max(stats, key=lambda s: s.speech_s)
    reason = "highest combined score"
    if by_time.label != top.label:
        reason += " (not the longest talker: a participant spoke more)"
    return TutorPick(top.label, round(max(0.0, margin), 3), stats, reason)
