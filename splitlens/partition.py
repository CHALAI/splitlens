"""Plan a holdout while keeping connected overlap components intact."""

from __future__ import annotations

import csv
import hashlib
import json
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from . import __version__
from .audit import normalize
from .near import NearIndex
from .records import DataError, _field, _objects


class NoSplitError(ValueError):
    """The requested rules leave no nonempty train/evaluation split."""


def _ratio(value, name, allow_one=False):
    if type(value) not in (int, float, Fraction):
        raise ValueError(f"Choose a numeric {name}.")
    ratio = Fraction(str(value)) if isinstance(value, float) else Fraction(value)
    if not 0 < ratio < 1 and not (allow_one and ratio == 1):
        raise ValueError(f"Invalid {name}.")
    return ratio


def _seed(value):
    if type(value) is not int or not 0 <= value < 2**32:
        raise ValueError("Seed must be an integer from 0 to 4294967295.")
    return value


def _validate_checks(options, *extra_fields):
    fields = [options.text, *extra_fields]
    fields.extend(x for x in (options.identifier, options.group, options.label) if x is not None)
    if any(not isinstance(f, str) or not f.strip() for f in fields) or len(set(fields)) < len(fields):
        raise ValueError("Choose distinct, nonempty field names.")
    if type(options.min_chars) is not int or options.min_chars < 3 or type(options.exact_only) is not bool:
        raise ValueError("Use an integer minimum length of at least 3 and a Boolean exact_only.")
    return _ratio(options.threshold, "threshold", allow_one=True)


@dataclass(frozen=True, slots=True)
class PartitionOptions:
    text: str = "text"
    identifier: str | None = None
    group: str | None = None
    label: str | None = None
    threshold: Fraction | float = Fraction(3, 4)
    min_chars: int = 12
    exact_only: bool = False
    eval_fraction: Fraction | float = 0.2
    seed: int = 73129

    def __post_init__(self):
        object.__setattr__(self, "threshold", _validate_checks(self))
        object.__setattr__(self, "eval_fraction", _ratio(self.eval_fraction, "evaluation fraction"))
        _seed(self.seed)


def _read(path, options, digest, observer=None):
    number = 1
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            for number, row in enumerate(_objects(file, path.suffix.lower()), 1):
                data = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
                digest.update(data.encode("ascii") + b"\n")
                label = _field(row, options.label, "label")
                if options.label and not label:
                    raise DataError("empty selected label")
                text = normalize(_field(row, options.text, "text"))
                identifier = _field(row, options.identifier, "ID")
                group = _field(row, options.group, "group")
                if observer is not None:
                    observer.record(number, row, text, identifier, group)
                yield text, identifier, group, label
                number += 1
    except DataError as exc:
        raise DataError(f"Input record {number}: {exc}") from None
    except csv.Error:
        raise DataError(f"Input record {number}: malformed or oversized CSV field") from None
    except UnicodeDecodeError:
        raise DataError("Expected UTF-8 input.") from None
    except RecursionError:
        raise DataError("Input nesting exceeds supported depth.") from None
    except OSError as exc:
        raise DataError(f"Cannot read partition input ({exc.strerror}).") from None


def _checks(options):
    checks = ["exact"]
    if not options.exact_only:
        checks.append("near")
    if options.identifier:
        checks.append("id")
    if options.group:
        checks.append("group")
    return checks


class _Forest:
    """Union by size. Only keep a witness when two trees actually merge."""

    def __init__(self):
        self.parent = [0]  # logical rows start at 1
        self.edges = []
        self.counts = dict.fromkeys(("exact", "id", "group", "near"), 0)

    def root(self, i):
        while self.parent[i] > 0:
            i = self.parent[i]
        return i

    def link(self, a, b, check, hit=None):
        self.counts[check] += 1
        x, y = self.root(a), self.root(b)
        if x == y:
            return
        if self.parent[x] > self.parent[y]:
            x, y = y, x
        self.parent[x] += self.parent[y]
        self.parent[y] = x
        edge = dict(a=a, b=b, check=check)
        if hit is not None:
            edge.update(score=round(2 * hit.overlap / hit.size_sum, 6),
                        shared_trigrams=hit.overlap, size_sum=hit.size_sum)
        self.edges.append(edge)

    def components(self):
        groups, edges = defaultdict(list), defaultdict(list)
        for row in range(1, len(self.parent)):
            groups[self.root(row)].append(row)
        for edge in self.edges:
            edges[self.root(edge["a"])].append(edge)
        return [(members, edges[key]) for key, members in groups.items()]


def _reachable(pools):
    """For each size, store attainable totals using only *smaller* sizes."""
    suffix = {}
    bits = 1
    for size in sorted(pools):
        suffix[size] = bits
        # Binary bundles cover every count 0..len(pool), including a remainder.
        remaining, bundle = len(pools[size]), 1
        while remaining:
            take = min(bundle, remaining)
            bits |= bits << (size * take)
            remaining -= take
            bundle *= 2
    return suffix, bits


