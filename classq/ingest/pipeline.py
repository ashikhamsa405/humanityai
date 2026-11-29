"""End-to-end ingestion: recording (+ optional VTT) -> anonymised ClassEvidence + sampled frames.

Every expensive stage is cached under ``data/cache/<sha256 prefix>/``. Failures in a stage
(no audio stream, corrupt file, ASR timeout, unreadable VTT) become ``warnings`` rather than
exceptions, so the caller always gets an evidence object.
"""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from classq import DEFAULT_DATA_DIR
from classq.evidence import ClassEvidence, Metrics, Participants, SampledFrame, Visual
from classq.ingest import asr as asr_mod
from classq.ingest import groq_asr
from classq.ingest.cache import StageCache, file_sha256
from classq.ingest.media import MediaError, ProbeInfo, extract_audio, frame_schedule, probe, sample_frames
from classq.ingest.vtt import Cue, parse_vtt
from classq.signals import prosody as prosody_mod
from classq.signals import visual as visual_mod
from classq.signals.pseudonym import Pseudonymiser, build_label_map, label_token_patterns, scrub
from classq.signals.speakers import identify_tutor
from classq.signals.transcript import anonymise_cues, transcript_signals

ProgressFn = Callable[[str, float], None]

# overall progress fraction at the *start* of each stage
_STAGE_START = {"hash": 0.0, "probe": 0.03, "audio": 0.05, "transcript": 0.15, "frames": 0.75,
                "signals": 0.92, "done": 1.0}
_STAGE_END = {"hash": 0.03, "probe": 0.05, "audio": 0.15, "transcript": 0.75, "frames": 0.92,
              "signals": 1.0, "done": 1.0}

LOW_TUTOR_CONFIDENCE = 0.3
LOW_COHERENCE_FLAG = 0.08
ASR_SOURCES = frozenset({"groq_whisper", "local_asr"})


@dataclass
class _Run:
    """Mutable bookkeeping for one pipeline run (timings, warnings, progress)."""

    progress: ProgressFn | None
    timings: dict[str, float] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def report(self, stage: str, within: float = 0.0) -> None:
        if self.progress is None:
            return
        a, b = _STAGE_START[stage], _STAGE_END[stage]
        try:
            self.progress(stage, round(a + (b - a) * min(1.0, max(0.0, within)), 4))
        except Exception:  # a broken UI callback must not kill ingestion
            pass

    def timed(self, stage: str, t0: float) -> None:
        self.timings[stage] = round(self.timings.get(stage, 0.0) + time.perf_counter() - t0, 2)


# ------------------------------------------------------------------ stages


def _probe_stage(src: Path, cache: StageCache, run: _Run) -> ProbeInfo | None:
    cached = cache.load_json("probe.json")
    if cached:
        return ProbeInfo(**cached)
    try:
        info = probe(src)
    except MediaError as exc:
        run.warnings.append(f"media probe failed ({exc}); audio, frames and prosody unavailable")
        return None
    cache.save_json("probe.json", info.to_dict())
    return info


def _audio_stage(src: Path, info: ProbeInfo | None, cache: StageCache, run: _Run) -> Path | None:
    wav = cache.path("audio.wav")
    if wav.exists() and wav.stat().st_size > 1024:
        return wav
    if info is None:
        return None
    if not info.has_audio:
        run.warnings.append("recording has no audio stream; ASR and prosody unavailable")
        return None
    try:
        return extract_audio(src, wav)
    except MediaError as exc:
        run.warnings.append(f"audio extraction failed: {exc}")
        return None


def _vtt_stage(vtt: Path, cache: StageCache, run: _Run) -> list[Cue]:
    key = f"transcript_vtt_{file_sha256(vtt)[:12]}.json"
    cached = cache.load_json(key)
    if cached is not None:
        return [Cue.from_dict(c) for c in cached]
    try:
        cues = parse_vtt(vtt)
    except OSError as exc:
        run.warnings.append(f"could not read VTT: {exc}")
        return []
    cache.save_json(key, [c.to_dict() for c in cues])
    return cues


def _asr_stage(wav: Path, model: str, timeout_s: float | None, cache: StageCache,
               run: _Run) -> asr_mod.AsrResult | None:
    key = f"transcript_asr_{model}.json"
    cached = cache.load_json(key)
    if cached is not None:
        res = asr_mod.AsrResult.from_dict(cached)
        run.warnings.extend(res.warnings)
        return res
    try:
        res = asr_mod.transcribe(str(wav), model, timeout_s=timeout_s,
                                 progress=lambda f: run.report("transcript", f))
    except Exception as exc:  # model download / runtime failure
        run.warnings.append(f"ASR failed: {exc.__class__.__name__}: {exc}")
        return None
    run.warnings.extend(res.warnings)
    if res.completed:
        cache.save_json(key, res.to_dict())
    return res


