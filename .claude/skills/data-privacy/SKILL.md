---
name: data-privacy
description: Confidentiality and child-safety rules for the 8x8 class recordings — what may never be committed, deployed, logged or sent to external services; name anonymisation; secrets handling; pre-commit and pre-deploy checklist. Use before any git commit, deployment, external API call with recording data, or when writing docs/logs.
---

# Data Privacy & Confidentiality

The recordings show **children**, are confidential, and must not be published or redistributed. The
organiser only allows processing with services they have permitted.

## Never
- Commit MP4/VTT/WAV/frames/transcripts or derived excerpts. All of it lives in `data/`, which is
  git-ignored.
- Bundle sample recordings into the deployed app, or show sample transcripts in the UI.
- Put student or tutor names into docs, eval reports, prompts, logs or the write-up. Use batch IDs,
  `TUTOR`, and `S1…Sn` instead.
- Hard-code API keys. Use the `GROQ_API_KEY` env var or `st.secrets`. Keep `.env` and
  `.streamlit/secrets.toml` git-ignored.
- Send recording data to any service outside the approved list below.

## Approved data flow (user decision, 2026-11-28: free models only)
| Data | Destination |
|---|---|
| Full MP4 | Local only (hosting machine) |
| Audio track | **Only when no VTT is uploaded:** compressed mono audio goes to Groq Whisper (free tier) for transcription (user decision, 2026-11-29). Fall back to local faster-whisper if that fails. With a VTT, audio stays local |
| Sampled video frames | Local only. Visual checks with OpenCV/numpy; **no image is sent anywhere** |
| Pseudonymised transcript excerpts + metrics | Groq API free tier (open-weight model) |
| Uploaded test recording | Streamlit Community Cloud, temporarily during processing, then deleted |
No other third-party service (hosted ASR, Gemini or any other LLM, analytics) receives recording data.
The README and `docs/submission.md` must describe this flow and the reasoning, since the organiser's
permitted list was not available.

## Always
- Pseudonymise speaker names at the ingestion boundary, before anything is sent to Claude.
- Keep uploaded files in a temp directory and delete them after processing. Cache derived
  JSON by hash only.
- Keep the hosted app free of public sample data. Testers bring their own recording.
- Redact AI interaction logs before submitting them (see `submission-packaging`).

## Pre-commit / pre-deploy checklist
1. `git status` shows no files under `data/`, and no media or `.vtt` files.
2. Grep staged files for the tutor names listed in `feedbacks.pdf` and for student names seen in
   transcripts. Expect 0 hits.
3. Grep for `gsk_` and `GROQ_API_KEY=`. Expect 0 hits outside docs that describe the variable.
4. The README tells users to supply their own key and recording.
5. The deployed app's file listing has no media.
