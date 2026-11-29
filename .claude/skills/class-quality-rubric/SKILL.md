---
name: class-quality-rubric
description: Domain knowledge for judging 8x8 online children's chess class quality — the label scale, rubric dimensions derived from the organiser's reviewer feedback, observable signals per dimension, and misleading signals to avoid. Use when designing features, writing assessment prompts, interpreting results, or explaining a verdict.
---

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
