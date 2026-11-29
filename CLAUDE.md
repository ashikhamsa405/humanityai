# Class Quality Assessor — Humaniti AI Build Challenge

## Mission
Build a simple, hosted AI app that accepts an 8x8 online **chess class** recording (upload or link),
classifies it as **Poor / Average / Good / Excellent**, and explains the verdict with **specific,
timestamped observations** — not generic statements. It will be tested on an unseen recording.

Time budget: ~4–5 hours total. Favour a working, honest, well-reasoned pipeline over breadth.

## Evaluation weights (optimise in this order)
1. Quality & usefulness of the assessment — 35%
2. Problem-solving & effective use of AI — 30%
3. Working app & code quality — 25%
4. Clarity of approach — 10%

## Deliverables
1. Hosted app link (Streamlit preferred). 2. GitHub repo + short README (no secrets).
3. AI interaction history (redacted). 4. ≤300-word explanation: approach, what worked/failed, limitations.
See the `submission-packaging` skill.

## Hard rules (non-negotiable)
- **Recordings, transcripts and frames are confidential and involve children.** Never commit them,
  never put them in a public app/repo, never paste student names into docs. See `data-privacy` skill.
- No secrets in the repo. API keys come from env vars / `st.secrets`.
- Never tune the system on batch IDs or tutor names — it must generalise to an unseen recording.

## Repository layout (target for Phase 2)
```
app/                 Streamlit entry point (app/streamlit_app.py)
classq/              Python package
  ingest/            download, VTT parsing, ASR fallback, audio + frame extraction
  signals/           transcript / audio / visual feature extractors
  assess/            rubric, prompts, Claude client, scoring + explanation
  eval/              leave-one-out evaluation harness
docs/                assignment brief, rubric, findings, submission write-up
data/                LOCAL ONLY, git-ignored (recordings, transcripts, manifests, caches)
ai-logs/             redacted AI interaction history for submission
```
Language: Python 3.12. LLM calls via **Groq's free tier** using the official `groq` Python SDK only
(see the `llm-assessment` skill). No paid APIs.

## Local environment (Windows, Smart App Control ENFORCED)
- Always use `.\.venv\Scripts\python.exe` (built from the signed python.org 3.12). Do **not** use the
  system `python` (3.15: no onnxruntime wheels) or uv-managed interpreters (unsigned DLLs are blocked).
- Install deps with `python -m uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt`.
- No system ffmpeg: use `imageio_ffmpeg.get_ffmpeg_exe()` for the binary and PyAV (`av`) for probing/decoding.
  On Streamlit Cloud, add `ffmpeg` to `packages.txt` too.
- Shell is PowerShell 5.1. Git installed via winget (may need a new shell for PATH).
- Dataset is downloaded to `data/raw/<BATCH>_<DATE>/{recording.mp4,transcript.vtt}` (demos: `data/raw/DEMO-EN/`, `DEMO-ML/`).
- `GROQ_API_KEY` is stored as a **User** environment variable. Shells started before it was set don't
  see it, so load it at the start of a PowerShell command:
  `$env:GROQ_API_KEY = [Environment]::GetEnvironmentVariable('GROQ_API_KEY','User')`.
  Never print it, write it to a file in the repo, or put it in logs. Code must fail with a clear message
  if the key is missing.
- Groq text models verified available on 2026-11-28: `openai/gpt-oss-120b` (primary, 131k context),
  `qwen/qwen3.8-27b` and `openai/gpt-oss-20b` (fallbacks). Check the free-tier rate limits in the console.

## Agent team & workflow
The **main session is the orchestrator / tech lead**: it plans, delegates to subagents, integrates
results, and keeps the user in the loop. Subagents cannot spawn subagents — the main session routes
every hand-off.

| Agent | Owns | Hands off to |
|---|---|---|
| `dataset-analyst` | Dataset study, evidence-backed rubric, signal hypotheses (`docs/findings.md`, `docs/rubric.md`) | signal-engineer, assessment-engineer |
| `signal-engineer` | `classq/ingest`, `classq/signals` → a `ClassEvidence` JSON per recording | assessment-engineer |
| `assessment-engineer` | `classq/assess` — prompts, structured output, verdict + explanation | app-engineer, evaluator |
| `app-engineer` | `app/`, deployment, README, config | evaluator |
| `evaluator` | Read-only QA: LOO accuracy, explanation specificity, privacy/secrets audit | orchestrator |

Recommended Phase 2 sequence:
1. `dataset-analyst` → rubric + findings (parallel with step 2 scaffolding).
2. `signal-engineer` → ingestion + signals, cached per recording under `data/cache/`.
3. `assessment-engineer` → scoring prompt; iterate with `evaluator` on the 8 labelled recordings.
4. `app-engineer` → Streamlit UI + deploy; `evaluator` runs an end-to-end smoke test on a demo recording.
5. Orchestrator → `submission-packaging` (write-up, AI logs, final checks).

## Contracts between agents
- `ClassEvidence` (signal-engineer → assessment-engineer): defined in the `recording-ingestion` skill.
- `Assessment` (assessment-engineer → app/evaluator): defined in the `llm-assessment` skill.
Change a contract only via the orchestrator, and update the skill that defines it.

## Decisions
- **External services (decided by user, 2026-11-28, revised same day):** free AI only, no Claude API.
  The organiser cannot be asked, so we use:
  - speech-to-text: use the uploaded Zoom VTT when one is supplied. Otherwise use **Groq Whisper**
    (`whisper-large-v3-turbo`, free tier). The user approved sending class audio to Groq for this case
    only, on 2026-11-29. Local faster-whisper is the fallback if Groq fails or hits its rate limit.
  - **local** visual checks on sampled frames (OpenCV face detection, brightness, camera-on); frames never leave the server
  - **Groq free tier** for the rating and explanation, receiving only pseudonymised text and metrics
  - **Streamlit Community Cloud** for hosting.

  No other external service receives recording data. Gemini's free tier was rejected because its terms
  allow Google to use submitted content. State this data flow plainly in the README and the write-up.

## Open questions
- Whether "quality issue" recordings map to **Poor** (current assumption).
- Fallback hosting (Hugging Face Space) if Streamlit Cloud size/time limits block large uploads.
