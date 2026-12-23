"""A deterministic prefix join for sets of character trigrams."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from typing import Iterator


def trigrams(text: str) -> set[str]:
    return {text[i : i + 3] for i in range(len(text) - 2)}


@dataclass(frozen=True, slots=True)
class Hit:
    text: str
    first: int
    count: int
    overlap: int
    size_sum: int


def _signature(grams: set[int]) -> int:
    """Bit collisions can hide differences but can never create differences."""
    mask = 0
    for gram in grams:
        mask |= 1 << (gram % 1024)
    return mask


class NearIndex:
    """Index distinct texts and verify every candidate using exact arithmetic."""

    def __init__(self, texts: dict[str, list[int]], min_chars: int, threshold: Fraction,
                 *, use_bound: bool = True):
        p, q = threshold.numerator, threshold.denominator
        self.p, self.q = p, q
        self.use_bound = use_bound
        self.pruned = 0
        # If Dice >= p/q, intersection >= p/(2q-p) times *each* set size.
        self.divisor = 2 * q - p
        df = Counter()
        for text in texts:
            if len(text) >= min_chars:
                df.update(trigrams(text))

        # The same total order on both sides is essential to the prefix guarantee.
        order = sorted(df, key=lambda gram: (df[gram], gram))
        self.rank = {gram: i for i, gram in enumerate(order)}
        self.postings: dict[int, list[tuple[int, int]]] = defaultdict(list)
        self.docs: list[tuple[str, set[int], int, int, int]] = []
        for text, (first, count) in texts.items():
            if len(text) < min_chars:
                continue
            grams = {self.rank[g] for g in trigrams(text)}
            doc = len(self.docs)
            self.docs.append((text, grams, first, count, _signature(grams) if use_bound else 0))
            for gram in sorted(grams)[: self._prefix_size(len(grams))]:
                self.postings[gram].append((len(grams), doc))
        for entries in self.postings.values():
            entries.sort()
        self.comparisons = 0

    def _minimum(self, size: int) -> int:
        return (size * self.p + self.divisor - 1) // self.divisor

    def _prefix_size(self, size: int) -> int:
        return size - self._minimum(size) + 1

    def find(self, text: str) -> Iterator[Hit]:
        raw = trigrams(text)
        size = len(raw)
        # Unknown grams sort last. They count toward Dice's denominator but
        # cannot contribute to the intersection or any postings list.
        known = {self.rank[g] for g in raw if g in self.rank}
        low, high = self._minimum(size), size * self.divisor // self.p
        if len(known) < low:
            return
        signature = _signature(known) if self.use_bound else 0
        unknown = size - len(known)
        margin = self.q - self.p
        seen: set[int] = set()
        for gram in sorted(known)[: self._prefix_size(size)]:
            entries = self.postings.get(gram, ())
            start = bisect_left(entries, (low,))
            stop = bisect_right(entries, (high, len(self.docs)))
            for i in range(start, stop):
                doc = entries[i][1]
                if doc in seen:
                    continue
                seen.add(doc)
                other, grams, first, count, mask = self.docs[doc]
                if text == other:  # handled independently by the exact check
                    continue
                size_sum = size + len(grams)
                # Dice = 1 - |A xor B| / (|A|+|B|). Each differing bit
                # witnesses at least one difference. OOV grams never match.
                if self.use_bound and self.q * ((signature ^ mask).bit_count() + unknown) > margin * size_sum:
                    self.pruned += 1
                    continue
                self.comparisons += 1
                overlap = len(known & grams)
                if 2 * self.q * overlap >= self.p * size_sum:
                    yield Hit(other, first, count, overlap, size_sum)
