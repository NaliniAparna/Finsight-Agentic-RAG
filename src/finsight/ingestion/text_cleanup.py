"""Fix extraction problems in PDF text before chunking.

Two levels:

1. Common clean-up, applied to every document: odd space characters become normal spaces,
   control characters are removed, and ligatures such as "ﬁ" become "fi".

2. Broken-font repair, applied only when a document shows the problem. Some PDFs (the TCS
   FY2024-25 report is one) use fonts whose character map is wrong, so text extraction returns
   the wrong characters: the digit 4 comes out as 'ϰ', the rupee sign as '༤', '%' as 'й', and
   spaces appear inside numbers ("255, 3 24"). The map below was built from those reports and
   only contains characters that never appear in normal English annual-report text.

3. Lost-"t" repair, switched on per document in config/documents.toml (repair_lost_t = true).
   The HCLTech FY2024-25 PDF drops the letter t after r or t in about half of its pages, probably
   because those letter pairs are drawn as one glyph with no text mapping: "report" comes out as
   "repor", "committee" as "commitee", "https" as "htps". A word is repaired only if it is not a
   known word and adding one t after an r or a t gives exactly one known word. Known words come
   from config/vocabulary.txt, built from the other three reports, whose text does not have this problem.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

from finsight.ingestion.pdf_loader import PageRecord

# ---------- level 1: common clean-up ----------
_COMMON = {
    "\u00a0": " ", "\u2002": " ", "\u2003": " ", "\u2009": " ", "\u202f": " ",  # unusual spaces
    "\x03": " ",                                                                 # control character
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl",  # ligatures
}

# ---------- level 2: broken-font repair ----------
# Digits 0-9 were extracted as U+03EC to U+03F5 (Coptic/Greek symbols).
_BROKEN_DIGITS = {chr(0x03EC + d): str(d) for d in range(10)}
_BROKEN_OTHER = {
    "\u0f24": "₹", "\u0439": "%", "\u0358": ".", "\u0357": ":", "\u035e": '"', "\u035f": '"',
    "\u036c": "/", "\u0372": "-", "\u0374": "-", "\u043d": "+", "\u0398": "&",
    "\u037e": "(", "\u037f": ")", "\u037b": "•",
    "\u0169": "j", "\u01c1": "w", "\u01c0": "v", "\u0138": "ffi", "\u01a9": "tt", "\u019a": "t",
    "\u011a": "d", "\u0189": "p", "\u01b5": "u", "\u0150": "g", "\u0128": "f", "\u01c6": "x", "\u016c": "k",
}
_BROKEN_MAP = {**_BROKEN_DIGITS, **_BROKEN_OTHER}

# How many broken digit symbols a document needs before it counts as "broken font".
BROKEN_FONT_THRESHOLD = 20

# A line holding only a number (or numbers): digits, commas, dots, brackets, minus, %, ₹ and spaces.
_NUMERIC_LINE = re.compile(r"^[\s\d,.()\-–%₹]+$")
_SPACE_INSIDE_NUMBER = re.compile(r"(?<=[\d,.])[ \t]+(?=[\d,.])")
# A line of years such as "2025 2024" is a table header, not one number split by spaces.
_YEARS_LINE = re.compile(r"^\s*(?:19|20)\d\d(?:\s+(?:19|20)\d\d)+\s*$")


@dataclass
class CleanupInfo:
    broken_font: bool = False
    broken_digit_symbols: int = 0
    characters_replaced: int = 0
    numeric_lines_fixed: int = 0
    lost_t_words_repaired: int = 0


def count_broken_digits(text: str) -> int:
    return sum(text.count(ch) for ch in _BROKEN_DIGITS)


def common_cleanup(text: str) -> str:
    return "".join(_COMMON.get(ch, ch) for ch in text)


def repair_broken_font(text: str) -> tuple[str, int, int]:
    """Return (repaired text, characters replaced, numeric lines fixed)."""
    replaced = sum(text.count(ch) for ch in _BROKEN_MAP)
    text = "".join(_BROKEN_MAP.get(ch, ch) for ch in text)

    fixed = 0
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if _NUMERIC_LINE.match(line) and any(c.isdigit() for c in line) and not _YEARS_LINE.match(line):
            new = _SPACE_INSIDE_NUMBER.sub("", line)
            if new != line:
                lines[i], fixed = new, fixed + 1
    return "\n".join(lines), replaced, fixed


# ---------- level 3: lost-"t" repair ----------
# A word counts as known if it appears at least this often in the vocabulary file,
# and a repair is used only if the repaired word appears at least REPAIR_MIN_COUNT times.
KNOWN_MIN_COUNT = 3
REPAIR_MIN_COUNT = 5
_WORD = re.compile(r"[A-Za-z]+")


def build_vocabulary(texts, min_count: int = KNOWN_MIN_COUNT) -> dict[str, int]:
    """Count lower-case words (2+ letters) in texts; keep those seen at least min_count times.
    config/vocabulary.txt was made this way from the cleaned pages of the Infosys, TCS and Wipro reports."""
    counts: dict[str, int] = {}
    for text in texts:
        for w in _WORD.findall(text):
            if len(w) >= 2:
                w = w.lower()
                counts[w] = counts.get(w, 0) + 1
    return {w: n for w, n in counts.items() if n >= min_count}


def write_vocabulary(vocab: dict[str, int], path: Path, note: str) -> None:
    lines = [f"# {note}", "# word count"] + [f"{w} {n}" for w, n in sorted(vocab.items())]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def load_vocabulary(path: Path) -> dict[str, int]:
    """Read config/vocabulary.txt: one 'word count' pair per line."""
    vocab = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            word, count = line.split()
            vocab[word] = int(count)
    return vocab


def _fix_lost_t(word: str, vocab: dict[str, int]) -> str:
    lower = word.lower()
    if len(lower) < 3 or vocab.get(lower, 0) >= KNOWN_MIN_COUNT:
        return word
    candidates = {lower[:i] + "t" + lower[i:] for i in range(1, len(lower) + 1) if lower[i - 1] in "rt"}
    candidates = {c for c in candidates if vocab.get(c, 0) >= REPAIR_MIN_COUNT}
    if len(candidates) != 1:
        return word                   # no repair, or more than one possible: leave it alone
    fixed = candidates.pop()
    if word.isupper():
        return fixed.upper()
    if word[0].isupper():
        return fixed[0].upper() + fixed[1:]
    return fixed


def repair_lost_t(text: str, vocab: dict[str, int]) -> tuple[str, int]:
    """Put back a t lost after r or t ("repor" -> "report"). Returns (text, words repaired)."""
    count = 0

    def fix(match: re.Match) -> str:
        nonlocal count
        fixed = _fix_lost_t(match.group(), vocab)
        if fixed != match.group():
            count += 1
        return fixed

    return _WORD.sub(fix, text), count


def clean_pages(pages: list[PageRecord], repair_t: bool = False,
                vocabulary: dict[str, int] | None = None) -> tuple[list[PageRecord], CleanupInfo]:
    """Clean every page of one document. The broken-font repair is switched on only if the document needs it;
    the lost-t repair only when repair_t is True (it needs the vocabulary)."""
    if repair_t and not vocabulary:
        raise ValueError("repair_t needs a vocabulary (config/vocabulary.txt)")
    info = CleanupInfo()
    info.broken_digit_symbols = sum(count_broken_digits(p.text) for p in pages)
    info.broken_font = info.broken_digit_symbols >= BROKEN_FONT_THRESHOLD

    cleaned = []
    for page in pages:
        text = common_cleanup(page.text)
        if info.broken_font:
            text, replaced, fixed = repair_broken_font(text)
            info.characters_replaced += replaced
            info.numeric_lines_fixed += fixed
        if repair_t:
            text, repaired = repair_lost_t(text, vocabulary)
            info.lost_t_words_repaired += repaired
        cleaned.append(replace(page, text=text, characters=len(text.strip())))
    return cleaned, info
