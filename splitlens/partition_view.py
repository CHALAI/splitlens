"""Offline review for a newly partitioned dataset."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from string import Template

from .render import LABELS, _coverage


def _audit_status(report: dict) -> tuple[str, str, str, list[str]]:
    """Never infer a successful re-audit from the partition graph alone."""
    stats, rules = report["summary"], report["settings"]
    audit = report.get("audit")
    if not audit:
        return "pending", "No re-audit recorded", "Check the exported files before use.", []
    summary = audit["summary"]
    counts = summary["by_check"]
    same = all(audit[key]["rows"] == stats[key] for key in ("train", "eval"))
    same &= set(counts) == set(rules["checks"]) == set(audit["settings"]["checks"])
    same &= all(audit["settings"][key] == rules[key]
                for key in ("threshold", "min_chars", "unicode_version"))
    if not same:
        return "pending", "Re-audit mismatch", "The row counts or check settings differ.", []
    if summary["flagged"] or any(counts.values()):
        return "failed", "Overlap detected", "Review the findings in report.json.", []
    return "passed", "Re-audit passed", (
        f'0 of {stats["eval"]:,} evaluation rows matched training data on the enabled checks.'
    ), _coverage(audit)


def _details(report: dict) -> str:
    """Only include generated identifiers and the evidence needed by the explorer."""
    groups = []
    for item in report["components"]:
        links = [
            [link["a"], link["b"], link["check"], link.get("score")]
            for link in item["links"]
        ]
        groups.append([item["component"], item["split"], item["rows"], links])
    labels = [[item["label"], item["train"], item["eval"]] for item in report["labels"]]
    # Use logical row numbers as keys even if a reader reorders the assignment list.
    classes = {row["row"]: row["label"] for row in report["assignments"] if row["label"]}
    data = dict(groups=groups, labels=labels, classes=classes, titles=LABELS)
    return escape(json.dumps(data, separators=(",", ":"), allow_nan=False), quote=False)


def partition_html(report: dict) -> str:
    """Render a self-contained report for a partition and its cross-split audit."""
    template = Template(Path(__file__).with_name("partition.html").read_text(encoding="utf-8"))
    stats, rules = report["summary"], report["settings"]
    tone, headline, message, skipped = _audit_status(report)
    alerts = report["warnings"]
    warnings = ""
    if alerts:
        warnings = (
            '<aside><h2>Check before use</h2><ul>'
            + "".join(f"<li>{escape(s)}</li>" for s in alerts)
            + "</ul></aside>"
        )
    if skipped:
        warnings += ('<details class="skipped"><summary>Skipped checks by split</summary>'
                     + "".join(f"<p>{escape(s)}</p>" for s in skipped) + "</details>")
    links = ""
    if not report["labels"]:
        rows = "".join(
            f'<tr><td>{LABELS[k]}</td><td>{stats["links"][k]:,}</td></tr>'
            for k in rules["checks"]
        )
        links = (
            '<table><thead><tr><th>Check</th><th>Links</th></tr></thead>'
            f'<tbody>{rows}</tbody></table>'
            '<p class="hint">Repeated values link back to their first row. Near links count '
            'distinct text pairs. Several checks can connect the same rows.</p>'
        )
    checks = "".join(
        f'<span class="tag {key}">{LABELS[key]}</span>' for key in rules["checks"]
    )
    near = ("Character trigram Dice ≥ " + str(rules["threshold"])
            + f' for texts of at least {rules["min_chars"]} normalized characters.'
            if "near" in rules["checks"] else "Near matching was disabled.")
    target = rules["eval_fraction"]
    fraction = stats["eval"] / stats["rows"]
    shift = stats["label_tv"]
    label_info = (
        f"Total variation {shift:.1%}" if shift is not None else "No label field"
    )
    return template.substitute(
        tone=tone, headline=headline, message=message, warnings=warnings,
        checks=checks, near=escape(near), version=escape(report["splitlens_version"]),
        seed=rules["seed"], train=f'{stats["train"]:,}', evaluation=f'{stats["eval"]:,}',
        train_total=stats["train"], eval_total=stats["eval"], total=f'{stats["rows"]:,}',
        groups=f'{stats["components"]:,}', largest=f'{stats["largest_component"]:,}',
        linked=f'{stats["linked_rows"]:,}', fraction=f"{fraction:.1%}",
        target=f"{100 * target:.5f}".rstrip("0").rstrip(".") + "%",
        target_rows=f'{stats["target_eval"]:,}', bar=f"{fraction:.6%}",
        label_info=label_info, balance_title="Label balance" if report["labels"] else "Input links",
        links=links, payload=_details(report),
    )
