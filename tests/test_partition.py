"""Check the partition optimizer against exhaustive small instances."""

from collections import Counter, defaultdict
from dataclasses import replace
from itertools import combinations, combinations_with_replacement
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from splitlens.partition import (
    NoSplitError, PartitionOptions, _allocate, _nearest, _reachable, partition, prepare,
)


def pools_for(sizes):
    pools = defaultdict(list)
    for index, size in enumerate(sizes):
        pools[size].append(index)
    return pools


class OptimizerTests(unittest.TestCase):
    def test_closest_feasible_holdout_for_every_target(self):
        for length in range(2, 7):
            for sizes in combinations_with_replacement(range(1, 5), length):
                feasible = {sum(subset) for k in range(1, length)
                            for subset in combinations(sizes, k)}
                n = sum(sizes)
                pools = pools_for(sizes)
                suffix, bits = _reachable(pools)
                self.assertEqual(feasible, {t for t in range(1, n) if bits >> t & 1})
                for target in range(1, n):
                    expected = min(feasible, key=lambda k: (abs(k - target), k))
                    size = _nearest(bits, target, n)
                    self.assertEqual(size, expected)
                    held, _ = _allocate(pools, suffix, [Counter() for _ in sizes],
                                        Counter(), n, size, seed=target)
                    self.assertEqual(sum(sizes[i] for i in held), expected)

    def test_label_objective_optimal_for_equal_size_pure_components(self):
        # In this case sorting marginal increments is exact. Mixed groups
        # and unequal sizes need a heuristic, so do not make that claim there.
        for counts in ((1, 4, 4), (3, 4, 5), (2, 2, 2), (1, 1, 2, 3)):
            labels = [i for i, count in enumerate(counts) for _ in range(count)]
            for size in (1, 3):
                n = len(labels) * size
                totals = Counter({i: count * size for i, count in enumerate(counts)})
                histograms = [Counter({label: size}) for label in labels]
                pools = pools_for([size] * len(labels))
                suffix, _ = _reachable(pools)
                for k in range(1, len(labels)):
                    target = k * size

                    def score(indices):
                        selected = Counter(labels[i] for i in indices)
                        missing = sum(selected[i] in (0, c) for i, c in enumerate(counts))
                        error = sum(abs(n * selected[i] * size - target * c * size)
                                    for i, c in enumerate(counts))
                        return missing, error

                    best = min(score(ids) for ids in combinations(range(len(labels)), k))
                    held, chosen = _allocate(pools, suffix, histograms, totals, n, target, seed=k)
                    self.assertEqual(score(held), best)
                    self.assertEqual(chosen, sum((histograms[i] for i in held), Counter()))


class PartitionTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "secret-path.jsonl"

    def data(self, *rows):
        self.path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return self.path

    def test_prepared_reuse_is_deterministic_and_independent(self):
        rows = [{"text": f"secret-{i}", "group": i // 2, "label": i % 4} for i in range(40)]
        opts = PartitionOptions(group="group", label="label", exact_only=True)
        plan = prepare(self.data(*rows), opts)
        ids = set()
        for seed in (0, 1, 73129, 2**32 - 1):
            report = plan.partition(seed=seed)
            self.assertEqual(report, partition(self.path, replace(opts, seed=seed)))
            ids.add(tuple(a["row"] for a in report["assignments"] if a["split"] == "eval"))
            report["components"][0]["links"][0]["a"] = 999
            report["components"][0]["rows"].clear()
            report["summary"]["links"]["exact"] = 99
            report["labels"][0]["rows"] = 1
        self.assertGreater(len(ids), 1)
        expected = partition(self.path, opts)
        self.path.unlink()
        self.assertEqual(plan.partition(), expected)
        with self.assertRaises(ValueError):
            plan.partition(seed=-1)

    def test_privacy_and_class_total_variation(self):
        rows = [{"body": f"secret-text-{i}", "key": "secret-id-" + str(i),
                 "group": "secret-account" if i < 6 else "",
                 "class": "secret-first" if i < 6 else "secret-second",
                 "secret": [i]} for i in range(8)]
        opts = PartitionOptions(text="body", label="class", identifier="key", group="group",
                                exact_only=True, eval_fraction=0.5)
        report = partition(self.data(*rows), opts)
        self.assertNotIn("secret", json.dumps(report))
        stats = report["summary"]
        self.assertEqual((stats["eval"], stats["train"], stats["target_eval"]), (2, 6, 4))
        self.assertEqual(stats["label_tv"], 1)
        self.assertEqual(stats["empty_group"], 2)
        self.assertEqual(report["labels"][0],
                         dict(label="L1", rows=6, components=1, train=6, eval=0))
        self.assertIn("L1", " ".join(report["warnings"]))
        self.assertIn("nearest feasible", " ".join(report["warnings"]))
        rows[1]["secret"] = ["new"]
        self.assertNotEqual(partition(self.data(*rows), opts)["input_id"], report["input_id"])

    def test_rounding_empty_and_short_rows(self):
        self.data(*({"text": text} for text in (None, " ", "A", "B", "C")))
        for fraction, expected in ((0.01, 1), (0.5, 3), (0.99, 4)):
            report = partition(self.path, PartitionOptions(eval_fraction=fraction))
            self.assertEqual(report["summary"]["eval"], expected)
            self.assertEqual(report["summary"]["empty_text"], 2)
            self.assertEqual(report["summary"]["short_text"], 3)
            self.assertIsNone(report["summary"]["label_tv"])
            self.assertEqual(report["labels"], [])
            self.assertTrue(all(a["label"] is None for a in report["assignments"]))

    def test_invalid_settings(self):
        for key, values in dict(text=[None, "", True], identifier=["", "text"],
                                group=[" "], label=["text", []], exact_only=[1, "yes"],
                                threshold=[False, "1", 0, 2, float("nan")],
                                eval_fraction=[True, 1, 0, -2, float("inf")],
                                min_chars=[True, 1.5, 2], seed=[False, -1, 2**32]).items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    PartitionOptions(**{key: value})

    def test_invalid_data_and_inseparable_rows(self):
        for bad_label in ("", None, False, [], 1.5):
            rows = [{"text": "safe", "label": 1}, {"text": "private", "label": bad_label}]
            with self.assertRaisesRegex(ValueError, "record 2"):
                prepare(self.data(*rows), PartitionOptions(label="label"))
        for bad_source in ("", '[1,2]', '{"text":"a"}', '{"text":"one","text":"two"}'):
            self.path.write_text(bad_source, encoding="utf-8")
            with self.assertRaises(ValueError):
                prepare(self.path)
        with self.assertRaises(NoSplitError):
            prepare(self.data({"text": "first"}, {"text": " FIRST "}))
