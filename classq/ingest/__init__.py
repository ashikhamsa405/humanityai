"""Ingestion: input resolution, probing, audio/frames extraction, VTT parsing, ASR.

Public API::

    from classq.ingest import build_evidence
    evidence, frames = build_evidence("class.mp4", "class.vtt", progress=cb)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

__all__ = ["build_evidence", "resolve_input"]

if TYPE_CHECKING:  # pragma: no cover
    from classq.ingest.pipeline import build_evidence
    from classq.ingest.resolve import resolve_input


def __getattr__(name: str) -> Any:
    # Lazy so that `import classq.ingest.vtt` stays light (no av / faster-whisper import).
    if name == "build_evidence":
        from classq.ingest.pipeline import build_evidence

        return build_evidence
    if name == "resolve_input":
        from classq.ingest.resolve import resolve_input

        return resolve_input
    raise AttributeError(name)
