"""CLI: ``python -m classq.ingest <mp4|url> [--vtt <vtt>]``.

Writes ``data/cache/<hash>/evidence.json`` (and ``evidence_<source>.json``) plus ``frames/``,
and prints the per-stage timings and warnings. Never prints participant names.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from classq import DEFAULT_DATA_DIR
from classq.ingest.asr import DEFAULT_ASR_MODEL
from classq.ingest.cache import HASH_PREFIX, file_sha256
from classq.ingest.pipeline import build_evidence
from classq.ingest.resolve import InputError, is_url, resolve_input


def _parse(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m classq.ingest", description=__doc__)
    p.add_argument("source", help="MP4 path, Google Drive share link or direct URL")
    p.add_argument("--vtt", help="optional Zoom VTT transcript (path or URL)")
    p.add_argument("--asr-model", default=None,
                   help=f"faster-whisper model (default: env CLASSQ_ASR_MODEL or {DEFAULT_ASR_MODEL})")
    p.add_argument("--asr-timeout", type=float, default=None,
                   help="ASR wall-time budget in seconds (default: env CLASSQ_ASR_TIMEOUT_S or 900; <=0 = none)")
    p.add_argument("--backend", choices=["groq", "local"], default=None,
                   help="ASR when no VTT: groq (default, env CLASSQ_ASR_BACKEND) with local fallback, or local only")
    p.add_argument("--max-frames", type=int, default=60)
    p.add_argument("--cache-root", type=Path, default=DEFAULT_DATA_DIR / "cache")
    p.add_argument("--fresh", action="store_true", help="delete this recording's cache first")
    p.add_argument("--print", dest="print_json", action="store_true", help="print the evidence JSON")
    return p.parse_args(argv)


def _progress(stage: str, fraction: float) -> None:
    print(f"\r[{fraction:6.1%}] {stage:<12}", end="", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    with tempfile.TemporaryDirectory(dir=DEFAULT_DATA_DIR if DEFAULT_DATA_DIR.exists() else None) as tmp:
        try:
            video = resolve_input(args.source, Path(tmp))
            vtt = resolve_input(args.vtt, Path(tmp), "transcript.vtt") if args.vtt else None
        except InputError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if args.fresh:
            shutil.rmtree(args.cache_root / file_sha256(video)[:HASH_PREFIX], ignore_errors=True)
        t0 = time.perf_counter()
        evidence, frames = build_evidence(video, vtt, progress=_progress, cache_root=args.cache_root,
                                          asr_model=args.asr_model, asr_timeout_s=args.asr_timeout,
                                          max_frames=args.max_frames, backend=args.backend)
        total = time.perf_counter() - t0
        if is_url(args.source):
            print("\n(downloaded input deleted after processing)", file=sys.stderr)
    out_dir = args.cache_root / evidence.recording_id
    timings = json.loads((out_dir / f"timings_{evidence.transcript_source}.json").read_text(encoding="utf-8"))
    print(file=sys.stderr)
    print(f"recording_id: {evidence.recording_id}  source: {evidence.transcript_source}  "
          f"duration: {evidence.duration_s / 60:.1f} min  frames: {len(frames)}")
    print(f"evidence: {out_dir / 'evidence.json'}")
    print("timings (s): " + ", ".join(f"{k}={v}" for k, v in timings.items()) + f", total={total:.1f}")
    for w in evidence.warnings:
        print(f"warning: {w}")
    if args.print_json:
        print(evidence.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
