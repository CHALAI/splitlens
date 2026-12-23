"""Bind human decisions to the exact queue, without storing source text or paths."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path

from .records import _object


def report_id(report: dict) -> str:
    canonical = json.dumps(report, sort_keys=True, ensure_ascii=False,
                           separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def read_decisions(path: Path, report: dict) -> dict[int, str]:
    try:
        saved = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_object)
    except (ValueError, RecursionError):
        raise ValueError("Invalid review JSON or repeated field.") from None
    if not isinstance(saved, dict) or set(saved) != {
        "format", "report_id", "total_flagged", "queue_size", "decisions"
    } or saved["format"] != "splitlens/review-v1":
        raise ValueError("Expected a SplitLens v1 review.")
    allowed = {f["eval_row"] for f in report["findings"]}
    if (saved["report_id"] != report_id(report)
            or type(saved["queue_size"]) is not int or saved["queue_size"] != len(allowed)
            or type(saved["total_flagged"]) is not int
            or saved["total_flagged"] != report["summary"]["flagged"]):
        raise ValueError("Review mismatch. Check input order, options and SplitLens version.")
    if not isinstance(saved["decisions"], list):
        raise ValueError("Expected a list of review decisions.")
    result = {}
    for item in saved["decisions"]:
        if not isinstance(item, dict) or set(item) != {"eval_row", "decision", "note"}:
            raise ValueError("Invalid review entry.")
        row, note = item["eval_row"], item["note"]
        if type(row) is not int or row not in allowed or row in result:
            raise ValueError("Review contains an unknown or repeated row.")
        if item["decision"] not in ("exclude", "keep", "unsure"):
            raise ValueError("Unknown decision.")
        if not isinstance(note, str) or len(note.encode("utf-16-le")) > 4000:
            raise ValueError("Review note must fit within 2,000 UTF-16 code units.")
        result[row] = item["decision"]
    return result


def manifest(report: dict, flags: dict[int, list[str]], decisions: dict[int, str]) -> Iterator[str]:
    """Stream a status per logical record. Never infer a decision from a flag."""
    reviewed_queue = {hit["eval_row"] for hit in report["findings"]}
    for row in range(1, report["eval"]["rows"] + 1):
        checks = flags.get(row, [])
        state = "unflagged"
        if checks:
            state = "pending" if row in reviewed_queue else "omitted"
        yield json.dumps({"eval_row": row, "checks": checks,
                          "decision": decisions.get(row, state)}) + "\n"
