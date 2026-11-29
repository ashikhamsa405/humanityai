---
name: llm-assessment
description: Standards for the LLM scoring step using Groq's free tier — SDK usage, model choice within free-tier rate limits, compact prompt budget, structured Assessment JSON output, rubric-based grading with timestamped evidence, calibration with anonymised examples, retries and failure handling. Use when writing or changing anything under classq/assess or any LLM call.
---

# LLM Assessment Standards (Groq free tier)

## Provider and SDK
- Use Groq's free tier through the official `groq` Python SDK (`from groq import Groq`). Groq's API is
  OpenAI-compatible, but don't add the `openai` package.
- Read the key from `GROQ_API_KEY` or `st.secrets["GROQ_API_KEY"]`. If it's missing, fail with a clear
  message. Never hard-code it.
- **Check against Groq's current docs before coding.** Model IDs, JSON-mode support and free-tier limits
  change often. Confirm them at console.groq.com/docs (models, structured outputs, rate limits), and
  record the model ID and the limits you checked in `classq/assess/config.py` with a date comment.
- Pick a capable open-weight text model on the free tier, for example `openai/gpt-oss-120b` or
  `llama-3.3-70b-versatile`. Keep a smaller fallback model in case of 429s or outages.
- Images are **never** sent. Visual evidence arrives as local metrics in `ClassEvidence.visual`.

## Free-tier constraints that shape the design
- Limits apply per model and per organisation, in requests/min, tokens/min and tokens/day. Some models
  allow only about 8k tokens/min, so a single verdict request (prompt + output) must fit comfortably
  inside the TPM limit. **Target ≤ 6k input tokens.**
- Keep the prompt compact:
  - a short rubric
  - one-paragraph calibration summaries
  - ClassEvidence trimmed to metrics, key moments and short opening/closing excerpts. Don't send the
    full transcript.
- Handle 429s with backoff that honours `retry-after`. Then fall back to the smaller model and record
  that in `limitations`.
- The LOO eval is 8 recordings × 2–3 runs. Space the calls out and cache results by
  hash + prompt version, so reruns don't burn the daily quota.

## Output: structured JSON
- Use Groq's JSON-schema structured output if the chosen model supports it. Otherwise use JSON mode
  (`response_format={"type": "json_object"}`) with the schema in the prompt.
- Always validate with Pydantic. If validation fails, retry once, sending the validation error back.
- Use a low temperature (around 0.2) for consistent results.

## Assessment output contract (assess → app / evaluator)
```python
class Observation(BaseModel):
    dimension: Literal["D1","D2","D3","D4","D5","D6","D7"]
    polarity: Literal["strength","weakness"]
    evidence: str          # quote/metric/frame-time, anonymised
    timestamp: str | None  # "mm:ss" or "mm:ss-mm:ss"
    suggestion: str | None # concrete improvement for weaknesses

class DimensionScore(BaseModel):
    dimension: Literal["D1","D2","D3","D4","D5","D6","D7"]
    score: int             # 1-4
    rationale: str

class Assessment(BaseModel):
    label: Literal["Poor","Average","Good","Excellent"]
    confidence: Literal["low","medium","high"]
    summary: str
    dimension_scores: list[DimensionScore]
    observations: list[Observation]  # 5-10, each with evidence
    limitations: list[str]
    model_used: str
```

## Hybrid scoring (open models are less reliable than frontier models)
- Compute what is deterministic in code: D4 homework present, D6 visual ratios, D7 AV-issue cue counts,
  and named-question coverage for D2. Pass these to the model as facts. Don't ask the model to count.
- The model judges the qualitative parts (D1 rapport, D3 delivery, D5 warmth from excerpts and prosody
  metrics) and writes the explanation.
- Apply the D6/D7 caps in code after the model responds, and say in the summary when a cap changed
  the label.

## Prompt rules
- Score each dimension before choosing the overall label.
- Every observation must cite evidence from the input. Before returning, check in code that each
  quoted snippet and timestamp actually exists in the evidence, and drop or flag any that don't.
- Calibrate with the anonymised summaries in `docs/calibration.md`. During LOO, leave out the
  held-out recording's summary.
- No names, batch IDs or folder labels in the prompt.
- Tell the model about the traps: shared-video lines, ASR gibberish, game-play gaps.
- If the evidence is weak (ASR only, faces rarely detected), lower confidence and list the reason in
  `limitations`.

## Logging
Log the model, prompt version, token usage (`usage` field) and latency for each call to
`data/eval/llm_calls.jsonl`. That file is git-ignored.
