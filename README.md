# Class Quality Assessor

A small hosted AI app that takes a recording of an online children's chess class (MP4 upload or a
link, plus an optional Zoom VTT transcript), rates it **Poor / Average / Good / Excellent**, and
explains the verdict with **specific, timestamped observations**: strengths, weaknesses, and a
concrete suggestion for each weakness.

- Hosted app: https://humanityai-mtq4srsdpg9f9zlcw6p54a.streamlit.app/ (upload the Zoom VTT with the
  recording for the fastest, most accurate result)
- The 7-dimension rubric (D1 Opening & rapport, D2 Inclusion, D3 Delivery, D4 Closure & homework,
  D5 Energy & warmth, D6 Visual presentation, D7 Audio/video quality) was derived from reviewer
  feedback on labelled classes. See `docs/rubric.md`.

## How it works

```
 MP4 upload / Drive link / URL        optional .vtt
            │                              │
            ▼                              ▼
 ┌──────────────────────── classq.ingest (runs on the server) ─────────────────────────┐
 │ resolve input -> probe (PyAV) -> audio 16 kHz (ffmpeg)                               │
 │ transcript: parse VTT, else Groq Whisper (fallback: local faster-whisper)            │
 │ tutor identification + pseudonymisation (TUTOR, S1, S2…)                             │
 │ classq.signals: questions, named turns, homework / closing cues, AV-trouble cues,    │
 │   game-play gaps, prosody (pitch, loudness); sampled frames -> OpenCV face/camera/   │
 │   lighting checks (frames never leave the server)                                    │
 └───────────────────────────────┬─────────────────────────────────────────────────────┘
                                 ▼
                 ClassEvidence (pseudonymised JSON: metrics + short excerpts)
                                 ▼
 ┌──────────────────────── classq.assess ──────────────────────────────────────────────┐
 │ deterministic facts (code) -> one Groq call (open-weight model, JSON schema output)  │
 │ -> pydantic validation -> check every quote/timestamp against the evidence           │
 │ -> D4/D6/D7 caps applied in code -> Assessment                                       │
 └───────────────────────────────┬─────────────────────────────────────────────────────┘
                                 ▼
            app/streamlit_app.py: label badge, confidence, summary, D1–D7 scores,
            timestamped strengths / weaknesses + suggestions, limitations, evidence view
```

Layout: `app/` (Streamlit UI only), `classq/ingest`, `classq/signals`, `classq/assess`,
`docs/` (rubric, findings, calibration summaries), `tests/`.

## Run locally

Requirements: Python 3.12 and ffmpeg.

```powershell
# Windows (PowerShell)
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:GROQ_API_KEY = "<your key>"          # free at https://console.groq.com
.\.venv\Scripts\python.exe -m streamlit run app/streamlit_app.py
```

```bash
# macOS / Linux
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export GROQ_API_KEY="<your key>"
streamlit run app/streamlit_app.py
```

Instead of an environment variable you can put the key in `.streamlit/secrets.toml`
(git-ignored):

```toml
GROQ_API_KEY = "<your key>"
```

Optional settings (env var or secret): `CLASSQ_ASR_MODEL` (faster-whisper model, default `base`;
`tiny` is faster on small machines), `CLASSQ_ASR_TIMEOUT_S` (default 1200).

**ffmpeg.** Audio extraction needs an ffmpeg binary. Locally, the `imageio-ffmpeg` package (in
`requirements.txt`) ships one, so no system install is needed. On Streamlit Community Cloud,
`packages.txt` installs the system `ffmpeg` with apt.

The first run without a VTT downloads the faster-whisper model (about 150 MB for `base`).

**Timing (measured locally on an 8-core laptop).** With a VTT, a 160 MB class took about 30 s end to
end. Without a VTT, local speech-to-text dominates. The `base` model took 2–8 minutes for a
38–60 minute class on an idle machine. On a busy machine it hit the 20-minute ASR timeout halfway
through a 52-minute class.

Command-line use, without the UI:

```powershell
.\.venv\Scripts\python.exe -m classq.ingest path\to\recording.mp4 --vtt path\to\transcript.vtt
```

