"""Hold out every future row and measure its links to eligible training data."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path
import re
import unicodedata

from . import __version__
from .partition import NoSplitError, _checks, _overlap_graph, _validate_checks
from .records import DataError, _field, _objects


_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_STAMP = re.compile(_DATE.pattern + r"T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?"
                    r"(?:Z|[+-][0-9]{2}:[0-5][0-9])")


def _utc(value: str, role: str) -> datetime:
    # No implicit system timezone. Bound precision before parsing so distinct
    # instants can never collapse onto a boundary through silent truncation.
    try:
        if isinstance(value, str):
            if _DATE.fullmatch(value):
                return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
            if _STAMP.fullmatch(value):
                fmt = "%Y-%m-%dT%H:%M:%S" + (".%f" if "." in value else "") + "%z"
                return datetime.strptime(value, fmt).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        pass
    raise DataError(f"Invalid {role}. Use YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS[.ffffff] "
                    "with Z or an explicit ±HH:MM offset.")


def _stamp(instant):
    return instant.isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class TemporalOptions:
    time: str
    cutoff: str
    gap_days: int = 0
    purge: bool = False
    text: str = "text"
    identifier: str | None = None
    group: str | None = None
    label: str | None = None
    threshold: Fraction | float = Fraction(3, 4)
    min_chars: int = 12
    exact_only: bool = False

    def __post_init__(self):
        object.__setattr__(self, "threshold", _validate_checks(self, self.time))
        if type(self.gap_days) is not int or self.gap_days < 0 or type(self.purge) is not bool:
            raise ValueError("Use a nonnegative integer gap in days and a Boolean purge.")
        self.boundaries()

    def boundaries(self) -> tuple[datetime, datetime]:
        """Return the exclusive training end and inclusive evaluation start in UTC."""
        end = _utc(self.cutoff, "cutoff")
        try:
            return end - timedelta(days=self.gap_days), end
        except OverflowError:
            raise ValueError("The gap extends outside the supported date range.") from None


class _Exposure:
    """Keep direct witnesses even when an earlier link already joined two rows."""

    def __init__(self, options):
        self.field = options.time
        self.start, self.end = options.boundaries()
        self.windows = [None]  # logical row numbers start at 1
        self.train = {"exact": {}, "id": {}, "group": {}}
        self.evaluation = {}
        self.near_enabled = not options.exact_only
        self.best = {}

    def record(self, number, row, text, identifier, group):
        instant = _utc(_field(row, self.field, "time"), "time")
        values = dict(exact=text, id=identifier, group=group)
        if instant < self.start:
            self.windows.append("train")
            for key, value in values.items():
                if value:
                    self.train[key].setdefault(value, number)
        elif instant >= self.end:
            self.windows.append("eval")
            self.evaluation[number] = values
            if self.near_enabled:
                self.best[text] = None
        else:
            self.windows.append("gap")

    def near(self, text, hit):
        # The join emits an unordered pair once. Either text can occur in
        # *both* windows. Rank by unrounded Dice, then earliest source row.
        for query, candidate in ((text, hit.text), (hit.text, text)):
            if query not in self.best:
                continue
            row = self.train["exact"].get(candidate)
            if row is None:
                continue
            previous = self.best.get(query)
            if previous is not None:
                overlap, size, first = previous
                diff = hit.overlap * size - overlap * hit.size_sum
                if diff < 0 or (diff == 0 and row >= first):
                    continue
            self.best[query] = (hit.overlap, hit.size_sum, row)

    def witnesses(self, row):
        """Record a representative per check, including redundant near evidence."""
        if row not in self.evaluation:
            return dict(matches={})
        keys = self.evaluation[row]
        matches = {k: self.train[k][v] for k, v in keys.items() if v in self.train[k]}
        best = self.best.get(keys["exact"])
        if best is None:
            return dict(matches=matches)
        overlap, size, first = best
        matches["near"] = first
        return dict(matches=matches, near=dict(score=round(2 * overlap / size, 6),
                                              shared_trigrams=overlap, size_sum=size))


def check_windows(train: Path, evaluation: Path, options: TemporalOptions) -> None:
    """Reparse the materialized times independently of the assignment log."""
    start, end = options.boundaries()
    for path in (train, evaluation):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in _objects(stream, path.suffix.lower()):
                instant = _utc(_field(row, options.time, "time"), "time")
                if (path == train and instant >= start) or (path == evaluation and instant < end):
                    raise ValueError("Re-audit found a record outside its time window.")


def _labels(assignments, summary):
    codes = {}
    for item in assignments:
        code = item["label"]
        if code is not None:
            if code not in codes:
                codes[code] = dict(label=code, rows=0, train_before=0, train=0,
                                   eval=0, gap=0, purged=0)
            counts = codes[code]
            counts["rows"] += 1
            counts[item["split"]] += 1
            counts["train_before"] = counts["train"] + counts["purged"]
    for key, training in (("label_tv_before", "train_before"), ("label_tv", "train")):
        m, n = summary[training], summary["eval"]
        delta = sum(abs(c[training] * n - c["eval"] * m) for c in codes.values())
        summary[key] = delta / (2 * m * n) if codes else None
    return list(codes.values())


def _warnings(summary, labels):
    warnings = []
    indirect = summary["indirect_eval"]
    if 2 * indirect > summary["exposed_eval"]:
        subject = "One evaluation row links" if indirect == 1 else f"{indirect:,} evaluation rows link"
        warnings.append(
            f"{subject} to training only indirectly. "
            f"Components spanning both windows cover {summary['at_risk_train']:,} of "
            f"{summary['train_before']:,} eligible training rows ({summary['at_risk_fraction']:.1%}). "
            "Inspect the chains before using this split."
        )
    if summary["at_risk_train"] and not summary["purged"]:
        warnings.append("Training and evaluation share connected components. "
                        "Review the links before interpreting scores.")
    if summary["purged"]:
        warnings.append("Purging uses future links to select training rows. "
                        "Compare with a chronological run to assess this selection effect.")
    for field in ("text", "id", "group"):
        count = summary["empty_" + field]
        if count:
            warnings.append(f"Empty {field} values create no links for this field ({count} rows).")
    if summary["short_text"]:
        warnings.append(f"Below the near-match length cutoff ({summary['short_text']} rows).")
    missing = sum(bool(c["eval"]) and not c["train"] for c in labels)
    if missing:
        subject = "One evaluation class is" if missing == 1 else f"{missing} evaluation classes are"
        warnings.append(f"{subject} absent from the final training split.")
    if (summary["label_tv"] or 0) >= 0.1:
        warnings.append("Final label total variation is at least 0.10. Inspect the class mix.")
    return warnings


def temporal(path: Path, options: TemporalOptions) -> dict:
    """Plan a chronological split. Input order need not be chronological."""
    observed = _Exposure(options)
    input_id, groups, labels, stats = _overlap_graph(path, options, observed)
    checks = _checks(options)
    assignments = [None] * len(labels)
    components = []
    crossing = 0
    for rows, links in groups:
        windows = {observed.windows[i] for i in rows}
        exposed = {"train", "eval"} <= windows
        crossing += exposed
        components.append(dict(component=rows[0], rows=rows, links=links))
        for i in rows:
            split = observed.windows[i]
            if options.purge and exposed and split == "train":
                split = "purged"
            assignments[i - 1] = dict(row=i, component=rows[0], split=split, exposed=exposed,
                                      label=labels[i - 1], **observed.witnesses(i))

    counts = Counter(a["split"] for a in assignments)
    affected = Counter(a["split"] for a in assignments if a["exposed"])
    if not counts["eval"]:
        raise NoSplitError("No evaluation rows on or after the cutoff.")
    if not counts["train"]:
        if counts["purged"]:
            raise NoSplitError("Purging removes all eligible training rows.")
        raise NoSplitError("No training rows before the cutoff and gap.")
    summary = dict(rows=len(labels), train_before=counts["train"] + counts["purged"],
                   train=counts["train"], eval=counts["eval"], gap=counts["gap"],
                   purged=counts["purged"], at_risk_train=affected["train"] + affected["purged"],
                   exposed_eval=affected["eval"], crossing_components=crossing,
                   components=len(groups), largest_component=max(len(g[0]) for g in groups), **stats)
    classes = _labels(assignments, summary)
    direct = Counter(check for a in assignments for check in a["matches"])
    before = dict(flagged=sum(bool(a["matches"]) for a in assignments),
                  by_check={check: direct[check] for check in checks})
    summary["indirect_eval"] = summary["exposed_eval"] - before["flagged"]
    summary["at_risk_fraction"] = summary["at_risk_train"] / summary["train_before"]
    # Every direct witness is necessarily in the same component. The CLI
    # independently reopens the actual exported files to verify this prediction.
    after = dict(flagged=0 if options.purge else before["flagged"],
                 by_check={check: 0 if options.purge else direct[check] for check in checks})
    settings = dict(checks=checks, threshold=float(options.threshold), min_chars=options.min_chars,
                    unicode_version=unicodedata.unidata_version, cutoff=_stamp(observed.end),
                    train_before=_stamp(observed.start), gap_days=options.gap_days, purge=options.purge)
    return dict(format="splitlens/temporal-v1", splitlens_version=__version__, input_id=input_id,
                settings=settings, summary=summary, warnings=_warnings(summary, classes),
                before=before, after=after, labels=classes, components=components,
                assignments=assignments)
