# Subagent log 5

## User

Phase 2, step 1: analyse the labelled 8x8 chess-class dataset and produce the evidence-backed rubric.

Context: read D:\projects\humanity\CLAUDE.md and D:\projects\humanity\docs\assignment-brief.md first. Labels are in D:\projects\humanity\data\manifest.csv. Decided: "quality issue" folder = Poor; demo folder = unlabelled (do not use for calibration).

Data access: transcripts are being downloaded to D:\projects\humanity\data\raw\<BATCH>_<DATE>\transcript.vtt (VTTs download first, within a minute or two). If a local VTT is missing, read it through the Google Drive tool `mcp__claude_ai_Google_Drive__read_file_content` using the vtt_drive_id from the manifest. Do NOT download MP4s through the Drive tool (too large). MP4s will appear in data/raw later; you may optionally sample a few frames from them with the venv's ffmpeg (`.\.venv\Scripts\python.exe -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"`) into the scratchpad to check visual feedback items (background, face visible, camera on, lighting), but transcripts are the priority. Use only `.\.venv\Scripts\python.exe` for any script; put scripts in your scratchpad, not the repo.

Do the analysis described in your agent instructions across all 8 labelled recordings (two B435 recordings exist — distinguish by date). Key care points: exclude "Audio shared by" lines from tutor speech; treat ASR gibberish from Malayalam code-switching as noise; long gaps are game play.

Write: docs/findings.md, docs/rubric.md, docs/calibration.md (anonymised; source batch in an HTML comment for leave-one-out exclusion). Absolutely no student or tutor names in any file — TUTOR / S1..Sn only.

Final reply to me (keep under 300 words): top 5 discriminating signals with which labels they separate, top 3 misleading signals, top 3 risks, any proposed changes to the class-quality-rubric skill, and any recording where the human label looks inconsistent with the evidence.

## User

<command-message>class-quality-rubric</command-message>
<command-name>class-quality-rubric</command-name>
<skill-format>true</skill-format>

Base directory for this skill: D:\projects\humanity\.claude\skills\class-quality-rubric

# Class Quality Rubric (8x8 children's chess classes)

## Label scale
Ordinal: **Poor (0) < Average (1) < Good (2) < Excellent (3)**.
Training folders map: excellent→Excellent, good→Good, average→Average, weak→Poor,
quality issue→Poor (assumption — confirm with user). Demo folder is unlabelled.

## What the reviewers actually reward
Derived from `feedbacks.pdf`. The reviewers judge **teaching behaviour and on-screen professionalism**,
not chess correctness. Each dimension below lists its observable evidence and where to find it.

| # | Dimension | Positive evidence | Negative evidence | Modality |
|---|---|---|---|---|
| D1 | Opening & rapport | Warm greeting, small talk, students greeted by name, topic introduced before teaching, new joiners invited to self-introduce | Jumps straight into revision/content, no greeting round | Transcript (first ~5–8 min) |
| D2 | Individual engagement / inclusion | Tutor calls on students **by name**, most present students get a turn, questions directed individually | Only open questions to "everyone", a few students dominate, many never addressed | Transcript |
| D3 | Teaching delivery | Clear concept explanation, checks for understanding ("did you understand?"), uses topic videos/puzzles, corrects answers with reasons | Monologue, no checks, unexplained corrections | Transcript (+ "Audio shared by" = video use) |
| D4 | Closure & homework | Recap/summary, homework assigned, proper goodbye | Abrupt end, no homework | Transcript (last ~5–8 min) |
| D5 | Energy & warmth | Enthusiastic, praising, varied intonation, laughter, encouraging language | Flat/monotone, curt replies, low energy | Audio prosody + transcript sentiment |
| D6 | Visual professionalism | 8x8 branded virtual background, tutor face visible & well lit, camera on throughout | No background, face not visible, camera off, dark room | Video frames |
| D7 | Technical/AV quality | Clear audio, few "can you hear me?" moments | Repeated audio/visual problems, connectivity complaints | Audio + transcript cues |

Reviewers' language maps directly: "rapport building" → D1, "consider everyone / individually asking" → D2,
"given HWs" → D4, "energetic / pleasant interaction" → D5, "background / face / camera / light" → D6,
"quality issues" → D7.

## How dimensions combine (starting heuristic — refine with `dataset-analyst` findings)
- Excellent: strong on D1, D2, D4 and D5, no D6/D7 problems.
- Good: solid D1/D2, one notable gap (e.g. missing homework, could be warmer).
- Average: competent teaching but several gaps (low energy, no homework, lighting/background issues).
- Poor: missing rapport/intro **and** weak inclusion or energy, or serious D6/D7 issues (camera off, face not visible).
D6/D7 failures act as **caps** (cannot be Excellent with camera off), not just additive penalties.

## Misleading signals (do NOT rely on these)
- Raw word counts or tutor talk time: "Audio shared by …" lines are video playback, and long silent
  game-play periods are normal.
