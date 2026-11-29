"""Per-recording stage cache under ``data/cache/<sha256 prefix>/``."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HASH_PREFIX = 16


def file_sha256(path: Path, chunk: int = 1 << 22) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while block := fh.read(chunk):
            h.update(block)
    return h.hexdigest()


@dataclass(frozen=True)
class StageCache:
    root: Path

    @staticmethod
    def for_file(path: Path, cache_root: Path) -> "StageCache":
        digest = file_sha256(path)[:HASH_PREFIX]
        root = cache_root / digest
        root.mkdir(parents=True, exist_ok=True)
        return StageCache(root)

    @property
    def recording_id(self) -> str:
        return self.root.name

    def path(self, name: str) -> Path:
        return self.root / name

    def load_json(self, name: str) -> Any | None:
        p = self.path(name)
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None  # corrupt cache entry: recompute

    def save_json(self, name: str, data: Any) -> Path:
        p = self.path(name)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)
        return p
