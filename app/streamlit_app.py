"""Class Quality Assessor: Streamlit UI.

Thin presentation layer only. All analysis lives in the ``classq`` package:
``classq.ingest.build_evidence`` (VTT, or Groq Whisper with local ASR fallback; local
visual checks; pseudonymisation) and
``classq.assess.assess`` (Groq free-tier verdict on pseudonymised text + metrics).

Privacy: uploads/downloads go to a per-run temp directory together with every derived
media file (audio WAV, sampled frames, raw transcript). The directory is deleted after
processing. Only the pseudonymised evidence + assessment (JSON-like dicts) are kept, in
an in-memory ``st.cache_data`` keyed by the file hash. No image is displayed or stored.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # `streamlit run app/streamlit_app.py` puts app/ on sys.path, not the repo root
    sys.path.insert(0, str(ROOT))

KEY_NAME = "GROQ_API_KEY"
VIDEO_TYPES = ["mp4", "m4v", "mov", "mkv", "webm"]
CACHE_TTL_S = 24 * 3600

DIMENSION_NAMES = {
    "D1": "Opening & rapport",
    "D2": "Inclusion",
    "D3": "Delivery",
    "D4": "Closure & homework",
    "D5": "Energy & warmth",
    "D6": "Visual presentation",
    "D7": "Audio/video quality",
}
LABEL_COLOURS = {"Poor": "red", "Average": "orange", "Good": "blue", "Excellent": "green"}

# Pipeline stage -> user-facing step
STAGE_LABELS = {
    "hash": "1/4 Ingest: reading file",
    "probe": "1/4 Ingest: checking the recording",
    "audio": "1/4 Ingest: extracting audio",
    "transcript": "2/4 Transcript: parsing VTT / speech-to-text (longest step)",
    "frames": "3/4 Frames: local visual checks",
    "signals": "3/4 Frames: computing class metrics",
    "done": "3/4 Evidence ready",
}


class UserFacingError(Exception):
    """An error with a plain-language message for the user."""


# ------------------------------------------------------------------ configuration


def _secret(name: str) -> str | None:
    try:
        value = st.secrets.get(name)  # raises if no secrets.toml exists
    except Exception:  # noqa: BLE001
        value = None
    return str(value) if value else os.environ.get(name) or None


def ensure_api_key() -> bool:
    """Make GROQ_API_KEY visible to classq.assess (env var). Never displays the key."""
    key = _secret(KEY_NAME)
    if key:
        os.environ[KEY_NAME] = key
        return True
    return False


def asr_model() -> str:
    # 'base' by default; on small cloud machines 'tiny' is faster but less accurate.
    return _secret("CLASSQ_ASR_MODEL") or "base"


def asr_timeout_s() -> float:
    try:
        return float(_secret("CLASSQ_ASR_TIMEOUT_S") or 1200)
    except ValueError:
        return 1200.0


# ------------------------------------------------------------------ caching (by file hash)


@st.cache_data(ttl=CACHE_TTL_S, max_entries=32, show_spinner=False)
def _result_cache(key: str, _payload: dict | None = None) -> dict:
    """Store/lookup results by hash key. Exceptions are not cached, so a miss raises KeyError
    and nothing is stored; calling with ``_payload`` stores it under ``key``."""
    if _payload is None:
        raise KeyError(key)
    return _payload


def cache_get(key: str) -> dict | None:
    try:
        return _result_cache(key)
    except KeyError:
        return None


def cache_put(key: str, payload: dict) -> None:
    _result_cache(key, _payload=payload)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def prompt_version() -> str:
    try:
        from classq.assess import config as acfg

        return acfg.PROMPT_VERSION
    except Exception:  # noqa: BLE001
        return "unknown"


# ------------------------------------------------------------------ input handling


def materialise_input(upload, link: str, vtt_upload, workdir: Path) -> tuple[Path, Path | None]:
    """Write the upload (or download the link) and optional VTT into ``workdir``."""
    from classq.ingest import resolve_input
    from classq.ingest.resolve import InputError

    try:
        if upload is not None:
            suffix = Path(upload.name).suffix.lower().lstrip(".")
            if suffix not in VIDEO_TYPES:
                raise UserFacingError(f"Unsupported file type '.{suffix}'. Please upload an MP4 recording.")
            video = resolve_input(upload, workdir, "recording." + suffix)
        else:
            video = resolve_input(link.strip(), workdir, "recording.mp4")
    except UserFacingError:
        raise
    except InputError as exc:
        raise UserFacingError(
            f"Could not download the recording: {exc}. For Google Drive, share the file as "
            "'Anyone with the link'; otherwise use a direct link to the MP4 file, or upload it."
        ) from exc
    except Exception as exc:  # noqa: BLE001  (network errors, gdown quirks)
        raise UserFacingError(
            f"Could not download the recording ({type(exc).__name__}). Check that the link is public "
            "and points to a single video file, or upload the MP4 instead."
        ) from exc

    if video.stat().st_size < 10_000:
        raise UserFacingError("The recording is empty or too small to be a class video.")
    with video.open("rb") as fh:
        head = fh.read(512).lower()
    if b"<html" in head or b"<!doctype" in head:
        raise UserFacingError(
            "The link returned a web page instead of a video. Use a direct download link or "
            "a Google Drive file link shared as 'Anyone with the link'."
        )

    vtt = None
    if vtt_upload is not None:
        vtt = workdir / "transcript.vtt"
        vtt.write_bytes(vtt_upload.getvalue())
        if not vtt.read_bytes()[:200].lstrip(b"\xef\xbb\xbf").strip().upper().startswith(b"WEBVTT"):
            raise UserFacingError("The transcript file is not a WebVTT (.vtt) file. Remove it or upload a Zoom VTT.")
    return video, vtt


def unreadable_media(evidence) -> bool:
    return any(w.startswith("media probe failed") for w in evidence.warnings) and evidence.duration_s == 0


# ------------------------------------------------------------------ pipeline


def run_pipeline(upload, link: str, vtt_upload, status) -> dict:
    """Ingest -> evidence -> assessment. Returns a dict of plain data for rendering."""
    from classq.assess import assess
    from classq.ingest import build_evidence

    bar = status.progress(0.0, text="Starting…")
    t_start = time.perf_counter()
    workdir = Path(tempfile.mkdtemp(prefix="classq_"))
    try:
        status.update(label="1/4 Ingest: receiving the recording…")
        video, vtt = materialise_input(upload, link, vtt_upload, workdir)
        key = "|".join([sha256_file(video), sha256_file(vtt) if vtt else "novtt", asr_model(), prompt_version()])
        cached = cache_get(key)
        if cached is not None:
            bar.progress(1.0, text="Loaded previous result for this exact file")
            return {**cached, "from_cache": True}

        last = {"pct": -1}

        def on_progress(stage: str, fraction: float) -> None:
            pct = int(fraction * 90)  # leave the last 10% for the assessment call
            if pct != last["pct"]:
                last["pct"] = pct
                label = STAGE_LABELS.get(stage, stage)
                bar.progress(pct / 100, text=label)
                status.update(label=label + "…")

        t0 = time.perf_counter()
        evidence, _frames = build_evidence(
            video,
            vtt,
            progress=on_progress,
            cache_root=workdir / "cache",  # all derived media (wav, frames) lives in the temp dir
            asr_model=asr_model(),
            asr_timeout_s=asr_timeout_s(),
        )
        t_evidence = time.perf_counter() - t0
        if unreadable_media(evidence):
            raise UserFacingError(
                "This file could not be read as a video (it may be corrupt or not a recording). "
                "Please upload the MP4 exported from Zoom/8x8."
            )

        bar.progress(0.92, text="4/4 Assessment: rating with the rubric (Groq, text + metrics only)")
        status.update(label="4/4 Assessment: rating with the rubric…")
        t0 = time.perf_counter()
        assessment = assess(evidence)
        t_assess = time.perf_counter() - t0
        bar.progress(1.0, text="Done")

        result = {
            "assessment": assessment.model_dump(mode="json"),
            "evidence": evidence.model_dump(mode="json"),
            "timings": {
                "evidence_s": round(t_evidence, 1),
                "assessment_s": round(t_assess, 1),
                "total_s": round(time.perf_counter() - t_start, 1),
            },
        }
        cache_put(key, result)
        return {**result, "from_cache": False}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def explain_exception(exc: Exception) -> str:
    """Map library/network failures to plain language. Never includes secrets."""
    if isinstance(exc, UserFacingError):
        return str(exc)
    text = f"{type(exc).__name__}: {exc}"
    low = text.lower()
    if KEY_NAME.lower() in low or "api key" in low or "authentication" in low or "401" in low:
        return ("The Groq API key is missing or invalid. Set GROQ_API_KEY in the app secrets "
                "(free key from console.groq.com).")
    if "ratelimit" in low or "rate limit" in low or "429" in low or "quota" in low:
        return ("The free AI service is rate-limited right now (too many requests). The evidence was "
                "computed, but the rating could not be generated. Please wait a minute and try again.")
    if "timeout" in low or "timed out" in low:
        return "The AI rating service timed out. Please try again in a minute."
    if "connection" in low or "network" in low:
        return "Could not reach the AI rating service (network problem). Please try again."
    if isinstance(exc, MemoryError):
        return "The recording is too large for this server's memory. Try a shorter recording or run locally."
    return f"Something went wrong while processing the recording ({type(exc).__name__}). Please try again."


# ------------------------------------------------------------------ rendering


def render_result(res: dict) -> None:
    a, ev, timings = res["assessment"], res["evidence"], res.get("timings", {})
    label = a["label"]

    st.subheader("Result")
    c1, c2, c3 = st.columns([2, 1, 1])
    c1.markdown(f"## :{LABEL_COLOURS.get(label, 'gray')}-background[ {label} ]")
    c2.metric("Confidence", a["confidence"].capitalize())
    c3.metric("Class length", f"{ev.get('duration_s', 0) / 60:.0f} min")
    st.write(a["summary"])
    model = a.get("model_used") or "unknown"
    primary = primary_model()
    if primary and model != primary:
        st.warning(
            f"This result came from the fallback model **{model}** because the primary model ({primary}) "
            "was busy or rate-limited. Quality may be lower. You can retry in a minute."
        )
    meta = [f"Rated by: {model}", f"Transcript: {transcript_label(ev)}"]
    if timings:
        meta.append(f"processing: {timings.get('total_s', 0) / 60:.1f} min")
    if res.get("from_cache"):
        meta.append("cached result")
    st.caption(" · ".join(meta))

    st.markdown("#### Scores by dimension (1 = weak, 4 = strong)")
    for d in sorted(a["dimension_scores"], key=lambda x: x["dimension"]):
        name = DIMENSION_NAMES.get(d["dimension"], d["dimension"])
        col_a, col_b = st.columns([1, 3])
        col_a.markdown(f"**{d['dimension']} {name}**")
        col_a.progress(d["score"] / 4, text=f"{d['score']} / 4")
        col_b.write(d["rationale"])

    strengths = [o for o in a["observations"] if o["polarity"] == "strength"]
    weaknesses = [o for o in a["observations"] if o["polarity"] == "weakness"]
    left, right = st.columns(2)
    with left:
        st.markdown("#### Strengths")
        if not strengths:
            st.caption("None identified.")
        for o in strengths:
            st.markdown(_obs_md(o))
    with right:
        st.markdown("#### Weaknesses and suggestions")
        if not weaknesses:
            st.caption("None identified.")
        for o in weaknesses:
            md = _obs_md(o)
            if o.get("suggestion"):
                md += f"\n\n  *Suggestion:* {o['suggestion']}"
            st.markdown(md)

    lims = list(a.get("limitations") or [])
    st.warning(
        "**Limitations**\n\n"
        + "\n".join(f"- {x}" for x in lims or ["None reported."])
        + "\n\nThis is an automated, rubric-based estimate from a prototype. Use it to guide a human review, "
        "not to replace one."
    )

    with st.expander("Evidence used (anonymised metrics; names replaced by TUTOR / S1, S2…)"):
        st.caption(
            f"Transcript source: {transcript_label(ev)}. Language notes: {ev.get('language_notes') or 'n/a'}"
        )
        if ev.get("warnings"):
            st.markdown("**Pipeline warnings**\n" + "\n".join(f"- {w}" for w in ev["warnings"]))
        st.markdown("**Participants**")
        st.json(ev.get("participants", {}), expanded=False)
        st.markdown("**Transcript and audio metrics**")
        st.json(ev.get("metrics", {}), expanded=False)
        st.markdown("**Visual metrics** (computed locally on sampled frames; no image is stored or sent)")
        st.json(ev.get("visual", {}), expanded=False)
        st.markdown("**Key moments**")
        st.json(ev.get("key_moments", []), expanded=False)
        if timings:
            st.caption(f"Timings (s): {timings}")

    st.download_button(
        "Download assessment (JSON)",
        data=_json_bytes({"assessment": a, "evidence": ev}),
        file_name="class_assessment.json",
        mime="application/json",
    )


def primary_model() -> str | None:
    try:
        from classq.assess import config as acfg

        return acfg.PRIMARY_MODEL
    except Exception:  # noqa: BLE001
        return None


def transcript_label(ev: dict) -> str:
    """Human-readable transcript source: VTT / Groq Whisper / local ASR / none."""
    src = str(ev.get("transcript_source") or "none").lower()
    if src == "vtt":
        return "Zoom VTT (uploaded)"
    if src == "none":
        return "none (no speech found)"
    hints = " ".join([src, ev.get("language_notes") or "", *(ev.get("warnings") or [])]).lower()
    engine = str((ev.get("metrics") or {}).get("asr_engine") or ev.get("asr_engine") or "").lower()
    if "groq" in src or "groq" in engine or "groq whisper" in hints or "whisper-large" in hints:
        if "local" in engine or "faster-whisper" in hints:
            return "Groq Whisper with local ASR fallback"
        return "Groq Whisper (speech-to-text)"
    return "local ASR (faster-whisper)"


def _obs_md(o: dict) -> str:
    ts = f"`{o['timestamp']}` " if o.get("timestamp") else ""
    dim = f"{o['dimension']} {DIMENSION_NAMES.get(o['dimension'], '')}".strip()
    return f"- {ts}**{dim}:** {o['evidence']}"


def _json_bytes(obj) -> bytes:
    import json

    return json.dumps(obj, indent=2, ensure_ascii=False).encode("utf-8")


# ------------------------------------------------------------------ page


def main() -> None:
    st.set_page_config(page_title="Class Quality Assessor", layout="wide")
    st.title("Class Quality Assessor")
    st.write(
        "Upload a recording of an online chess class (or paste a link). The app rates it as "
        "**Poor / Average / Good / Excellent** against a 7-dimension rubric and explains the verdict "
        "with timestamped observations."
    )
    st.info(
        "**Processing takes several minutes.** With the Zoom VTT transcript, a 45–60 minute class takes "
        "about 1–3 minutes. Without it, the audio is transcribed by Groq Whisper (usually a few minutes). "
        "If Groq is unavailable, the app falls back to speech-to-text on this server, which can take "
        "15–30 minutes, and very long classes may be only partly transcribed. Keep this tab open."
    )

    has_key = ensure_api_key()
    if not has_key:
        st.error(
            "The AI rating key is not configured. The app owner must set GROQ_API_KEY in the Streamlit "
            "secrets (or as an environment variable when running locally). A free key is available at "
            "console.groq.com."
        )

    with st.form("inputs"):
        tab_up, tab_link = st.tabs(["Upload MP4", "Paste a link"])
        with tab_up:
            upload = st.file_uploader("Class recording", type=VIDEO_TYPES, help="Up to 400 MB.")
        with tab_link:
            link = st.text_input(
                "Google Drive share link or direct URL to the MP4",
                placeholder="https://drive.google.com/file/d/…/view",
                help="Recommended for large files. Drive files must be shared as 'Anyone with the link'.",
            )
        vtt_upload = st.file_uploader(
            "Zoom transcript (.vtt), optional but recommended",
            type=["vtt"],
            help="Zoom: Recordings > Audio transcript. Gives speaker labels and better accuracy.",
        )
        st.caption(
            "**Recommended: upload the Zoom VTT as well.** It is faster and more accurate, and the audio "
            "then stays on this server. Without a VTT, the audio track is sent to Groq Whisper for "
            "speech-to-text."
        )
        submitted = st.form_submit_button("Assess class", type="primary", disabled=not has_key)

    with st.expander("How your data is handled"):
        st.markdown(
            "- The recording is stored in a temporary folder on this server only while it is processed, "
            "then deleted together with the extracted audio and frames.\n"
            "- The visual checks (OpenCV on sampled frames) run **on this server**. Video and frames "
            "never leave the server.\n"
            "- Speech-to-text: if you upload the Zoom VTT, it is used and **the audio stays on this "
            "server**. Without a VTT, the audio track is sent to **Groq Whisper** (free tier) for "
            "transcription. If that fails, local speech-to-text (faster-whisper) runs on this server "
            "instead.\n"
            "- Names are replaced with TUTOR / S1, S2… before anything leaves the server. Only these "
            "pseudonymised transcript excerpts and numeric metrics are sent to an open-weight model on "
            "Groq's free tier to produce the rating.\n"
            "- The anonymised result is kept in server memory for up to 24 h, keyed by the file's hash, "
            "so re-submitting the same file is instant."
        )

    if submitted:
        if upload is None and not (link or "").strip():
            st.error("Please upload an MP4 file or paste a link first.")
        elif upload is not None and (link or "").strip():
            st.error("Please provide either an upload or a link, not both.")
        else:
            st.session_state.pop("result", None)
            with st.status("Processing… this can take several minutes", expanded=True) as status:
                try:
                    st.session_state["result"] = run_pipeline(upload, link or "", vtt_upload, status)
                    status.update(label="Assessment complete", state="complete", expanded=False)
                except Exception as exc:  # noqa: BLE001
                    status.update(label="Processing failed", state="error", expanded=True)
                    st.error(explain_exception(exc))

    if "result" in st.session_state:
        render_result(st.session_state["result"])


main()