def _groq_stage(wav: Path, total_s: float, cache: StageCache, run: _Run,
                client: Any | None = None) -> asr_mod.AsrResult | None:
    """Groq Whisper (primary when no VTT). Returns None on failure so the caller falls back."""
    key = f"transcript_groq_{groq_asr.GROQ_ASR_MODEL}.json"
    cached = cache.load_json(key)
    if cached is not None:
        res = asr_mod.AsrResult.from_dict(cached)
        run.warnings.extend(res.warnings)
        return res
    try:
        res = groq_asr.transcribe_groq(wav, cache.path("groq_upload"), total_s, client=client,
                                       progress=lambda f: run.report("transcript", f))
    except groq_asr.GroqAsrError as exc:
        run.warnings.append(f"Groq Whisper unavailable ({exc}); falling back to local faster-whisper")
        return None
    except Exception as exc:  # never let a remote failure kill ingestion
        run.warnings.append(f"Groq Whisper failed ({exc.__class__.__name__}); falling back to local faster-whisper")
        return None
    if not res.cues:
        run.warnings.append("Groq Whisper returned no segments; falling back to local faster-whisper")
        return None
    run.warnings.extend(res.warnings)
    cache.save_json(key, res.to_dict())
    return res


def asr_backend(explicit: str | None = None) -> str:
    """Explicit > env ``CLASSQ_ASR_BACKEND`` (``groq`` | ``local``) > ``groq``."""
    value = (explicit or os.environ.get("CLASSQ_ASR_BACKEND", "") or "groq").strip().lower()
    return value if value in {"groq", "local"} else "groq"


def _frames_stage(src: Path, info: ProbeInfo | None, max_frames: int, cache: StageCache,
                  run: _Run) -> list[dict]:
    cached = cache.load_json("frames.json")
    if cached is not None and all(Path(f["path"]).exists() for f in cached):
        return cached
    if info is None or not info.has_video:
        run.warnings.append("no video stream; visual checks unavailable")
        return []
    times = frame_schedule(info.duration_s, max_frames=max_frames)
    try:
        frames = sample_frames(src, cache.path("frames"), times, analyser=visual_mod.analyse_frame,
                               progress=lambda f: run.report("frames", f))
    except Exception as exc:
        run.warnings.append(f"frame sampling failed: {exc.__class__.__name__}: {exc}")
        return []
    if any("analysis_error" in f for f in frames):
        run.warnings.append("visual analysis failed on some frames")
    cache.save_json("frames.json", frames)
    return frames


def _language_probe(wav: Path, spans: list[tuple[float, float]], model: str, cache: StageCache,
                    run: _Run) -> dict[str, int] | None:
    key = f"language_probe_{model}.json"
    cached = cache.load_json(key)
    if cached is not None:
        return cached
    try:
        audio, sr = prosody_mod.load_wav(wav)
        votes = asr_mod.detect_languages(audio, model, spans=spans, sr=sr)
    except Exception as exc:
        run.warnings.append(f"language probe failed: {exc.__class__.__name__}")
        return None
    cache.save_json(key, votes)
    return votes


# ------------------------------------------------------------------ helpers


def _students_in_order(cues: list[Cue], tutor: str | None) -> list[str]:
    seen: list[str] = []
    for c in cues:
        if c.speaker and not c.shared and c.speaker != tutor and c.speaker not in seen:
            seen.append(c.speaker)
    return seen


def _language_notes(source: str, asr_res: asr_mod.AsrResult | None, votes: dict[str, int] | None,
                    low_coh: float | None) -> str:
    parts: list[str] = []
    if source in ASR_SOURCES and asr_res is not None:
        parts.append(f"{source} detected language '{asr_res.language}' (p={asr_res.language_probability})")
    if votes:
        total = sum(votes.values())
        parts.append("audio language probe on tutor speech: "
                     + ", ".join(f"{k} {v}/{total}" for k, v in sorted(votes.items(), key=lambda kv: -kv[1])))
    if low_coh is not None:
        parts.append(f"{low_coh:.1%} of transcript lines look low-coherence")
    non_en = bool(votes) and sum(v for k, v in votes.items() if k != "en") >= 2  # one stray vote is noise
    if (low_coh or 0) >= LOW_COHERENCE_FLAG or non_en:
        parts.append("likely English with Indian-language (e.g. Malayalam) code-switching; "
                     "non-English speech is rendered as English-like gibberish, do not quote it as meaningful")
    elif parts:
        parts.append("mostly English")
    return "; ".join(parts)


# ------------------------------------------------------------------ public API


