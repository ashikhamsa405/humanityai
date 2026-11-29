"""Configuration for the Groq-based assessment step.

Verified 2026-11-28 against the live Groq API with this project's free-tier key
(`client.models.list()` plus a 1-token probe per model, reading the
`x-ratelimit-*` response headers):

| model                 | context | max completion | json_schema strict | RPD (hdr) | TPM (hdr) |
|-----------------------|---------|----------------|--------------------|-----------|-----------|
| openai/gpt-oss-120b   | 131072  | 65536          | yes                | 1000      | 8000      |
| qwen/qwen3.8-27b      | 131072  | 16384          | yes                | 1000      | 8000      |
| openai/gpt-oss-20b    | 131072  | 65536          | yes                | 1000      | 8000      |
| llama-3.3-70b-versatile | not available to this key (404 model_not_found)                         |

Header meanings on Groq: `x-ratelimit-limit-requests` = requests per day,
`x-ratelimit-limit-tokens` = tokens per minute. Groq's docs also list ~30 RPM and a
tokens/day cap (~200k TPD for gpt-oss-120b on the free tier at the time of
writing); the TPD value is not exposed in headers, so we budget conservatively.

Design consequences:
- One verdict request must fit inside 8k TPM *including* max_completion_tokens
  (Groq rejects requests whose input + max output exceed the TPM budget), so the
  prompt targets <= 5k input tokens and output is capped at MAX_COMPLETION_TOKENS.
- gpt-oss models are reasoning models: use reasoning_effort="low" and hide the
  reasoning text so it does not eat the output budget.
- An 8-recording x 3-run LOO sweep is ~24 calls x ~7k tokens ~= 170k tokens, which
  fits one day's quota; results are cached so reruns cost nothing.
"""

from __future__ import annotations

from classq import DEFAULT_DATA_DIR, PROJECT_ROOT

# Bump whenever prompt text, facts, verification or caps change: it is part of the cache key.
PROMPT_VERSION = "v1.5"

PRIMARY_MODEL = "openai/gpt-oss-120b"
# Fallback order on 429 / outage: smaller models with the same structured-output support.
FALLBACK_MODELS: tuple[str, ...] = ("qwen/qwen3.8-27b", "openai/gpt-oss-20b")
MODEL_CHAIN: tuple[str, ...] = (PRIMARY_MODEL, *FALLBACK_MODELS)

# Per-model extra request parameters (all verified accepted on 2026-11-28).
MODEL_PARAMS: dict[str, dict] = {
    "openai/gpt-oss-120b": {"reasoning_effort": "low", "include_reasoning": False},
    "openai/gpt-oss-20b": {"reasoning_effort": "low", "include_reasoning": False},
    "qwen/qwen3.8-27b": {"reasoning_effort": "none"},
}

TEMPERATURE = 0.2
MAX_COMPLETION_TOKENS = 3000

# Free-tier limits observed 2026-11-28 (see table above).
TPM_LIMIT = 8000
RPD_LIMIT = 1000
TARGET_INPUT_TOKENS = 5000  # hard ceiling 6000 per the llm-assessment skill
MAX_INPUT_TOKENS = 6000

# Retry / backoff.
MAX_RETRIES_PER_MODEL = 2  # 429 / 5xx retries on the same model before falling back
MAX_RETRY_WAIT_S = 75.0  # if retry-after is longer (e.g. daily quota), fall back immediately
BASE_BACKOFF_S = 4.0

# Prompt trimming (characters; ~4 chars per token for this English-ish text).
OPENING_EXCERPT_CHARS = 2600
CLOSING_EXCERPT_CHARS = 2000
KEY_MOMENTS_MAX = 14
KEY_MOMENT_CHARS = 120

# Deterministic thresholds (from docs/rubric.md + docs/findings.md; n is tiny, treat as guidance).
D7_TUTOR_AV_CUES_FAIL = 4  # >= 4 tutor-side AV cues after minute 5 -> D7 failure
D7_TUTOR_AV_CUES_MINOR = 2
AV_GRACE_PERIOD_S = 300  # cues in the first 5 minutes are normal start-of-class checks
D6_MIN_FRAMES = 10  # fewer sampled frames -> visual facts are "unreliable", no caps
D6_CAMERA_ON_FAIL = 0.60  # camera on in < 60% of frames -> serious D6 failure
D6_FACE_VISIBLE_FAIL = 0.15  # face essentially never visible -> serious D6 failure
D6_LIGHTING_ISSUE = 0.30  # lighting ok in < 30% of face frames -> D6 issue (no Excellent)
D6_CAMERA_ON_ISSUE = 0.75  # camera off in > 25% of frames -> D6 issue (no Excellent)
# v1.2 (2026-11-28): isolated camera-off frames and the background-consistency proxy no longer
# count as D6 issues. Across all 10 labelled evidence files, 1-4 camera-off frames appear in most
# classes incl. both Excellent ones, and the proxy reads 0.44 on an Excellent class; using them
# capped held-out Excellent classes to Good. Change is a general rule, not tied to one recording.
D4_WEAK_MAX_ELEMENTS = 1  # <= 1 closing element (signal field) AND no homework anywhere -> weak D4
# Personal questions in the first 10 min are *graded* evidence passed to the model (no Excellent cutoff).
# The only code use is the Poor floor: <= 1 personal question counts as a weak opening.
PERSONAL_RAPPORT_WEAK_MAX = 1
# v1.3 (2026-11-29): closing elements / personal questions now come from the signal layer
# (metrics.closing_elements, metrics.personal_questions_first10); video_through_mic_segments are
# removed from tutor-speech excerpts; prompt says low warmth alone is never Poor; personal questions
# are graded evidence. v1.4: code-only change, prompt text identical to v1.3. The Poor floor
# (caps.py) now requires weak closure or a D6/D7 failure; v1.3's extra weak-opening condition
# lifted a reviewer-Poor class in LOO.
# v1.5 (2026-11-29, after evaluator report docs/eval/2026-11-29-v1.4.md): v1.4 floor reverted. The final
# label is derived in code from the model's D1-D7 scores (labeling.py decision table) to cut run-to-run
# flips. Poor requires weak closure AND (D6/D7 failure OR <= 1 personal question). Good is reachable with a
# transactional but structured opening. One-to-one classes are not penalised on D2. A single D6 issue now
# caps at Average (rubric rule 3). Fallback-model results are not cached. Spliced quotes are rejected.

# Paths (all under data/, which is git-ignored).
CALIBRATION_PATH = PROJECT_ROOT / "docs" / "calibration.md"
CACHE_DIR = DEFAULT_DATA_DIR / "cache" / "assess"
CALL_LOG_PATH = DEFAULT_DATA_DIR / "eval" / "llm_calls.jsonl"

API_KEY_ENV = "GROQ_API_KEY"
