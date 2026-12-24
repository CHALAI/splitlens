"""Temporal boundary cases and an independent all-pairs exposure oracle."""

from collections import Counter
from dataclasses import replace
from fractions import Fraction
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from splitlens.partition import NoSplitError
from splitlens.temporal import TemporalOptions, temporal
from tests.test_partition_oracle import dense_graph, reachable


class TemporalTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "private.jsonl"
        self.options = TemporalOptions(time="when", cutoff="2024-03-01")

    def write(self, rows):
        self.path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
        return self.path

    def test_equivalent_instants_unsorted_ties_and_one_microsecond(self):
        stamps = [
            "2024-02-29T19:00:00-05:00", "2024-02-28T23:59:59.999999Z",
            "2024-02-29", "2024-03-01T01:00:00+01:00",
            "2024-03-01T00:59:59.999999+01:00", "2024-03-01",
            "2024-03-01T00:00:00.1Z", "2024-02-29T10:59:59+11:00",
        ]
        path = self.write([dict(when=t, text=f"private-{i}") for i, t in enumerate(stamps)])
        opts = replace(self.options, cutoff="2024-02-29T18:30:00-05:30", gap_days=1)
        report = temporal(path, opts)
        self.assertEqual(report, temporal(path, replace(opts, cutoff="2024-03-01")))
        self.assertEqual(report["settings"]["train_before"], "2024-02-29T00:00:00Z")
        self.assertEqual([a["split"] for a in report["assignments"]],
                         ["eval", "train", "gap", "eval", "gap", "eval", "eval", "train"])
        self.assertFalse(report["labels"])
        self.assertIsNone(report["summary"]["label_tv_before"])
        self.assertIsNone(report["summary"]["label_tv"])
        for secret in ("private", "2024-02-28T23:59", "19:00:00", str(self.path)):
            self.assertNotIn(secret, json.dumps(report))
        fine = temporal(path, replace(opts, cutoff="2024-03-01T00:00:00.000001Z", gap_days=0))
        self.assertEqual(fine["summary"]["eval"], 1)
        self.assertEqual(fine["summary"]["gap"], 0)

    def test_invalid_times_and_options(self):
        for stamp in ("2024-02-30", "2024-1-1", "20240101", "2024-03-01T00:00:00",
                      "2024-02-01T23:59:59.1234567Z", "0001-01-01T01:00:00+02:00",
                      "9999-12-31T23:59:59-01:00", "2024-03-01T09:15:00+24:00",
                      "2024-03-01T09:15:00+01:60", "secret-date", "", None, 123, True, []):
            with self.subTest(stamp=stamp):
                with self.assertRaises(ValueError):
                    replace(self.options, cutoff=stamp)
                path = self.write([dict(when="2024-02-01", text="x"), dict(when=stamp, text="y")])
                with self.assertRaisesRegex(ValueError, "record 2") as exc:
                    temporal(path, self.options)
                self.assertNotIn("secret", str(exc.exception))
        for key, values in dict(time=["", None, "text"], identifier=["when"], label=["when"],
                                group=["when"], gap_days=[-1, 1.5, True, 10**40], purge=[1, "yes"],
                                min_chars=[2], threshold=[False, -1], exact_only=["no"]).items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    replace(self.options, **{key: value})

    def test_empty_windows_and_one_component(self):
        for stamps in (["2024-02-01", "2024-02-29"], ["2024-03-01", "2024-03-30"],
                       ["2024-02-29", "2024-03-01"]):
            path = self.write([dict(text="x", when=t) for t in stamps])
            with self.assertRaises(NoSplitError):
                temporal(path, replace(self.options, gap_days=1))
        path = self.write([dict(text="x", when=t) for t in ("2024-02-29", "2024-03-01")])
        self.assertEqual(temporal(path, self.options)["before"]["flagged"], 1)
        with self.assertRaisesRegex(NoSplitError, "Purging"):
            temporal(path, replace(self.options, purge=True))

    def test_gap_bridge_and_label_drift(self):
        rows = [
            dict(when="2024-03-01", text="abcdef", k=0, c="private"),
            dict(when="2024-02-29", text="abcdex", k=1, c="gap-only"),
            dict(when="2024-02-02", text="a", k=" 1 ", c="private"),
            dict(when="2024-02-03", text="b", k="", c=10),
            dict(when="2024-03-02", text="c", k=None, c=10),
            dict(when="2024-02-29", text="b", k="", c=10),
        ]
        opts = replace(self.options, gap_days=1, purge=True, label="c", identifier="k", min_chars=3)
        report = temporal(self.write(rows), opts)
        self.assertEqual(report["before"]["flagged"], 0)
        self.assertEqual(report["summary"]["exposed_eval"], 1)
        self.assertEqual(report["summary"]["at_risk_train"], 1)
        self.assertEqual(report["summary"]["crossing_components"], 1)
        self.assertEqual(report["summary"]["indirect_eval"], 1)
        self.assertEqual(report["summary"]["at_risk_fraction"], 0.5)
        self.assertIn("only indirectly", report["warnings"][0])
        self.assertIn("50.0%", report["warnings"][0])
        self.assertEqual(report["summary"]["label_tv_before"], 0)
        self.assertEqual(report["summary"]["label_tv"], 0.5)
        self.assertEqual(report["labels"][0], dict(label="L1", rows=2, train_before=1, train=0,
                                                   eval=1, purged=1, gap=0))
        self.assertNotIn("private", json.dumps(report))
        self.assertEqual([a["split"] for a in report["assignments"]],
                         ["eval", "gap", "purged", "train", "eval", "gap"])
        links = report["components"][0]["links"]
        self.assertEqual([l["check"] for l in links], ["id", "near"])
        self.assertEqual(links[1]["score"], 0.75)
        for opts in (replace(opts, threshold=0.750001), replace(opts, exact_only=True)):
            self.assertEqual(temporal(self.path, opts)["summary"]["purged"], 0)

    def test_all_window_assignments_against_dense_pairs(self):
        # Multiple witnesses, duplicates and a weaker near edge can all be
        # decisive. Place each row in every window independently, in file order.
        samples = [("abcdef", 7, "A"), ("ＡBCDEF", 9, "B"), ("abcdex", 9, "A"),
                   ("xbcdef", None, "B"), ("x", " 7 ", None)]
        rows = [dict(text=t, k=k, g=g) for t, k, g in samples]
        rows += [dict(text="", k=None, g=None), dict(text="", k=None, g=None)]
        opts = replace(self.options, gap_days=1, identifier="k", group="g", min_chars=3)
        edges, counts = dense_graph(rows, opts)
        components = {i: reachable(i, edges) for i in range(1, len(rows) + 1)}
        dates = {"train": "2024-02-28", "gap": "2024-02-29", "eval": "2024-03-01"}
        for windows in product(dates, repeat=len(samples)):
            sides = dict(enumerate((*windows, "train", "eval"), 1))
            path = self.write([dict(row, when=dates[sides[i]]) for i, row in enumerate(rows, 1)])
            train = {i for i in sides if sides[i] == "train"}
            held = {i for i in sides if sides[i] == "eval"}
            crossing = {i for i, group in components.items() if group & train and group & held}
            witnesses = {}
            for i in held:
                best = {}
                for j in train:
                    for check, score in edges.get(tuple(sorted((i, j))), {}).items():
                        best[check] = max(best.get(check, (-1, 0)), (score or 0, -j))
                witnesses[i] = {check: -pair[1] for check, pair in best.items()}
            direct = Counter(check for matches in witnesses.values() for check in matches)
            for purge in (False, True):
                report = temporal(path, replace(opts, purge=purge))
                stats = report["summary"]
                self.assertEqual(stats["links"], counts)
                self.assertEqual(stats["at_risk_train"], len(train & crossing))
                self.assertEqual(stats["exposed_eval"], len(held & crossing))
                self.assertEqual(stats["purged"], len(train & crossing) if purge else 0)
                self.assertEqual(report["before"]["flagged"], sum(map(bool, witnesses.values())))
                warn = stats["exposed_eval"] > 2 * report["before"]["flagged"]
                self.assertEqual(warn, any("only indirectly" in w for w in report["warnings"]))
                self.assertEqual(report["before"]["by_check"],
                                 {key: direct[key] for key in report["settings"]["checks"]})
                self.assertEqual(report["after"]["flagged"], 0 if purge else report["before"]["flagged"])
                for item in report["assignments"]:
                    i = item["row"]
                    expected = "purged" if purge and i in train & crossing else sides[i]
                    self.assertEqual(item["split"], expected)
                    self.assertEqual(item["component"], min(components[i]))
                    self.assertEqual(item["exposed"], i in crossing)
                    self.assertEqual(item["matches"], witnesses.get(i, {}))
                    if "near" in item["matches"]:
                        pair = tuple(sorted((i, item["matches"]["near"])))
                        near = item["near"]
                        ratio = Fraction(2 * near["shared_trigrams"], near["size_sum"])
                        self.assertEqual(ratio, edges[pair]["near"])
                        self.assertEqual(near["score"], round(float(ratio), 6))
                    else:
                        self.assertNotIn("near", item)
