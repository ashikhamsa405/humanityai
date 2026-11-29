---
name: submission-packaging
description: Checklist and templates for the final Humaniti AI submission — hosted link verification, README contents, the ≤300-word approach explanation, and exporting/redacting the AI interaction history from Claude Code. Use at the end of Phase 2 or whenever preparing deliverables.
---

# Submission Packaging

## 1. Hosted app
- Deploy to Streamlit Community Cloud (or a Hugging Face Space). Set the API key in the platform's
  secrets.
- Check it from a logged-out browser: upload a demo recording and confirm you get a full Assessment.
- Raise the upload limit for 50–350 MB files, or accept a Drive/URL link as well. Say clearly in the UI
  that processing takes several minutes.

## 2. GitHub repo + README
The README covers:
- what it does
- the architecture diagram, in ASCII or Mermaid
- how to run locally (`pip install -r requirements.txt`, set `GROQ_API_KEY` (free at console.groq.com), `streamlit run app/streamlit_app.py`)
- the required system dependency (ffmpeg)
- how to run the eval
- a data-handling statement (no recordings in the repo).

Run the `data-privacy` checklist before every push.

## 3. AI interaction history
- Claude Code session transcripts are stored as JSONL under
  `~/.claude/projects/D--projects-humanity/`. Copy the relevant ones to `ai-logs/raw/`, which is
  git-ignored.
- Export a redacted Markdown version to `ai-logs/redacted/`:
  - Replace student names, tutor names, emails and keys with placeholders.
  - Remove transcript excerpts.
  - Keep prompts, decisions, debugging turns and agent delegations.
- Include `.claude/agents` and `.claude/skills`. They show the agentic approach, which is part of the
  30% "effective use of AI" criterion.

## 4. Explanation (≤300 words): `docs/submission.md`
Template (count the words before you finish):
- **Approach and why** (~120 words): the multimodal evidence (transcript, audio prosody, frames), a
  rubric derived from the reviewer feedback, and Claude scoring each dimension before the overall label.
- **What worked / failed** (~100 words): cite the LOO metrics, and say which signals helped and which
  misled (for example shared-video audio or ASR gibberish).
- **Data handling** (1–2 sentences, inside the word budget): visual checks run locally; audio goes to
  Groq Whisper only when no transcript is supplied; only pseudonymised text and metrics go to the
  free open model on Groq; no recordings are stored or published.
- **Limitations** (~80 words): only 8 labelled examples, ASR quality on Malayalam, speaker attribution
  without a VTT, free-tier rate limits and open-model reliability, latency on long recordings, and rubric assumptions such as "quality
  issue" = Poor.

## Final gate
All four deliverables are present, links open without login, there are no secrets and no data, and
the word count is ≤300.
