"""Regression and replay checks for temporal bridge review."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from splitlens.bridges import bridges
from splitlens.cli import main
from splitlens.impact import impact
from splitlens.partition import NoSplitError


def choice(row, action="ignore", reason="Checked manually"):
    return dict(id=row, action=action, reason=reason)


class ImpactTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "private-source.csv"
        self.review = self.path.with_name("choices.json")
        self.report = self.path.with_name("report.json")
        self.options = dict(time="date", group="story", cutoff="2025-01-03", gap_days=1)
        self.path.write_text(
            'date,story,text,category\n'
            '2025-01-01,a,"ＳECRET\nwords",rare\n\n'
            '2025-01-01,a,unique,rare\n'
            '2025-01-01,b,secret words,common\n'
            '2025-01-02,c,SECRET   WORDS,common\n'
            '2025-01-03,c,future,rare\n'
            '2025-01-01,d,parallel,common\n'
            '2025-01-01,d,other,common\n'
            '2025-01-03,e,parallel,common\n'
            '2025-01-03,e,other,common\n'
            '2025-01-01,f,alone,common\n'
            '2025-01-03,f,same group,common\n'
            '2025-01-01,g,alone,common\n', encoding="utf-8")
        self.argv = ["impact", "--input", str(self.path), "--time", "date", "--group", "story",
                     "--cutoff", "2025-01-03", "--gap-days", "1"]

    def run_cli(self, *args, expected=0):
        stream = StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            code = main(self.argv + list(args))
        self.assertEqual(code, expected, stream.getvalue())
        return stream.getvalue()

    def test_browser_review_on_delivery_example(self):
        source = Path(__file__).resolve().parents[1] / "examples/impact/delivery.csv"
        # Fingerprint and decisions from the browser's sample export.
        saved = dict(format="splitlens/impact-review-v1",
                     input_id="e7196573cd8ee1ea807ae26030ae5a4ac2a82c250bf5bd0afe4e9151eea3a459",
                     settings=dict(time="date", group="account", text="text",
                                   cutoff="2025-06-16T00:00:00Z", gap_days=2),
                     choices=[choice(i, reason="Generic notification.") for i in (1, 11, 12)])
        self.review.write_text(json.dumps(saved), encoding="utf-8")
        data = impact(source, time="date", group="account", cutoff="2025-06-16",
                      gap_days=2, label="label", review=self.review)
        self.assertEqual([(b["id"], b["impact"]) for b in data["bridges"]],
                         [(1, 6), (7, 4), (20, 1), (15, 0), (11, 0), (12, 0)])
        self.assertEqual(data["disconnected_rows"], [1, 2, 3, 4, 5, 6, 11, 12, 13])
        self.assertEqual(data["summary"]["remaining_train"], 6)
        self.assertEqual(data["summary"]["remaining_exposed_eval"], 3)

    def test_windows_labels_and_source_rows(self):
        decisions = [choice(1), choice(6), choice(7), choice(10, "keep")]
        result = impact(self.path, label="category", choices=decisions, **self.options)
        summary = result["summary"]
        self.assertEqual(summary, dict(rows=12, train_before=7, gap=1, eval=4,
                        empty_text=0, empty_group=0, at_risk_train=7, group_only_train=1,
                        remaining_train=2, disconnected_train=5, exposed_eval=4,
                        remaining_exposed_eval=1, bridge_texts=4, with_effect=2, ignored=3, kept=1))
        self.assertEqual(result["disconnected_rows"], [1, 2, 3, 6, 7])
        self.assertEqual(result["labels"], [
            dict(label="L1", train_before=2, eval=1, unlinked_before=0, unlinked_after=2),
            dict(label="L2", train_before=5, eval=3, unlinked_before=0, unlinked_after=3)])
        ranking = result["bridges"]
        self.assertEqual([(b["id"], b["impact"]) for b in ranking],
                         [(1, 3), (10, 1), (6, 0), (7, 0)])
        self.assertEqual(ranking[0]["rows"], [1, 3, 4])
        reference = bridges(self.path, **self.options)
        self.assertEqual(result["input_id"], reference["input_id"])
        for key in ("exposed_eval", "at_risk_train"):
            self.assertEqual(summary[key], reference["policies"][-1][key])
        self.assertEqual(summary["group_only_train"], reference["policies"][0]["at_risk_train"])

    def test_deep_chain_overlapping_marginals(self):
        # Each successive text links group i-1 to group i. Removing the first
        # or second already disconnects most of the same training rows.
        n = 2500
        with self.path.open("w", encoding="utf-8") as output:
            output.write("date,story,text\n2025-01-03,0,future\n")
            for i in range(1, n + 1):
                output.write(f"2025-01-01,{i-1},t{i}\n2025-01-01,{i},t{i}\n")
        result = impact(self.path, choices=[choice(2), choice(4)], **self.options)
        self.assertEqual([b["impact"] for b in result["bridges"]], list(range(2*n-1, 0, -2)))
        self.assertEqual(result["summary"]["disconnected_train"], 2*n-1)
        self.assertEqual(result["summary"]["remaining_train"], 1)

    def test_many_groups_and_unreachable_text(self):
        self.path.write_text("date,story,text\n2025-01-03,p,same\n"
                             + "2025-01-01,,same\n" * 10
                             + "2025-01-01,a,other\n2025-01-01,b,other\n", encoding="utf-8")
        report = impact(self.path, **self.options)
        self.assertEqual(report["bridges"][0], dict(id=1, groups=11, rows=list(range(1, 9)),
                                                  impact=10, action=None))
        self.assertEqual(report["bridges"][1]["impact"], 0)
        self.assertEqual(report["summary"]["empty_group"], 10)
        self.assertEqual(report["summary"]["at_risk_train"], 10)

    def test_empty_ranking_and_time_boundaries(self):
        self.path.write_text("date,story,text\n2025-01-01,a,one\n"
                             "2025-01-02T19:00:00-05:00,b,two\n"
                             "2025-01-03,a,one\n", encoding="utf-8")
        result = impact(self.path, **self.options)
        self.assertEqual(result["bridges"], [])
        self.assertEqual(result["summary"]["exposed_eval"], 1)
        self.assertEqual(result["summary"]["eval"], 2)
        self.assertEqual(result["summary"]["remaining_train"], 1)
        for date in ("2025-01-01", "2025-01-04"):
            with self.assertRaises(NoSplitError):
                impact(self.path, **dict(self.options, cutoff=date))
        for change in [dict(group=None), dict(gap_days=True), dict(group="date"),
                       dict(label="missing"), dict(time="missing"), dict(text="missing")]:
            with self.assertRaises(ValueError):
                impact(self.path, **dict(self.options, **change))

    def test_cli_private_round_trip_and_correction(self):
        private = "confidential reason 📖"
        output = self.run_cli("--ignore", "1", private, "--keep", "6", "manual review",
                              "--save-review", str(self.review), "--json", str(self.report),
                              "--limit", "1")
        self.assertIn("Showing 1 of 4", output)
        report = json.loads(self.report.read_text(encoding="utf-8"))
        saved = json.loads(self.review.read_text(encoding="utf-8"))
        self.assertEqual(saved, dict(format="splitlens/impact-review-v1",
                         input_id=report["input_id"], settings=dict(self.options, text="text",
                         cutoff="2025-01-03T00:00:00Z"),
                         choices=[choice(1, reason=private), choice(6, "keep", "manual review")]))
        self.assertEqual(len(report["bridges"]), 4)
        self.assertNotIn("confidential", output + json.dumps(report))
        for word in ("words", "private-source", "rare", "2025-01-01", "future"):
            self.assertNotIn(word, output + json.dumps(report) + json.dumps(saved))
        replay = impact(self.path, review=self.review,
                        **dict(self.options, cutoff="2025-01-02T19:00:00-05:00"))
        self.assertEqual(report, replay)
        updated = impact(self.path, **self.options, label="category", review=self.review,
                         choices=[choice(1, "keep"), choice(6), choice(7)])
        self.assertEqual(updated["disconnected_rows"], [6, 7])
        self.assertEqual(updated["summary"]["kept"], 1)
        self.assertEqual(json.loads(self.review.read_text()), saved)

    def test_review_validation_and_binding(self):
        impact(self.path, **self.options, choices=[choice(1)], save_review=self.review)
        valid = self.review.read_text()
        data = json.loads(valid)
        for change in [dict(cutoff="2025-01-02", gap_days=0), dict(gap_days=0), dict(text="category")]:
            with self.assertRaisesRegex(ValueError, "mismatch"):
                impact(self.path, **dict(self.options, **change), review=self.review)
        bad_logs = ["null", "[]", "{", valid.replace('"id": 1', '"id": 6, "id": 1')]
        for change in [dict(extra=2), dict(input_id="other"), dict(format="foreign"),
                       dict(settings=dict(data["settings"], gap_days=True)),
                       dict(settings=[]), dict(choices="invalid")]:
            bad_logs.append(json.dumps(dict(data, **change)))
        for choices in ([choice(True)], [choice(1.0)], [choice(1), choice(1)], [choice(4)],
                        [choice(100)], [choice(1, "skip")], [choice(1, reason=" \n ")],
                        [choice(1, reason=None)], [choice(1, reason="📖" * 1001)],
                        [choice(1, reason="\ud800")], [dict(id=1)], [dict(choice(1), extra=True)]):
            bad_logs.append(json.dumps(dict(data, choices=choices)))
        for invalid in bad_logs:
            self.review.write_text(invalid)
            with self.assertRaises(ValueError):
                impact(self.path, **self.options, review=self.review, save_report=self.report)
            self.assertFalse(self.report.exists())
        self.review.write_text(valid)
        self.path.write_text(self.path.read_text().replace("rare", "other label"))
        with self.assertRaisesRegex(ValueError, "mismatch"):
            impact(self.path, **self.options, review=self.review)

    def test_cli_rejects_invalid_choices_and_unsafe_paths(self):
        old = self.path.read_bytes()
        self.review.symlink_to(self.review.with_name("missing"))
        for args in [("--limit", "-1"), ("--ignore", "unknown", "reason"),
                     ("--ignore", "1", " "), ("--keep", "1", "x", "--ignore", "1", "y"),
                     ("--review", str(self.path.parent)), ("--save-review", str(self.review)),
                     ("--save-review", str(self.report)), ("--save-review", str(self.path)),
                     ("--save-review", str(self.path.parent / "missing" / "file"))]:
            self.run_cli("--json", str(self.report), *args, expected=2)
            self.assertFalse(self.report.exists())
        self.assertEqual(old, self.path.read_bytes())
        self.assertTrue(self.review.is_symlink())
        self.assertFalse(self.review.resolve().exists())
        self.run_cli("--json", str(self.report))
        saved = self.report.read_bytes()
        self.run_cli("--json", str(self.report), "--ignore", "1", "test", expected=2)
        self.assertEqual(saved, self.report.read_bytes())

    def test_partial_write_rolls_back_new_files(self):
        original = json.dump

        def fail_second(data, *args, **kwargs):
            if data["format"] == "splitlens/impact-review-v1":
                raise OSError("mocked write failure")
            return original(data, *args, **kwargs)

        with patch("splitlens.impact.json.dump", fail_second), self.assertRaises(OSError):
            impact(self.path, **self.options, save_report=self.report, save_review=self.review)
        self.assertFalse(self.report.exists())
        self.assertFalse(self.review.exists())