def build_evidence(
    video_path: str | Path,
    vtt_path: str | Path | None = None,
    *,
    progress: ProgressFn | None = None,
    cache_root: Path | None = None,
    asr_model: str | None = None,
    asr_timeout_s: float | None = None,
    max_frames: int = 60,
    language_probe: bool = True,
    backend: str | None = None,
    groq_client: Any | None = None,
) -> tuple[ClassEvidence, list[SampledFrame]]:
    """Build anonymised :class:`ClassEvidence` for one recording.

    Returns ``(evidence, frames)`` where frames are the sampled JPEGs (with timestamps)
    under ``<cache>/frames/``. ``progress(stage, fraction)`` is called with an overall
    fraction in [0, 1]. Never raises for media/transcript problems: they become warnings.

    Without a VTT the transcript comes from Groq Whisper (``backend="groq"``, default; env
    ``CLASSQ_ASR_BACKEND``) with local faster-whisper as the fallback (``backend="local"`` forces it).
    ``groq_client`` lets tests inject a fake client.
    """
    src = Path(video_path)
    run = _Run(progress)
    asr_model = asr_mod.asr_model_name(asr_model)  # arg > CLASSQ_ASR_MODEL > "base"
    asr_timeout_s = asr_mod.asr_timeout_s(asr_timeout_s)  # arg > CLASSQ_ASR_TIMEOUT_S > 900; <=0 disables
    cache_root = cache_root or (DEFAULT_DATA_DIR / "cache")

    t0 = time.perf_counter()
    run.report("hash")
    cache = StageCache.for_file(src, cache_root)
    run.timed("hash", t0)

    t0 = time.perf_counter()
    run.report("probe")
    info = _probe_stage(src, cache, run)
    run.timed("probe", t0)

    t0 = time.perf_counter()
    run.report("audio")
    wav = _audio_stage(src, info, cache, run)
    run.timed("audio", t0)

    # ---- transcript
    t0 = time.perf_counter()
    run.report("transcript")
    asr_res: asr_mod.AsrResult | None = None
    cues: list[Cue] = []
    source = "none"
    if vtt_path is not None:
        cues = _vtt_stage(Path(vtt_path), cache, run)
        if cues:
            source = "vtt"
        else:
            run.warnings.append("VTT supplied but contained no usable cues; falling back to ASR")
    if source == "none":
        if vtt_path is None:
            run.warnings.append("no VTT supplied; transcript produced by speech recognition")
        if wav is not None:
            total_s = info.duration_s if info else 0.0
            if asr_backend(backend) == "groq":
                asr_res = _groq_stage(wav, total_s, cache, run, client=groq_client)
                if asr_res is not None:
                    cues, source = asr_res.cues, "groq_whisper"
                    run.warnings.append("transcript from Groq Whisper (whisper-large-v3-turbo); "
                                        "compressed audio was sent to Groq because no VTT was supplied")
                    run.timings["groq_asr"] = asr_res.wall_s
            if source == "none":
                asr_res = _asr_stage(wav, asr_model, asr_timeout_s, cache, run)
                if asr_res is not None and asr_res.cues:
                    cues, source = asr_res.cues, "local_asr"
                    run.warnings.append(f"transcript from local faster-whisper ({asr_model}, CPU)")
                    run.timings["local_asr_model_load_and_decode"] = asr_res.wall_s
    if source == "none":
        run.warnings.append("no transcript available; transcript metrics are empty")
    run.timed("transcript", t0)

    # ---- speakers + pseudonymisation (before anything else touches the text)
    t0 = time.perf_counter()
    pick = identify_tutor(cues) if source == "vtt" else None
    if source == "vtt" and pick is not None:
        students_raw = _students_in_order(cues, pick.tutor)
        pz = Pseudonymiser(build_label_map(pick.tutor, students_raw))
        students = [pz.label_map[s] for s in students_raw]
        if pick.tutor is None:
            run.warnings.append("VTT has no speaker labels; tutor could not be identified")
        elif pick.confidence < LOW_TUTOR_CONFIDENCE:
            run.warnings.append(f"tutor identification is uncertain (confidence {pick.confidence:.2f}); "
                                "a participant spoke almost as much as the tutor")
    else:
        pz = Pseudonymiser({}, asr_mode=True)
        students = []
        if source in ASR_SOURCES:
            run.warnings.append("ASR transcript has no speaker labels: all speech is attributed to the "
                                "tutor; question counts are upper bounds, students_spoke is unknown (0) and "
                                "student pseudonyms come from name-like words (lower confidence)")
    anon = anonymise_cues(cues, pz)
    ts = transcript_signals(anon, students) if anon else None
    metrics = Metrics(**ts.metrics) if ts else Metrics()
    if pick is not None:
        metrics.tutor_id_confidence = pick.confidence
    if metrics.video_through_mic_segments:
        spans = ", ".join(f"{s.start}-{s.end}" for s in metrics.video_through_mic_segments)
        run.warnings.append(f"video audio appears to be played through the tutor's microphone ({spans}); "
                            "these stretches are excluded from tutor-speech metrics and prosody")
    if source in ASR_SOURCES:
        # one-off capitalised words are mostly mis-recognised chess terms, not children
        students = pz.heuristic_names(min_count=2)
        addressed = [s for s in metrics.students_addressed_by_tutor if s in students]
        metrics.students_addressed_by_tutor = addressed
        metrics.students_addressed = len(addressed)
    anon_rows, _ = scrub([{"t": c.t, "start": c.start, "end": c.end, "speaker": c.speaker, "text": c.text,
                           "shared": c.shared} for c in anon], label_token_patterns(pz.label_map))
    cache.save_json(f"transcript_anon_{source}.json", anon_rows)
    tutor_spans = ts.tutor_spans if ts else []
    gaps = ts.gap_spans if ts else []
    run.timed("signals_transcript", t0)

    # ---- prosody
    t0 = time.perf_counter()
    if wav is not None and tutor_spans:
        span_sig = hashlib.sha1(repr((tutor_spans, gaps)).encode()).hexdigest()[:10]
        key = f"prosody_{source}_{span_sig}.json"  # re-computed whenever the tutor spans change
        pros = cache.load_json(key)
        if pros is None:
            try:
                audio, sr = prosody_mod.load_wav(wav)
                pros = prosody_mod.prosody(audio, sr, tutor_spans, gaps).to_dict()
                cache.save_json(key, pros)
            except Exception as exc:
                run.warnings.append(f"prosody failed: {exc.__class__.__name__}: {exc}")
                pros = None
        if pros:
            metrics.rms_db_mean = pros["rms_db_mean"]
            metrics.pitch_std_hz = pros["pitch_std_hz"]
            metrics.pitch_std_semitones = pros["pitch_std_semitones"]
            metrics.pitch_median_hz = pros["pitch_median_hz"]
            metrics.silence_ratio = pros["silence_ratio"]
            if source in ASR_SOURCES:
                run.warnings.append("prosody measured over all speech (no speaker labels), not tutor-only")
    else:
        metrics.rms_db_mean = None
        metrics.pitch_std_hz = None
    run.timed("prosody", t0)

    # ---- language notes
    t0 = time.perf_counter()
    votes = None
    if language_probe and source == "vtt" and wav is not None and tutor_spans:
        votes = _language_probe(wav, tutor_spans, asr_model, cache, run)
    language_notes = _language_notes(source, asr_res, votes, metrics.low_coherence_ratio)
    run.timed("language_probe", t0)

    # ---- frames + local visual checks
    t0 = time.perf_counter()
    run.report("frames")
    frames = _frames_stage(src, info, max_frames, cache, run)
    visual, vextra = visual_mod.aggregate(frames, tutor_spans if source == "vtt" else None)
    if frames:
        visual = visual.model_copy(update=vextra)
    else:
        visual = Visual(frames_sampled=0, notes=["no frames sampled"])
    run.timed("frames_visual", t0)
    run.report("signals", 0.5)

    duration = info.duration_s if info else max((c.end for c in cues), default=0.0)
    if info and cues and max(c.end for c in cues) > info.duration_s + 120:
        run.warnings.append("transcript runs past the end of the video: VTT may belong to another recording")

    evidence = ClassEvidence(
        recording_id=cache.recording_id,
        duration_s=round(duration, 1),
        transcript_source=source,  # type: ignore[arg-type]
        language_notes=language_notes,
        participants=Participants(tutor="TUTOR", students=students),
        opening_excerpt=ts.opening_excerpt if ts else "",
        closing_excerpt=ts.closing_excerpt if ts else "",
        metrics=metrics,
        visual=visual,
        key_moments=ts.key_moments if ts else [],
        warnings=list(dict.fromkeys(run.warnings)),
    )
    # Final privacy safety pass: no speaker-label token may survive in any string field.
    payload = evidence.model_dump(mode="json")
    payload, leaks = scrub(payload, label_token_patterns(pz.label_map))
    if leaks:
        payload["warnings"].append(f"privacy safety pass redacted {leaks} surviving name token(s)")
        evidence = ClassEvidence.model_validate(payload)
    cache.save_json(f"evidence_{source}.json", payload)
    cache.save_json("evidence.json", payload)
    cache.save_json(f"timings_{source}.json", run.timings)
    run.report("done")

    sampled = [SampledFrame(path=f["path"], t_s=f["t_s"], t=f["t"]) for f in frames]
    return evidence, sampled
