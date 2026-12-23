"""Read logical records without echoing their contents in diagnostics."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, TextIO


class DataError(ValueError):
    """The supplied dataset does not satisfy the selected schema."""


@dataclass(frozen=True, slots=True)
class Fields:
    text: str = "text"
    identifier: str | None = None
    group: str | None = None

    def __post_init__(self):
        chosen = [f for f in (self.text, self.identifier, self.group) if f is not None]
        if any(not f.strip() for f in chosen) or len(set(chosen)) != len(chosen):
            raise DataError("Choose distinct, nonempty field names.")


@dataclass(frozen=True, slots=True)
class Record:
    text: str
    identifier: str = ""
    group: str = ""


def _object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def _reject_constant(value):
    raise ValueError("nonstandard JSON constant")


def _objects(file: TextIO, suffix: str) -> Iterator[dict]:
    if suffix == ".csv":
        reader = csv.reader(file, strict=True)
        header = next(reader, [])
        if not header or any(not key.strip() for key in header) or len(set(header)) != len(header):
            raise DataError("CSV requires a header with unique, nonempty fields")
        for line in reader:
            if not line:
                continue
            if len(line) != len(header):
                raise DataError("CSV row width differs from the header")
            yield dict(zip(header, line))
    elif suffix == ".jsonl":
        for line in file:
            if not line.strip():
                continue
            try:
                item = json.loads(line, object_pairs_hook=_object, parse_constant=_reject_constant)
            except (ValueError, RecursionError):
                raise DataError("invalid JSON or duplicate key") from None
            if not isinstance(item, dict):
                raise DataError("expected a JSON object")
            yield item
    else:
        raise DataError("expected a .csv or .jsonl file")


def _field(row: dict, key: str | None, role: str) -> str:
    if key is None:
        return ""
    if key not in row:
        raise DataError(f"missing selected {role} field")
    value = row[key]
    if value is None:
        return ""
    if role != "text" and type(value) is int:
        return str(value)
    if not isinstance(value, str):
        raise DataError(f"invalid type for {role} field")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise DataError(f"invalid Unicode in {role} field") from None
    return value if role == "text" else value.strip()


def records(path: Path, fields: Fields, split: str) -> Iterator[Record]:
    """Rows are numbered from one, ignoring the CSV header and blank lines."""
    count = 0
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            for row in _objects(file, path.suffix.lower()):
                item = Record(
                    _field(row, fields.text, "text"),
                    _field(row, fields.identifier, "ID"),
                    _field(row, fields.group, "group"),
                )
                count += 1
                yield item
        if not count:
            raise DataError("no data records")
    except DataError as exc:
        raise DataError(f"{split} record {count + 1}: {exc}") from None
    except csv.Error:
        raise DataError(f"{split} record {count + 1}: malformed or oversized CSV field") from None
    except UnicodeDecodeError:
        raise DataError(f"{split}: expected UTF-8 input") from None
    except OSError as exc:
        raise DataError(f"Cannot read {split} input ({exc.strerror}).") from None
