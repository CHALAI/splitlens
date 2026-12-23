"""Present one audit as plain text or an offline, browsable report."""

from __future__ import annotations

from html import escape
from pathlib import Path
from string import Template

LABELS = {"exact": "Exact text", "near": "Near text", "id": "Shared ID", "group": "Shared group"}
ACTIONS = {
    "exact": "Compare labels and trace the source. Keep duplicate records in one split.",
    "near": "Compare the full wording. Check for templates and small edits that change the label.",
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


def _quote(hit: dict) -> str:
    if "excerpt" not in hit:
        return ""
    text = hit["excerpt"].replace("\x00", "\ufffd")
    return f'<blockquote dir="auto">{escape(text) or "(blank text)"}</blockquote>'


def _finding(item: dict) -> str:
    tags, bodies = [], []
    for key, hit in item["matches"].items():
        tags.append(f'<span class="tag {key}">{LABELS[key]}</span>')
        count = hit["count"]
        score = ""
        if key == "near":
            score = f' · Dice {hit["score"]:.4f} · {hit["shared_trigrams"]:,} shared trigrams'
        bodies.append(
            f'<section><b>{LABELS[key]} · Train #{hit["train_row"]:,}</b>{score}'
            f'<small>{count:,} matching training {"row" if count == 1 else "rows"}</small>'
            f'{_quote(hit)}<p>{ACTIONS[key]}</p></section>'
        )
    keys = " ".join(item["matches"])
    row = item["eval_row"]
    return (
        f'<details class="finding" data-checks="{keys}" data-row="{row}">'
        f'<summary><strong>Eval #{row:,}</strong><span>{"".join(tags)}</span>'
        f'<span class="expand" aria-hidden="true">+</span></summary>'
        f'<div class="evidence">{_quote(item)}{"".join(bodies)}</div></details>'
    )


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
                        'Rerun with --limit 0 for every flagged row.')
    if settings["include_examples"]:
        warnings.append("These excerpts may contain sensitive data. Review before sharing.")
    return template.substitute(
        version=report["splitlens_version"],
        privacy="Excerpts included" if settings["include_examples"] else "Row numbers only",
        train=f'{report["train"]["rows"]:,}',
        distinct=f'{summary["distinct_train_texts"]:,}',
        total=f"{total:,}", flagged=f"{flagged:,}", rate=f"{flagged / total:.1%}",
        rate_width=f"{flagged / total:.6%}", clear=f"{total - flagged:,}",
        bars="".join(bars), filters="".join(filters), near=near,
        warnings="".join(f'<p class="notice">{warning}</p>' for warning in warnings),
        rows="".join(map(_finding, report["findings"])),
        empty="No rows match these filters." if flagged else "No overlaps detected with these settings.",
        unicode=settings["unicode_version"],
    )
