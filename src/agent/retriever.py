"""Retrieval (the R in RAG): the company's churn documents in knowledge/ are split into sections,
and BM25 keyword scoring picks the sections most related to the question. No vector database
and no embedding model: the documents are small, and BM25 is fast, explainable and free."""

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

# \w matches Arabic letters too, so Arabic questions are tokenised the same way
TOKEN = re.compile(r"\w+", re.UNICODE)
STOP = {
    "the",
    "a",
    "an",
    "is",
    "are",
    "of",
    "to",
    "and",
    "or",
    "in",
    "for",
    "what",
    "how",
    "do",
    "does",
    "i",
    "we",
    "my",
    "our",
    "it",
    "this",
    "that",
    "with",
    "on",
    "be",
    "can",
    "should",
    "about",
}


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text.lower()) if t not in STOP]


@dataclass
class Chunk:
    source: str
    heading: str
    text: str


def load_chunks(folder: str | Path) -> list[Chunk]:
    """One chunk per '## ' section of every markdown file."""
    chunks = []
    for path in sorted(Path(folder).glob("*.md")):
        heading, lines = path.stem, []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                if any(x.strip() for x in lines):
                    chunks.append(Chunk(path.name, heading, "\n".join(lines).strip()))
                heading, lines = line[3:].strip(), []
            elif not line.startswith("# "):
                lines.append(line)
        if any(x.strip() for x in lines):
            chunks.append(Chunk(path.name, heading, "\n".join(lines).strip()))
    return chunks


class Retriever:
    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(c.heading + " " + c.text)) for c in chunks]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.avg_len = sum(self.lengths) / max(len(self.docs), 1)
        df = Counter(t for d in self.docs for t in d)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def search(self, query: str, k: int = 3) -> list[tuple[Chunk, float]]:
        if k <= 0:
            return []
        terms = tokenize(query)
        scored = []
        for chunk, doc, length in zip(self.chunks, self.docs, self.lengths, strict=True):
            score = 0.0
            for t in terms:
                if t in doc:
                    tf = doc[t]
                    norm = tf + self.k1 * (1 - self.b + self.b * length / self.avg_len)
                    score += self.idf[t] * tf * (self.k1 + 1) / norm
            if score > 0:
                scored.append((chunk, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:k]