def _nearest(bits, target, n):
    # Disallow both an empty train split and an empty holdout.
    bits &= (1 << n) - 2
    lower = (bits & ((1 << (target + 1)) - 1)).bit_length() - 1
    upper_bits = bits >> target
    upper = target + (upper_bits & -upper_bits).bit_length() - 1
    if lower < 0 or (upper_bits and upper - target < target - lower):
        return upper
    return lower


def _take_count(bits, size, count, need, proposal):
    # The suffix proves that every accepted choice has a completion.
    for distance in range(count + 1):
        for k in (proposal - distance, proposal + distance):
            if 0 <= k <= count and k * size <= need and bits >> (need - k * size) & 1:
                return k
    raise AssertionError("No completion for an attainable holdout size.")


def _choose(ids, k, histograms, selected, totals, n, target):
    """Keep mixed-label draws. Improve pure draws by convex marginal costs."""
    if not totals or k in (0, len(ids)):
        return ids[:k]
    mixed, pure = [], defaultdict(list)
    for j, index in enumerate(ids):
        counts = histograms[index]
        if len(counts) == 1:
            label, = counts
            pure[label].append((j, index))
        elif j < k:
            mixed.append(index)
    current = Counter()
    for index in mixed:
        current.update(histograms[index])
    costs = []
    for label, items in pure.items():
        size = histograms[items[0][1]][label]
        x, total = selected[label] + current[label], totals[label]
        for j, index in items:
            # Endpoint penalties encourage coverage. The secondary objective
            # is proportional to total variation for a fixed final split size.
            missed = int(x + size == total) - int(x == 0)
            error = abs((x + size) * n - target * total) - abs(x * n - target * total)
            costs.append((missed, error, j, index))
            x += size
    costs.sort()
    return mixed + [item[-1] for item in costs[:k - len(mixed)]]


def _allocate(pools, suffix, histograms, totals, n, target, seed):
    best_score, best = None, None
    for trial in range(8 if totals else 1):
        # Hashing stable integer coordinates avoids hash randomization and
        # version-specific changes to random sampling algorithms.
        def priority(i):
            key = f"{seed}/{trial}/{i}".encode("ascii")
            return int.from_bytes(hashlib.sha256(key).digest()[:8], "big")

        selected, held = Counter(), set()
        need, remaining = target, n
        for size in sorted(pools, reverse=True):
            order = sorted((priority(i), i) for i in pools[size])
            proposal = sum(r * remaining < need * 2**64 for r, _ in order)
            count = _take_count(suffix[size], size, len(order), need, proposal)
            picked = _choose([i for _, i in order], count, histograms, selected, totals, n, target)
            for i in picked:
                held.add(i)
                selected.update(histograms[i])
            need -= count * size
            remaining -= len(order) * size
        if need:
            raise AssertionError("Incomplete allocation.")
        score = (sum(selected[c] in (0, total) for c, total in totals.items()),
                 sum(abs(n * selected[c] - target * total) for c, total in totals.items()))
        if best_score is None or score < best_score:
            best_score, best = score, (held, selected)
        if score == (0, 0):
            break
    return best


class PreparedPartition:
    """A reusable graph. No raw text or raw key values are retained."""

    def __init__(self, options, input_id, groups, labels, diagnostics):
        self._options = options
        self._input_id = input_id
        self._groups = groups
        self._labels = labels
        self._diagnostics = diagnostics
        self._totals = Counter(labels) if options.label else Counter()
        self._support = Counter()
        pools = defaultdict(list)
        self._histograms = []
        for i, (members, _) in enumerate(groups):
            pools[len(members)].append(i)
            hist = Counter(labels[row - 1] for row in members) if options.label else Counter()
            self._histograms.append(hist)
            self._support.update(hist.keys())
        self._pools = pools
        self._suffix, bits = _reachable(pools)
        n = len(labels)
        self._target = max(1, min(n - 1, int(n * options.eval_fraction + Fraction(1, 2))))
        self._size = _nearest(bits, self._target, n)

    def partition(self, *, seed=None):
        """Draw a fresh assignment. Optional seed overrides the original setting."""
        opts = self._options
        seed = opts.seed if seed is None else _seed(seed)
        n, size, totals = len(self._labels), self._size, self._totals
        held, counts = _allocate(self._pools, self._suffix, self._histograms,
                                 totals, n, size, seed)
        components = []
        assignments = [None] * n
        for i, (members, links) in enumerate(self._groups):
            split = "eval" if i in held else "train"
            # The first input row is a stable, human-readable component ID.
            cid = members[0]
            components.append(dict(component=cid, rows=members.copy(), split=split,
                                   links=[edge.copy() for edge in links]))
            for num in members:
                assignments[num - 1] = dict(row=num, component=cid, split=split,
                                          label=self._labels[num - 1])
        labels = [dict(label=c, rows=t, train=t - counts[c], eval=counts[c],
                       components=self._support[c]) for c, t in totals.items()]
        tv = (sum(abs(n * counts[c] - t * size) for c, t in totals.items())
              / (2 * size * (n - size))) if totals else None
        summary = dict(rows=n, train=n - size, eval=size, target_eval=self._target,
                       eval_fraction=size / n, components=len(components),
                       largest_component=max(self._pools), linked_rows=n - len(self._pools.get(1, [])),
                       label_tv=tv, **self._diagnostics)
        summary["links"] = summary["links"].copy()
        return dict(format="splitlens/partition-v1", splitlens_version=__version__,
                    input_id=self._input_id,
                    settings=dict(checks=_checks(opts), threshold=float(opts.threshold),
                                  min_chars=opts.min_chars, eval_fraction=float(opts.eval_fraction),
                                  seed=seed, unicode_version=unicodedata.unidata_version),
                    summary=summary, warnings=_warnings(summary, labels), labels=labels,
                    components=components, assignments=assignments)


