"""Groq Whisper transcription (primary ASR when no VTT is supplied).

Data flow (user decision 2026-11-29): only when no VTT is uploaded, a *compressed mono audio
track* is sent to Groq's ``whisper-large-v3-turbo`` (free tier). Video and frames never leave the
machine. The returned transcript is pseudonymised downstream like any other transcript.

- Audio is encoded to mono 16 kHz Opus (~24 kbit/s, ~11 MB per hour) and split into chunks with
  timestamp offsets if a file would exceed the upload limit (free tier: 25 MB per request;
  override with ``CLASSQ_GROQ_MAX_BYTES``).
- ``verbose_json`` segments give timestamps; chunk offsets are added back when merging.
- Rate limits: ``retry-after`` is honoured up to ``max_wait_s``; beyond that a
  :class:`GroqAsrError` is raised and the pipeline falls back to local faster-whisper.
- The API key comes from ``GROQ_API_KEY`` (on Windows also the *User* environment). It is never
  printed or logged.
"""

from __future__ import annotations

import math
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from classq.ingest.asr import AsrResult
from classq.ingest.media import ffmpeg_exe
from classq.ingest.vtt import Cue

GROQ_ASR_MODEL = "whisper-large-v3-turbo"
DEFAULT_MAX_BYTES = 24 * 1024 * 1024  # free-tier upload limit is 25 MB; keep a safety margin
OPUS_BITRATE = "24k"
MAX_RETRIES = 3


class GroqAsrError(RuntimeError):
    """Groq transcription unavailable (no key, rate limit, network, API error)."""


# ------------------------------------------------------------------ configuration


def groq_api_key() -> str | None:
    """``GROQ_API_KEY`` from the process env, else (Windows) the User environment. Never logged."""
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if key:
        return key
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                value, _ = winreg.QueryValueEx(k, "GROQ_API_KEY")
                return str(value).strip() or None
        except OSError:
            return None
    return None


def max_upload_bytes() -> int:
    raw = os.environ.get("CLASSQ_GROQ_MAX_BYTES", "").strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else DEFAULT_MAX_BYTES


# ------------------------------------------------------------------ audio preparation


