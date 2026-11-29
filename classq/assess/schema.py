"""Assessment output contract (assess -> app / evaluator) plus the LLM response schema.

`Assessment` matches the contract in the `llm-assessment` skill. `LLMVerdict` is what the
model must return (same fields minus `model_used`); it is stricter (exactly one score per
dimension, suggestions required on weaknesses) so a bad response triggers one repair retry.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Dimension = Literal["D1", "D2", "D3", "D4", "D5", "D6", "D7"]
Label = Literal["Poor", "Average", "Good", "Excellent"]
Confidence = Literal["low", "medium", "high"]

DIMENSIONS: tuple[str, ...] = ("D1", "D2", "D3", "D4", "D5", "D6", "D7")
LABEL_ORDER: tuple[str, ...] = ("Poor", "Average", "Good", "Excellent")
CONFIDENCE_ORDER: tuple[str, ...] = ("low", "medium", "high")


class Observation(BaseModel):
    dimension: Dimension
    polarity: Literal["strength", "weakness"]
    evidence: str  # quote/metric/frame-time, anonymised
    timestamp: str | None = None  # "mm:ss" or "mm:ss-mm:ss"
    suggestion: str | None = None  # concrete improvement for weaknesses


class DimensionScore(BaseModel):
    dimension: Dimension
    score: int = Field(ge=1, le=4)
    rationale: str


class Assessment(BaseModel):
    label: Label
    confidence: Confidence
    summary: str
    dimension_scores: list[DimensionScore]
    observations: list[Observation]  # 5-10, each with evidence
    limitations: list[str]
    model_used: str


class LLMVerdict(BaseModel):
    """Raw model output, validated before verification and caps."""

    dimension_scores: list[DimensionScore]
    label: Label
    confidence: Confidence
    summary: str
    observations: list[Observation]
    limitations: list[str] = Field(default_factory=list)

    @field_validator("dimension_scores")
    @classmethod
    def _one_per_dimension(cls, v: list[DimensionScore]) -> list[DimensionScore]:
        dims = [d.dimension for d in v]
        missing = [d for d in DIMENSIONS if d not in dims]
        dupes = sorted({d for d in dims if dims.count(d) > 1})
        if missing or dupes:
            raise ValueError(f"need exactly one score per D1..D7; missing={missing} duplicated={dupes}")
        return sorted(v, key=lambda d: d.dimension)

    @field_validator("observations")
    @classmethod
    def _observation_rules(cls, v: list[Observation]) -> list[Observation]:
        if not 5 <= len(v) <= 10:
            raise ValueError(f"need 5-10 observations, got {len(v)}")
        bad = [i for i, o in enumerate(v) if o.polarity == "weakness" and not (o.suggestion or "").strip()]
        if bad:
            raise ValueError(f"observations {bad} are weaknesses without a concrete suggestion")
        empty = [i for i, o in enumerate(v) if not o.evidence.strip()]
        if empty:
            raise ValueError(f"observations {empty} have empty evidence")
        return v

    @model_validator(mode="after")
    def _summary_nonempty(self) -> "LLMVerdict":
        if not self.summary.strip():
            raise ValueError("summary is empty")
        return self


# Hand-written JSON schema for Groq strict structured output (flat, no $refs, no numeric
# bounds — bounds are enforced by the pydantic model above).
_NULLABLE_STR = {"type": ["string", "null"]}
_DIM = {"type": "string", "enum": list(DIMENSIONS)}

VERDICT_JSON_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "dimension_scores": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "dimension": _DIM,
                    "score": {"type": "integer"},
                    "rationale": {"type": "string"},
                },
                "required": ["dimension", "score", "rationale"],
                "additionalProperties": False,
            },
        },
        "label": {"type": "string", "enum": list(LABEL_ORDER)},
        "confidence": {"type": "string", "enum": list(CONFIDENCE_ORDER)},
        "summary": {"type": "string"},
        "observations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "dimension": _DIM,
                    "polarity": {"type": "string", "enum": ["strength", "weakness"]},
                    "evidence": {"type": "string"},
                    "timestamp": _NULLABLE_STR,
                    "suggestion": _NULLABLE_STR,
                },
                "required": ["dimension", "polarity", "evidence", "timestamp", "suggestion"],
                "additionalProperties": False,
            },
        },
        "limitations": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["dimension_scores", "label", "confidence", "summary", "observations", "limitations"],
    "additionalProperties": False,
}
