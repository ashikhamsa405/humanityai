"""classq: class-quality assessment for 8x8 online chess class recordings."""

from pathlib import Path

__all__ = ["PROJECT_ROOT", "DEFAULT_DATA_DIR"]

PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR: Path = PROJECT_ROOT / "data"
