"""Measure how exact texts shared across groups affect a chronological split."""

from __future__ import annotations

import argparse
from bisect import bisect_left
from collections import defaultdict
import hashlib
from html import escape
import json
from pathlib import Path
import sys
import unicodedata

from . import __version__
from .partition import NoSplitError, _Forest, _read
from .records import _field
from .temporal import TemporalOptions, _stamp, _utc


_POLICIES = (("group_only", 1), ("le2", 2), ("le3", 3), ("le5", 5), ("le10", 10), ("all", None))


class _Index:
    """Collapse the fixed group links first. Each missing group gets its own node."""

    def __init__(self, field):
        self.field = field
        self.groups = {}
        self.times = defaultdict(list)
        self.first = {}
        self.bridges = {}
        self.empty_group = self.empty_text = self.rows = 0

    def record(self, number, row, text, identifier, group):
        instant = _utc(_field(row, self.field, "time"), "time")
        self.rows += 1
        self.empty_group += not group
        self.empty_text += not text
        # Nonempty keys are strings, so integer row numbers cannot collide.
        node = self.groups.setdefault(group or number, len(self.groups) + 1)
        self.observe(number, node, instant, row)
        if text:
            # Most texts occur in one group. Allocate a witness map only
            # when a second distinct group actually uses this text.
            first, row_number = self.first.setdefault(text, (node, number))
            if first != node:
                self.bridges.setdefault(text, {first: row_number}).setdefault(node, number)

    def observe(self, number, node, instant, row):
        self.times[node].append(instant)


def _read_index(path, options, index):
    digest = hashlib.sha256()
    for _ in _read(Path(path), options, digest, index):
        pass
    if index.rows < 2:
        raise ValueError("A split needs at least two input rows.")
    index.first.clear()
    index.groups.clear()
    return digest.hexdigest()


def _policies(times, links):
    # Fanout is fixed in the original group graph. Add whole text classes in
    # ascending order, even if earlier links made some unions redundant.
    forest = _Forest()
    forest.parent.extend([-1] * len(times))
    components = None
    enabled = 0
    for policy, limit in _POLICIES:
        before = enabled
        while enabled < len(links) and (limit is None or len(links[enabled]) <= limit):
            nodes = iter(links[enabled])
            first = next(nodes)
            for node in nodes:
                forest.link(first, node, "exact")
            enabled += 1
        if components is None or enabled != before:
            components = defaultdict(list)
            for node, instants in times.items():
                components[forest.root(node)].extend(instants)
            for instants in components.values():
                instants.sort()
        stats = dict(policy=policy, max_groups=limit, bridge_texts=enabled,
                     components=len(components), largest_component=max(map(len, components.values())))
        yield stats, components.values()


def _measure(components, start, end):
    train = evaluation = risk = exposed = crossing = 0
    for instants in components:
        earlier = bisect_left(instants, start)
        later = len(instants) - bisect_left(instants, end)
        train += earlier
        evaluation += later
        if earlier and later:
            risk += earlier
            exposed += later
            crossing += 1
    if not evaluation:
        raise NoSplitError("No evaluation rows on or after the cutoff.")
    if not train:
        raise NoSplitError("No training rows before the cutoff and gap.")
    return dict(train_before=train, eval=evaluation, at_risk_train=risk, exposed_eval=exposed,
                at_risk_fraction=risk / train, exposed_fraction=exposed / evaluation,
                crossing_components=crossing)


def bridge_sweep(path: Path, *, time: str, group: str, cutoffs, text: str = "text",
                 gap_days: int = 0) -> list[dict]:
    """Read once and reuse the six component graphs for all cutoffs, in input order."""
    if not group:
        raise ValueError("Choose a group field.")
    options = [TemporalOptions(time=time, group=group, text=text, cutoff=cut,
                               gap_days=gap_days, exact_only=True) for cut in cutoffs]
    if not options:
        raise ValueError("Supply at least one cutoff.")
    windows = [opt.boundaries() for opt in options]
    index = _Index(time)
    input_id = _read_index(path, options[0], index)
    links = sorted(index.bridges.values(), key=len)
    index.bridges.clear()
    # Stable ties use the first source occurrence. Each witness represents
    # a different original group, even when a group repeats the text.
    top = sorted(links, key=lambda m: (-len(m), next(iter(m.values()))))[:10]
    reports = []
    for start, end in windows:
        settings = dict(cutoff=_stamp(end), train_before=_stamp(start), gap_days=gap_days,
                        unicode_version=unicodedata.unidata_version)
        summary = dict(rows=index.rows, empty_text=index.empty_text, empty_group=index.empty_group,
                       bridge_texts=len(links))
        examples = [dict(groups=len(m), rows=list(m.values())[:8]) for m in top]
        reports.append(dict(format="splitlens/bridges-v1", splitlens_version=__version__,
                            input_id=input_id, settings=settings, summary=summary,
                            policies=[], top_bridges=examples))
    for stats, components in _policies(index.times, links):
        for report, window in zip(reports, windows):
            metrics = _measure(components, *window)
            if not report["policies"]:
                train, held = metrics["train_before"], metrics["eval"]
                report["summary"].update(train_before=train, eval=held, gap=index.rows - train - held)
            report["policies"].append(dict(stats, **metrics))
    return reports