- ASR gibberish from Malayalam/English code-switching — not a sign of incoherent teaching.
- Chess terminology errors in the transcript (ASR mangles "zugzwang", square names).
- Class length, level (Beginner/Intermediate) or batch ID — not quality signals.
- Tutor or student names — never let identity leak into the judgement.
- Student count — depends on enrolment, not teaching.

## Explanation standard
Every observation must cite evidence: a timestamp range, a quoted (anonymised) phrase, a measured value,
or a frame time. Prefer "At 00:04:11 the tutor introduced the topic only after greeting 4 of 6 students by
name" over "good engagement". Pair each weakness with a concrete improvement, as the reviewers do.


## User

<command-message>recording-ingestion</command-message>
<command-name>recording-ingestion</command-name>
<skill-format>true</skill-format>

Base directory for this skill: D:\projects\humanity\.claude\skills\recording-ingestion

# Recording Ingestion & Signal Extraction

## Inputs the app must accept
- MP4 upload (sample files are 54–340 MB; set Streamlit `server.maxUploadSize` accordingly), **or**
- a link (Google Drive share link or direct URL) → download to a temp dir,
- an **optional** Zoom VTT transcript. Unseen test input may arrive without one → ASR fallback is required.

Local dev data: download from Drive using IDs in `data/manifest.csv` into `data/raw/<batch>/`.
Never write data outside `data/` (git-ignored).

## Pipeline (each stage cached to `data/cache/<sha256-of-file>/`)
1. **Probe** with ffprobe: duration, resolution, audio stream present.
2. **Audio**: `ffmpeg -i in.mp4 -ac 1 -ar 16000 audio.wav`.
3. **Transcript**: parse VTT if supplied; else ASR with `faster-whisper` (CPU, `small` or `base`, int8,
   `language=None` for auto-detect, VAD on). Budget: ASR on a 60-min class must finish in a few minutes on
   CPU — prefer the smaller model and document the trade-off.
4. **Frames**: sample 1 frame every ~60 s plus extra frames in the first and last 5 min; downscale to
   ≤768 px wide JPEG. ~40–60 frames total; send a subset to Claude vision.
5. **Signals** → `ClassEvidence` JSON (below).

## Zoom VTT quirks (verified on the sample data)
- Cue text format: `Speaker Name: utterance`. Some names are mangled (`__NAME__X__`), some are device names ("HP").
- `Audio shared by <Tutor>: …` = **shared video playback**. Count as "video used" evidence; exclude from
  tutor-speech metrics.
- **Tutor identification**: the speaker with the most non-shared speech time, who also opens and closes
  the class. Everyone else is a student/participant.
- Code-switched Malayalam is transcribed as English-looking gibberish; flag low-coherence lines rather than
  feeding them in as meaningful quotes.
- Large timestamp gaps (>5 min) = game play / independent practice; record as segments, not dead air.
- ASR transcripts (no VTT) have no speaker labels: use simple heuristics (dominant voice ≈ tutor) or
  diarisation only if cheap; mark the evidence as lower-confidence.

## Signals to compute (map to rubric dimensions D1–D7)
Transcript (deterministic, cheap):
- opening window (first 8 min of speech) and closing window (last 8 min) as text excerpts
- distinct participants who spoke; participants addressed by name by tutor; per-student turn counts
- tutor question count/rate; individually-addressed questions (name + "?")
- homework keywords (homework, HW, assignment, practice at home, puzzles for next class) with timestamps
- greeting/self-introduction cues; recap/goodbye cues
- video-share segments; long-gap segments
- "can you hear me", "you're on mute", "network", "not visible" style AV-trouble cues with timestamps
Audio (librosa / numpy):
- tutor loudness (RMS) and pitch variability (F0 std over voiced frames) as energy proxies — compare
  against the labelled set's distribution, not absolute thresholds
- silence ratio excluding game-play gaps
Visual (Claude vision on sampled frames, structured output):
- per frame: tutor camera on?, face visible?, branded/virtual background?, lighting adequate?, screen-share active?

## ClassEvidence contract (signal-engineer → assessment-engineer)
```json
{
  "recording_id": "sha256 prefix",
  "duration_s": 0,
  "transcript_source": "vtt | asr",
  "language_notes": "e.g. english with malayalam code-switching",
  "participants": {"tutor": "TUTOR", "students": ["S1", "S2"]},
  "opening_excerpt": "anonymised text with [mm:ss] markers",
  "closing_excerpt": "…",
  "metrics": {"tutor_questions": 0, "named_questions": 0, "students_addressed": 0,
              "students_spoke": 0, "homework_mentions": [{"t": "mm:ss", "text": "…"}],
              "video_share_segments": [], "game_play_gaps": [], "av_issue_cues": [],
              "pitch_std_hz": 0.0, "rms_db_mean": 0.0},
  "visual": {"frames_sampled": 0, "camera_on_ratio": 0.0, "face_visible_ratio": 0.0,
             "branded_background_ratio": 0.0, "lighting_ok_ratio": 0.0, "notes": []},
  "key_moments": [{"t": "mm:ss", "dimension": "D2", "text": "…"}],
  "warnings": ["e.g. no VTT supplied, ASR used"]
}
```
Names are replaced with stable pseudonyms (TUTOR, S1, S2…) **before** the evidence leaves this stage.


