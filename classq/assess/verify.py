"""Evidence verification: every observation must be anchored in the input evidence.

Rules
- Timestamps: each end of "mm:ss" / "mm:ss-mm:ss" must lie within TOLERANCE_S of a time that
  appears in the evidence (excerpt markers, cue times, segment bounds, frame times). Otherwise
  the timestamp is removed and the observation is flagged.
- Quoted snippets ("..." in the evidence field) must appear (normalised, or fuzzy >= 0.85) in
  the evidence text (fuzzy >= 0.9; quotes spliced with "..." must match verbatim). A fabricated quote
  drops the whole observation.
- An observation survives only if at least one anchor remains: a verified timestamp, a verified
  quote, a verified [mm:ss] inside the evidence text, or a number that matches a metric/fact.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from classq.assess.facts import Facts, parse_t
from classq.assess.schema import Observation
from classq.evidence import ClassEvidence

TOLERANCE_S = 20.0
_TIME_RE = re.compile(r"\b(\d{1,3}:\d{2}(?::\d{2})?)\b")
_QUOTE_RE = re.compile(r"[\"“”]([^\"“”]{4,200})[\"“”]")
_NUM_RE = re.compile(r"(?<![\d:])(\d+(?:\.\d+)?)(\s*%)?(?![\d:])")
_GENERIC_SUGGESTIONS = re.compile(
    r"^(?:try to )?(?:be more|improve|work on|focus on|consider)\b.{0,25}$", re.I
)


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", s.lower()).split())


class EvidenceIndex:
    def __init__(self, ev: ClassEvidence, facts: Facts, extra_text: str = ""):
        texts = [ev.opening_excerpt, ev.closing_excerpt, extra_text]
        times: list[str] = []
        m, v = ev.metrics, ev.visual
        for coll in (m.homework_mentions, m.av_issue_cues, m.greeting_cues, m.self_intro_cues,
                     m.recap_goodbye_cues, m.understanding_checks, ev.key_moments,
                     m.closing_elements.recap, m.closing_elements.homework, m.closing_elements.preview,
                     m.closing_elements.goodbye, m.personal_questions_first10.items):
            for c in coll:
                times.append(c.t)
                texts.append(c.text)
        for sg in list(m.video_share_segments) + list(m.game_play_gaps) + list(m.video_through_mic_segments):
            times += [sg.start, sg.end]
        times += list(v.camera_off_times) + list(v.no_face_times)
        texts += list(v.notes)
        for line in [ln for lines in facts.lines.values() for ln in lines]:
            texts.append(line)
        blob = "\n".join(t for t in texts if t)
        times += _TIME_RE.findall(blob)
        self.seconds = sorted({s for s in (parse_t(t) for t in times) if s is not None})
        self.text_norm = _norm(blob)
        self.numbers = self._collect_numbers(ev, facts, blob)

    @staticmethod
    def _collect_numbers(ev: ClassEvidence, facts: Facts, blob: str) -> set[float]:
        nums: set[float] = set()
        for val in facts.numbers.values():
            if val is None:
                continue
            nums.add(round(float(val), 2))
            if 0 <= val <= 1:
                nums.add(round(100 * float(val)))
        for k, val in ev.metrics.model_dump().items():
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                nums.add(round(float(val), 2))
                nums.add(round(float(val)))
        for k, val in ev.visual.model_dump().items():
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                nums.add(round(float(val), 3))
                nums.add(round(float(val), 2))
                if 0 <= val <= 1:
                    nums.add(round(100 * float(val)))
        for tok, _pct in _NUM_RE.findall(_TIME_RE.sub(" ", blob)):
            nums.add(round(float(tok), 2))
        nums.add(round(ev.duration_s / 60))
        nums.add(float(len(ev.participants.students)))
        return nums

    def time_ok(self, t: str) -> bool:
        s = parse_t(t)
        if s is None:
            return False
        return any(abs(s - k) <= TOLERANCE_S for k in self.seconds)

    def quote_ok(self, quote: str) -> bool:
        q = _norm(quote)
        if not q:
            return True
        if q in self.text_norm:
            return True
        if "..." in quote or "…" in quote:
            return False  # spliced fragments must match verbatim as a whole
        words = q.split()
        if len(words) < 3:
            return False
        # fuzzy: scan windows starting at occurrences of the first word
        n = len(q)
        start = 0
        while True:
            i = self.text_norm.find(words[0], start)
            if i < 0:
                return False
            window = self.text_norm[i: i + n + 10]
            if SequenceMatcher(None, q, window[: n]).ratio() >= 0.9:
                return True
            start = i + 1

    def number_ok(self, evidence: str) -> bool:
        stripped = _TIME_RE.sub(" ", evidence)
        for tok, _pct in _NUM_RE.findall(stripped):
            val = float(tok)
            if val in (0.0, 1.0) and not _pct:
                continue  # too common to count as an anchor
            if round(val, 2) in self.numbers or round(val) in self.numbers:
                return True
        return False


def verify_observations(obs: list[Observation], index: EvidenceIndex) -> tuple[list[Observation], list[str]]:
    """Return (kept observations, notes about what was dropped/flagged)."""
    kept: list[Observation] = []
    notes: list[str] = []
    for i, o in enumerate(obs):
        quotes = _QUOTE_RE.findall(o.evidence)
        bad_quotes = [q for q in quotes if not index.quote_ok(q)]
        if bad_quotes:
            notes.append(f"dropped observation {i + 1} ({o.dimension}): quote not found in evidence")
            continue
        ts_ok = False
        if o.timestamp:
            ends = [p.strip() for p in o.timestamp.split("-") if p.strip()]
            if ends and all(index.time_ok(p) for p in ends):
                ts_ok = True
            else:
                notes.append(f"removed unverified timestamp {o.timestamp} from observation {i + 1} ({o.dimension})")
                o = o.model_copy(update={"timestamp": None})
        inline_times = _TIME_RE.findall(o.evidence)
        inline_ok = any(index.time_ok(t) for t in inline_times)
        bad_inline = [t for t in inline_times if not index.time_ok(t)]
        if bad_inline:
            notes.append(f"observation {i + 1} ({o.dimension}) cites unverified time(s) {', '.join(bad_inline)}")
            if not (ts_ok or quotes or index.number_ok(o.evidence)):
                continue
        anchored = ts_ok or bool(quotes) or inline_ok or index.number_ok(o.evidence)
        if not anchored:
            notes.append(f"dropped observation {i + 1} ({o.dimension}): no verifiable timestamp, quote or metric")
            continue
        kept.append(o)
    return kept, notes


def is_specific(o: Observation) -> bool:
    """Self-check mirroring the evaluator's specificity bar: anchored evidence + concrete suggestion."""
    has_anchor = bool(o.timestamp) or bool(_TIME_RE.search(o.evidence)) or bool(_QUOTE_RE.search(o.evidence)) \
        or bool(_NUM_RE.search(o.evidence))
    if not has_anchor:
        return False
    if o.polarity == "weakness":
        s = (o.suggestion or "").strip()
        if len(s) < 25 or _GENERIC_SUGGESTIONS.match(s):
            return False
    return True
