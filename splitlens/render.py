"""Present one audit as plain text or an offline, browsable report."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from string import Template

from .review import report_id

LABELS = {"exact": "Exact text", "near": "Near text", "id": "Shared ID", "group": "Shared group"}
ACTIONS = {
    "exact": "Check the source and labels before deciding if the duplicate belongs in evaluation.",
    "near": "Compare the full wording. Even a high Dice score can hide a change in meaning.",
    "id": "Trace both records to the source. Check whether an ID was reused or a record revised.",
    "group": "Check the intended unit of generalization. Split by group for unseen-group evaluation.",
}


def _coverage(report: dict) -> list[str]:
    lines = []
    checks = report["settings"]["checks"]
    for side in ("train", "eval"):
        stats = report[side]
        skipped = []
        if stats["empty_text"]:
            skipped.append(f'{stats["empty_text"]:,} blank texts')
        if "near" in checks and stats["short_text"]:
            skipped.append(f'{stats["short_text"]:,} below the near length cutoff')
        for key in ("id", "group"):
            if key in checks and stats["empty_" + key]:
                skipped.append(f'{stats["empty_" + key]:,} blank {key} keys')
        if skipped:
            lines.append(f'{side.capitalize()} skipped checks on ' + ", ".join(skipped) + ".")
    return lines


def terminal(report: dict) -> str:
    total = report["eval"]["rows"]
    summary = report["summary"]
    flagged = summary["flagged"]
    lines = [
        f'SplitLens   {report["train"]["rows"]:,} train  /  {total:,} eval',
        f"{flagged:,} of {total:,} eval rows flagged ({flagged / total:.1%})",
        "",
    ]
    for key, n in summary["by_check"].items():
        lines.append(f"  {LABELS[key]:<14} {n:>8,}   {n / total:>6.1%}")
    lines.extend(["", "Each row counts once overall. Checks can overlap.", *_coverage(report)])
    for item in report["findings"][:3]:
        pairs = ", ".join(
            f'{key} -> train #{hit["train_row"]}' for key, hit in item["matches"].items()
        )
        lines.append(f'  eval #{item["eval_row"]}  {pairs}')
    if summary["omitted"]:
        lines.append(f'{summary["omitted"]:,} findings omitted from details by --limit.')
    if report["settings"]["include_examples"]:
        lines.append("Warning: report files include text excerpts.")
    return "\n".join(lines)


def html_report(report: dict) -> str:
    template = Template(Path(__file__).with_name("report.html").read_text(encoding="utf-8"))
    summary = report["summary"]
    settings = report["settings"]
    flagged = summary["flagged"]
    total = report["eval"]["rows"]
    bars, filters = [], []
    for key, n in summary["by_check"].items():
        bars.append(
            f'<li class="{key}"><span>{LABELS[key]}</span><b>{n:,}</b>'
            f'<div class="bar"><i style="width:{n / total:.6%}"></i></div>'
            f'<span>{n / total:.1%}</span></li>'
        )
        filters.append(f'<option value="{key}">{LABELS[key]}</option>')
    near = "Near matching disabled."
    if "near" in settings["checks"]:
        near = (
            f'Character trigram Dice ≥ {settings["threshold"]} for texts of at least '
            f'{settings["min_chars"]} normalized characters. '
            f'{summary["near_comparisons"]:,} candidate pairs scored.'
        )
    warnings = _coverage(report)
    if summary["omitted"]:
        warnings.append(f'{summary["omitted"]:,} additional flagged rows omitted by the detail limit. '
                        'They cannot be reviewed here. Rerun with --limit 0 to include them.')
    if settings["include_examples"]:
        warnings.append("These excerpts may contain sensitive data. Review before sharing.")
    return template.substitute(
        version=escape(report["splitlens_version"]),
        report_id=report_id(report),
        count=flagged,
        near_hidden="" if "near" in settings["checks"] else "hidden",
        # The inert template contains JSON as HTML text, never script source.
        # Escaping ampersands also preserves entity-like strings verbatim.
        payload=escape(json.dumps(
            {"rows": report["findings"], "labels": LABELS, "actions": ACTIONS},
            ensure_ascii=False, separators=(",", ":"), allow_nan=False,
        ), quote=False),
        privacy="Excerpts included" if settings["include_examples"] else "Row numbers only",
        train=f'{report["train"]["rows"]:,}',
        distinct=f'{summary["distinct_train_texts"]:,}',
        total=f"{total:,}", flagged=f"{flagged:,}", rate=f"{flagged / total:.1%}",
        rate_width=f"{flagged / total:.6%}", clear=f"{total - flagged:,}",
        bars="".join(bars), filters="".join(filters), near=near,
        warnings="".join(f'<p class="notice">{warning}</p>' for warning in warnings),
        empty="No rows match these filters." if flagged else "No overlaps detected with these settings.",
        unicode=escape(settings["unicode_version"]),
    )
