"""Shared fixtures. All transcripts here are SYNTHETIC (invented names and dialogue).

Fixture files use the ``.vtt.txt`` extension because ``*.vtt`` is git-ignored for privacy.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def class_vtt() -> Path:
    return FIXTURES / "synthetic_class.vtt.txt"


@pytest.fixture
def chatty_vtt() -> Path:
    return FIXTURES / "chatty_student.vtt.txt"