def bridges(path: Path, *, time: str, group: str, cutoff: str, text: str = "text",
            gap_days: int = 0) -> dict:
    """Compare group-only through unrestricted group and exact text connectivity."""
    return bridge_sweep(path, time=time, group=group, cutoffs=[cutoff], text=text, gap_days=gap_days)[0]


def _name(policy):
    limit = policy["max_groups"]
    if limit == 1:
        return "Groups only"
    return "All exact texts" if limit is None else f"Up to {limit:d} groups"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     epilog="Rank individual texts with splitlens impact --help.")
    parser.add_argument("--input", type=Path, required=True, help="CSV or JSONL source")
    parser.add_argument("--time", required=True, help="date or timestamp field")
    parser.add_argument("--group", required=True, help="group field")
    parser.add_argument("--text", default="text", help="text field (default: text)")
    parser.add_argument("--cutoff", required=True, help="inclusive start of evaluation")
    parser.add_argument("--gap-days", type=int, default=0, help="whole days to exclude before cutoff")
    parser.add_argument("--json", type=Path, help="new JSON report")
    parser.add_argument("--html", type=Path, help="new standalone HTML report")
    args = parser.parse_args(argv)
    try:
        outputs = [p for p in (args.json, args.html) if p is not None]
        if not outputs:
            raise ValueError("Choose --json, --html or both.")
        for path in outputs:
            if path.exists() or path.is_symlink() or not path.parent.is_dir():
                raise ValueError("Choose new report names in existing directories.")
        if len(set(p.resolve() for p in outputs)) != len(outputs):
            raise ValueError("Choose distinct output paths.")
        if not args.input.is_file() or args.input.suffix.lower() not in (".csv", ".jsonl"):
            raise ValueError("Expected a regular .csv or .jsonl input.")
        report = bridges(args.input, time=args.time, group=args.group, cutoff=args.cutoff,
                         text=args.text, gap_days=args.gap_days)
        if args.json:
            with args.json.open("x", encoding="utf-8", newline="\n") as output:
                print(json.dumps(report, indent=2), file=output)
        if args.html:
            with args.html.open("x", encoding="utf-8", newline="\n") as output:
                output.write(bridges_html(report))
    except (ValueError, OSError, RuntimeError) as error:
        message = error.strerror if isinstance(error, OSError) else str(error)
        print("splitlens:", message, file=sys.stderr)
        return 2
    print("Counterfactuals only. All group links and source rows are preserved.")
    for row in report["policies"]:
        print(f'{_name(row):16} {row["at_risk_train"]}/{row["train_before"]} training at risk, '
              f'{row["exposed_eval"]}/{row["eval"]} evaluation exposed, '
              f'largest component {row["largest_component"]}')
    return 0


def _bar(count, fraction):
    return (f'<b>{count:,}</b> · {fraction:.1%}'
            f'<div class="track"><i style="width:{fraction * 100:.6f}%"></i></div>')


