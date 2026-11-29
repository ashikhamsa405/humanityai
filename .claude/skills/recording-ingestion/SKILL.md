---
name: recording-ingestion
description: How to ingest an 8x8 Zoom class recording (MP4 upload or link, optional VTT) and turn it into a ClassEvidence JSON — VTT parsing quirks, tutor identification, ASR fallback, audio prosody features, frame sampling for visual checks, caching. Use when building or debugging anything under classq/ingest or classq/signals.
---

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
3. **Transcript**: parse the VTT if one is supplied. Otherwise:
   - **Primary:** Groq Whisper `whisper-large-v3-turbo` through the `groq` SDK
     (`client.audio.transcriptions.create`, `response_format="verbose_json"` for segment timestamps).
     Compress the audio to mono Opus/FLAC so it stays under Groq's upload size limit, and split it into
     chunks with timestamp offsets if it's still too large. Respect the audio rate limits (honour
     `retry-after`).
   - **Fallback:** local `faster-whisper` (CPU, int8, VAD, configurable model/threads/timeout via env),
     for when Groq fails or rate-limits.
   - Record the backend used in `transcript_source` (`vtt | groq_whisper | local_asr`) and in `warnings`.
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
Visual (computed **locally**, frames never leave the server):
- face visible: OpenCV face detector (YuNet `cv2.FaceDetectorYN` if available, otherwise a Haar cascade).
  Zoom gallery or speaker view means the tutor tile has to be located, so use the largest or most
  persistent face.
- camera on: the tutor tile isn't a static black or avatar placeholder (low variance across frames).
- lighting: mean luminance and contrast of the face region.
- screen share: a large, mostly static, high-edge-density region (for example a chessboard) dominating
  the frame.
- background consistency: low colour variance in the area around the face across frames, as a proxy
  for a virtual or branded background. Mark this as low-confidence.
Report these as ratios over the sampled frames, plus timestamps when the camera was off or no face was
found.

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
