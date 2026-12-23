"""Summarize seed-level rates and the paired gap from saved aggregate counts."""

import argparse
import json
from pathlib import Path
from statistics import mean

from .study import GROUPS, MODELS
from .controls import EXTRA, STEP


def percentage(n, d):
    return 100 * n / d if d else None


def scores(cells):
    tp, fp, fn, tn = cells
    return {
        "recall": percentage(tp, tp+fn), "precision": percentage(tp, tp+fp),
        "f1": percentage(2*tp, 2*tp+fp+fn), "specificity": percentage(tn, tn+fp),
    }


def span(values):
    return dict(mean=mean(values), minimum=min(values), maximum=max(values))


def summarize(data):
    trials = data["trials"]
    result = {}
    for key in ("random", "exact", "protected", "matched", "purged"):
        runs = [r[key] for r in trials]
        part = {"training": span([sum(r["train"]) for r in runs]),
                "evaluation": span([sum(r["eval"]) for r in runs]),
                "training_spam": span([r["train"][1] for r in runs]),
                "eval_spam": span([r["eval"][1] for r in runs]),
                "linked": span([sum(r["eval"]) - sum(r["exposure"]["unlinked"]) for r in runs]),
                "exposed_spam": span([r["eval"][1] - r["exposure"]["unlinked"][1] for r in runs])}
        for model in MODELS:
            values = [scores(r[model]["all"]) for r in runs]
            part[model] = {metric: span([v[metric] for v in values]) for metric in values[0]}
        result[key] = part

    # Paired differences in points. Never subtract endpoints of marginal ranges.
    result["matched_minus_purged"] = {}
    for model in MODELS:
        gaps = [scores(r["matched"][model]["all"])["recall"]
                - scores(r["purged"][model]["all"])["recall"] for r in trials]
        result["matched_minus_purged"][model] = dict(
            **span(gaps), positive=sum(d > 0 for d in gaps), zero=gaps.count(0))
    slices = {}
    for group in GROUPS:
        counts = [sum(r["random"]["exposure"][group][i] for r in trials) for i in (0, 1)]
        slices[group] = {"ham": counts[0], "spam": counts[1]}
        for model in MODELS:
            slices[group][model] = {
                key: sum(r[key][model][group][0] for r in trials)
                for key in ("random", "matched", "purged")}
    result["fixed_strata_true_positives"] = slices
    return result


def paired(data, extra):
    """Hold tests fixed, then average (1 + EXTRA) matched draws within each seed."""
    table = {(r["seed"], r["control_seed"]): r for r in extra}
    if len(extra) != len(table) or len(extra) != EXTRA * len(data["trials"]):
        raise ValueError("Unexpected number of training samples")
    out = {}
    for model in MODELS:
        gaps, ranges, control_recall = [], [], []
        counts = {k: [] for k in GROUPS}
        for trial in data["trials"]:
            seed = trial["seed"]
            controls = [trial["matched"][model]] + [
                table[seed, seed + i*STEP][model] for i in range(2, EXTRA + 2)]
            positives = trial["random"]["eval"][1]
            matches = [s["all"][0] for s in controls]
            control_recall.append(100 * mean(matches) / positives)
            ranges.append(100 * (max(matches) - min(matches)) / positives)
            gaps.append(100 * (mean(matches) - trial["purged"][model]["all"][0]) / positives)
            for k in GROUPS:
                counts[k].append(mean(s[k][0] for s in controls))
        out[model] = {"matched_recall": mean(control_recall),
                      "matched_minus_purged": dict(**span(gaps),
                                                   positive=sum(d > 0 for d in gaps),
                                                   zero=gaps.count(0)),
                      "within_seed_matched_range": span(ranges),
                      "mean_correct_summed_across_seeds": {k: sum(v) for k, v in counts.items()},
                      "gaps": gaps}
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("results", type=Path, nargs="?", default=Path(__file__).with_name("results.json"))
    cli.add_argument("controls", type=Path, nargs="?", default=Path(__file__).with_name("controls.json"))
    args = cli.parse_args()
    data = json.loads(args.results.read_text(encoding="utf-8"))
    result = summarize(data)
    result["repeated_controls"] = paired(data, json.loads(args.controls.read_text(encoding="utf-8")))
    print(json.dumps(result, indent=2))
