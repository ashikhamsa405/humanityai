# Dataset Findings

Source: transcript and frame analysis of the 10 labelled recordings by the dataset-analyst agent,
2026-11-28. Recordings are referred to by batch ID only. The two "quality issue" (QI) recordings are
treated as Poor.

**Every pattern here is suggestive, not proven.** There are only 2–4 recordings per label.

## Per-recording metrics

| Batch | Label | Personal Qs, first 10 min | Student words/min | Named students | Understanding checks | Praise words | Tutor AV cues after 5 min | Homework | Closing elements (0–4) | Video (min) | Longest tutor silence (min) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| B491 | Excellent | 5 | 33.5 | 7/8 | 7 | 60 | 0 | not in VTT | 2 | 0 | 1.8 |
| B472 | Excellent | 13 | 32.4 | 5/5 | 4 | 9 | 0 | yes (45:31, 47:02) | 3 | 13.5 | 3.8 |
| B552 | Good | 0 | 32.3 | ≥2/4 (device labels) | 0 | 54 | 1 | yes (44:26) | 4 | 0 | 2.2 |
| B435 (07-25) | Good | 3 | 3.6 | 5/6 | 3 | 0 | 1 | no | 1 | 9.8 | 11.5 (games) |
| B516 | Average | 0 | 14.4 | 5/5 | 1 | 4 | 1 | yes (14:47) | 2 | 0 | 1.4 |
| B435 (08-28) | Average | 0 | 2.9 | 3/3 | 10 | 6 | 1 | no | 3 | 11.1 | 2.1 |
| B558 | Poor | 3 | 19.6 (inflated) | 2/3 | 9 | 32 | 0 | no | 0–1 | ~10 (via mic) | 1.1 |
| B482 | Poor | 0 | 9.6 | 5/5 | 1 | 0 | 0 | no | 1 | 0 | 14.2 (games) |
| B392 | Poor (QI) | 0 | 16.6 | 5/5 | 14 | 18 | 4 | no | 1 | 0 | 1.9 |
| B441 | Poor (QI) | 0 | 9.9 | 9/9 | 11 | 16 | 5 | no | 0 | 12.7 | 5.8 |

## Discriminating signals
1. **Personal rapport in the opening.** Personal questions in the first 10 minutes: 5 and 13 in the
   Excellent classes, ≤3 everywhere else. New joiners introduced to the group only in Excellent.
   Separates **Excellent** from the rest.
2. **Closing and homework.** Homework in 0 of 4 Poor classes. A tutor-led wrap-up or group goodbye in
   all 6 Average-or-better classes. Separates **Poor** from **Average and above**.
3. **AV trouble.** Tutor "can you hear me?"-type cues after minute 5: ≥4 in both QI recordings, ≤1
   elsewhere. Isolates the quality-issue Poor classes.
4. **Visual problems.** Unbranded background, no face, camera off, dim lighting or background
   artefacts: 3 of 4 Poor, 2 of 2 Average, 0 of 4 Good/Excellent.
5. **Student talk.** About 32 student words/min for Excellent and B552 (Good), ≤20 for Average and
   Poor. B435 (07-25, Good) breaks this pattern at 3.6.

## Misleading signals
- Named-question counts and "clear? / any doubts?" checks. These are *higher* in Poor than Excellent.
- Praise-word counts, video use and game-play gaps. None of them separate the labels.

## Key moments
- B491: new joiner introduced to the group 2:36–3:13; tutor says they give everyone at least 3 chances (51:22).
- B472: personal chat 0:56–8:52; homework 47:02.
- B552: recap, preview, homework and goodbye 43:15–45:47.
- B435 (07-25): tutor checks "did I ask everyone?" 24:41; games 32:53–44:20.
- B516: a dismissive remark 15:27; background segmentation artefacts in frames.
- B435 (08-28): face dim; recap 36:33.
- B558: curt "Next." / "Okay, great." 28:27–33:23; video played through the tutor's mic 34:21–44:14; no goodbye.
- B482: silent wait 4:19–6:51; new joiner asked only name and age 11:58; abrupt exit 58:51; 8x8 logo tile (camera off) in ~3 of 10 frames.
- B392: "can you hear me?" ×4 11:27–14:07; unbranded space background; one-to-one chat in a regional language 54:28–60:26.
- B441: AV problems and name confusion 0:57–6:57; no face in any frame; tournament with no closing.

## Reviewer comments not verifiable from the transcript
- Background, face, camera and lighting: all confirmed on frames.
- Energy: needs audio features.
- B491's videos and homework: not found in the transcript. The recording may be truncated.

## Risks
1. A tiny sample makes overfitting easy.
2. Energy and visuals drive the Poor labels but aren't in the transcript. During screen share the
   tutor is only a thumbnail, so visual checks need a crop. Without a VTT, speaker-based metrics weaken.
3. Speaker labels are often device names, so name matching is unreliable. In B558, video audio
   through the tutor's mic is labelled as tutor speech.

## Possible label inconsistencies
- On the transcript alone, B392 (QI) and B558 read closer to Average. Their Poor labels rest on
  AV, visual and energy issues.
- B491's reviewer notes mention videos and homework that are absent from its transcript.

## Open questions
- Is the B491 recording truncated?
- Should QI recordings be their own category rather than Poor?
- Do the audio prosody features separate energy?
- Did B558 have a new joiner? No cue was found.
