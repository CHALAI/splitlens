"""Render a chronological holdout as a self-contained review."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from string import Template

from .render import LABELS, _coverage


def _evidence(report: dict) -> str:
    """Include only the generated codes, counts and witnesses needed for review."""
    checks = report["settings"]["checks"]
    rows = [
        [r["row"], r["component"], r["label"], r["split"], r["exposed"],
         [[k, r["matches"][k]] for k in checks if k in r["matches"]]]
        for r in report["assignments"]
    ]
    links = [
        [e["a"], e["b"], e["check"], e.get("score")]
        for group in report["components"] for e in group["links"]
    ]
    labels = [
        [r["label"], r["train_before"], r["train"], r["eval"]]
        for r in report["labels"]
    ]
    data = dict(rows=rows, links=links, labels=labels, checks=LABELS)
    return escape(json.dumps(data, allow_nan=False, separators=(",", ":")), quote=False)


def _status(report: dict) -> tuple[str, str, list[str]]:
    audit = report.get("audit")
    if not audit:
        return "warn", "No re-audit recorded", []
    rules, stats = report["settings"], report["summary"]
    result = audit["summary"]
    same = all(audit[s]["rows"] == stats[s] for s in ("train", "eval"))
    same &= set(audit["settings"]["checks"]) == set(rules["checks"])
    same &= all(audit["settings"][k] == rules[k]
                for k in ("threshold", "min_chars", "unicode_version"))
    same &= set(rules["checks"]) == set(result["by_check"])
    same &= all(result[k] == report["after"][k] for k in ("flagged", "by_check"))
    if not same:
        return "warn", "Re-audit mismatch", []
    if result["flagged"] or any(result["by_check"].values()):
        return "warn", "Re-audit found overlap", _coverage(audit)
    return "ok", "Re-audit found no direct matches", _coverage(audit)


def _boundary(value: str) -> str:
    return escape(value.removesuffix("Z").removesuffix("T00:00:00").replace("T", " "))


def temporal_html(report: dict) -> str:
    """Render the report without source paths, original field values or fingerprints."""
    template = Template(Path(__file__).with_name("temporal.html").read_text(encoding="utf-8"))
    stats, rules = report["summary"], report["settings"]
    tone, status, skipped = _status(report)
    warnings = "".join(f"<li>{escape(w)}</li>" for w in [*report["warnings"], *skipped])
    if warnings:
        warnings = f'<aside><strong>Check before use</strong><ul>{warnings}</ul></aside>'
    parts = ("train", "purged", "gap", "eval")
    bar = "".join(
        f'<i class="{key}" style="width:{stats[key] / stats["rows"]:.8%}"></i>'
        for key in parts if stats[key]
    )
    checks = rules["checks"]
    counts = "".join(
        f'<tr><th>{LABELS[k]}</th><td>{report["before"]["by_check"][k]:,}</td>'
        f'<td>{report["after"]["by_check"][k]:,}</td></tr>' for k in checks
    )
    near = (
        f'Character trigram Dice ≥ {rules["threshold"]} for at least '
        f'{rules["min_chars"]} normalized characters.'
        if "near" in checks else "Near matching was disabled."
    )
    before, after = stats["label_tv_before"], stats["label_tv"]
    gap_days = rules["gap_days"]
    direct = report["before"]["flagged"]
    affected, groups = stats["at_risk_train"], stats["crossing_components"]
    risk = (
        f"{affected:,} eligible training " + ("row" if affected == 1 else "rows")
        + f" in {groups:,} crossing " + ("component." if groups == 1 else "components.")
        if affected else "No component spans eligible training and evaluation."
    )
    return template.substitute(
        version=escape(report["splitlens_version"]), payload=_evidence(report),
        status=status, tone=tone, warnings=warnings, bar=bar,
        **{k: f"{stats[k]:,}" for k in (*parts, "rows", "train_before", "exposed_eval")},
        gap_days=f"{gap_days:,} day" + ("s" if gap_days != 1 else ""), risk=risk,
        cutoff=_boundary(rules["cutoff"]), train_before_date=_boundary(rules["train_before"]),
        purge="on" if rules["purge"] else "off",
        checks=counts, near=escape(near), direct=f"{direct:,}",
        indirect=f'{stats["exposed_eval"] - direct:,}', final=f'{report["after"]["flagged"]:,}',
        tv_before=f"{before:.1%}" if before is not None else "",
        tv=f"{after:.1%}" if after is not None else "",
        no_labels="hidden" if report["labels"] else "",
        rules_open="" if report["labels"] else "open",
        labels_hidden="" if report["labels"] else "hidden",
    )
