"""Offline checks of the comparison design using made-up texts only."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .study import (GROUPS, MODELS, checked_split, components, confusion, counts,
                    exposure, interventions, predict, random_split, reference_graph, run)


def validate_trial(case, total, trial):
    case.assertEqual(trial["matched"]["train"], trial["purged"]["train"])
    for key in ("random", "exact", "protected", "matched", "purged"):
        record = trial[key]
        if key in ("random", "exact", "protected"):
            case.assertEqual([a+b for a, b in zip(record["eval"], record["train"])], total)
        else:
            case.assertEqual(record["eval"], trial["random"]["eval"])
        if key in ("protected", "purged"):
            case.assertEqual(record["exposure"]["unlinked"], record["eval"])
        if key == "exact":
            case.assertEqual(record["exposure"]["exact"], [0, 0])
        case.assertEqual([sum(x) for x in zip(*record["exposure"].values())], record["eval"])
        for model in MODELS:
            metrics = record[model]
            tp, fp, fn, tn = metrics["all"]
            case.assertEqual([tn + fp, tp + fn], record["eval"])
            if key in ("random", "matched", "purged"):
                case.assertEqual([sum(x) for x in zip(*(metrics[g] for g in GROUPS))], metrics["all"])
                for group in GROUPS:
                    tp, fp, fn, tn = metrics[group]
                    # Exposure slices must not drift after training interventions.
                    case.assertEqual([tn + fp, tp + fn], trial["random"]["exposure"][group])


class SensitivityTests(unittest.TestCase):
    def test_direct_pairs_and_chains(self):
        exact, near = reference_graph(["abcdefghijkl", "cdefghijklmn", "efghijklmnop",
                                       "yes", "yes", "efghijklmnop", "else"])
        self.assertEqual(near[0], {1})
        self.assertEqual(near[1], {0, 2, 5})
        self.assertEqual(exact[3], {4})
        self.assertEqual(near[3], set())
        graph = components(exact, near)
        self.assertEqual(graph, [0, 0, 0, 3, 3, 0, 6])
        self.assertEqual(exposure({0, 3}, {1, 2, 4, 5, 6}, graph, exact, near),
                         {"exact": {4}, "near_only": {1}, "chain_only": {2, 5}, "unlinked": {6}})

    def test_partition_mismatch(self):
        def fixture(*values):
            return {"assignments": [dict(row=i, component=c, split=s)
                                    for i, (c, s) in enumerate(values, 1)]}

        for wrong in (fixture((1, "train"), (1, "eval")), fixture((1, "train"), (2, "train")),
                      fixture((1, "train"))):
            with self.assertRaises(ValueError):
                checked_split(wrong, [0, 0])
        with self.assertRaises(ValueError):
            checked_split(fixture((1, "eval"), (1, "eval")), [0, 1])

    def test_matched_removal(self):
        y = [0, 1] * 20
        train, test = random_split(y, 47)
        self.assertEqual(counts(y, test), [4, 4])
        family = {min(test), *sorted(train)[:6]}
        keys = [0 if i in family else i+1 for i in range(len(y))]
        purged, control = interventions(train, test, y, keys, 47)
        self.assertEqual(purged, train - family)
        self.assertEqual(counts(y, purged), counts(y, control))
        self.assertLess(control, train)
        self.assertEqual(interventions(train, test, y, keys, 47), (purged, control))

    def test_out_of_vocabulary_is_ignored(self):
        y = [1, 0, 0, 1, 1]
        corpus = [["visit"], ["stay"], ["stay"], ["novel"] * 1000, ["visit"] * 10]
        self.assertEqual(predict(corpus, y, {0, 1, 2}, {3, 4}), {4})
        self.assertEqual(confusion(y, {4}, {3, 4}), [1, 0, 1, 0])

    def test_end_to_end_counts(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "local.jsonl"
            rows = [dict(text=f"excerpt {i}", label="ham" if i % 2 else "spam")
                    for i in range(60)]
            rows += [dict(text=t, label="spam")
                     for t in ("abcdefghijkl", "cdefghijklmn", "efghijklmnop")] + rows[:6]
            path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            report = run(path, [11, 22, 33])
            from .controls import run as repeat_controls
            self.assertEqual(len(repeat_controls(path, report)), 30)
            path.write_text("", encoding="utf-8")
            with self.assertRaises(ValueError):
                repeat_controls(path, report)
        self.assertNotIn("excerpt", json.dumps(report))
        self.assertEqual(report["graphs"]["near_row_pairs"], 2)
        self.assertEqual(report["graphs"]["exact_row_pairs"], 6)
        for trial in report["trials"]:
            validate_trial(self, report["rows"], trial)

    def test_published_design_and_extra_controls(self):
        from .figure import render
        from .summarize import paired

        folder = Path(__file__).parent
        data = json.loads((folder / "results.json").read_text(encoding="utf-8"))
        extras = json.loads((folder / "controls.json").read_text(encoding="utf-8"))
        self.assertEqual(len(extras), 200)
        trials = {t["seed"]: t for t in data["trials"]}
        self.assertEqual(sorted(trials), list(range(73129, 73149)))
        for trial in trials.values():
            validate_trial(self, data["rows"], trial)
            self.assertEqual(trial["random"]["eval"], [966, 149])
            for rule in ("protected", "exact"):
                self.assertEqual(trial[rule]["eval"], trial["random"]["eval"])
        for row in extras:
            trial = trials[row["seed"]]
            for model in MODELS:
                self.assertEqual([sum(x) for x in zip(*(row[model][k] for k in GROUPS))],
                                 row[model]["all"])
                for k in GROUPS:
                    tp, fp, fn, tn = row[model][k]
                    self.assertEqual([tn + fp, tp + fn], trial["random"]["exposure"][k])
        with self.assertRaises(ValueError):
            paired(data, extras[:-1])
        for model, stats in paired(data, extras).items():
            # All sensitivity runs have the same test prevalence. Compute
            # the difference again by pooling positives across 11 controls.
            tp = sum(t["matched"][model]["all"][0] for t in trials.values())
            tp += sum(x[model]["all"][0] for x in extras)
            purge = sum(t["purged"][model]["all"][0] for t in trials.values())
            self.assertAlmostEqual(stats["matched_minus_purged"]["mean"],
                                   100 * (tp/11 - purge)/(20*149))
        self.assertEqual(render(data, extras), (folder / "comparison.svg").read_text(encoding="utf-8"))
