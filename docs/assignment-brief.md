# Assignment Brief (source of truth: Drive folder "class recordings")

Source files: `Humaniti_AI_24_Hour_Build_Challenge(1).pdf`, `feedbacks.pdf`, six recording folders.
Tutor and student names are intentionally omitted here (confidential data; see `data-privacy` skill).

## The task
8x8 runs online chess classes for children. Build an AI app that:
- accepts a new class recording (upload or link),
- classifies quality as **Poor, Average, Good, Excellent**,
- explains the assessment with specific, useful observations.
Tested on an unseen recording. Need not be perfect, but must genuinely process the input.

## Dataset
Each recording is a Zoom MP4 plus a Zoom VTT transcript (speaker-labelled, timestamped).

| Drive folder | Batch (level, date) | Label used | Human feedback (paraphrased) |
|---|---|---|---|
| excellent | B491 Beginner 2026-06-29 | Excellent | Strong one-to-one interaction, background on, questions students individually, plays topic videos, shares homework |
| excellent | B472 Intermediate 2026-08-24 | Excellent | Good rapport, includes everyone, individual questions, homework given |
| good | B552 Beginner 2026-09-02 | Good | Good intro, fixed 8x8 background, homework given; needs more pleasant interaction |
| good | B435 Intermediate 2026-07-25 | Good | Good intro, includes everyone, individual questions; should give homework |
| average | B516 Beginner 2026-09-03 | Average | Background on, individual attention at start and in puzzles, homework given; clarity issues with background |
| average | B435 Intermediate 2026-08-28 | Average | Background on, individual questions; needs more energy and warmth, no homework, poor lighting |
| weak | B558 Beginner 2026-09-05 | Poor | Background on; weak intro and conclusion, no self-intro time for new joiners, low energy |
| weak | B482 Intermediate 2026-09-02 | Poor | Jumped into revision without rapport, no self-intro for new joiners, camera off at times |
| quality issue | B392 Beginner 2026-09-02 | Poor (assumed) | Interaction present but no background, not a happy interaction, repeated quality complaints |
| quality issue | B441 Beginner 2026-08-26 | Poor (assumed) | Background on but face not visible, no rapport building, needs happier communication |
| demo | Demo English, Demo Malayalam | Unlabelled | Demo classes — use as unseen smoke tests |

File sizes: 54–340 MB per MP4. Drive file IDs live in `data/manifest.csv` (git-ignored).

## Observations from a sample transcript
- Speaker lines prefixed `Audio shared by <tutor>:` are **shared video playback**, not tutor speech.
- Malayalam/English code-switching produces ASR gibberish; treat low-coherence lines as noise.
- Long gaps (10+ min) occur during student game play; this is normal, not dead air.
- Students are addressed by name; individual calling is directly observable in the text.

## Deliverables and evaluation
Hosted app link · GitHub repo + README · AI interaction history · ≤300-word explanation.
Weights: assessment quality 35% · problem-solving & AI use 30% · app & code 25% · clarity 10%.

## Ground rules
Individual work, AI assistance encouraged. Keep recordings confidential; do not publish them or expose
them through public apps/repos; process only with organiser-permitted services.
