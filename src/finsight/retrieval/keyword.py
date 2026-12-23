"""Keyword search with BM25.

Vector search finds chunks with a similar meaning; it is weak at exact names and numbers
("Topaz", "ai360", "2,33,346"). BM25 is the standard keyword ranking: a chunk scores high when
it contains the query's words, more so for words that are rare in the collection, with a
correction so that long chunks do not win just by being long.

    score(chunk, query) = sum over query words w of
        idf(w) * tf(w, chunk) * (k1 + 1) / (tf(w, chunk) + k1 * (1 - b + b * length(chunk) / average length))

Numbers are written in two ways in these reports (Indian 2,55,324 and international 255,324),
so the tokenizer removes the commas and both become the token 255324.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

# A number with optional comma grouping and decimals, or a run of letters and digits (keeps "ai360", "fy25").
_TOKEN = re.compile(r"\d[\d,]*(?:\.\d+)?|[a-z0-9]+")

# Common English words that carry no meaning for search (questions are full of them).
STOPWORDS = frozenset("""
a about above after again all also am an and any are as at be been before being below between both but by
can could did do does doing during each few for from further had has have having he her here hers him his how
i if in into is it its itself just me more most my no nor not of off on once only or other our ours out over
own same she should so some such than that the their theirs them then there these they this those through to
too under until up very was we were what when where which while who whom why will with would you your yours
""".split())


def tokenize(text: str) -> list[str]:
    """Lower-case tokens without stopwords; '2,55,324' and '255,324' both become '255324'."""
    tokens = []
    for tok in _TOKEN.findall(text.lower()):
        if tok[0].isdigit():
            tok = tok.replace(",", "").rstrip(".")
            if not tok:
                continue
        elif tok in STOPWORDS or len(tok) < 2:
            continue
        tokens.append(tok)
    return tokens


@dataclass(frozen=True)
class ChunkRecord:
    chunk_id: str
    company: str
    fiscal_year: str
    pdf_page: int
    printed_page: int | None
    text: str


def load_chunks(chunks_files: list[Path]) -> list[ChunkRecord]:
    """Read data_processed/<prefix>_chunks.jsonl files written by ingestion."""
    chunks = []
    for path in chunks_files:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    r = json.loads(line)
                    chunks.append(ChunkRecord(r["chunk_id"], r["company"], r["fiscal_year"], int(r["pdf_page"]),
                                              r.get("printed_page"), r["text"]))
    return chunks


class BM25Index:
    """BM25 (Okapi) over a list of chunks. k1 and b are the usual defaults."""

    def __init__(self, chunks: list[ChunkRecord], k1: float = 1.5, b: float = 0.75):
        if not chunks:
            raise ValueError("BM25Index needs at least one chunk")
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.term_freqs = [Counter(tokenize(c.text)) for c in chunks]
        self.lengths = [sum(tf.values()) for tf in self.term_freqs]
        self.avg_length = sum(self.lengths) / len(self.lengths)
        doc_freq = Counter(term for tf in self.term_freqs for term in tf)
        n = len(chunks)
        # The "+1" inside the log keeps idf positive even for words in more than half the chunks.
        self.idf = {term: math.log(1 + (n - df + 0.5) / (df + 0.5)) for term, df in doc_freq.items()}

    def scores(self, query: str) -> list[float]:
        terms = [t for t in tokenize(query) if t in self.idf]
        out = []
        for tf, length in zip(self.term_freqs, self.lengths):
            s = 0.0
            norm = self.k1 * (1 - self.b + self.b * length / self.avg_length)
            for t in terms:
                f = tf.get(t, 0)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + norm)
            out.append(s)
        return out

    def search(self, query: str, k: int = 10, company: str | None = None) -> list[tuple[ChunkRecord, float]]:
        """Top k chunks with a score above 0, optionally only one company's."""
        scored = [(c, s) for c, s in zip(self.chunks, self.scores(query))
                  if s > 0 and (company is None or c.company == company)]
        scored.sort(key=lambda cs: (-cs[1], cs[0].chunk_id))
        return scored[:k]
