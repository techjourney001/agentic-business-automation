"""Finds the policy sections for a message.

Each section has a reference such as 'refund_policy.md#Refund timescales', which a reply must cite. The ranking is by
words (TF-IDF): five short documents need no vector database, and anyone can see why a section was found.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from business_agents.config import DATA

STOPWORDS = set("""a an and are as at be been but by can could do does for from had has have how
i if in into is it its me my no not of on or our please so than that the their them then there
these they this to was we were what when where which who why will with would you your yours""".split())


def tokenize(text: str) -> list[str]:
    tokens = []
    for t in re.findall(r"[a-z0-9]+", text.lower()):
        if t in STOPWORDS or len(t) < 2 or t.isdigit():   # numbers like 99 in £3.99 aren't topics
            continue
        for suffix in ("ing", "ed", "s"):
            if t.endswith(suffix) and len(t) > len(suffix) + 3:
                t = t[: -len(suffix)]
                break
        tokens.append(t)
    return tokens


@dataclass
class Chunk:
    source: str      # e.g. refund_policy.md#Refund timescales
    text: str


def load_chunks(kb_dir: Path = DATA / "knowledge_base") -> list[Chunk]:
    chunks = []
    for path in sorted(kb_dir.glob("*.md")):
        current, lines = None, []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                if current:
                    chunks.append(Chunk(f"{path.name}#{current}", "\n".join(lines).strip()))
                current, lines = line[3:].strip(), []
            elif current:
                lines.append(line)
        if current:
            chunks.append(Chunk(f"{path.name}#{current}", "\n".join(lines).strip()))
    return chunks


class Retriever:
    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        docs = [tokenize(c.source.split("#")[1] + " " + c.text) for c in chunks]
        df = Counter(t for d in docs for t in set(d))
        n = len(docs)
        self.idf = {t: math.log((1 + n) / (1 + f)) + 1 for t, f in df.items()}
        self.vectors = [self._vector(d) for d in docs]

    def _vector(self, tokens: list[str]) -> dict[str, float]:
        tf = Counter(tokens)
        vec = {t: c * self.idf.get(t, 0.0) for t, c in tf.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {t: v / norm for t, v in vec.items()}

    def search(self, query: str, k: int = 3) -> list[dict]:
        q = self._vector(tokenize(query))
        scored = [{"source": c.source, "text": c.text, "score": round(sum(w * v.get(t, 0.0) for t, w in q.items()), 4)}
                  for c, v in zip(self.chunks, self.vectors, strict=True)]
        ranked = sorted(scored, key=lambda s: -s["score"])
        # The other sections of the best policy too: an exception often stands next to the rule, in other words
        return ranked[:k] + [s for s in ranked[k:] if policy(s) == policy(ranked[0])]


def policy(section: dict) -> str:
    return section["source"].split("#")[0]
