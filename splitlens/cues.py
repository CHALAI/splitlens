"""Observable edits that make lexical overlap worth a second look."""

from __future__ import annotations

import re
from collections import Counter

TOKEN = re.compile(r"\w+(?:['’]\w+)?")
NUMBER = re.compile(r"[+−-]?\d+(?:[.,]\d+)*")
NEGATORS = {"no", "not", "never", "without", "none", "nor", "neither", "cannot"}


def _negations(words: list[str]) -> int:
    return sum(w in NEGATORS or w.endswith(("n't", "n’t")) for w in words)


def cues(left: str, right: str) -> list[str]:
    """Expect normalized text. Repeated tokens cannot anchor a swap unambiguously."""
    a, b = TOKEN.findall(left), TOKEN.findall(right)
    left_count, right_count = Counter(a), Counter(b)
    positions = {word: i for i, word in enumerate(a)
                 if left_count[word] == right_count[word] == 1}
    indices = [positions[word] for word in b if word in positions]
    edits = []
    if any(x > y for x, y in zip(indices, indices[1:])):
        edits.append("reordered")
    if Counter(NUMBER.findall(left)) != Counter(NUMBER.findall(right)):
        edits.append("numbers")
    if _negations(a) != _negations(b):
        edits.append("negation")
    return edits
