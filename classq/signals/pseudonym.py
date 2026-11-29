"""Pseudonymisation: replace speaker labels and names in text with TUTOR / S1..Sn.

Zoom spells the same child differently in labels and in speech ("Zahra" vs "Zara"), so
name tokens are compared on a crude phonetic key plus a fuzzy ratio. Capitalised words
that look like names but match no known speaker are replaced with ``[NAME]`` (VTT mode)
or a stable ``S<n>`` pseudonym (ASR mode, where no speaker list exists).
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any

from classq.signals.lexicon import BATCH_CODE_RE, COMMON_WORDS, DEVICE_TOKENS, NON_NAME_CAPS

_WORD_RE = re.compile(r"[^\W\d_][\w'’]*", re.U)
UNKNOWN_NAME = "[NAME]"
BATCH = "[BATCH]"


def phonetic_key(word: str) -> str:
    """Crude spelling-insensitive key: 'Zahra' and 'Zara' -> 'sara'."""
    w = re.sub(r"['’]s$", "", word.casefold())
    w = re.sub(r"[^a-z]", "", w)
    for a, b in (("ph", "f"), ("ck", "k"), ("sh", "s"), ("th", "t"), ("ee", "i"), ("oo", "u")):
        w = w.replace(a, b)
    w = w[:1] + w[1:].replace("h", "") if w else w
    w = w.translate(str.maketrans({"y": "i", "w": "v", "z": "s", "q": "k", "c": "k"}))
    return re.sub(r"(.)\1+", r"\1", w)


def name_tokens(label: str) -> list[str]:
    """Personal-name tokens of a speaker label (device words and short tokens dropped)."""
    raw = re.split(r"[^\w'’]+|_+", label)
    out: list[str] = []
    for tok in raw:
        tok = re.sub(r"['’]s$", "", tok).strip("'’")
        if len(tok) < 3 or tok.isdigit() or tok.casefold() in DEVICE_TOKENS:
            continue
        out.append(tok)
    return out


def _similar(a: str, b: str) -> bool:
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or a[0] != b[0]:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def _sentence_initial(text: str, pos: int) -> bool:
    before = text[:pos].rstrip()
    return not before or before[-1] in ".?!…:;\"“"


@dataclass
class Pseudonymiser:
    """Maps raw speaker labels to pseudonyms and redacts names in free text."""

    label_map: dict[str, str]
    asr_mode: bool = False
    _index: list[tuple[str, str, bool]] = field(default_factory=list, init=False)
    _unknown: dict[str, str] = field(default_factory=dict, init=False)
    _unknown_counts: dict[str, int] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        for label, pseudo in self.label_map.items():
            for tok in name_tokens(label):
                key = phonetic_key(tok)
                if len(key) >= 2:
                    self._index.append((key, pseudo, tok.casefold() in COMMON_WORDS))

    def speaker(self, label: str | None) -> str | None:
        if label is None:
            return None
        return self.label_map.get(label, UNKNOWN_NAME)

    def match_known(self, word: str, capitalised_mid: bool) -> str | None:
        key = phonetic_key(word)
        if len(key) < 2:
            return None
        is_common = word.casefold() in COMMON_WORDS
        for tok_key, pseudo, tok_common in self._index:
            if tok_common or is_common:
                # ordinary words only count as names when exactly equal and capitalised mid-sentence
                if capitalised_mid and key == tok_key:
                    return pseudo
                continue
            if _similar(key, tok_key):
                return pseudo
        return None

    def _looks_like_name(self, text: str, m: re.Match[str]) -> bool:
        word = m.group(0)
        if len(word) < 3 or not word[0].isupper() or any(ch.isdigit() for ch in word):
            return False  # short words, lowercase words, chess notation (Nf3, Kd8)
        folded = re.sub(r"['’]s$", "", word.casefold())
        if folded in NON_NAME_CAPS or folded in COMMON_WORDS:
            return False
        if word.isupper() and len(word) <= 3:
            return False  # acronyms like HW, OK
        if not _sentence_initial(text, m.start()):
            return True
        # sentence-initial: vocatives / one-word sentences like "Zara, ...", "Zara?", "Zara." or a
        # cue that is just the name. Ordinary one-word sentences ("Okay.", "Exactly.") are in the
        # vocabularies above, so an unknown capitalised word standing alone is treated as a name.
        after = text[m.end() :].lstrip(" ")[:1]
        return after in {",", "?", "!", ".", "…", ""}

    def redact(self, text: str) -> tuple[str, list[str]]:
        """Return (redacted text, pseudonyms of known/heuristic names mentioned)."""
        mentioned: list[str] = []
        pieces: list[str] = []
        last = 0
        for m in _WORD_RE.finditer(text):
            word = m.group(0)
            cap_mid = word[:1].isupper() and not _sentence_initial(text, m.start())
            repl = self.match_known(word, cap_mid)
            if repl is None and self._looks_like_name(text, m):
                if self.asr_mode:
                    key = phonetic_key(word)
                    if key not in self._unknown:
                        n_known = sum(1 for p in self.label_map.values() if p.startswith("S"))
                        self._unknown[key] = f"S{n_known + len(self._unknown) + 1}"
                    repl = self._unknown[key]
                    self._unknown_counts[repl] = self._unknown_counts.get(repl, 0) + 1
                else:
                    repl = UNKNOWN_NAME
            if repl is not None:
                pieces.append(text[last : m.start()])
                pieces.append(repl)
                last = m.end()
                if repl != UNKNOWN_NAME:
                    mentioned.append(repl)
        pieces.append(text[last:])
        out = "".join(pieces)
        out = re.sub(r"\b(TUTOR|S\d+|\[NAME\])(?:\s+\1\b)+", r"\1", out)  # "S1 S1" -> "S1"
        out = BATCH_CODE_RE.sub(BATCH, out)  # spoken batch codes identify the class group
        return out, mentioned

    def heuristic_names(self, min_count: int = 2) -> list[str]:
        """ASR mode: pseudonyms of name-like words seen at least ``min_count`` times."""
        keep = {p for p, n in self._unknown_counts.items() if n >= min_count}
        return sorted(keep, key=lambda s: int(s[1:]))


def label_token_patterns(label_map: dict[str, str]) -> list[tuple[re.Pattern[str], str]]:
    """Exact (case-insensitive, possessive-aware) patterns for every name token of every label."""
    out: list[tuple[re.Pattern[str], str]] = []
    for label, pseudo in label_map.items():
        for tok in name_tokens(label):
            if tok.casefold() in COMMON_WORDS:
                continue
            out.append((re.compile(rf"(?<![\w]){re.escape(tok)}(?:['’]s)?(?![\w])", re.I), pseudo))
    return out


def scrub(obj: Any, patterns: list[tuple[re.Pattern[str], str]]) -> tuple[Any, int]:
    """Safety pass over any JSON-like structure: replace surviving label tokens. Returns (obj, hits)."""
    if isinstance(obj, str):
        hits = 0
        for pat, pseudo in patterns:
            obj, n = pat.subn(pseudo, obj)
            hits += n
        return obj, hits
    if isinstance(obj, list):
        items = [scrub(v, patterns) for v in obj]
        return [v for v, _ in items], sum(n for _, n in items)
    if isinstance(obj, dict):
        items = {k: scrub(v, patterns) for k, v in obj.items()}
        return {k: v for k, (v, _) in items.items()}, sum(n for _, n in items.values())
    return obj, 0


def build_label_map(tutor_label: str | None, student_labels: list[str]) -> dict[str, str]:
    """Stable mapping: tutor -> TUTOR, students -> S1..Sn in the given order."""
    mapping: dict[str, str] = {}
    if tutor_label:
        mapping[tutor_label] = "TUTOR"
    for i, label in enumerate(student_labels, start=1):
        mapping[label] = f"S{i}"
    return mapping
