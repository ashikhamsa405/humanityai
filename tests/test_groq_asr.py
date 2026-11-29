"""Groq Whisper path, fully mocked: no network, no API key needed. Audio is a synthetic tone."""

from __future__ import annotations

import subprocess
from pathlib import Path

import httpx
import pytest

from classq.ingest import groq_asr
from classq.ingest.asr import AsrResult
from classq.ingest.media import ffmpeg_exe
from classq.ingest.vtt import Cue


def _tone(path: Path, seconds: int = 6, video: bool = False) -> Path:
    src = ["-f", "lavfi", "-i", f"sine=frequency=220:duration={seconds}:sample_rate=16000"]
    if video:
        src += ["-f", "lavfi", "-i", f"color=c=gray:s=320x240:d={seconds}", "-shortest", "-pix_fmt", "yuv420p"]
    subprocess.run([ffmpeg_exe(), "-nostdin", "-loglevel", "error", "-y", *src, "-ac", "1", str(path)],
                   check=True, capture_output=True)
    return path


class _Seg:
    def __init__(self, start: float, end: float, text: str) -> None:
        self.start, self.end, self.text = start, end, text


class FakeTranscriptions:
    def __init__(self, script: list) -> None:
        self.script = list(script)  # items: dict response or Exception to raise
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeClient:
    def __init__(self, script: list) -> None:
        self.audio = type("Audio", (), {})()
        self.audio.transcriptions = FakeTranscriptions(script)


def _rate_limit(retry_after: str | None):
    import groq

    headers = {"retry-after": retry_after} if retry_after else {}
    resp = httpx.Response(429, headers=headers, request=httpx.Request("POST", "https://example.invalid/"))
    return groq.RateLimitError("rate limited", response=resp, body=None)


# ---------------------------------------------------------------- pure helpers


def test_merge_chunk_segments_applies_offsets_and_sorts():
    chunks = [
        (600.0, {"segments": [{"start": 0.5, "end": 2.0, "text": " second chunk "}]}),
        (0.0, {"segments": [{"start": 1.0, "end": 3.0, "text": "first"}, {"start": 4, "end": 5, "text": "  "}]}),
        (1200.0, type("R", (), {"segments": [_Seg(10.0, 9.0, "third (end before start)")]})()),
    ]
    cues = groq_asr.merge_chunk_segments(chunks)
    assert [c.text for c in cues] == ["first", "second chunk", "third (end before start)"]
    assert cues[1].start == 600.5 and cues[1].end == 602.0
    assert cues[2].start == 1210.0 and cues[2].end == 1210.0
    assert all(c.speaker is None for c in cues)


def test_plan_chunks_covers_duration():
    plan = groq_asr.plan_chunks(3600.0, encoded_bytes=50_000_000, max_bytes=24_000_000)
    assert len(plan) == 3
    assert plan[0][0] == 0.0 and abs(sum(d for _, d in plan) - 3600.0) < 1e-6
    assert groq_asr.plan_chunks(100.0, 1000, 24_000_000) == [(0.0, 100.0)]


# ---------------------------------------------------------------- transcribe_groq with a fake client


def test_transcribe_groq_chunks_and_merges(tmp_path, monkeypatch):
    wav = _tone(tmp_path / "a.wav", seconds=6)
    monkeypatch.setenv("CLASSQ_GROQ_MAX_BYTES", "4000")  # force chunking of the tiny file
    responses = [{"language": "english", "segments": [{"start": 0.2, "end": 1.0, "text": f"part {i}"}]}
                 for i in range(10)]
    client = FakeClient(responses)
    res = groq_asr.transcribe_groq(wav, tmp_path / "up", 6.0, client=client, sleep=lambda s: None)
    n = len(client.audio.transcriptions.calls)
    assert n >= 2
    assert [c.text for c in res.cues] == [f"part {i}" for i in range(n)]
    offsets = [c.start - 0.2 for c in res.cues]
    assert offsets[0] == pytest.approx(0.0) and offsets == sorted(offsets) and offsets[-1] > 0
    assert all(call["response_format"] == "verbose_json" for call in client.audio.transcriptions.calls)
    assert all(call["model"] == "whisper-large-v3-turbo" for call in client.audio.transcriptions.calls)
    assert res.model == "groq:whisper-large-v3-turbo" and res.language == "english"
    assert list((tmp_path / "up").glob("*.ogg")) == []  # upload artefacts removed


