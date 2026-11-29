"""Probing (PyAV), audio extraction (bundled ffmpeg) and frame sampling (PyAV + Pillow).

No system ffmpeg is required: the ffmpeg binary comes from ``imageio_ffmpeg``.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from classq.ingest.vtt import fmt_ts


class MediaError(RuntimeError):
    """Raised for unreadable media; the pipeline turns it into a warning."""


@dataclass(frozen=True)
class ProbeInfo:
    duration_s: float
    width: int | None
    height: int | None
    fps: float | None
    has_video: bool
    has_audio: bool
    audio_codec: str | None
    video_codec: str | None

    def to_dict(self) -> dict:
        return asdict(self)


def probe(path: Path) -> ProbeInfo:
    import av

    try:
        with av.open(str(path)) as c:
            vs = c.streams.video[0] if c.streams.video else None
            aus = c.streams.audio[0] if c.streams.audio else None
            duration = (c.duration or 0) / 1e6
            if not duration and vs is not None and vs.duration:
                duration = float(vs.duration * vs.time_base)
            return ProbeInfo(
                duration_s=round(duration, 3),
                width=vs.codec_context.width if vs else None,
                height=vs.codec_context.height if vs else None,
                fps=float(vs.average_rate) if vs is not None and vs.average_rate else None,
                has_video=vs is not None,
                has_audio=aus is not None,
                audio_codec=aus.codec_context.name if aus else None,
                video_codec=vs.codec_context.name if vs else None,
            )
    except (av.FFmpegError, OSError) as exc:  # corrupt / not a media file
        raise MediaError(f"could not open media: {exc.__class__.__name__}: {exc}") from exc


def ffmpeg_exe() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def extract_audio(src: Path, dst: Path, sample_rate: int = 16000, timeout_s: float = 900) -> Path:
    """``ffmpeg -i src -vn -ac 1 -ar 16000 dst.wav`` (16-bit PCM). Writes atomically."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".tmp.wav")
    cmd = [
        ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(src), "-vn", "-ac", "1", "-ar", str(sample_rate), "-c:a", "pcm_s16le", str(tmp),
    ]  # fmt: skip
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        tmp.unlink(missing_ok=True)
        raise MediaError(f"audio extraction timed out after {timeout_s:.0f}s") from exc
    if proc.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 1024:
        tmp.unlink(missing_ok=True)
        raise MediaError(f"ffmpeg audio extraction failed: {proc.stderr.strip()[-300:]}")
    tmp.replace(dst)
    return dst


def frame_schedule(duration_s: float, max_frames: int = 60, edge_s: float = 300.0,
                   edge_frames: int = 6, base_interval_s: float = 60.0) -> list[float]:
    """Target timestamps: ~1/min in the middle plus denser sampling in the first/last 5 min."""
    if duration_s <= 0:
        return []
    edge_s = min(edge_s, duration_s / 2)
    times: set[float] = set()
    for i in range(edge_frames):
        offset = 5.0 + i * (edge_s - 5.0) / edge_frames
        times.add(round(min(offset, duration_s - 1), 1))
        times.add(round(max(0.0, duration_s - 5.0 - i * (edge_s - 5.0) / edge_frames), 1))
    middle = duration_s - 2 * edge_s
    if middle > 0:
        n_mid = max(1, min(max_frames - 2 * edge_frames, int(middle // base_interval_s)))
        step = middle / (n_mid + 1)
        times.update(round(edge_s + step * (k + 1), 1) for k in range(n_mid))
    return sorted(times)[:max_frames]


def sample_frames(src: Path, out_dir: Path, times: list[float], max_width: int = 768,
                  quality: int = 80, analyser: Callable[[Any], dict] | None = None,
                  progress: Callable[[float], None] | None = None) -> list[dict]:
    """Save one JPEG per target time using the nearest preceding keyframe (fast: no full decode).

    Returns ``[{"path", "t_s", "t"}]`` with the *actual* frame timestamp. Targets that
    land on the same keyframe are de-duplicated. If ``analyser`` is given it is called on
    the full-resolution RGB array and its result stored under ``"analysis"``.
    """
    import av

    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    seen: set[int] = set()
    with av.open(str(src)) as c:
        if not c.streams.video:
            return []
        vs = c.streams.video[0]
        vs.thread_type = "AUTO"
        tb = vs.time_base
        for i, target in enumerate(times):
            if progress:
                progress(i / max(1, len(times)))
            try:
                c.seek(int(target / tb), stream=vs, backward=True, any_frame=False)
                frame = next(c.decode(vs), None)
            except (av.FFmpegError, StopIteration):
                continue
            if frame is None or frame.pts is None or frame.pts in seen:
                continue
            seen.add(frame.pts)
            t_s = float(frame.pts * tb)
            rgb = frame.to_ndarray(format="rgb24")
            record: dict = {"t_s": round(t_s, 2), "t": fmt_ts(t_s)}
            if analyser is not None:
                try:
                    record["analysis"] = analyser(rgb)
                except Exception as exc:  # analysis must never break frame sampling
                    record["analysis_error"] = f"{exc.__class__.__name__}: {exc}"
            img = Image.fromarray(rgb)
            if img.width > max_width:
                img = img.resize((max_width, round(img.height * max_width / img.width)))
            path = out_dir / f"frame_{int(t_s):05d}.jpg"
            img.save(path, "JPEG", quality=quality)
            results.append({"path": str(path), **record})
    return results
