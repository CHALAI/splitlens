"""Build a training index, then audit one evaluation record at a time."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from . import __version__
from .cues import cues
from .near import NearIndex
from .records import Fields, Record, records


def normalize(text: str) -> str:
    """NFKC, Unicode case folding and whitespace collapse. Keep punctuation."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _excerpt(text: str) -> str:
    compact = " ".join(text.split())
    return compact[:159] + "…" if len(compact) > 160 else compact


@dataclass(frozen=True, slots=True)
class Options:
    fields: Fields = Fields()
    threshold: Fraction | float = Fraction(3, 4)
    min_chars: int = 12
    exact_only: bool = False
    include_examples: bool = False
    limit: int = 250

    def __post_init__(self):
        if isinstance(self.threshold, float):
            object.__setattr__(self, "threshold", Fraction(str(self.threshold)))
        if not 0 < self.threshold <= 1:
            raise ValueError("Threshold must be greater than 0 and at most 1.")
        if self.min_chars < 3 or self.limit < 0:
            raise ValueError("Minimum length must be at least 3 and limit cannot be negative.")


def _stats() -> dict:
    return dict(rows=0, empty_text=0, short_text=0, empty_id=0, empty_group=0)


def _keys(row: Record, stats: dict, options: Options) -> dict[str, str]:
    stats["rows"] += 1
    text = normalize(row.text)
    if not text:
        stats["empty_text"] += 1
    elif len(text) < options.min_chars:
        stats["short_text"] += 1
    keys = {"exact": text}
    if options.fields.identifier:
        keys["id"] = row.identifier
    if options.fields.group:
        keys["group"] = row.group
    for key in ("id", "group"):
        if key in keys and not keys[key]:
            stats["empty_" + key] += 1
    return keys


def _best_near(index: NearIndex, text: str) -> dict | None:
    best = None
    total = 0
    for hit in index.find(text):
        total += hit.count
        if best is not None:
            difference = hit.overlap * best.size_sum - best.overlap * hit.size_sum
            if difference < 0 or (difference == 0 and hit.first > best.first):
                continue
        best = hit
    if best is None:
        return None
    return dict(
        train_row=best.first,
        cues=cues(best.text, text),
        count=total,
        score=round(2 * best.overlap / best.size_sum, 6),
        shared_trigrams=best.overlap,
        size_sum=best.size_sum,
    )


def audit(train: Path, evaluation: Path, options: Options = Options(), *,
          flags: dict[int, list[str]] | None = None) -> dict:
    """Return the same JSON-compatible report used by both CLI renderers."""
    train_stats, eval_stats = _stats(), _stats()
    digest = hashlib.sha256()

    def observed(path: Path, split: str):
        digest.update(split.encode("ascii") + b"\n")
        for number, row in enumerate(records(path, options.fields, split), 1):
            digest.update(json.dumps([row.text, row.identifier, row.group],
                                     ensure_ascii=False).encode("utf-8") + b"\n")
            yield number, row
    checks = ["exact"]
    if not options.exact_only:
        checks.append("near")
    if options.fields.identifier:
        checks.append("id")
    if options.fields.group:
        checks.append("group")
    # Each distinct nonempty key needs only its first row and total multiplicity.
    lookup: dict[str, dict[str, list[int]]] = {k: {} for k in checks if k != "near"}
    excerpts = {}
    for number, row in observed(train, "train"):
        for check, value in _keys(row, train_stats, options).items():
            if value:
                entry = lookup[check].setdefault(value, [number, 0])
                entry[1] += 1
                if options.include_examples and entry[0] == number:
                    excerpts[number] = _excerpt(row.text)

    index = None
    if not options.exact_only:
        index = NearIndex(lookup["exact"], options.min_chars, options.threshold)

    findings = []
    flagged = 0
    counts = dict.fromkeys(checks, 0)
    for number, row in observed(evaluation, "eval"):
        keys = _keys(row, eval_stats, options)
        matches = {}
        for check in checks:
            if check == "near":
                if index is not None and len(keys["exact"]) >= options.min_chars:
                    hit = _best_near(index, keys["exact"])
                    if hit:
                        matches[check] = hit
            elif keys[check] in lookup[check]:
                first, count = lookup[check][keys[check]]
                matches[check] = dict(train_row=first, count=count)
        if matches:
            flagged += 1
            if flags is not None:
                flags[number] = list(matches)
            for check in matches:
                counts[check] += 1
            if options.limit and len(findings) >= options.limit:
                continue
            finding = dict(eval_row=number, matches=matches)
            if options.include_examples:
                finding["excerpt"] = _excerpt(row.text)
                for match in matches.values():
                    match["excerpt"] = excerpts[match["train_row"]]
            findings.append(finding)

    return {
        "schema_version": 1,
        "input_id": digest.hexdigest(),
        "splitlens_version": __version__,
        "settings": {
            "checks": checks,
            "threshold": float(options.threshold),
            "min_chars": options.min_chars,
            "include_examples": options.include_examples,
            "limit": options.limit,
            "unicode_version": unicodedata.unidata_version,
        },
        "train": train_stats,
        "eval": eval_stats,
        "summary": {
            "flagged": flagged,
            "by_check": counts,
            "omitted": flagged - len(findings),
            "pruned_by_signature": index.pruned if index is not None else 0,
            "near_comparisons": index.comparisons if index is not None else 0,
            "distinct_train_texts": len(lookup["exact"]),
        },
        "findings": findings,
    }
