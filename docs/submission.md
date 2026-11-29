# Approach (≤300 words)

**Approach.** Studying the labelled recordings against the reviewers' feedback showed they judge how a
class is run, not the chess, so I built a seven-dimension rubric: rapport, inclusion, delivery, closing and homework, warmth, on-screen presentation, and
audio/video quality. The pipeline extracts evidence: the Zoom transcript (or Groq Whisper when none
is supplied), voice prosody, and local OpenCV checks on sampled frames. Code computes the hard facts:
closing and homework, personal questions in the first ten minutes, "can you hear me?" cues, camera
and lighting ratios, and student talk rate. An open-weight model (gpt-oss-120b on Groq's free tier)
scores the qualitative dimensions and writes timestamped observations. Code then derives the label
from the scores, applies caps, and drops unverifiable quotes.

**What worked.** Closing and homework separated Poor classes, early personal rapport separated
Excellent ones, and audio-trouble cues flagged quality-issue classes. In fresh leave-one-out runs
13/20 labels were exact, 17/20 were within one level, and the mean absolute error was 0.50. Every
observation cites a timestamp or metric, and no fabricated quote reached the output.

**What failed.** Counting named questions and praise words was misleading. Letting the model choose
the label made results unstable, so the label is now computed in code. The final rules replay at
19/20 within one level, but their thresholds were tuned on the same ten recordings. During testing a
pseudonymisation gap sent one child's first name to Groq. An audit caught it and I fixed it.

**Limitations.** Ten labelled examples means generalisation is unproven, and Good is rarely
predicted. The visual checks miss logo tiles and backgrounds. Free-tier limits can trigger a weaker
fallback model. The no-transcript path is untested on real audio.

**Data handling.** Video frames never leave the server. Audio goes to Groq only without a transcript.
Only pseudonymised text and metrics reach the LLM.
