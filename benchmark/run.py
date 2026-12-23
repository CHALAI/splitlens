"""Evaluate row-level content flags against a fixed synthetic duplicate policy."""

from __future__ import annotations

import csv
import json
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from splitlens.audit import Options, audit

POSITIVE = {"normalized", "edit", "rewrite"}
SLICES = ("normalized", "edit", "rewrite", "counterfactual", "independent")


def dataset():
    with Path(__file__).with_name("cases.csv").open(encoding="utf-8", newline="") as source:
        cases = list(csv.DictReader(source))
    train = [{"text": case["train"]} for case in cases]
    test = []
    for number, case in enumerate(cases, 1):
        case["normalized"] = "  ".join(case["train"].upper().split())
        for kind in SLICES:
            test.append({
                "text": case[kind],
                "slice": kind,
                "duplicate_of": number if kind in POSITIVE else None,
            })
    return train, test


def _dump(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def evaluate():
    train, test = dataset()
    truth = {i for i, row in enumerate(test, 1) if row["duplicate_of"] is not None}
    with TemporaryDirectory() as directory:
        training = Path(directory) / "train.jsonl"
        evaluation = Path(directory) / "eval.jsonl"
        _dump(training, train)
        _dump(evaluation, test)
        for cutoff in (None, "0.60", "0.75", "0.90"):
            options = Options(
                threshold=Fraction(cutoff or "0.75"), exact_only=cutoff is None, limit=0
            )
            report = audit(training, evaluation, options)
            predicted = {item["eval_row"] for item in report["findings"]}
            tp = len(predicted & truth)
            fp = len(predicted - truth)
            fn = len(truth - predicted)
            tn = len(test) - tp - fp - fn
            by_slice = {
                kind: sum(test[i - 1]["slice"] == kind for i in predicted) for kind in SLICES
            }
            yield {
                "mode": f"exact + near {cutoff}" if cutoff else "exact only",
                "tp": tp, "fp": fp, "fn": fn, "tn": tn,
                "precision": round(tp / (tp + fp), 3) if tp + fp else None,
                "recall": round(tp / (tp + fn), 3),
                "flags_by_slice": by_slice,
                "comparisons": report["summary"]["near_comparisons"],
            }


if __name__ == "__main__":
    print(json.dumps(list(evaluate()), indent=2))
