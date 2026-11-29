"""Zoom WebVTT parsing.

Zoom cue text looks like ``Speaker Name: utterance``. Quirks handled here:
- ``Audio shared by <Name>: ...`` is shared video playback -> ``shared=True`` and the
  sharer's name is kept separately (it is almost always the tutor).
- Speaker labels may be mangled (``__NAME__X__``), device names (``HP``, ``x's iPhone``)
  or differ only in case between cues -> labels are normalised case-insensitively.
- Optional cue identifiers, cue settings, CRLF, BOM, multi-line cue text.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path

_TS = r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})"
_TIMING_RE = re.compile(rf"^\s*{_TS}\s*-->\s*{_TS}")
_SPEAKER_RE = re.compile(r"^\s*([^:\n]{1,80}?)\s*:\s+(.*)$", re.S)
_SHARED_RE = re.compile(r"^audio shared by\s+(.+)$", re.I)
_MAX_LABEL_WORDS = 8


@dataclass(frozen=True)
class Cue:
    """One transcript unit. ``speaker`` is the raw (normalised) label, or None."""

    start: float
    end: float
    text: str
    speaker: str | None = None
    shared: bool = False

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Cue":
        return Cue(**d)


def fmt_ts(seconds: float) -> str:
    """Seconds -> ``mm:ss`` (minutes are not wrapped at 60)."""
    s = max(0, int(round(seconds)))
    return f"{s // 60:02d}:{s % 60:02d}"


def _to_seconds(h: str | None, m: str, s: str, ms: str) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000.0


def normalise_label(label: str) -> str:
    """Collapse whitespace; used as the identity key for a speaker (case-insensitive)."""
    return " ".join(label.split())


def split_speaker(text: str) -> tuple[str | None, str, bool]:
    """Split ``"Name: utterance"`` -> (speaker, utterance, shared).

    For ``Audio shared by X: ...`` the speaker is ``X`` and shared is True.
    Text without a plausible speaker label returns (None, text, False).
    """
    m = _SPEAKER_RE.match(text)
    if not m:
        return None, text.strip(), False
    label, body = m.group(1).strip(), m.group(2).strip()
    if not label or len(label.split()) > _MAX_LABEL_WORDS:
        return None, text.strip(), False
    shared = _SHARED_RE.match(label)
    if shared:
        return normalise_label(shared.group(1)), body, True
    return normalise_label(label), body, False


def parse_vtt_text(raw: str) -> list[Cue]:
    """Parse WebVTT content into cues sorted by start time. Never raises on bad blocks."""
    raw = raw.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", raw):
        lines = [ln for ln in block.split("\n") if ln.strip()]
        idx = next((i for i, ln in enumerate(lines) if _TIMING_RE.match(ln)), None)
        if idx is None:
            continue  # header, NOTE, STYLE, or junk
        m = _TIMING_RE.match(lines[idx])
        assert m is not None
        start = _to_seconds(*m.groups()[0:4])
        end = _to_seconds(*m.groups()[4:8])
        text = " ".join(ln.strip() for ln in lines[idx + 1 :]).strip()
        text = re.sub(r"<[^>]+>", "", text)  # strip voice/style tags
        if not text:
            continue
        speaker, body, shared = split_speaker(text)
        if not body:
            continue
        cues.append(Cue(start=start, end=max(end, start), text=body, speaker=speaker, shared=shared))
    cues.sort(key=lambda c: (c.start, c.end))
    return _merge_label_case(cues)


def _merge_label_case(cues: list[Cue]) -> list[Cue]:
    """Map labels differing only in case to the most frequent spelling."""
    counts: dict[str, dict[str, int]] = {}
    for c in cues:
        if c.speaker:
            counts.setdefault(c.speaker.casefold(), {}).setdefault(c.speaker, 0)
            counts[c.speaker.casefold()][c.speaker] += 1
    canon = {k: max(v.items(), key=lambda kv: kv[1])[0] for k, v in counts.items()}
    return [
        Cue(c.start, c.end, c.text, canon[c.speaker.casefold()], c.shared) if c.speaker else c
        for c in cues
    ]


def parse_vtt(path: Path) -> list[Cue]:
    return parse_vtt_text(Path(path).read_text(encoding="utf-8", errors="replace"))