def test_rate_limit_honours_retry_after(tmp_path):
    wav = _tone(tmp_path / "a.wav", seconds=3)
    slept: list[float] = []
    client = FakeClient([_rate_limit("2"), {"segments": [{"start": 0, "end": 1, "text": "ok"}]}])
    res = groq_asr.transcribe_groq(wav, tmp_path / "up", 3.0, client=client, sleep=slept.append)
    assert slept == [2.5]
    assert [c.text for c in res.cues] == ["ok"]


def test_long_retry_after_raises_for_fallback(tmp_path):
    wav = _tone(tmp_path / "a.wav", seconds=3)
    client = FakeClient([_rate_limit("3600")])
    with pytest.raises(groq_asr.GroqAsrError):
        groq_asr.transcribe_groq(wav, tmp_path / "up", 3.0, client=client, sleep=lambda s: None)


def test_missing_key_raises(tmp_path, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(groq_asr, "groq_api_key", lambda: None)
    with pytest.raises(groq_asr.GroqAsrError, match="GROQ_API_KEY"):
        groq_asr.transcribe_groq(tmp_path / "missing.wav", tmp_path / "up", 3.0)


# ---------------------------------------------------------------- pipeline: primary + fallback


def _fake_local(*_args, **_kwargs) -> AsrResult:
    return AsrResult(cues=[Cue(0.5, 2.0, "Hello everyone, how are you?")], language="en",
                     language_probability=0.9, model="base", wall_s=0.1, audio_s=6.0, completed=True)


def test_pipeline_uses_groq_when_no_vtt(tmp_path, monkeypatch):
    from classq.ingest import pipeline

    video = _tone(tmp_path / "class.mp4", seconds=6, video=True)
    client = FakeClient([{"segments": [{"start": 0.5, "end": 2.0, "text": "Hello Ferolind, how was your day?"}]}])
    monkeypatch.setattr(pipeline, "_asr_stage", lambda *a, **k: pytest.fail("local ASR must not run"))
    ev, _ = pipeline.build_evidence(video, None, cache_root=tmp_path / "cache", groq_client=client,
                                    language_probe=False)
    assert ev.transcript_source == "groq_whisper"
    assert "Ferolind" not in ev.opening_excerpt  # ASR output is pseudonymised too
    assert any("Groq Whisper" in w for w in ev.warnings)


def test_pipeline_falls_back_to_local_on_groq_failure(tmp_path, monkeypatch):
    from classq.ingest import pipeline

    video = _tone(tmp_path / "class.mp4", seconds=6, video=True)
    client = FakeClient([_rate_limit("3600")])
    monkeypatch.setattr(pipeline, "_asr_stage", _fake_local)
    ev, _ = pipeline.build_evidence(video, None, cache_root=tmp_path / "cache", groq_client=client,
                                    language_probe=False)
    assert ev.transcript_source == "local_asr"
    assert any("falling back to local faster-whisper" in w for w in ev.warnings)


def test_pipeline_local_backend_skips_groq(tmp_path, monkeypatch):
    from classq.ingest import pipeline

    video = _tone(tmp_path / "class.mp4", seconds=6, video=True)
    monkeypatch.setattr(pipeline, "_asr_stage", _fake_local)
    monkeypatch.setattr(pipeline, "_groq_stage", lambda *a, **k: pytest.fail("groq must not run"))
    ev, _ = pipeline.build_evidence(video, None, cache_root=tmp_path / "cache", backend="local",
                                    language_probe=False)
    assert ev.transcript_source == "local_asr"
