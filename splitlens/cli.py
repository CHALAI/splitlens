"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from collections.abc import Iterable
from fractions import Fraction
from pathlib import Path

from . import __version__
from .audit import Options, audit
from .records import Fields
from .review import manifest, read_decisions
from .render import html_report, terminal


def _threshold(value: str) -> Fraction:
    if not re.fullmatch(r"(?:[01](?:\.\d{0,6})?|\.\d{1,6})", value):
        raise argparse.ArgumentTypeError("use a decimal with up to six places, e.g. 0.75")
    return Fraction(value)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="splitlens", description="Audit train/eval overlap locally in UTF-8 CSV or JSONL.",
        epilog="Build a grouped split with splitlens partition --help, a future holdout "
               "with splitlens temporal --help, or replay either with splitlens verify --help. "
               "Compare text rules with splitlens bridges --help and rank individual texts "
               "with splitlens impact --help."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--train", required=True, type=Path, help="training input")
    parser.add_argument("--eval", required=True, type=Path, help="evaluation input")
    parser.add_argument("--text", default="text", help="text field in both splits (default: text)")
    parser.add_argument("--id", help="also check shared example IDs in this field")
    parser.add_argument("--group", help="also check shared group keys in this field")
    parser.add_argument("--threshold", type=_threshold, default=Fraction(3, 4),
                        help="inclusive trigram Dice threshold (default: 0.75)")
    parser.add_argument("--min-chars", type=int, default=12,
                        help="minimum normalized length for near matching (default: 12)")
    parser.add_argument("--exact-only", action="store_true",
                        help="skip near matching, keeping requested ID and group checks")
    parser.add_argument("--limit", type=int, default=250,
                        help="first N flagged rows in reports, 0 for all (default: 250)")
    parser.add_argument("--top-k", type=int, default=1,
                        help="distinct near matches to show per row, 1 to 25 (default: 1)")
    parser.add_argument("--include-examples", action="store_true",
                        help="include sensitive 160-character text excerpts in reports")
    parser.add_argument("--json", type=Path, help="write JSON report to file")
    parser.add_argument("--html", type=Path, help="write self-contained HTML report to file")
    parser.add_argument("--review", type=Path, help="load human decisions for this exact report")
    parser.add_argument("--manifest", type=Path, help="write JSONL statuses for every evaluation row")
    parser.add_argument("--fail-on", choices=("none", "any", "exact", "near", "id", "group"),
                        default="none", help="return 1 on selected findings (default: none)")
    return parser


def _validate_outputs(args) -> None:
    paths = [args.train, args.eval]
    if args.review is not None:
        if args.manifest is None:
            raise ValueError("--review requires --manifest.")
        paths.append(args.review)
    for output in [args.json, args.html, args.manifest]:
        if output is None:
            continue
        if output.is_symlink() or (output.exists() and not output.is_file()):
            raise ValueError("Use a regular file for each report.")
        if any(parent.exists() and not parent.is_dir() for parent in output.parents):
            raise ValueError("A report directory is already occupied by a file.")
        destination = output.resolve()
        for other in paths:
            resolved = other.resolve()
            if destination in resolved.parents or resolved in destination.parents:
                raise ValueError("Report paths cannot contain each other or an input.")
            same_file = other.exists() and output.exists() and output.samefile(other)
            if resolved == destination or same_file:
                raise ValueError("Report paths must differ from inputs and each other.")
        paths.append(output)


def _write(path: Path, content: str | Iterable[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as temp:
        tmp = Path(temp.name)
        try:
            if isinstance(content, str):
                temp.write(content)
            else:
                temp.writelines(content)
            temp.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "impact":
        from .impact import main as impact_main
        return impact_main(argv[1:])
    if argv and argv[0] == "bridges":
        from .bridges import main as bridges_main
        return bridges_main(argv[1:])
    if argv and argv[0] in ("partition", "temporal", "verify"):
        from .partition_cli import run
        return run(argv[0], argv[1:])
    args = _parser().parse_args(argv)
    try:
        options = Options(
            Fields(args.text, args.id, args.group), args.threshold, args.min_chars,
            args.exact_only, args.include_examples, args.limit, args.top_k,
        )
        if ((args.fail_on == "near" and args.exact_only)
                or (args.fail_on == "id" and not args.id)
                or (args.fail_on == "group" and not args.group)):
            raise ValueError("--fail-on requires the corresponding check to be enabled.")
        _validate_outputs(args)
        flags = {} if args.manifest else None
        report = audit(args.train, args.eval, options, flags=flags)
        if flags is not None:
            decisions = read_decisions(args.review, report) if args.review else {}
            _write(args.manifest, manifest(report, flags, decisions))
        if args.json:
            _write(args.json, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        if args.html:
            _write(args.html, html_report(report))
    except MemoryError:
        print("splitlens: out of memory. Try --exact-only or reduce --limit and input size.",
              file=sys.stderr)
        return 2
    except (ValueError, OSError, RuntimeError) as exc:
        message = exc.strerror if isinstance(exc, OSError) else str(exc)
        print(f"splitlens: {message}", file=sys.stderr)
        return 2

    print(terminal(report))
    summary = report["summary"]
    if args.fail_on == "any":
        return int(summary["flagged"] > 0)
    return int(summary["by_check"].get(args.fail_on, 0) > 0)