def encode_opus(wav: Path, dst: Path, start_s: float | None = None, duration_s: float | None = None,
                bitrate: str = OPUS_BITRATE) -> Path:
    """Encode (a slice of) the 16 kHz mono wav to Ogg/Opus with the bundled ffmpeg."""
    cmd = [ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
    if start_s is not None:
        cmd += ["-ss", f"{start_s:.3f}"]
    cmd += ["-i", str(wav)]
    if duration_s is not None:
        cmd += ["-t", f"{duration_s:.3f}"]
    cmd += ["-ac", "1", "-ar", "16000", "-c:a", "libopus", "-b:a", bitrate, "-application", "voip", str(dst)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if proc.returncode != 0 or not dst.exists():
        raise GroqAsrError(f"audio compression failed: {proc.stderr.strip()[-200:]}")
    return dst


def plan_chunks(total_s: float, encoded_bytes: int, max_bytes: int) -> list[tuple[float, float]]:
    """Split ``total_s`` into equal (offset, duration) chunks so each stays under ``max_bytes``."""
    if total_s <= 0:
        return []
    n = max(1, math.ceil(encoded_bytes * 1.1 / max_bytes))
    step = total_s / n
    return [(round(i * step, 3), round(min(step, total_s - i * step), 3)) for i in range(n)]


def prepare_chunks(wav: Path, work_dir: Path, total_s: float, max_bytes: int) -> list[tuple[Path, float]]:
    """Return [(opus_path, offset_s)]; a single file unless it would exceed ``max_bytes``."""
    work_dir.mkdir(parents=True, exist_ok=True)
    full = encode_opus(wav, work_dir / "audio.ogg")
    size = full.stat().st_size
    if size <= max_bytes:
        return [(full, 0.0)]
    chunks = []
    for i, (offset, dur) in enumerate(plan_chunks(total_s, size, max_bytes)):
        chunks.append((encode_opus(wav, work_dir / f"chunk_{i:02d}.ogg", offset, dur), offset))
    full.unlink(missing_ok=True)
    return chunks


# ------------------------------------------------------------------ response handling


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    value = getattr(obj, name, None)
    if value is None:
        extra = getattr(obj, "model_extra", None) or {}
        value = extra.get(name, default)
    return value


def merge_chunk_segments(chunks: list[tuple[float, Any]]) -> list[Cue]:
    """[(offset_s, verbose_json response)] -> time-ordered cues on the recording timeline."""
    cues: list[Cue] = []
    for offset, resp in chunks:
        for seg in _get(resp, "segments", []) or []:
            text = str(_get(seg, "text", "")).strip()
            if not text:
                continue
            start = float(_get(seg, "start", 0.0)) + offset
            end = float(_get(seg, "end", 0.0)) + offset
            cues.append(Cue(start=round(start, 2), end=round(max(end, start), 2), text=text))
    cues.sort(key=lambda c: (c.start, c.end))
    return cues


def _retry_after_s(exc: Exception) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) or {}
    raw = headers.get("retry-after") if hasattr(headers, "get") else None
    try:
        return float(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _call_with_retry(client: Any, path: Path, model: str, max_wait_s: float,
                     sleep: Callable[[float], None]) -> Any:
    import groq

    for attempt in range(MAX_RETRIES + 1):
        try:
            with path.open("rb") as fh:
                return client.audio.transcriptions.create(
                    file=(path.name, fh.read()),
                    model=model,
                    response_format="verbose_json",
                    temperature=0.0,
                )
        except groq.RateLimitError as exc:
            wait = _retry_after_s(exc)
            if wait is None or wait > max_wait_s or attempt == MAX_RETRIES:
                raise GroqAsrError(f"Groq rate limit (retry-after={wait})") from exc
            sleep(wait + 0.5)
        except (groq.APIConnectionError, groq.InternalServerError) as exc:
            if attempt == MAX_RETRIES:
                raise GroqAsrError(f"Groq unavailable: {exc.__class__.__name__}") from exc
            sleep(2.0 * (attempt + 1))
        except groq.APIStatusError as exc:  # auth, bad request, too large...
            raise GroqAsrError(f"Groq API error {exc.status_code}: {exc.__class__.__name__}") from exc
    raise GroqAsrError("Groq transcription failed")


def transcribe_groq(
    wav: Path,
    work_dir: Path,
    total_s: float,
    *,
    client: Any | None = None,
    model: str = GROQ_ASR_MODEL,
    max_wait_s: float = 90.0,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[float], None] | None = None,
) -> AsrResult:
    """Transcribe via Groq. Raises :class:`GroqAsrError` on any failure (caller falls back)."""
    t0 = time.perf_counter()
    if client is None:
        key = groq_api_key()
        if not key:
            raise GroqAsrError("GROQ_API_KEY is not set")
        import groq

        client = groq.Groq(api_key=key, max_retries=0, timeout=300.0)
    try:
        chunks = prepare_chunks(wav, work_dir, total_s, max_upload_bytes())
        responses = []
        for i, (path, offset) in enumerate(chunks):
            responses.append((offset, _call_with_retry(client, path, model, max_wait_s, sleep)))
            if progress:
                progress((i + 1) / len(chunks))
    finally:
        for p in work_dir.glob("*.ogg"):  # compressed audio is a transient upload artefact
            p.unlink(missing_ok=True)
    cues = merge_chunk_segments(responses)
    language = _get(responses[0][1], "language") if responses else None
    warnings = []
    if len(chunks) > 1:
        warnings.append(f"audio sent to Groq in {len(chunks)} chunks; words at chunk boundaries may be split")
    return AsrResult(
        cues=cues,
        language=str(language) if language else None,
        language_probability=None,
        model=f"groq:{model}",
        wall_s=round(time.perf_counter() - t0, 1),
        audio_s=round(total_s, 1),
        completed=True,
        warnings=warnings,
    )