## Evaluation

Leave-one-out evaluation on the labelled recordings (stored locally under `data/`, never committed):

Each labelled recording is assessed with its own calibration example removed
(`assess(evidence, exclude_calibration_batch=...)`), twice, and compared with the reviewer label.

| Version | Exact | Within one level | MAE (0–3) | Notes |
|---|---|---|---|---|
| v1.4 (fresh calls) | 13/20 | 17/20 | 0.50 | 8/10 labels stable across runs |
| v1.5 (label rule replayed on v1.4 scores) | 13/20 | 19/20 | 0.40 | thresholds tuned on the same 10 recordings, not independently validated |

Every observation cites a timestamp or metric, and no fabricated quote reached the output. Full reports
are in [`docs/eval/`](docs/eval/). Raw outputs stay in the git-ignored `data/eval/`.

Tests: `.\.venv\Scripts\python.exe -m pytest -q`

## Deploying (Streamlit Community Cloud)

Repository: https://github.com/ashikhamsa405/humanityai

1. Push the repo (no data, no secrets). On share.streamlit.io, create an app from that repo with
   branch `main`, entry point `app/streamlit_app.py`, and Python 3.12 (under Advanced settings).
2. In the app's settings, under Secrets, add:
   ```toml
   GROQ_API_KEY = "…"
   CLASSQ_ASR_MODEL = "tiny"      # the 2-core cloud CPU is too slow for "base" on long classes
   CLASSQ_ASR_TIMEOUT_S = "1200"
   ```
3. `packages.txt` installs ffmpeg. `.streamlit/config.toml` raises the upload limit to 400 MB and
   turns off usage statistics.

Community Cloud limits (from the Streamlit docs, figures as of Feb 2024): up to 2 CPU cores, about
2.7 GB RAM, 50 GB storage, and apps sleep after 12 hours without traffic. Uploaded files are held in
memory. A 300 MB upload, the faster-whisper `tiny`/`base` model (well under 1 GB) and the audio
fit in that RAM. CPU time is the real constraint: without a VTT, ASR on a 60-minute class can take
longer than the timeout, and the rest of the class is then left untranscribed. This is reported in
the result's limitations. Supply the VTT whenever you have it.

## Data handling

The class recordings show children and are confidential.

- **No recordings, transcripts, audio or frames are in this repository or bundled with the app.**
  `data/` is git-ignored. Testers bring their own recording and their own API key.
- The visual checks (OpenCV on sampled frames) run **locally on the machine hosting the app**. No
  image is sent to any service.
- Speech-to-text: if you upload the Zoom transcript (VTT), it is used and **the audio stays on the
  server**. Without one, the compressed audio track is sent to **Groq Whisper** (free tier) for
  transcription, because local transcription on the free host's 2 CPU cores is too slow for a full
  class. If Groq fails, local faster-whisper is used instead.
- Names are replaced with `TUTOR` and `S1…Sn` at ingestion. Only these **pseudonymised transcript
  excerpts and numeric metrics** are sent to an open-weight model on **Groq's free tier** to produce
  the rating and explanation.
- In the hosted app, the uploaded file sits in a temporary directory on Streamlit Community Cloud
  only while it is processed. It is then deleted together with the extracted audio, frames and raw
  transcript. Only the anonymised result is kept, in server memory for up to 24 hours, keyed by the
  file's hash.
- No other third-party service receives recording data, and usage statistics are turned off.
  **Why:** the organiser's list of permitted services was not available, so we chose the most
  conservative free option that still works on a free host. Audio goes to Groq only when no
  transcript is supplied. Video and images never leave the server. Gemini's free tier was rejected
  because its terms allow Google to use submitted content.

## Limitations

- Only a handful of labelled classes were available to derive and calibrate the rubric.
- Without a VTT there are no speaker labels, so tutor and student speech are inferred, and
  code-switched Malayalam is transcribed poorly. Confidence is lowered in that case.
- Free-tier rate limits on Groq: if the primary model is busy, a smaller fallback model is used and
  this is reported in the result.
- Long recordings without a VTT take several minutes on the hosted CPU.
