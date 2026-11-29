"""Compact verdict prompt: short rubric + one-paragraph calibration + FACTS + trimmed evidence.

No names, batch IDs, folder labels or recording IDs ever reach the prompt; `assert_clean`
enforces that before every call.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from classq.assess import config as cfg
from classq.assess.facts import (
    Facts,
    fmt_t,
    in_ranges,
    parse_excerpt,
    parse_t,
    render_facts,
    video_through_mic_ranges,
)
from classq.evidence import ClassEvidence

_SOURCE_RE = re.compile(r"<!--\s*source:\s*(\S+)\s+label:\s*(\w+)\s*-->")


@dataclass
class CalibrationExample:
    source: str
    label: str
    text: str


def load_calibration(path=cfg.CALIBRATION_PATH) -> list[CalibrationExample]:
    """Parse docs/calibration.md into examples. Source tags stay in code; only text goes to the prompt."""
    raw = path.read_text(encoding="utf-8")
    matches = list(_SOURCE_RE.finditer(raw))
    out: list[CalibrationExample] = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
        body = raw[m.end():end]
        body = re.split(r"\n## ", body)[0]  # stop at next label heading
        body = re.sub(r"\*\*[^*]+\*\*", "", body)  # drop "Excellent example A." headers
        body = " ".join(ln.strip().lstrip("-").strip() for ln in body.strip().splitlines() if ln.strip())
        out.append(CalibrationExample(m.group(1), m.group(2), body))
    return out


def select_calibration(examples: list[CalibrationExample], exclude: str | None) -> list[CalibrationExample]:
    """Leave-one-out: drop examples whose source equals `exclude` (e.g. 'B491_2026-06-29').

    A bare batch prefix ('B435') drops every example of that batch. Raises if `exclude` matches
    nothing, so a typo cannot silently leak the held-out example into the prompt.
    """
    if not exclude:
        return list(examples)
    key = exclude.strip()
    kept = [e for e in examples if not (e.source == key or e.source.startswith(key + "_"))]
    if len(kept) == len(examples):
        raise ValueError(f"exclude_calibration_batch={exclude!r} matches no calibration example")
    return kept


SYSTEM_PROMPT = """You are a senior teaching coordinator reviewing one online children's chess class (8x8 platform).
You judge teaching behaviour and on-screen professionalism, NOT chess correctness. Return JSON only.

RUBRIC (score each dimension 1=weak, 2=below adequate, 3=adequate/good, 4=strong):
D1 Opening & rapport (graded): 4 = sustained personal conversation in the opening (day, school, hobbies; many personal questions) and/or new joiners introduced to the group; 3 = a proper structured opening: greeting AND link to last class (recap or homework check) AND explicit topic introduction, OR some personal questions with individual greetings; 2 = greeting with only one of link/topic intro; 1 = straight into content, silence while waiting, or opening lost to AV trouble. A transactional but well-structured opening is a 3, not a 2.
D2 Inclusion: 4 = every present student gets named, conversational turns (follow-ups like "why?"); 3 = most students get named turns or the tutor checks everyone had a turn; 1-2 = few addressed, one dominates, or purely mechanical round-robin. Raw named-question counts do NOT indicate quality. In a ONE-TO-ONE class, score D2 on how conversational the exchange with the single student is; never lower it for "only one student".
D3 Delivery: 4 = students explain ideas, corrections come with reasons, videos paused and discussed; 3 = clear explanation; 1-2 = bare "Next."/"Okay" acknowledgements, video replaces teaching. "Any doubts?" counts do NOT indicate quality.
D4 Closure & homework: recap, homework, next-class preview, group goodbye. 4 = 3-4 of these; 3 = 2 incl. a tutor-led goodbye; 1 = 0-1 (ends on a video, a tournament, a 1:1 chat or no ending).
D5 Energy & warmth: 4 = warm contextual praise, students volunteer talk; 2-3 = neutral/transactional; 1 = flat, curt or dismissive, students ask tutor to speak louder.
D6 Visual: branded background, face visible and well lit, camera on. Use FACTS only (no images exist).
D7 AV quality: use the FACTS count of tutor-side AV cues after minute 5 (>=4 = failure).

LABEL: the final label is computed by code from your dimension scores, so score each dimension carefully and independently against the anchors above. For reference, code uses the mean of D1-D5: Excellent = D1 4 and mean 3.0+; Good = mean 2.6+ (e.g. a structured but transactional opening with solid teaching and closing); Poor = weak closing together with no rapport or an AV/visual failure, and mean below 2.5; otherwise Average. AV/visual problems cap the label. Low energy or warmth alone is never grounds for Poor. Still give your own holistic "label" (used only as a consistency check). Never raise scores for question counts, praise counts, video use, class length or student count.

TRAPS: transcript lines may be video audio played through the tutor's mic (fluent narrated monologue) — not tutor teaching. ASR mangles chess terms and code-switched speech into gibberish — ignore it, do not quote it as incoherence. Long gaps are usually game play/practice, not dead air. "SPK" = unlabelled ASR speaker (could be tutor or student).

