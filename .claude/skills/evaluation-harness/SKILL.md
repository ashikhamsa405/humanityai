---
name: evaluation-harness
description: How to measure the class-quality assessor against the 8 labelled recordings — leave-one-out protocol, ordinal metrics, explanation-specificity checks, stability across reruns, and the report format. Use when evaluating, comparing prompt/feature variants, or deciding whether a change helped.
---

# Evaluation Harness

## Dataset reality
Only 8 labelled recordings (2 per class) plus 2 unlabelled demos. Any metric is very noisy. Use the eval
to catch regressions and gross miscalibration, and don't chase decimal points. Report the numbers honestly
in the write-up.

## Protocol
- **Leave-one-out (LOO):** for each labelled recording, run the full pipeline with that recording's
  calibration example removed from the prompt.
- **Blinding:** the model must never see the folder name, batch ID or tutor name.
- **Stability:** run each recording at least twice (3 if the budget allows) and report how often the
  label changes.
- **Smoke test:** run both demo recordings end to end through the *app*, not just the library, with
  and without a VTT.

## Metrics
- Exact accuracy, and within-one accuracy on the ordinal scale.
- Mean absolute error (MAE) on 0–3.
- A 4×4 confusion matrix.
- Per-dimension agreement with the reviewer feedback. For example, if feedback says "should give HWs",
  D4 should be scored as a weakness.
- **Explanation specificity:** the share of observations that have a timestamp or metric. Target ≥80%.
  Also check that every quoted text appears in the evidence (a hallucination check).
- Cost and latency for each recording.

## Output
Write `docs/eval/<YYYY-MM-DD-HHMM>-<variant>.md` with:
- the variant description
- a metrics table
- the confusion matrix
- a per-recording table (batch, gold label, predicted labels, confidence, key misses)
- notable failures and a recommendation.

Refer to recordings by batch ID only, never by person's name. Keep the raw JSON outputs under
`data/eval/` (git-ignored).

## Decision rule
Keep a change only if MAE does not get worse and specificity holds. Break ties on stability, then cost.