def bridges_html(report):
    """Render a self-contained comparison without record values or scripts."""
    summary, settings = report["summary"], report["settings"]
    policies = report["policies"]
    first, last = policies[0], policies[-1]
    rows = []
    for row in policies:
        rows.append(f"""<tr><th scope="row">{_name(row)}</th>
        <td data-label="Texts linking groups">{row["bridge_texts"]:,}</td>
        <td data-label="Training at risk">{_bar(row["at_risk_train"], row["at_risk_fraction"])}</td>
        <td class="eval" data-label="Evaluation exposed">{_bar(row["exposed_eval"], row["exposed_fraction"])}</td>
        <td data-label="Largest component (rows)">{row["largest_component"]:,}</td></tr>""")
    examples = []
    for item in report["top_bridges"]:
        witnesses = ", ".join(f"{i:d}" for i in item["rows"])
        examples.append(f'<li><b>{item["groups"]:,} groups</b> · Rows {witnesses}</li>')
    review = ("<ol>" + "".join(examples) + "</ol>" if examples
              else "<p>No nonempty normalized text occurs in multiple groups.</p>")
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>SplitLens · Text bridges across groups</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;color:#13313b;background:#f2f7f8;font:15px/1.5 system-ui,sans-serif;font-variant-numeric:tabular-nums}}
main{{max-width:1070px;margin:auto;padding:28px 3%}}header,section{{border-radius:15px;padding:20px 24px;overflow-wrap:anywhere}}
header{{background:#102f3b;color:#fff}}header small{{color:#c6dbdf}}header b,header strong{{color:#9fe5d3}}
header b{{font-size:12px;letter-spacing:1px}}h1,h2,p,ol{{margin:0 0 8px}}h1{{font-size:clamp(23px,3vw,30px);letter-spacing:-.03em}}
h2{{font-size:20px}}section{{margin:15px 0;background:white;border:1px solid #d5e2e4}}
section p,footer,thead{{color:#506873;font-size:14px}}table{{width:100%;border-collapse:collapse;text-align:left}}
td,th,li{{border-bottom:1px solid #dfebed;padding:11px 8px}}tr:last-child>*{{border:0}}
.track,i{{height:7px;border-radius:4px;background:#e4edf1}}.track{{margin-top:6px}}
i{{display:block;background:#28649e}}.eval i{{background:#096953}}ol{{padding-left:22px}}
@media(max-width:840px){{header,section{{padding:15px}}table,tbody,tr,td,th{{display:block}}thead{{display:none}}
tr{{border-top:1px solid #d5e2e4;padding:8px 0}}td,th{{border:0;padding:4px 0}}
td::before{{content:attr(data-label);float:left;color:#506873;font-size:13px}}
td{{text-align:right}}td::before,th{{text-align:left}}}}
@media print{{body,header{{color:#13313b;background:white}}header b,header strong,header small{{color:inherit}}
tr,li{{break-inside:avoid}}}}
</style><main><header><b>SplitLens &nbsp; / &nbsp; TEMPORAL DIAGNOSTIC</b>
<h1>Which exact texts connect groups?</h1>
<p>Groups alone put <strong>{first["at_risk_fraction"]:.1%}</strong> of training rows at risk.
With all exact text links, <strong>{last["at_risk_fraction"]:.1%}</strong> are at risk.</p>
<small>{summary["train_before"]:,} eligible training rows before {escape(settings["train_before"])} ·
{summary["gap"]:,} in the gap · {summary["eval"]:,} evaluation rows from {escape(settings["cutoff"])}</small></header>
<section><h2>Compare the same rows under six link rules</h2>
<p>Every rule keeps all group links. Each limit counts distinct groups sharing a normalized text
across the entire input. A text over the limit contributes no links in that comparison.</p>
<p>A component spanning both windows puts its training rows at risk and exposes its evaluation rows.
Gap rows can connect the two sides. Bars show 0–100% of each window.</p>
<table><thead><tr><th>Exact text rule</th><th>Texts linking groups</th><th>Training at risk</th>
<th>Evaluation exposed</th><th>Largest component (rows)</th></tr></thead><tbody>{"".join(rows)}</tbody></table></section>
<section><h2>Texts shared by the most groups</h2>
<p>Inspect up to ten texts using the first source row from each of up to eight distinct groups.
Count records from one, skipping blank lines and the CSV header. Other paths can connect the same groups.</p>
{review}</section>
<footer><p>This comparison changes no data. Limiting links can hide genuine overlap.
The full comparison uses normalized exact text and groups only.</p>
<p>Missing groups (each treated separately) · {summary["empty_group"]:,}.
Empty texts (no text links) · {summary["empty_text"]:,}. SplitLens {escape(report["splitlens_version"])} ·
Unicode {escape(settings["unicode_version"])}</p></footer></main></html>
"""


if __name__ == "__main__":
    raise SystemExit(main())
