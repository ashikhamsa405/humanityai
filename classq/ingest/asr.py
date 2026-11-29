"""Local ASR fallback with faster-whisper (CPU, int8, VAD, language auto-detect).

Audio never leaves the machine. Output segments have no speaker labels.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from classq.ingest.vtt import Cue

DEFAULT_ASR_MODEL = "base"
DEFAULT_ASR_TIMEOUT_S = 900.0
MAX_DEFAULT_THREADS = 4


def asr_model_name(explicit: str | None = None) -> str:
    """Explicit argument > env ``CLASSQ_ASR_MODEL`` > ``base``."""
    return explicit or os.environ.get("CLASSQ_ASR_MODEL", "").strip() or DEFAULT_ASR_MODEL


def asr_timeout_s(explicit: float | None = None) -> float | None:
    """Explicit argument > env ``CLASSQ_ASR_TIMEOUT_S`` > 900 s. A value <= 0 disables the timeout."""
    value = explicit
    if value is None:
        raw = os.environ.get("CLASSQ_ASR_TIMEOUT_S", "").strip()
        try:
            value = float(raw) if raw else DEFAULT_ASR_TIMEOUT_S
        except ValueError:
            value = DEFAULT_ASR_TIMEOUT_S
    return None if value <= 0 else value


def asr_threads() -> int:
    """Env ``CLASSQ_ASR_THREADS`` > min(cpu_count, 4) (avoids oversubscribing small cloud VMs)."""
    raw = os.environ.get("CLASSQ_ASR_THREADS", "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return max(1, min(os.cpu_count() or 2, MAX_DEFAULT_THREADS))


@dataclass
class AsrResult:
    cues: list[Cue]
    language: str | None
    language_probability: float | None
    model: str
    wall_s: float
    audio_s: float
    completed: bool
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "cues": [c.to_dict() for c in self.cues],
            "language": self.language,
            "language_probability": self.language_probability,
            "model": self.model,
            "wall_s": self.wall_s,
            "audio_s": self.audio_s,
            "completed": self.completed,
            "warnings": self.warnings,
        }

    @staticmethod
    def from_dict(d: dict) -> "AsrResult":
        return AsrResult(**{**d, "cues": [Cue.from_dict(c) for c in d["cues"]]})


def load_model(model_name: str, download_root: str | None = None):
    from faster_whisper import WhisperModel

    kwargs = dict(device="cpu", compute_type="int8", cpu_threads=asr_threads(), download_root=download_root)
    try:
        # avoid Hugging Face network round-trips (which can stall for minutes) once the model is cached
        return WhisperModel(model_name, local_files_only=True, **kwargs)
    except Exception:
        return WhisperModel(model_name, **kwargs)


def transcribe(
    wav_path: str,
    model_name: str = DEFAULT_ASR_MODEL,
    *,
    timeout_s: float | None = None,
    progress: Callable[[float], None] | None = None,
    download_root: str | None = None,
) -> AsrResult:
    """Transcribe a 16 kHz mono wav. Stops early (with a warning) if ``timeout_s`` is exceeded."""
    import soundfile as sf

    t0 = time.perf_counter()
    model = load_model(model_name, download_root)
    # Load the 16 kHz mono wav ourselves: faster-whisper's own decoder calls
    # av.open(metadata_errors=...), which PyAV >= 14 no longer accepts.
    audio, sr = sf.read(wav_path, dtype="float32", always_2d=False)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != 16000:
        raise ValueError(f"expected 16 kHz audio, got {sr} Hz")
    segments, info = model.transcribe(
        audio,
        language=None,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
        beam_size=1,
        condition_on_previous_text=False,  # avoids repetition loops on long, noisy classes
    )
    total = float(info.duration or 0.0)
    cues: list[Cue] = []
    warnings: list[str] = []
    completed = True
    for seg in segments:
        text = seg.text.strip()
        if text:
            cues.append(Cue(start=round(seg.start, 2), end=round(seg.end, 2), text=text))
        if progress and total:
            progress(min(1.0, seg.end / total))
        if timeout_s is not None and time.perf_counter() - t0 > timeout_s:
            completed = False
            warnings.append(
                f"ASR stopped after {timeout_s:.0f}s timeout at {seg.end / 60:.1f} of "
                f"{total / 60:.1f} min; later part of the class has no transcript"
            )
            break
    return AsrResult(
        cues=cues,
        language=info.language,
        language_probability=round(float(info.language_probability), 3),
        model=model_name,
        wall_s=round(time.perf_counter() - t0, 1),
        audio_s=round(total, 1),
        completed=completed,
        warnings=warnings,
    )


def detect_languages(audio, model_name: str = DEFAULT_ASR_MODEL, n_clips: int = 6,
                     clip_s: float = 30.0, spans: list[tuple[float, float]] | None = None,
                     sr: int = 16000) -> dict[str, int]:
    """Language votes over a few 30 s clips (taken from ``spans`` if given). Cheap code-switch probe."""
    import numpy as np

    model = load_model(model_name)
    dur = len(audio) / sr
    if spans:
        starts = [s for s, e in spans if e - s > 2]
    else:
        starts = list(np.linspace(0, max(0.0, dur - clip_s), n_clips + 2)[1:-1])
    if len(starts) > n_clips:
        idx = np.linspace(0, len(starts) - 1, n_clips).astype(int)
        starts = [starts[i] for i in idx]
    votes: dict[str, int] = {}
    for s in starts:
        clip = audio[int(s * sr) : int((s + clip_s) * sr)]
        if len(clip) < sr * 2:
            continue
        lang, _prob, _all = model.detect_language(clip.astype("float32"))
        votes[lang] = votes.get(lang, 0) + 1
    return votes
