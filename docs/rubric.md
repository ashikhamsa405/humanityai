# Refined rubric: 8x8 class quality (evidence-backed, v1)

Builds on the `class-quality-rubric` skill. The thresholds come from 10 labelled recordings (n=1–4 per label), so
treat them as **suggestive** and feed them to the model as guidance, not as hard rules. Metrics refer to the
`ClassEvidence` fields; new fields that are needed are marked **[new]**.

## Dimension indicators

| Dim | Strong (→ Excellent) | Adequate (→ Good/Average) | Weak (→ Poor) | Measure |
|---|---|---|---|---|
| D1 Opening & rapport | ≥5 personal/rapport questions in the first 10 min (day, hobbies, school, age), or ≥3 min of off-topic conversation; new joiners introduced to the group | Greeting plus a link to the last class (recap or homework check) plus an explicit topic introduction; individual "how are you" | Content starts with no greeting round, silence while waiting, or the opening is consumed by AV/name confusion; a new joiner only gets name/age | `personal_q_open10` **[new]**, `new_joiner_cue` **[new]** + whether a group intro follows, opening excerpt |
| D2 Inclusion | Every present student gets named turns **and** the turns are conversational (follow-up "why?", "then?") | Named turns for most students; coverage check ("did I ask everyone?") | Few students addressed, or only mechanical round-robin | Students addressed / students present; **do not reward raw named-question counts** |
| D3 Delivery | Students explain concepts; corrections come with reasons; videos are paused and discussed | Clear explanation, some checks | Bare "Next." / "Okay" acknowledgements; a video replaces teaching | Share of tutor acknowledgements that are ≤3 words **[new]**; reasons given ("because") |
| D4 Closure & homework | Recap + homework + next-class preview + group goodbye (≥3 of 4) | 2 of 4, incl. a tutor-led group goodbye | 0–1 of 4: the class ends on a video, a 1:1 chat, the tutor leaving mid-tournament, or no ending | `closing_elements` **[new]**: recap, homework, preview, goodbye. Homework is searched across the **whole** class, not only the last 8 min |
| D5 Energy & warmth | Warm praise in context; students volunteer personal talk; student words ≥30/min | Neutral tone | Flat, curt or dismissive replies; students ask the tutor to speak louder | Audio pitch/RMS variability (to validate); `student_wpm` **[new]**; dismissive-phrase cues |
| D6 Visual | Branded background, face visible and well lit throughout | n/a | Any of: non-branded background, logo tile instead of a face (camera off), dim face, segmentation artefacts | Vision on the **cropped tutor thumbnail** during screen share |
| D7 AV | ≤1 tutor-side AV cue after minute 5 | 2–3 | ≥4 tutor "can you hear me / can you see" cues after minute 5 | `av_issue_cues` filtered to tutor speaker, t > 5 min, excluding camera/unmute requests to students |

## Combination rules (v1)

1. **Excellent** needs a strong D1 (personal rapport) **and** at least an adequate D2 and D4, with no D6/D7
   failure. Both Excellent examples are the only recordings with ≥5 personal questions in the opening.
2. **Good** needs an adequate D1 (greeting plus a link to the last class plus a topic introduction), D2 inclusion,
   and no D6/D7 failure. One clear gap is allowed (no homework, or transactional tone).
3. **Average**: competent teaching and a tutor-led closing, but no rapport talk **or** a single D6 issue
   (lighting, background artefacts) **or** a warmth deficit.
4. **Poor** if either condition holds:
   - (a) weak D1 **and** weak D4 (no homework and no group closure), or
   - (b) a D7 failure (≥4 tutor AV cues after min 5) or a serious D6 failure (face never visible, no branding,
     camera off for a large part of the class) combined with weak D1 or D4.
5. **Caps:** a D6 or D7 failure caps the label at Average. When both are present, or either is combined with weak
   D4, the cap is Poor. Strong D2 does not lift a capped class.
6. **Never** move the label up for: named-question count, comprehension-check count, praise-word count, video use,
   class length, student count or tutor talk share. All of these are flat or inverted across labels in the
   dataset.

## Proposed changes to the `class-quality-rubric` skill (for orchestrator approval)

- D2: replace "tutor calls on students by name" as positive evidence with "named turns **that are
  conversational**, plus coverage". Add to the misleading list: "named-question and comprehension-check counts
  (higher in Poor than Excellent in this dataset)".
- D1: separate an **Excellent-level opening** (personal rapport, new-joiner group introduction) from a
  **Good-level opening** (recap of the last class, homework check, topic introduction).
- D4: closure is the main **Poor vs Average** separator. List the Poor endings: class ends on a video, a 1:1 chat,
  the tutor leaves during the tournament, or there is no ending.
- D7: add the threshold (≥4 tutor cues after minute 5) and exclude start-of-class checks and camera/unmute
  requests to students.
- D6: during screen share, the tutor appears only as a thumbnail. An 8x8 logo tile means camera off or face not
  visible, not "background on". Add "virtual-background segmentation artefacts" as a negative.
- `recording-ingestion` skill: add the VTT quirk that **video audio played through the tutor's microphone is
  labelled as TUTOR** (runs of ≥45-word fluent cues). Exclude these runs from tutor-speech metrics.
