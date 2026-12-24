"""Write a grouped or temporal split to a new directory, or replay a saved run."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
import tempfile
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path
from typing import Iterator, TextIO

from . import __version__
from .audit import Options, audit
from .cli import _threshold
from .partition import PartitionOptions, partition
from .partition_view import partition_html
from .records import Fields
from .temporal import TemporalOptions, check_windows, temporal
from .temporal_view import temporal_html


def _parser(command: str) -> argparse.ArgumentParser:
    verifying = command == "verify"
    timed = command == "temporal"
    descriptions = {
        "verify": "Rebuild the split from its settings and compare every output byte.",
        "temporal": "Keep all future evaluation records and measure overlap with earlier training.",
        "partition": "Keep linked records together, save the splits and audit them again.",
    }
    parser = argparse.ArgumentParser(
        prog=f"splitlens {command}", description=descriptions[command],
        allow_abbrev=False,
    )
    parser.add_argument("--input", type=Path, required=True, help="original UTF-8 CSV or JSONL")
    parser.add_argument("--out", type=Path, required=True,
                        help="existing split directory" if verifying else "new split directory")
    if verifying:
        parser.add_argument("--report-sha256", help="pin the original report digest from the run")
    else:
        parser.add_argument("--text", default="text", help="text field (default: text)")
        parser.add_argument("--id", help="link rows with the same nonempty ID")
        parser.add_argument("--group", help="link rows with the same nonempty group")
        parser.add_argument("--label", help="report class drift" if timed else
                            "try to balance this class field across splits")
        parser.add_argument("--threshold", type=_threshold, default=Fraction(3, 4),
                            help="inclusive near-match Dice cutoff (default: 0.75)")
        parser.add_argument("--min-chars", type=int, default=12,
                            help="minimum normalized length for near matching (default: 12)")
        parser.add_argument("--exact-only", action="store_true",
                            help="skip near checks, retaining ID and group constraints")
    if timed:
        parser.add_argument("--time", required=True, help="date or timestamp field")
        parser.add_argument("--cutoff", required=True,
                            help="first evaluation instant, YYYY-MM-DD (UTC) or "
                            "YYYY-MM-DDTHH:MM:SS[.ffffff] with Z or ±HH:MM")
        parser.add_argument("--gap-days", type=int, default=0,
                            help="exclude this many whole days immediately before the cutoff (default: 0)")
        parser.add_argument("--purge", action="store_true",
                            help="remove training rows linked to evaluation, including via gap rows")
    elif not verifying:
        parser.add_argument("--eval-fraction", type=float, default=0.2,
                            help="target evaluation share between 0 and 1 (default: 0.2)")
        parser.add_argument("--seed", type=int, default=73129, help="32-bit unsigned split seed (default: 73129)")
    return parser


def _digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def _raw_rows(stream: TextIO, suffix: str) -> Iterator[str]:
    """Keep complete records, including original quotes, decimals and line endings."""
    if suffix == ".jsonl":
        yield from (line for line in stream if line.strip())
        return

    # csv.reader consumes exactly the lines spanned by a single logical record.
    pending = []

    def lines():
        for line in stream:
            pending.append(line)
            yield line

    for values in csv.reader(lines(), strict=True):
        if values:
            yield "".join(pending)
        pending.clear()


def _materialize(source: Path, report: dict, folder: Path) -> tuple[Path, Path, Path]:
    suffix = source.suffix.lower()
    train, evaluation = (folder / (name + suffix) for name in ("train", "eval"))
    assignments = folder / "assignments.jsonl"
    with (source.open(encoding="utf-8-sig", newline="") as src,
          train.open("x", encoding="utf-8", newline="") as left,
          evaluation.open("x", encoding="utf-8", newline="") as right,
          assignments.open("x", encoding="utf-8", newline="") as log):
        outputs = {"train": left, "eval": right}
        excluded = {"gap", "purged"} if report["format"] == "splitlens/temporal-v1" else set()
        records = _raw_rows(src, suffix)
        if suffix == ".csv":
            header = next(records)
            left.write(header)
            right.write(header)
        for i, (record, assignment) in enumerate(zip(records, report["assignments"], strict=True), 1):
            split = assignment["split"]
            if assignment["row"] != i or (split not in outputs and split not in excluded):
                raise ValueError("Unexpected assignment order or split.")
            if split in outputs:
                outputs[split].write(record)
            log.write(json.dumps(assignment, sort_keys=True) + "\n")
    return train, evaluation, assignments


def _build(source: Path, folder: Path, options: PartitionOptions | TemporalOptions) -> dict:
    digest = _digest(source)
    timed = isinstance(options, TemporalOptions)
    render = temporal_html if timed else partition_html
    report = temporal(source, options) if timed else partition(source, options)
    train, evaluation, assignments = _materialize(source, report, folder)
    if _digest(source) != digest:
        raise ValueError("Input changed during partitioning. Retry with an immutable copy.")
    # Exercise the same file parsers and overlap checks as an independent user.
    checks = Options(Fields(options.text, options.identifier, options.group),
                     options.threshold, options.min_chars, options.exact_only, limit=1)
    if timed:
        check_windows(train, evaluation, options)
        flags = {}
        result = audit(train, evaluation, checks, flags=flags)
        expected = report["after"]
        if any(result["summary"][k] != expected[k] for k in ("flagged", "by_check")):
            raise ValueError("Re-audit disagrees with predicted temporal overlap.")
        held = (r for r in report["assignments"] if r["split"] == "eval")
        for i, row in enumerate(held, 1):
            matches = {} if options.purge else row["matches"]
            if set(flags.get(i, ())) != set(matches):
                raise ValueError("Re-audit found different temporal matches.")
    else:
        result = audit(train, evaluation, checks)
        if result["summary"]["flagged"] or any(result["summary"]["by_check"].values()):
            raise ValueError("Re-audit found cross-split overlap. No split was published.")
    settings = ("checks", "min_chars", "threshold", "unicode_version")
    if any(result["settings"][s] != report["settings"][s] for s in settings):
        raise ValueError("Re-audit settings disagree with the partition.")
    if set(result["summary"]["by_check"]) != set(report["settings"]["checks"]):
        raise ValueError("Re-audit omitted a required check.")
    if any(result[key]["rows"] != report["summary"][key] for key in ("train", "eval")):
        raise ValueError("Re-audit row counts disagree with the assignment.")
    command = asdict(options)
    command["threshold"] = float(options.threshold)
    if not timed:
        command["eval_fraction"] = float(options.eval_fraction)
    report.update(
        source_sha256=digest,
        command=command,
        artifacts={p.name: _digest(p) for p in (train, evaluation, assignments)},
        audit=result,
    )
    (folder / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                                        encoding="utf-8", newline="")
    (folder / "report.html").write_text(render(report), encoding="utf-8", newline="")
    return report


def _publish(args, command) -> dict:
    out = args.out
    if os.path.lexists(out):
        raise ValueError("Output already exists. Choose a new directory.")
    common = dict(text=args.text, identifier=args.id, group=args.group, label=args.label,
                  threshold=args.threshold, min_chars=args.min_chars, exact_only=args.exact_only)
    if command == "temporal":
        options = TemporalOptions(**common, time=args.time, cutoff=args.cutoff,
                                  gap_days=args.gap_days, purge=args.purge)
    else:
        options = PartitionOptions(**common, eval_fraction=args.eval_fraction, seed=args.seed)
    out.parent.mkdir(parents=True, exist_ok=True)
    # Use a sibling to keep rename on one filesystem. A failed build leaves no target.
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".splitlens-") as tmp:
        stage = Path(tmp) / "output"
        stage.mkdir(mode=0o700)
        report = _build(args.input, stage, options)
        if os.path.lexists(out):
            raise ValueError("Output already exists. Choose a new directory.")
        stage.rename(out)
    return report


def _read_settings(saved: Path, source: Path) -> PartitionOptions | TemporalOptions:
    try:
        data = json.loads(saved.read_bytes())
        formats = {"splitlens/partition-v1": PartitionOptions, "splitlens/temporal-v1": TemporalOptions}
        if not isinstance(data, dict):
            raise ValueError
        cls = formats[data["format"]]
        settings = data["command"]
        if type(settings["threshold"]) is not float:
            raise ValueError
        if cls is PartitionOptions and type(settings["eval_fraction"]) is not float:
            raise ValueError
        settings["threshold"] = Fraction(str(settings["threshold"]))
        options = cls(**settings)
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        raise ValueError("Invalid partition report or settings.") from None
    if data.get("splitlens_version") != __version__:
        raise ValueError("Replay requires the original SplitLens version.")
    if data.get("source_sha256") != _digest(source):
        raise ValueError("Source bytes differ from the original input.")
    return options


def _verify(args) -> dict:
    folder = args.out
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Expected the original split directory.")
    files = ("report.json", "report.html", "assignments.jsonl",
             "train" + args.input.suffix.lower(), "eval" + args.input.suffix.lower())
    for name in files:
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing or unsafe file {name}.")
    saved = folder / "report.json"
    if args.report_sha256 is not None and _digest(saved) != args.report_sha256:
        raise ValueError("Report digest differs from the expected value.")
    options = _read_settings(saved, args.input)
    with tempfile.TemporaryDirectory(prefix="splitlens-verify-") as tmp:
        scratch = Path(tmp)
        report = _build(args.input, scratch, options)
        for name in files:
            if _digest(scratch / name) != _digest(folder / name):
                raise ValueError(f"Replay differs in {name}. Check data, settings and versions.")
    return report


def run(command: str, argv: list[str]) -> int:
    args = _parser(command).parse_args(argv)
    try:
        if not args.input.is_file() or args.input.suffix.lower() not in (".csv", ".jsonl"):
            raise ValueError("Expected a regular .csv or .jsonl input.")
        report = _verify(args) if command == "verify" else _publish(args, command)
        digest = _digest(args.out / "report.json")
    except MemoryError:
        print("splitlens: out of memory while building or checking the split.", file=sys.stderr)
        return 2
    except (ValueError, OSError, RuntimeError, csv.Error, StopIteration, OverflowError) as exc:
        message = exc.strerror if isinstance(exc, OSError) else str(exc)
        print(f"splitlens: {message}", file=sys.stderr)
        return 2
    counts = report["summary"]
    action = "Verified" if command == "verify" else "Created"
    if report["format"] == "splitlens/temporal-v1":
        print(f"{counts['train_before']} eligible train / {counts['gap']} in gap / "
              f"{counts['purged']} purged. Before purge, {counts['exposed_eval']} evaluation "
              f"rows connected ({report['before']['flagged']} directly, {counts['indirect_eval']} "
              "only indirectly).")
    flagged = report["audit"]["summary"]["flagged"]
    print(f"{action} {counts['train']} train / {counts['eval']} eval "
          f"across {counts['components']} components. Re-audit found {flagged} flagged rows.")
    for warning in report["warnings"]:
        print("Warning:", warning, file=sys.stderr)
    print("Report SHA-256", digest)
    return 0