## User

<command-message>data-privacy</command-message>
<command-name>data-privacy</command-name>
<skill-format>true</skill-format>

Base directory for this skill: D:\projects\humanity\.claude\skills\data-privacy

# Data Privacy & Confidentiality

The recordings show **children**, are confidential, and must not be published or redistributed. The
organiser only allows processing with services they have permitted.

## Never
- Commit MP4/VTT/WAV/frames/transcripts or derived excerpts. All of it lives in `data/`, which is
  git-ignored.
- Bundle sample recordings into the deployed app, or show sample transcripts in the UI.
- Put student or tutor names into docs, eval reports, prompts, logs or the write-up. Use batch IDs,
  `TUTOR`, and `S1…Sn` instead.
- Hard-code API keys. Use the `ANTHROPIC_API_KEY` env var or `st.secrets`. Keep `.env` and
  `.streamlit/secrets.toml` git-ignored.
- Send recording data to any service outside the approved list below.

## Approved data flow (user decision, 2026-11-28)
| Data | Destination |
|---|---|
| Full MP4 / audio | Local only (hosting machine). ASR with faster-whisper |
| Transcript text | Claude API, after names are replaced with TUTOR/S1…Sn |
| Sampled video frames (≤ ~60, downscaled) | Claude API. Frames are **not** anonymised, so send only as many as the visual checks need |
| Uploaded test recording | Streamlit Community Cloud, temporarily during processing, then deleted |
No other third-party service (hosted ASR, other LLMs, analytics) receives recording data. The README
and `docs/submission.md` must describe this flow and the reasoning, since the organiser's permitted
list was not available.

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
3. Grep for `sk-ant-` and `ANTHROPIC_API_KEY=`. Expect 0 hits outside docs that describe the variable.
4. The README tells users to supply their own key and recording.
5. The deployed app's file listing has no media.


## Claude

*[Tool: Read]*

## Claude

*[Tool: Read]*

## Claude

*[Tool: Read]*

## Claude

*[Tool: Glob]*

## Claude

*[Tool: Read]*

## Claude

*[Write: C:\Users\<user>\AppData\Local\Temp\claude\4635d22f7e722904\5c8b43fc-5b81-44c7-82f8-b935d8142e7f\scratchpad\analyse.py]*

## Claude

*[Shell: Run transcript analysis script]*

## Claude

*[Shell: Print homework, AV cues, gaps per recording]*

## Claude

*[Write: C:\Users\<user>\AppData\Local\Temp\claude\4635d22f7e722904\5c8b43fc-5b81-44c7-82f8-b935d8142e7f\scratchpad\win.py]*

## Claude

*[Shell: Print opening/closing windows for Excellent recordings]*

## Claude

*[Tool: Read]*

## Claude

*[Shell: Print opening/closing windows for Good recordings]*

## Claude

*[Shell: Print windows for B435 good pre-gap and Average recordings]*

## Claude

*[Shell: Print windows for B435 good pre-gap and Poor recordings]*

## Claude

*[Shell: Print windows for quality-issue recordings]*

## Claude

*[Shell: Print B441 late window and B482 new-joiner window]*

## Claude

*[Tool: Glob]*

## Claude

*[Tool: Grep]*

## Claude

*[Tool: mcp__claude_ai_Google_Drive__search_files]*

## Claude

*[Tool: mcp__claude_ai_Google_Drive__get_file_metadata]*

## Claude

*[Tool: mcp__claude_ai_Google_Drive__search_files]*

## Claude

*[Tool: mcp__claude_ai_Google_Drive__search_files]*

## Claude

*[Tool: Grep]*

## Claude

*[Shell: Print B491 mid-class window]*

## Claude

*[Write: C:\Users\<user>\AppData\Local\Temp\claude\4635d22f7e722904\5c8b43fc-5b81-44c7-82f8-b935d8142e7f\scratchpad\m2.py]*

## Claude

*[Shell: Compute extended discriminating metrics]*

## Claude

*[Shell: Inspect B558 and B435 good middle sections]*

## Claude

*[Shell: Check which MP4s are downloaded and cache state]*

## Claude

*[Shell: Extract contact-sheet frames every 6 min per recording]*

## Claude

*[Shell: Extract contact-sheet frames every 6 min per recording]*

## Claude

*[Tool: Read]*

## Claude

*[Tool: Read]*

## Claude

*[Tool: Read]*

## Claude

*[Tool: Read]*

## Claude

*[Tool: Read]*

## Claude

*[Tool: Read]*

## Claude

*[Tool: Read]*

## Claude

*[Tool: Read]*

## Claude

*[Tool: Read]*

## Claude

*[Tool: Read]*

## Claude

Analysis complete. Writing the three deliverables now.

## Claude

*[Write: D:\projects\humanity\docs\findings.md]*

## Claude

*[Write: D:\projects\humanity\docs\calibration.md]*

## Claude

*[Write: D:\projects\humanity\docs\rubric.md]*

## Claude

*[Shell: Check written docs for leaked speaker-name tokens]*

## Claude

*[Tool: SubagentHandback]*