OUTPUT RULES:
1. Score D1..D7 first (one rationale each, citing a FACT or timestamp), then give your holistic label. "summary": 2-3 sentences on the main strengths and gaps; do not state an overall label in it.
2. Write 6-9 observations covering the most decision-relevant dimensions, both strengths and weaknesses. Each "evidence" must contain at least one of: a [mm:ss] time that appears in the input, a metric value from FACTS, or a short verbatim quote (in double quotes, <=12 words, copied exactly from the EXCERPTS or KEY MOMENTS). Never invent times or quotes; never quote the reference classes.
3. "timestamp" = "mm:ss" or "mm:ss-mm:ss" taken from the input (one time or one range only). Give a timestamp on nearly every observation; use null only for whole-class frame metrics. Quotes must be one contiguous span; never join fragments with "..." and never insert pseudonyms into a quote.
4. Every weakness needs a concrete suggestion tied to this class (what to do, when, how), e.g. "Spend the first 3-4 minutes asking each student about their day before the recap". Strengths: suggestion null.
5. Use pseudonyms only (TUTOR, S1..). If evidence is thin (ASR only, unlabelled speakers, few frames), lower confidence and say why in "limitations".
"""


def _trim_head(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    return cut[: cut.rfind("\n")] if "\n" in cut else cut


def _trim_tail(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[-limit:]
    return cut[cut.find("\n") + 1:] if "\n" in cut else cut


def _drop_mic_video(excerpt: str, ranges: list[tuple[float, float]]) -> str:
    """Replace excerpt lines inside video-through-mic segments with one marker per segment."""
    if not ranges:
        return excerpt
    out, marked = [], set()
    skipping = False
    for raw in excerpt.splitlines():
        lines = parse_excerpt(raw)
        if lines:
            hit = next((r for r in ranges if r[0] <= lines[0].s <= r[1]), None)
            skipping = hit is not None
            if hit is not None and hit not in marked:
                marked.add(hit)
                out.append(f"[{fmt_t(hit[0])}-{fmt_t(hit[1])}] (video audio through tutor mic, omitted)")
        if not skipping:
            out.append(raw)
    return "\n".join(out)


def render_evidence(ev: ClassEvidence) -> str:
    mic = video_through_mic_ranges(ev)
    parts = [
        f"Recording length: {ev.duration_s / 60:.0f} min. Transcript source: {ev.transcript_source}. "
        f"Language: {ev.language_notes or 'n/a'}. Students listed: {len(ev.participants.students)}.",
    ]
    if ev.warnings:
        parts.append("Pipeline warnings: " + " | ".join(w[:200] for w in ev.warnings[:5]))
    km = [k for k in ev.key_moments if not in_ranges(parse_t(k.t) or -1, mic)][: cfg.KEY_MOMENTS_MAX]
    if km:
        parts.append("KEY MOMENTS:\n" + "\n".join(f"[{k.t}] {k.dimension} {k.text[: cfg.KEY_MOMENT_CHARS]}" for k in km))
    for name, val in (("homework_mentions", ev.metrics.homework_mentions), ("av_issue_cues", ev.metrics.av_issue_cues)):
        if val:
            parts.append(f"{name}:\n" + "\n".join(f"[{c.t}] {c.speaker or 'SPK'}: {c.text[:120]}" for c in val[:8]))
    segs = [f"video {s.start}-{s.end}" for s in ev.metrics.video_share_segments[:6]]
    segs += [f"game-play gap {s.start}-{s.end}" for s in ev.metrics.game_play_gaps[:6]]
    if segs:
        parts.append("Segments: " + "; ".join(segs))
    parts.append("OPENING EXCERPT:\n" + _trim_head(_drop_mic_video(ev.opening_excerpt, mic),
                                                   cfg.OPENING_EXCERPT_CHARS))
    parts.append("CLOSING EXCERPT:\n" + _trim_tail(_drop_mic_video(ev.closing_excerpt, mic),
                                                   cfg.CLOSING_EXCERPT_CHARS))
    return "\n\n".join(parts)


def build_messages(ev: ClassEvidence, facts: Facts, calibration: list[CalibrationExample]) -> list[dict]:
    order = {"Excellent": 0, "Good": 1, "Average": 2, "Poor": 3}
    cal = sorted(calibration, key=lambda e: order.get(e.label, 9))
    cal_txt = "\n".join(f"- {e.label}: {e.text}" for e in cal)
    user = (
        "REFERENCE CLASSES (judged by human reviewers; anonymised; for calibration only, do not cite):\n"
        f"{cal_txt}\n\n"
        "FACTS (computed by code; trust these, do not recount):\n"
        f"{render_facts(facts)}\n\n"
        "THIS CLASS — EVIDENCE:\n"
        f"{render_evidence(ev)}\n\n"
        "Now score D1-D7, choose the label and write the observations as JSON."
    )
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": redact(user)}]
    assert_clean(msgs)
    return msgs


_BATCH_TOKEN_RE = re.compile(r"\b[Bb]\d{3}(?:_\d{4}-\d{2}-\d{2})?\b")


def redact(text: str) -> str:
    """Remove identifiers that can appear in speech (e.g. a tutor saying a batch code)."""
    return _BATCH_TOKEN_RE.sub("[BATCH]", text)


_FORBIDDEN = [
    re.compile(r"\bB\d{3}(?:_\d{4}-\d{2}-\d{2})?\b"),  # batch IDs / folder names
    re.compile(r"\b(?:excellent|good|average|weak|quality issue)[/\\]", re.I),  # folder labels as paths
    re.compile(r"gsk_[A-Za-z0-9]{10,}"),  # API keys
]


def assert_clean(messages: list[dict]) -> None:
    for msg in messages:
        for pat in _FORBIDDEN:
            hit = pat.search(msg["content"])
            if hit:
                raise ValueError(f"prompt contains a forbidden identifier pattern ({pat.pattern}); refusing to send")


def estimate_tokens(messages: list[dict]) -> int:
    """Pre-call estimate. Measured 2026-11-28 on gpt-oss-120b: ~3.3 chars/token for this prompt
    (18.7k chars -> 5,607 prompt tokens incl. the chat template). The real count is logged from `usage`."""
    return int(sum(len(m["content"]) for m in messages) / 3.3) + 60
