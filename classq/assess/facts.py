"""Deterministic dimension facts computed in code from ClassEvidence.

The model is never asked to count. Everything countable (closing elements, AV cues after
minute 5, visual ratios, inclusion coverage, rapport questions in the opening) is computed
here and passed to the prompt as FACTS. The same flags drive the D4/D6/D7 caps in `caps.py`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from classq.assess import config as cfg
from classq.evidence import ClassEvidence

_LINE_RE = re.compile(r"^\[(\d{1,3}:\d{2}(?::\d{2})?)\]\s*([^:\]]{1,24}):\s?(.*)$")
_STUDENT_RE = re.compile(r"^S\d+$")


def parse_t(t: str | None) -> float | None:
    """'mm:ss' (minutes may exceed 59) or 'h:mm:ss' -> seconds."""
    if not t:
        return None
    parts = t.strip().split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    if len(nums) == 3:
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    return None


def fmt_t(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 60:02d}:{s % 60:02d}"


@dataclass
class Line:
    t: str
    s: float
    speaker: str | None
    text: str


def parse_excerpt(excerpt: str) -> list[Line]:
    """Parse '[mm:ss] SPEAKER: text' lines; continuation lines are appended to the previous one."""
    out: list[Line] = []
    for raw in (excerpt or "").splitlines():
        m = _LINE_RE.match(raw.strip())
        if m:
            sec = parse_t(m.group(1))
            out.append(Line(m.group(1), sec if sec is not None else 0.0, m.group(2).strip(), m.group(3)))
        elif out and raw.strip():
            out[-1].text += " " + raw.strip()
    return out


def video_through_mic_ranges(ev: ClassEvidence) -> list[tuple[float, float]]:
    out = []
    for sg in ev.metrics.video_through_mic_segments:
        a, b = parse_t(sg.start), parse_t(sg.end)
        if a is not None and b is not None:
            out.append((a, b))
    return out


def _seg_labels(ev: ClassEvidence) -> list[tuple[str, str]]:
    return [(sg.start, sg.end) for sg in ev.metrics.video_through_mic_segments]


def in_ranges(sec: float, ranges: list[tuple[float, float]]) -> bool:
    return any(a <= sec <= b for a, b in ranges)


def is_tutor_side(speaker: str | None) -> bool:
    """TUTOR, unlabelled ASR speech (SPK/None) or anything that is not a student pseudonym."""
    return speaker is None or not _STUDENT_RE.match(speaker.strip())


# --- lexicons used only for facts (signal lexicons live in classq.signals.lexicon) ----------
NEW_JOINER_RE = re.compile(
    r"\b(introduce (?:yourself|yourselves)|new (?:student|friend|joinee|joiner|member)|say hi|"
    r"say hello|welcome to (?:our|the|this) (?:class|group|batch)|tell (?:us|everyone) about yourself)\b",
    re.I,
)
TOPIC_INTRO_RE = re.compile(
    r"\b(today(?:'s)? (?:we (?:will|are going to|'ll)|topic|class|lesson|we're going to)|"
    r"today we|we will be learning|we are going to learn|our topic)\b",
    re.I,
)
LAST_CLASS_RE = re.compile(
    r"\b(last class|previous class|last session|previous session|last time|previous lesson|"
    r"last week|remember (?:the|what))\b",
    re.I,
)
DISMISSIVE_RE = re.compile(
    r"\b(not my problem|i don'?t care|whatever|be quiet|stop talking|shut up|keep quiet|"
    r"don'?t disturb|i told you already)\b",
    re.I,
)
LOUDER_RE = re.compile(r"\b(louder|can'?t hear (?:you|sir|ma'?am|miss)|cannot hear (?:you|sir))\b", re.I)
STUDENT_REQUEST_RE = re.compile(
    r"\b(unmute|turn on (?:your )?(?:camera|video)|switch on|camera on|open (?:your )?camera|"
    r"your (?:camera|video))\b",
    re.I,
)


@dataclass
class Facts:
    """Deterministic facts per dimension + the flags used for caps."""

    lines: dict[str, list[str]] = field(default_factory=dict)  # dimension -> fact sentences
    flags: dict[str, bool] = field(default_factory=dict)
    numbers: dict[str, float] = field(default_factory=dict)  # named metric values (for verification)
    reliability_notes: list[str] = field(default_factory=list)  # feed into limitations/confidence
    confidence_ceiling: str = "high"
    d6_fail_reasons: list[str] = field(default_factory=list)
    d6_issue_reasons: list[str] = field(default_factory=list)
    d7_times: list[str] = field(default_factory=list)

    def add(self, dim: str, text: str) -> None:
        self.lines.setdefault(dim, []).append(text)


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{round(100 * x)}%"


def _seg_minutes(segs) -> float:
    return sum(float(getattr(s, "duration_s", 0.0) or 0.0) for s in segs) / 60.0


def compute_facts(ev: ClassEvidence) -> Facts:
    f = Facts()
    m, v = ev.metrics, ev.visual
    mic_video = video_through_mic_ranges(ev)
    opening = [ln for ln in parse_excerpt(ev.opening_excerpt) if not in_ranges(ln.s, mic_video)]
    closing = [ln for ln in parse_excerpt(ev.closing_excerpt) if not in_ranges(ln.s, mic_video)]
    asr = ev.transcript_source not in ("vtt", "none")
    unlabelled = asr or any("no speaker labels" in w.lower() for w in ev.warnings)
    duration_min = ev.duration_s / 60.0 if ev.duration_s else 0.0

    # ---------------- context / reliability ----------------
    if ev.transcript_source == "none":
        f.reliability_notes.append("No transcript available: D1-D5 cannot be judged from speech.")
        f.confidence_ceiling = "low"
    elif asr:
        src = {"groq_whisper": "Groq Whisper speech recognition", "local_asr": "local speech recognition"}.get(
            ev.transcript_source, "speech recognition")
        f.reliability_notes.append(
            f"No Zoom transcript was supplied; the transcript comes from {src}, which mangles names and "
            "code-switched speech and may lack speaker labels, so rapport, inclusion and closing evidence is "
            "less reliable."
        )
        f.confidence_ceiling = "medium"
    if mic_video:
        f.add("D3", "Video audio played through the tutor's mic (excluded from tutor-speech judgements): "
                    + ", ".join(f"{a}-{b}" for a, b in _seg_labels(ev)) + ".")
    if m.low_coherence_ratio is not None and m.low_coherence_ratio > 0.25:
        f.reliability_notes.append(
            f"{_pct(m.low_coherence_ratio)} of transcript lines look like ASR gibberish (likely code-switching)."
        )
        f.confidence_ceiling = "low" if m.low_coherence_ratio > 0.5 else min_conf(f.confidence_ceiling, "medium")

    # ---------------- D1 opening & rapport ----------------
    pq = m.personal_questions_first10
    joiner = [ln for ln in opening if NEW_JOINER_RE.search(ln.text)] + [
        c for c in m.self_intro_cues if (parse_t(c.t) or 0) <= 900
    ]
    topic = next((ln for ln in opening if is_tutor_side(ln.speaker) and TOPIC_INTRO_RE.search(ln.text)), None)
    last_link = next((ln for ln in opening if LAST_CLASS_RE.search(ln.text)), None)
    greet = [c for c in m.greeting_cues if (parse_t(c.t) or 0) <= 600]
    first_speech = opening[0].t if opening else None
    f.numbers["personal_questions_first10"] = pq.count
    f.flags["d1_weak_rapport"] = pq.count <= cfg.PERSONAL_RAPPORT_WEAK_MAX
    examples = "; ".join(f"[{it.t}] \"{it.text[:60]}\"" for it in pq.items[:3])
    f.add("D1", f"Personal (non-chess) questions by the tutor in the first 10 min: {pq.count}"
                + (f" (e.g. {examples})" if examples else "")
                + ". Graded evidence: more personal conversation = stronger rapport (reference classes: "
                  "0-1 none, 2-3 some, 5+ seen only in the best classes); weigh it with the opening excerpt, "
                  "not as a cutoff.")
    f.add("D1", f"Greeting cues in first 10 min: {len(greet)}" + (f" (first at [{greet[0].t}])" if greet else "")
                + (f"; first speech at [{first_speech}]" if first_speech else "") + ".")
    f.add("D1", "Link to last class in opening: " + (f"yes at [{last_link.t}]" if last_link else "not found") + "; "
                "explicit topic introduction: " + (f"yes at [{topic.t}]" if topic else "not found") + ".")
    f.add("D1", "New-joiner / self-introduction cue: " + (f"yes at [{joiner[0].t}]" if joiner else "none found") + ".")

    # ---------------- D2 inclusion ----------------
    n_students = len(ev.participants.students)
    addressed = len(m.students_addressed_by_tutor) or m.students_addressed
    f.numbers["students_present"] = n_students
    f.numbers["students_addressed"] = addressed
    one_to_one = n_students == 1 or (not unlabelled and n_students <= 1 and m.students_spoke <= 1)
    f.flags["one_to_one"] = one_to_one
    if one_to_one:
        f.add("D2", "ONE-TO-ONE class (a single student): group-coverage metrics do not apply. Judge D2 on how "
                    "conversational and responsive the tutor is with that student; do not penalise for 'only one "
                    "student'.")
        f.reliability_notes.append(
            "One-to-one class: the rubric's inclusion criteria were designed for groups, so D2 was judged on "
            "the single student's turns and not used against the label."
        )
    cov = f"{addressed}/{n_students}" if n_students else f"{addressed}/unknown"
    f.add("D2", f"Students addressed by name by the tutor: {cov}; students who spoke: "
                + ("unknown (no speaker labels)" if unlabelled else str(m.students_spoke)) + ".")
    if m.student_turns and not unlabelled:
        turns = sorted(m.student_turns.items(), key=lambda kv: -kv[1])
        total = sum(t for _, t in turns) or 1
        top_share = turns[0][1] / total
        f.numbers["top_student_turn_share"] = round(top_share, 2)
        f.add("D2", f"Student turns: {dict(turns[:6])}; most active student has {_pct(top_share)} of turns.")
    f.add("D2", f"Named questions: {m.named_questions} (NOT a quality signal: higher in Poor than Excellent classes "
                "in the reference set; judge whether turns are conversational and cover everyone).")
    if unlabelled and n_students:
        f.add("D2", "Student pseudonyms come from name-like words in ASR text: coverage is approximate.")

    # ---------------- D3 delivery ----------------
    video_min = _seg_minutes(m.video_share_segments)
    f.numbers["video_minutes"] = round(video_min, 1)
    f.add("D3", f"Understanding checks ('any doubts?' style): {len(m.understanding_checks)} (NOT a quality signal "
                "on its own). Video playback: " + (f"{video_min:.1f} min" if m.video_share_segments else "none detected")
                + ".")

    # ---------------- D4 closure & homework ----------------
    ce = m.closing_elements
    hw = list(m.homework_mentions)
    elements = {
        "recap": ce.recap,
        "homework": ce.homework,
        "next-class preview": ce.preview,
        "group goodbye": ce.goodbye,
    }
    n_el = ce.count
    f.numbers["closing_elements"] = n_el
    hw_anywhere = bool(hw or ce.homework)
    last_speech = max((ln.s for ln in closing), default=None)
    ends_on = None
    if last_speech is not None:
        for kind, segs in (("video playback", list(m.video_share_segments) + list(m.video_through_mic_segments)),
                           ("game play / tournament", m.game_play_gaps)):
            for sg in segs:
                end = parse_t(sg.end)
                if end is not None and end >= last_speech - 180:
                    ends_on = f"{kind} ({sg.start}-{sg.end})"
    if ev.duration_s and last_speech is not None:
        tail_min = (ev.duration_s - last_speech) / 60.0
        f.numbers["minutes_after_last_speech"] = round(tail_min, 1)
    # Weak closure = <= 1 closing element AND no homework anywhere in the class (findings: homework in
    # 0 of 4 Poor classes; a tutor-led wrap-up in all Average-or-better classes).
    f.flags["d4_weak"] = (n_el <= cfg.D4_WEAK_MAX_ELEMENTS and not hw_anywhere
                          and ev.transcript_source != "none")
    hw_txt = ", ".join(f"[{h.t}]" for h in hw[:3]) if hw else "none found in the whole class"
    parts = []
    for k, items in elements.items():
        parts.append(f"{k}=" + (f"yes [{items[0].t}]" if items else "no"))
    f.add("D4", f"Closing elements in the final ~10 min (detected in tutor speech"
                + (f" from {ce.window_start}" if ce.window_start else "") + f"): {n_el}/4 -> " + ", ".join(parts) + ".")
    f.add("D4", f"Homework mentions across the whole class: {hw_txt}.")
    if last_speech is not None:
        f.add("D4", f"Last transcribed speech at [{fmt_t(last_speech)}] of a {duration_min:.0f}-min recording"
                    + (f"; class appears to end on {ends_on}" if ends_on else "") + ".")
    if f.flags["d4_weak"]:
        f.add("D4", "Weak closure (<= 1 of 4 elements and no homework): in the reference set this separates "
                    "Poor from Average+.")

    # ---------------- D5 energy & warmth ----------------
    if m.student_wpm is not None:
        f.numbers["student_wpm"] = m.student_wpm
        f.add("D5", f"Student words per minute: {m.student_wpm:.1f} (reference: ~32 in the liveliest classes, "
                    "<= 20 elsewhere; one Good class had 3.6, so this is supporting evidence only).")
    f.add("D5", "Low energy or warmth alone is an Average-level or Good-level gap, never grounds for Poor.")
    all_lines = opening + closing
    dismissive = [ln for ln in all_lines if DISMISSIVE_RE.search(ln.text)] + [
        k for k in ev.key_moments if DISMISSIVE_RE.search(k.text)
    ]
    louder = [ln for ln in all_lines if not is_tutor_side(ln.speaker) and LOUDER_RE.search(ln.text)]
    louder += [c for c in m.av_issue_cues if not is_tutor_side(c.speaker) and LOUDER_RE.search(c.text)]
    pitch = m.pitch_std_semitones
    f.add("D5", "Prosody (" + ("all speech, no speaker labels" if unlabelled else "tutor") + "): pitch variability "
                + (f"{pitch:.1f} semitones std" if pitch is not None else "n/a")
                + (f", {m.pitch_std_hz:.0f} Hz std" if m.pitch_std_hz else "")
                + (f", mean loudness {m.rms_db_mean:.1f} dB" if m.rms_db_mean else "")
                + (f", silence ratio {_pct(m.silence_ratio)}" if m.silence_ratio is not None else "")
                + ". No calibrated threshold yet: treat as weak evidence.")
    f.add("D5", f"Praise words: {m.praise_count} (NOT a quality signal on its own). Dismissive-phrase cues: "
                + (", ".join(f"[{getattr(d, 't', '')}]" for d in dismissive[:3]) if dismissive else "none")
                + "; student asks tutor to speak louder: " + (f"yes [{louder[0].t}]" if louder else "no") + ".")

    # ---------------- D6 visual professionalism ----------------
    reliable = v.frames_sampled >= cfg.D6_MIN_FRAMES and v.camera_on_ratio is not None
    f.flags["visual_reliable"] = reliable
    for k in ("camera_on_ratio", "face_visible_ratio", "branded_background_ratio", "lighting_ok_ratio",
              "screen_share_ratio"):
        val = getattr(v, k, None)
        if val is not None:
            f.numbers[k] = val
    f.add("D6", f"Local frame analysis over {v.frames_sampled} frames: camera on {_pct(v.camera_on_ratio)}, "
                f"face visible {_pct(v.face_visible_ratio)}, lighting ok {_pct(v.lighting_ok_ratio)}, "
                f"background-consistency proxy {_pct(v.branded_background_ratio)} (low confidence, not logo "
                f"recognition), screen share {_pct(v.screen_share_ratio)}.")
    if v.camera_off_times:
        f.add("D6", "Camera off / placeholder frames at: " + ", ".join(v.camera_off_times[:8])
                    + ". Isolated frames are normal in most classes; only sustained camera-off matters.")
    if v.face_luma_median is not None:
        f.add("D6", f"Median face luminance {v.face_luma_median:.0f}/255 (ok range 70-225).")
    d6_fail_reasons: list[str] = []
    d6_issue_reasons: list[str] = []
    if reliable:
        if v.camera_on_ratio is not None and v.camera_on_ratio < cfg.D6_CAMERA_ON_FAIL:
            d6_fail_reasons.append(f"camera on in only {_pct(v.camera_on_ratio)} of frames")
        if v.face_visible_ratio is not None and v.face_visible_ratio < cfg.D6_FACE_VISIBLE_FAIL:
            d6_fail_reasons.append(f"face visible in only {_pct(v.face_visible_ratio)} of frames")
        if v.lighting_ok_ratio is not None and v.lighting_ok_ratio < cfg.D6_LIGHTING_ISSUE:
            d6_issue_reasons.append(f"lighting ok in only {_pct(v.lighting_ok_ratio)} of face frames")
        # Sustained camera-off only: isolated placeholder frames occur in nearly every class
        # (speaker switching, joining), so they are not treated as an issue.
        if (not d6_fail_reasons and v.camera_on_ratio is not None
                and v.camera_on_ratio < cfg.D6_CAMERA_ON_ISSUE):
            d6_issue_reasons.append(f"camera off/placeholder in {_pct(1 - v.camera_on_ratio)} of sampled frames")
        # branded_background_ratio is a low-confidence proxy: reported as a fact, never an issue/cap.
    else:
        f.reliability_notes.append(
            f"Visual evidence is thin ({v.frames_sampled} frames sampled): D6 is not scored from frames."
        )
    if any("no speaker labels" in n.lower() for n in v.notes):
        f.reliability_notes.append("The face measured in frames may belong to any participant (no speaker labels).")
    f.flags["d6_fail"] = bool(d6_fail_reasons)
    f.flags["d6_issue"] = bool(d6_issue_reasons) or bool(d6_fail_reasons)
    f.d6_fail_reasons = d6_fail_reasons
    f.d6_issue_reasons = d6_issue_reasons
    if d6_fail_reasons:
        f.add("D6", "D6 FAILURE (code rule): " + "; ".join(d6_fail_reasons) + ".")
    if d6_issue_reasons:
        f.add("D6", "D6 issue (code rule): " + "; ".join(d6_issue_reasons) + ".")

    # ---------------- D7 technical / AV ----------------
    tutor_av = [c for c in m.av_issue_cues
                if (parse_t(c.t) or 0) > cfg.AV_GRACE_PERIOD_S and is_tutor_side(c.speaker)
                and not STUDENT_REQUEST_RE.search(c.text)]
    early_av = [c for c in m.av_issue_cues if (parse_t(c.t) or 0) <= cfg.AV_GRACE_PERIOD_S]
    student_av = [c for c in m.av_issue_cues if not is_tutor_side(c.speaker)
                  and (parse_t(c.t) or 0) > cfg.AV_GRACE_PERIOD_S]
    f.numbers["tutor_av_cues_after_5min"] = len(tutor_av)
    f.flags["d7_fail"] = len(tutor_av) >= cfg.D7_TUTOR_AV_CUES_FAIL
    f.flags["d7_minor"] = cfg.D7_TUTOR_AV_CUES_MINOR <= len(tutor_av) < cfg.D7_TUTOR_AV_CUES_FAIL
    f.d7_times = [c.t for c in tutor_av]
    f.add("D7", f"Tutor-side AV-trouble cues after minute 5 (excluding camera/unmute requests to students): "
                f"{len(tutor_av)}" + (" at " + ", ".join(f"[{c.t}]" for c in tutor_av[:6]) if tutor_av else "")
                + f"; start-of-class checks (first 5 min): {len(early_av)}; student-side complaints after "
                  f"minute 5: {len(student_av)}. Reference: >= {cfg.D7_TUTOR_AV_CUES_FAIL} = failure, <= 1 normal.")
    if f.flags["d7_fail"]:
        f.add("D7", "D7 FAILURE (code rule): repeated tutor-side audio/visual trouble.")
    if unlabelled:
        f.add("D7", "Without speaker labels, AV cues cannot be split into tutor vs student side.")

    return f


def min_conf(a: str, b: str) -> str:
    order = ("low", "medium", "high")
    return order[min(order.index(a), order.index(b))]


def render_facts(f: Facts) -> str:
    out = []
    for dim in ("D1", "D2", "D3", "D4", "D5", "D6", "D7"):
        for line in f.lines.get(dim, []):
            out.append(f"{dim}: {line}")
    return "\n".join(out)