def _warnings(summary, labels):
    warnings = []
    if summary["target_eval"] != summary["eval"]:
        warnings.append("The requested row count is unreachable. Using the nearest feasible size.")
    if summary["largest_component"] * 2 >= summary["rows"] and summary["largest_component"] > 1:
        warnings.append("One component holds at least half the rows. Inspect its connecting links.")
    if summary["largest_component"] > min(summary["train"], summary["eval"]):
        warnings.append("Some components can only fit on the larger side.")
    for key in ("text", "id", "group"):
        count = summary["empty_" + key]
        if count:
            subject = "One row has an empty" if count == 1 else f"{count} rows have empty"
            value = "value" if count == 1 else "values"
            warnings.append(f"{subject} {key} {value}. Empty values create no links for this field.")
    short = summary["short_text"]
    if short:
        subject = "One text falls" if short == 1 else f"{short} texts fall"
        warnings.append(f"{subject} below the near-match length cutoff.")
    blocked = [lab["label"] for lab in labels if lab["components"] == 1]
    if len(blocked) == 1:
        warnings.append(f"All rows for {blocked[0]} belong to one component. "
                        "This label cannot appear in both splits.")
    elif blocked:
        warnings.append(f"{len(blocked)} labels each occur in just one component. "
                        "These labels cannot appear in both splits.")
    missing = [lab["label"] for lab in labels
               if lab["components"] > 1 and not min(lab["train"], lab["eval"])]
    if len(missing) == 1:
        warnings.append(f"{missing[0]} spans multiple components but appears in just one split.")
    elif missing:
        warnings.append(f"{len(missing)} labels span multiple components but appear in just one split.")
    if (summary["label_tv"] or 0) >= 0.1:
        warnings.append("Label total variation is at least 0.10. Inspect the class mix before evaluation.")
    return warnings


def _overlap_graph(path, options, observer=None):
    """Share the complete join. Observers see rows and near pairs before tree reduction."""
    digest = hashlib.sha256()
    keys = {"exact": {}, "id": {}, "group": {}}
    forest = _Forest()
    labels, codes = [], {}
    stats = dict(empty_text=0, empty_id=0, empty_group=0, short_text=0)
    rows = _read(Path(path), options, digest, observer)
    for i, (text, identifier, group, label) in enumerate(rows, 1):
        forest.parent.append(-1)
        labels.append(codes.setdefault(label, f"L{len(codes) + 1}") if label else None)
        stats["empty_text"] += not text
        stats["empty_id"] += bool(options.identifier and not identifier)
        stats["empty_group"] += bool(options.group and not group)
        stats["short_text"] += int(not options.exact_only and 0 < len(text) < options.min_chars)
        for check, key in (("exact", text), ("id", identifier), ("group", group)):
            if key:
                first = keys[check].setdefault(key, [i, 0])
                if first[1]:
                    forest.link(first[0], i, check)
                first[1] += 1
    if len(labels) < 2:
        raise ValueError("A split needs at least two input rows.")
    index = None
    if not options.exact_only:
        index = NearIndex(keys["exact"], options.min_chars, options.threshold)
        for text, (first, _) in keys["exact"].items():
            if len(text) >= options.min_chars:
                for hit in index.find(text):
                    if first < hit.first:
                        if observer is not None:
                            observer.near(text, hit)
                        forest.link(first, hit.first, "near", hit)
    groups = forest.components()
    stats.update(links=forest.counts, near_comparisons=index.comparisons if index else 0,
                 pruned_by_signature=index.pruned if index else 0)
    return digest.hexdigest(), groups, labels, stats


def prepare(path: Path, options: PartitionOptions = PartitionOptions()) -> PreparedPartition:
    """Discover all protected links once, retaining only the witness forest."""
    input_id, groups, labels, stats = _overlap_graph(path, options)
    if len(groups) < 2:
        raise NoSplitError("All rows form one connected component. No nonempty protected split exists.")
    return PreparedPartition(options, input_id, groups, labels, stats)


def partition(path: Path, options: PartitionOptions = PartitionOptions()) -> dict:
    """Plan a train/evaluation partition of UTF-8 CSV or JSONL records."""
    return prepare(path, options).partition()
