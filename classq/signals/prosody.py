"""Audio prosody proxies for tutor energy (D5) and silence (D7).

- ``rms_db_mean``: mean frame RMS (dBFS, 50 ms frames) over tutor speech spans,
  ignoring near-silent frames.
- ``pitch_std_hz`` / ``pitch_std_semitones``: F0 variability over voiced frames in tutor
  spans (Praat via parselmouth). Semitones are less sensitive to the speaker's base pitch.
- ``silence_ratio``: share of quiet frames, excluding long game-play gaps.

Values are meant to be compared against the labelled set's distribution, not against
absolute thresholds.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

FRAME_S = 0.05
SILENCE_DB = -45.0
FLOOR_DB = -60.0


@dataclass(frozen=True)
class Prosody:
    rms_db_mean: float | None
    pitch_std_hz: float | None
    pitch_std_semitones: float | None
    pitch_median_hz: float | None
    silence_ratio: float | None
    analysed_s: float

    def to_dict(self) -> dict:
        return asdict(self)


def frame_rms_db(audio: np.ndarray, sr: int, frame_s: float = FRAME_S) -> np.ndarray:
    n = int(sr * frame_s)
    usable = len(audio) // n * n
    if usable == 0:
        return np.zeros(0)
    frames = audio[:usable].astype(np.float64).reshape(-1, n)
    rms = np.sqrt(np.mean(frames**2, axis=1))
    return 20 * np.log10(np.maximum(rms, 1e-10))


def span_mask(n_frames: int, spans: list[tuple[float, float]], frame_s: float = FRAME_S) -> np.ndarray:
    mask = np.zeros(n_frames, dtype=bool)
    for s, e in spans:
        a, b = int(s / frame_s), int(np.ceil(e / frame_s))
        mask[max(0, a) : max(0, min(n_frames, b))] = True
    return mask


def _limit_spans(spans: list[tuple[float, float]], budget_s: float) -> list[tuple[float, float]]:
    """Evenly thin out spans so their total length stays under ``budget_s``."""
    total = sum(e - s for s, e in spans)
    if total <= budget_s or not spans:
        return spans
    keep_every = total / budget_s
    out, acc = [], 0.0
    for i, sp in enumerate(spans):
        if i >= acc:
            out.append(sp)
            acc += keep_every
    return out


def pitch_stats(audio: np.ndarray, sr: int, spans: list[tuple[float, float]],
                budget_s: float = 900.0) -> tuple[float | None, float | None, float | None]:
    import parselmouth

    pieces = [audio[int(s * sr) : int(e * sr)] for s, e in _limit_spans(spans, budget_s)]
    pieces = [p for p in pieces if len(p) > int(0.2 * sr)]
    if not pieces:
        return None, None, None
    snd = parselmouth.Sound(np.concatenate(pieces).astype(np.float64), sampling_frequency=sr)
    f0 = snd.to_pitch(time_step=0.01, pitch_floor=75.0, pitch_ceiling=600.0).selected_array["frequency"]
    f0 = f0[f0 > 0]
    if len(f0) < 50:
        return None, None, None
    med = float(np.median(f0))
    semis = 12 * np.log2(f0 / med)
    return round(float(np.std(f0)), 2), round(float(np.std(semis)), 3), round(med, 1)


def prosody(audio: np.ndarray, sr: int, tutor_spans: list[tuple[float, float]],
            gap_spans: list[tuple[float, float]]) -> Prosody:
    db = frame_rms_db(audio, sr)
    if db.size == 0:
        return Prosody(None, None, None, None, None, 0.0)
    tutor = span_mask(db.size, tutor_spans)
    voiced_tutor = tutor & (db > FLOOR_DB)
    rms_mean = round(float(db[voiced_tutor].mean()), 2) if voiced_tutor.any() else None
    not_gap = ~span_mask(db.size, gap_spans)
    silence = round(float((db[not_gap] < SILENCE_DB).mean()), 3) if not_gap.any() else None
    p_std, p_semi, p_med = pitch_stats(audio, sr, tutor_spans)
    return Prosody(rms_mean, p_std, p_semi, p_med, silence, round(float(tutor.sum() * FRAME_S), 1))


def load_wav(path) -> tuple[np.ndarray, int]:
    import soundfile as sf

    audio, sr = sf.read(str(path), dtype="float32", always_2d=False)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    return audio, sr
