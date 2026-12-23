import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from splitlens.partition import PartitionOptions
from splitlens.sensitivity import _crossings, main, sensitivity_html, sweep


class SensitivityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "private-source.csv"
        self.source.write_text(
            "text,private-label,group\nabcdef,secret-A,team\nabcdex,secret-B,team\n",
            encoding="utf-8",
        )
        self.out = self.source.with_suffix(".json")
        self.html = self.source.with_suffix(".html")

    def run_command(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main(["--input", str(self.source), *map(str, args)])

    def test_reference_and_infeasible_policy(self):
        opts = PartitionOptions(min_chars=3, label="private-label")
        report = sweep(self.source, [.75, .95], opts)
        self.assertEqual(report, sweep(self.source, [.95, .75], opts))
        baseline, strict, blocked = report["policies"]
        for row in [baseline, strict]:
            self.assertTrue(row["feasible"])
            self.assertEqual(row["reference_hits"], 1)
            self.assertEqual(row["reference_fraction"], 1)
            self.assertEqual(row["eval"], 1)
            self.assertEqual(row["label_tv"], 1)
            self.assertEqual(row["missing_in_train"], 1)
            self.assertEqual(row["missing_in_eval"], 1)
        self.assertFalse(blocked["feasible"])
        self.assertEqual(blocked["linked_rows"], 2)
        self.assertIsNone(blocked["reference_hits"])
        self.assertIn("No split possible", sensitivity_html(report))
        self.assertEqual(self.run_command("--min-chars", 3, "--label", "private-label",
                                           "--thresholds", ".75,.95", "--json", self.out,
                                           "--html", self.html), 0)
        self.assertEqual(json.loads(self.out.read_text()), report)
        for raw in ("private-source", "private-label", "secret-A", "abcdef", "team"):
            self.assertNotIn(raw, self.html.read_text() + self.out.read_text())

    def test_dispatch_example_changes_evaluation_population(self):
        path = Path(__file__).resolve().parents[1] / "examples/partition/dispatch.csv"
        opts = PartitionOptions(identifier="id", group="account", label="label", eval_fraction=.25)
        result = sweep(path, [.75, .85, .95], opts)
        self.assertEqual(result["format"], "splitlens/sensitivity-v1")
        policies = result["policies"]
        self.assertEqual([r["reference_hits"] for r in policies], [2, 2, 0, 0])
        self.assertEqual([r["largest_component"] for r in policies], [4, 4, 8, 8])
        self.assertEqual([r["retained_eval"] for r in policies], [6, 6, 0, 0])
        self.assertEqual([r["missing_in_eval"] for r in policies], [0, 0, 1, 1])

    def test_count_rows_once_at_boundary(self):
        texts = ["abcdef", "abcdef", "abcdex", "abcdex", ""]
        held = {3, 4, 5}
        self.assertEqual(_crossings(texts, held, PartitionOptions(min_chars=3)), 2)
        self.assertEqual(_crossings(texts, held, PartitionOptions(min_chars=3, threshold=.751)), 0)
        self.assertEqual(_crossings(texts, held, PartitionOptions()), 0)

    def test_group_blocks_baseline(self):
        self.assertEqual(self.run_command("--group", "group", "--json", self.out), 1)
        self.assertTrue(all(not r["feasible"] for r in json.loads(self.out.read_text())["policies"]))

    def test_malformed_and_existing_outputs(self):
        original = self.source.read_bytes()
        for cutoffs in (".5,.50", "0", "2", ".5,", "nan"):
            self.assertEqual(self.run_command("--thresholds", cutoffs, "--json", self.out), 2)
        self.assertEqual(self.run_command("--html", self.source, "--json", self.out), 2)
        self.assertEqual(self.run_command("--html", self.out, "--json", self.out), 2)
        self.assertEqual(self.run_command("--label", "missing", "--json", self.out), 2)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.source.read_bytes(), original)
