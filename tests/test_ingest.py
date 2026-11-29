from pathlib import Path

import numpy as np

from classq.evidence import ClassEvidence
from classq.ingest.media import frame_schedule
from classq.ingest.resolve import InputError, drive_file_id, resolve_input
from classq.signals.visual import aggregate


def test_drive_id_extraction():
    fid = "1AbCdEfGhIjKlMnOpQrStUv"
    assert drive_file_id(f"https://drive.google.com/file/d/{fid}/view?usp=sharing") == fid
    assert drive_file_id(f"https://drive.google.com/open?id={fid}") == fid
    assert drive_file_id(f"https://drive.google.com/uc?export=download&id={fid}") == fid
    assert drive_file_id("https://example.com/video.mp4") is None


def test_resolve_local_and_missing(tmp_path):
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x")
    assert resolve_input(str(f), tmp_path) == f
    try:
        resolve_input(str(tmp_path / "missing.mp4"), tmp_path)
    except InputError:
        pass
    else:
        raise AssertionError("expected InputError")


def test_asr_env_overrides(monkeypatch):
    from classq.ingest import asr

    monkeypatch.delenv("CLASSQ_ASR_THREADS", raising=False)
    assert 1 <= asr.asr_threads() <= 4
    monkeypatch.setenv("CLASSQ_ASR_THREADS", "2")
    assert asr.asr_threads() == 2
    monkeypatch.setenv("CLASSQ_ASR_MODEL", "small")
    assert asr.asr_model_name() == "small" and asr.asr_model_name("tiny") == "tiny"
    monkeypatch.setenv("CLASSQ_ASR_TIMEOUT_S", "120")
    assert asr.asr_timeout_s() == 120.0 and asr.asr_timeout_s(0) is None


def test_frame_schedule_density():
    times = frame_schedule(3600)
    assert 40 <= len(times) <= 60
    assert sum(t < 300 for t in times) >= 6 and sum(t > 3300 for t in times) >= 6
    assert times == sorted(times) and times[-1] < 3600
    assert frame_schedule(0) == []
    assert len(frame_schedule(120)) >= 6


def _rec(faces=(), std=60.0, tile_std=50.0, tile_luma=60.0):
    return {"faces": list(faces), "frame_std": std, "frame_luma": 80.0, "tile_std": tile_std,
            "tile_luma": tile_luma, "edge_density": 0.02, "detector": "test"}


def _face(area=0.003, luma=120.0, contrast=40.0, in_tile=True, hist=None):
    return {"box": [0.9, 0.05, 0.05, 0.08], "area": area, "score": 0.9, "luma": luma, "contrast": contrast,
            "in_tile": in_tile, "bg_hist": hist or [0.5, 0.25, 0.25, 0.0]}


def test_visual_aggregate_ratios_and_timestamps():
    frames = [{"t_s": 60.0 * i, "analysis": _rec([_face()])} for i in range(8)]
    frames += [{"t_s": 600.0, "analysis": _rec([], std=3.0)}]  # black placeholder
    frames += [{"t_s": 660.0, "analysis": _rec([_face(luma=25.0)])}]  # dark face
    visual, extra = aggregate(frames, tutor_spans=None)
    assert visual.frames_sampled == 10
    assert visual.camera_on_ratio == 0.9
    assert visual.face_visible_ratio == 0.9
    assert abs(visual.lighting_ok_ratio - 8 / 9) < 1e-3
    assert extra["camera_off_times"] == ["10:00"]
    assert any("camera appears off" in n for n in visual.notes)


def test_visual_aggregate_focuses_on_tutor_frames():
    frames = [{"t_s": float(t), "analysis": _rec([_face()] if t < 500 else [])} for t in range(0, 1000, 60)]
    visual, extra = aggregate(frames, tutor_spans=[(0, 480)])
    assert visual.face_visible_ratio == 1.0
    assert extra["frames_in_focus"] == 9


def test_camera_unknown_when_no_speaker_tile_is_ever_visible():
    frames = [{"t_s": float(t), "analysis": _rec([], std=60.0)} for t in range(0, 600, 60)]  # share, no faces
    visual, _ = aggregate(frames, tutor_spans=None)
    assert visual.camera_on_ratio is None
    assert visual.face_visible_ratio == 0.0
    assert any("camera state unknown" in n for n in visual.notes)


def test_static_placeholder_tile_counts_as_camera_off(monkeypatch):
    from classq.signals import visual as visual_mod

    monkeypatch.setattr(visual_mod, "STATIC_TILE_ENABLED", True)
    live = [{"t_s": 0.0, "analysis": {**_rec([_face()]), "tile_sig": [50] * 144}}]
    placeholder = [{"t_s": float(t), "analysis": {**_rec([]), "tile_sig": [200] * 144}} for t in (300, 600)]
    moving = [{"t_s": float(t), "analysis": {**_rec([]), "tile_sig": [int(t / 10) % 255] * 144}}
              for t in (900, 1200)]
    visual, extra = aggregate(live + placeholder + moving, tutor_spans=None)
    assert extra["camera_off_times"] == ["05:00", "10:00"]
    assert extra["camera_off_segments"] == ["05:00", "10:00"]
    assert visual.camera_on_ratio == 0.6


def test_build_evidence_survives_corrupt_media(tmp_path, class_vtt):
    from classq.ingest.pipeline import build_evidence

    bad = tmp_path / "broken.mp4"
    bad.write_bytes(np.random.default_rng(0).bytes(4096))
    stages = []
    ev, frames = build_evidence(bad, class_vtt, cache_root=tmp_path / "cache",
                                progress=lambda s, f: stages.append((s, f)))
    assert isinstance(ev, ClassEvidence)
    assert ev.transcript_source == "vtt"
    assert frames == []
    assert any("probe failed" in w for w in ev.warnings)
    assert ev.metrics.tutor_questions == 3
    assert stages[-1] == ("done", 1.0)
    assert (tmp_path / "cache" / ev.recording_id / "evidence.json").exists()
    ClassEvidence.model_validate_json((tmp_path / "cache" / ev.recording_id / "evidence.json").read_text("utf-8"))


def test_build_evidence_without_vtt_or_audio(tmp_path):
    from classq.ingest.pipeline import build_evidence

    bad = tmp_path / "broken.mp4"
    bad.write_bytes(b"\x00" * 2048)
    ev, _ = build_evidence(bad, None, cache_root=tmp_path / "cache")
    assert ev.transcript_source == "none"
    assert any("no VTT supplied" in w for w in ev.warnings)
    assert any("no transcript available" in w for w in ev.warnings)
