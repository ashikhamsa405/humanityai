"""Resolve user input (local path, uploaded file object, Google Drive link, direct URL) to a local file.

Downloads go into a caller-supplied directory (normally a ``tempfile.TemporaryDirectory``)
so the caller controls deletion after processing.
"""

from __future__ import annotations

import re
import shutil
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, BinaryIO

_DRIVE_ID_PATTERNS = (
    re.compile(r"drive\.google\.com/file/d/([\w-]{10,})"),
    re.compile(r"drive\.google\.com/(?:open|uc)\?(?:.*&)?id=([\w-]{10,})"),
    re.compile(r"docs\.google\.com/uc\?(?:.*&)?id=([\w-]{10,})"),
)
_USER_AGENT = "classq/0.1"


class InputError(ValueError):
    """Input could not be resolved to a readable local file."""


def drive_file_id(url: str) -> str | None:
    """Extract the file id from a Google Drive share link, or None."""
    for pat in _DRIVE_ID_PATTERNS:
        m = pat.search(url)
        if m:
            return m.group(1)
    return None


def is_url(value: str) -> bool:
    return bool(re.match(r"^https?://", value.strip(), re.I))


def _safe_name(name: str, default: str) -> str:
    name = re.sub(r"[^\w.\-]+", "_", Path(name).name)[:120]
    return name or default


def download_drive(file_id: str, dest_dir: Path, filename: str = "recording.mp4") -> Path:
    import gdown

    dest_dir.mkdir(parents=True, exist_ok=True)
    out = dest_dir / filename
    result = gdown.download(id=file_id, output=str(out), quiet=True)
    if not result or not out.exists() or out.stat().st_size == 0:
        raise InputError("Google Drive download failed (is the file shared as 'Anyone with the link'?)")
    return out


def download_url(url: str, dest_dir: Path, timeout_s: float = 60.0) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = _safe_name(urllib.parse.urlparse(url).path, "download.mp4")
    out = dest_dir / name
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp, out.open("wb") as fh:
            ctype = resp.headers.get("Content-Type", "")
            if ctype.startswith("text/html"):
                raise InputError("URL returned an HTML page, not a media file (use a direct link)")
            shutil.copyfileobj(resp, fh, length=1 << 20)
    except OSError as exc:
        out.unlink(missing_ok=True)
        raise InputError(f"download failed: {exc}") from exc
    if out.stat().st_size == 0:
        raise InputError("download produced an empty file")
    return out


def save_upload(fileobj: BinaryIO | Any, dest_dir: Path, default: str = "upload.mp4") -> Path:
    """Persist an uploaded file-like object (e.g. Streamlit ``UploadedFile``)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    out = dest_dir / _safe_name(getattr(fileobj, "name", default), default)
    with out.open("wb") as fh:
        if hasattr(fileobj, "getbuffer"):
            fh.write(fileobj.getbuffer())
        else:
            shutil.copyfileobj(fileobj, fh, length=1 << 20)
    return out


def resolve_input(source: str | Path | Any, dest_dir: Path, filename: str = "recording.mp4") -> Path:
    """Return a local path for ``source`` (path, URL, Drive link, or file-like upload)."""
    if hasattr(source, "read") or hasattr(source, "getbuffer"):
        return save_upload(source, dest_dir, filename)
    text = str(source).strip()
    if is_url(text):
        file_id = drive_file_id(text)
        if file_id:
            return download_drive(file_id, dest_dir, filename)
        if "drive.google.com" in text:
            raise InputError("Unsupported Google Drive link (folders are not supported; share a file link)")
        return download_url(text, dest_dir)
    path = Path(text).expanduser()
    if not path.is_file():
        raise InputError(f"file not found: {path}")
    return path
