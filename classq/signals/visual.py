"""Local visual checks on sampled frames (frames never leave the machine).

Zoom class recordings are mostly *screen share* (a chessboard) with the active speaker in
a small thumbnail tile (usually top-right), or speaker/gallery view. So:

- Each frame is analysed at full resolution (``analyse_frame``): faces are detected with
  OpenCV YuNet on the whole frame and again on an up-scaled crop of the top-right tile
  area (Haar cascade fallback if YuNet cannot load).
- ``aggregate`` turns the per-frame results into ``Visual`` ratios. Tutor-specific ratios
  use only frames where the transcript says the tutor was speaking (the active-speaker
  tile then shows the tutor); other ratios use all frames.

Heuristic and approximate: ``branded_background_ratio`` is a background-*consistency*
proxy (a static virtual background looks the same across frames), not brand recognition.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from classq.evidence import Visual
from classq.ingest.vtt import fmt_ts

MODEL_PATH = Path(__file__).parent / "models" / "face_detection_yunet_2023mar.onnx"
DETECT_WIDTH = 1280
TILE_X0, TILE_Y1 = 0.75, 0.25  # top-right thumbnail area (fractions of width / height)
SIG_X0, SIG_Y1 = 0.835, 0.165  # the speaker tile itself (used for the static-placeholder signature)
STATIC_SIG_DIFF = 2.0  # mean abs grey-level difference below which two tiles count as the same image
STATIC_TILE_ENABLED = False  # see aggregate(): too many false positives on the labelled set
FACE_SCORE = 0.7
LUMA_OK = (70.0, 225.0)
CONTRAST_OK = 18.0
SHARE_MAX_FACE_AREA = 0.02
BG_SIMILAR = 0.6
TUTOR_WINDOW_S = 4.0


# ------------------------------------------------------------------ detectors


@dataclass(frozen=True)
class Detector:
    kind: str  # "yunet" | "haar"
    impl: object

    def detect(self, bgr: np.ndarray) -> list[tuple[int, int, int, int, float]]:
        import cv2

        h, w = bgr.shape[:2]
        if self.kind == "yunet":
            self.impl.setInputSize((w, h))  # type: ignore[attr-defined]
            _, faces = self.impl.detect(bgr)  # type: ignore[attr-defined]
            if faces is None:
                return []
            return [(int(f[0]), int(f[1]), int(f[2]), int(f[3]), float(f[-1])) for f in faces]
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        found = self.impl.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(24, 24))  # type: ignore[attr-defined]
        return [(int(x), int(y), int(fw), int(fh), 0.9) for x, y, fw, fh in found]


@lru_cache(maxsize=1)
def get_detector() -> Detector:
    import cv2

    if MODEL_PATH.exists() and hasattr(cv2, "FaceDetectorYN"):
        try:
            det = cv2.FaceDetectorYN.create(str(MODEL_PATH), "", (320, 320), FACE_SCORE, 0.3, 50)
            return Detector("yunet", det)
        except cv2.error:
            pass
    cascade = cv2.CascadeClassifier(str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"))
    return Detector("haar", cascade)


# ------------------------------------------------------------------ per frame


def _resize_w(img: np.ndarray, width: int) -> tuple[np.ndarray, float]:
    import cv2

    h, w = img.shape[:2]
    scale = width / w
    return cv2.resize(img, (width, max(1, round(h * scale))), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC), scale


def _bg_hist(bgr: np.ndarray, box: tuple[int, int, int, int]) -> list[float]:
    """Hue/saturation histogram of a ring around the face (face itself masked out)."""
    import cv2

    h, w = bgr.shape[:2]
    x, y, fw, fh = box
    x0, y0 = max(0, x - fw), max(0, y - fh // 2)
    x1, y1 = min(w, x + 2 * fw), min(h, y + 2 * fh)
    region = bgr[y0:y1, x0:x1]
    if region.size == 0:
        return []
    mask = np.full(region.shape[:2], 255, np.uint8)
    mask[max(0, y - y0) : y - y0 + fh, max(0, x - x0) : x - x0 + fw] = 0
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], mask, [8, 8], [0, 180, 0, 256]).flatten()
    total = float(hist.sum()) or 1.0
    return [round(float(v) / total, 4) for v in hist]


def _face_record(bgr: np.ndarray, box: tuple[int, int, int, int, float], scale: float, offset: tuple[int, int],
                 frame_wh: tuple[int, int]) -> dict:
    import cv2

    x, y, fw, fh, score = box
    ox, oy = offset
    # box in full-frame pixel coordinates
    X, Y, W, H = int(x / scale) + ox, int(y / scale) + oy, int(fw / scale), int(fh / scale)
    luma = cv2.cvtColor(bgr[max(0, y) : y + fh, max(0, x) : x + fw], cv2.COLOR_BGR2GRAY)
    fw_total, fh_total = frame_wh
    return {
        "box": [round(X / fw_total, 4), round(Y / fh_total, 4), round(W / fw_total, 4), round(H / fh_total, 4)],
        "area": round(W * H / (fw_total * fh_total), 5),
        "score": round(score, 3),
        "luma": round(float(luma.mean()), 1) if luma.size else None,
        "contrast": round(float(luma.std()), 1) if luma.size else None,
        "in_tile": X / fw_total >= TILE_X0 and (Y + H) / fh_total <= TILE_Y1 + 0.05,
        "bg_hist": _bg_hist(bgr, (x, y, fw, fh)),
    }


def analyse_frame(rgb: np.ndarray) -> dict:
    """Per-frame features from a full-resolution RGB array."""
    import cv2

    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    H, W = bgr.shape[:2]
    det = get_detector()

    small, scale = _resize_w(bgr, min(DETECT_WIDTH, W))
    faces = [_face_record(small, b, scale, (0, 0), (W, H)) for b in det.detect(small)]

    tx0, ty1 = int(W * TILE_X0), int(H * TILE_Y1)
    tile = bgr[:ty1, tx0:]
    tile_up, tscale = _resize_w(tile, max(tile.shape[1], 640))
    for b in det.detect(tile_up):
        rec = _face_record(tile_up, b, tscale, (tx0, 0), (W, H))
        if not any(abs(rec["box"][0] - f["box"][0]) < 0.02 and abs(rec["box"][1] - f["box"][1]) < 0.02 for f in faces):
            faces.append(rec)

    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 80, 160)
    tile_gray = cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY)
    # tiny signature of the speaker-tile corner, to spot a static placeholder (profile picture/logo)
    corner = cv2.cvtColor(bgr[: int(H * SIG_Y1), int(W * SIG_X0) :], cv2.COLOR_BGR2GRAY)
    sig = cv2.resize(corner, (16, 9), interpolation=cv2.INTER_AREA)
    rec = {
        "tile_sig": [int(v) for v in sig.flatten()],
        "faces": sorted(faces, key=lambda f: f["area"], reverse=True)[:6],
        "frame_luma": round(float(gray.mean()), 1),
        "frame_std": round(float(gray.std()), 1),
        "edge_density": round(float((edges > 0).mean()), 4),
        "tile_luma": round(float(tile_gray.mean()), 1),
        "tile_std": round(float(tile_gray.std()), 1),
        "detector": det.kind,
    }
    rec["blank"] = _is_blank(rec)  # uniform black/grey: camera-off placeholder or nothing shown
    rec["screen_share"] = _is_share(rec)
    return rec


def _is_blank(rec: dict) -> bool:
    return rec.get("frame_std", 0.0) < 8.0


def _is_share(rec: dict) -> bool:
    """Screen share: textured content, no large face, not a gallery of several faces."""
    faces = rec.get("faces") or []
    max_area = max((f["area"] for f in faces), default=0.0)
    outside_tile = sum(not f["in_tile"] for f in faces)
    return (not _is_blank(rec) and rec.get("frame_std", 0.0) > 30
            and max_area < SHARE_MAX_FACE_AREA and outside_tile < 2)


# ------------------------------------------------------------------ aggregate


def _hist_corr(a: list[float], b: list[float]) -> float:
    va, vb = np.asarray(a), np.asarray(b)
    if va.size == 0 or va.size != vb.size or va.std() == 0 or vb.std() == 0:
        return 0.0
    return float(np.corrcoef(va, vb)[0, 1])


def _tutor_speaking(t: float, spans: list[tuple[float, float]], window: float = TUTOR_WINDOW_S) -> bool:
    return any(s - window <= t <= e + window for s, e in spans)


def _main_face(rec: dict) -> dict | None:
    """The face most likely to be the active speaker: tile face during share, else the largest."""
    faces = rec.get("faces") or []
    if not faces:
        return None
    if _is_share(rec):
        tile = [f for f in faces if f["in_tile"]]
        return max(tile, key=lambda f: f["area"]) if tile else max(faces, key=lambda f: f["area"])
    return max(faces, key=lambda f: f["area"])


def _camera_on(rec: dict, tile_layout: bool, static_tile: bool = False) -> bool | None:
    """True / False, or None when it cannot be judged from this frame.

    ``tile_layout``: a face was seen in the top-right speaker tile in at least one shared-screen
    frame of this recording, so that tile is where the speaker's camera appears.
    ``static_tile``: the face-less tile is pixel-identical to the tile in another frame minutes
    away, i.e. a profile picture / logo placeholder rather than live video.
    """
    if rec.get("faces"):
        return True
    if _is_blank(rec):
        return False
    if _is_share(rec):
        if not tile_layout:
            return None  # speaker tile hidden or elsewhere: camera state unknown
        if static_tile:
            return False
        # a camera-off tile is a near-uniform dark box with just a name
        return rec.get("tile_std", 0) > 25 and rec.get("tile_luma", 0) > 35
    return rec.get("frame_std", 0) > 20


def _static_tiles(recs: list[tuple[float, dict]], min_gap_s: float = 90.0) -> set[float]:
    """Times of face-less share frames whose speaker tile is an unchanging image.

    A live camera (even an empty room) changes a little between samples minutes apart; a
    profile picture or logo placeholder does not.
    """
    cands = [(t, np.asarray(r["tile_sig"], dtype=float)) for t, r in recs
             if r.get("tile_sig") and _is_share(r) and not any(f["in_tile"] for f in r.get("faces") or [])]
    out: set[float] = set()
    for i, (t1, s1) in enumerate(cands):
        for t2, s2 in cands[i + 1 :]:
            if abs(t2 - t1) >= min_gap_s and s1.size == s2.size and float(np.abs(s1 - s2).mean()) < STATIC_SIG_DIFF:
                out.update((t1, t2))
    return out


def _ranges(times: list[float], step: float = 90.0) -> list[str]:
    """Collapse sorted timestamps into 'mm:ss-mm:ss' ranges."""
    out: list[str] = []
    start = prev = None
    for t in sorted(times):
        if start is None:
            start = prev = t
        elif t - prev <= step:
            prev = t
        else:
            out.append(fmt_ts(start) if start == prev else f"{fmt_ts(start)}-{fmt_ts(prev)}")
            start = prev = t
    if start is not None:
        out.append(fmt_ts(start) if start == prev else f"{fmt_ts(start)}-{fmt_ts(prev)}")
    return out


def aggregate(frames: list[dict], tutor_spans: list[tuple[float, float]] | None = None) -> tuple[Visual, dict]:
    """``frames``: [{"t_s", "analysis": analyse_frame(...)}]. Returns (Visual, extra metrics)."""
    recs = [(f["t_s"], f["analysis"]) for f in frames if f.get("analysis")]
    n = len(recs)
    if n == 0:
        return Visual(frames_sampled=len(frames), notes=["no frames could be analysed"]), {}

    labelled = bool(tutor_spans)
    tutor_recs = [(t, r) for t, r in recs if _tutor_speaking(t, tutor_spans or [])] if labelled else []
    focus = tutor_recs if len(tutor_recs) >= 5 else recs
    focus_label = "frames where the tutor was speaking" if focus is tutor_recs else "sampled frames (all)"

    tile_layout = any(_is_share(r) and any(f["in_tile"] for f in r.get("faces") or []) for _, r in recs)
    # Static-placeholder detection (_static_tiles) is kept but disabled: on the labelled set it
    # mistook a hidden tile + static browser chrome for camera-off and missed the logo-tile case.
    static: set[float] = set() if not STATIC_TILE_ENABLED else (_static_tiles(recs) if tile_layout else set())
    cam_all = [(t, _camera_on(r, tile_layout, t in static)) for t, r in focus]
    cam = [(t, on) for t, on in cam_all if on is not None]
    unknown_cam = len(cam_all) - len(cam)
    face = [(t, _main_face(r)) for t, r in focus]
    with_face = [(t, f) for t, f in face if f is not None]
    lit = [f for _, f in with_face if f["luma"] is not None
           and LUMA_OK[0] <= f["luma"] <= LUMA_OK[1] and (f["contrast"] or 0) >= CONTRAST_OK]

    hists = [f["bg_hist"] for _, f in with_face if f.get("bg_hist")]
    if len(hists) >= 3:
        median = np.median(np.asarray(hists), axis=0).tolist()
        bg_ratio = sum(_hist_corr(h, median) >= BG_SIMILAR for h in hists) / len(hists)
    else:
        bg_ratio = None

    share_ratio = sum(_is_share(r) for _, r in recs) / n
    cam_off_t = [t for t, on in cam if not on]
    no_face_t = [t for t, f in face if f is None]
    luma_vals = [f["luma"] for _, f in with_face if f["luma"] is not None]

    notes = [
        f"local OpenCV analysis ({recs[0][1].get('detector', '?')} face detector) of {n} frames; "
        f"tutor ratios computed over {len(focus)} {focus_label}",
        f"screen share visible in {share_ratio:.0%} of frames; during share only the small "
        "active-speaker tile shows a face",
    ]
    if unknown_cam:
        notes.append(f"camera state unknown in {unknown_cam} frames (screen share with no visible speaker tile)")
    if cam_off_t:
        notes.append("camera appears off / placeholder at " + ", ".join(_ranges(cam_off_t)[:12]))
    if no_face_t:
        notes.append("no face found at " + ", ".join(_ranges(no_face_t)[:12]))
    if luma_vals:
        notes.append(f"face luminance median {np.median(luma_vals):.0f}/255 (ok range {LUMA_OK[0]:.0f}-{LUMA_OK[1]:.0f})")
    notes.append("branded_background_ratio is a LOW-CONFIDENCE background-consistency proxy, not logo recognition")
    if not labelled:
        notes.append("no speaker labels: the face measured may belong to any participant")

    visual = Visual(
        frames_sampled=len(frames),
        camera_on_ratio=round(sum(bool(on) for _, on in cam) / len(cam), 3) if cam else None,
        face_visible_ratio=round(len(with_face) / len(face), 3),
        branded_background_ratio=None if bg_ratio is None else round(bg_ratio, 3),
        lighting_ok_ratio=round(len(lit) / len(with_face), 3) if with_face else None,
        notes=notes,
    )
    extra = {
        "screen_share_ratio": round(share_ratio, 3),
        "camera_off_times": [fmt_ts(t) for t in cam_off_t],
        "camera_off_segments": _ranges(cam_off_t),
        "no_face_times": [fmt_ts(t) for t in no_face_t],
        "face_luma_median": round(float(np.median(luma_vals)), 1) if luma_vals else None,
        "frames_in_focus": len(focus),
    }
    return visual, extra
