"""The temporal review contains evidence without source text or raw field values."""

import csv
import json
import re
import unittest
from html import unescape
from pathlib import Path
from tempfile import TemporaryDirectory

from splitlens.audit import Options, audit
from splitlens.records import Fields
from splitlens.temporal import TemporalOptions, temporal
from splitlens.temporal_view import temporal_html


SOURCE = Path(__file__).resolve().parents[1] / "examples" / "temporal" / "dispatch.csv"


def payload(html):
    body = re.search(r'<template id="data">(.*?)</template>', html, re.DOTALL)
    return json.loads(unescape(body.group(1)))


class TemporalViewTests(unittest.TestCase):
    def measured(self, purge=True):
        options = TemporalOptions(
            time="date", cutoff="2025-06-16", gap_days=2, purge=purge,
            identifier="id", group="account", label="label",
        )
        report = temporal(SOURCE, options)
        with SOURCE.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        with TemporaryDirectory() as folder:
            files = [Path(folder) / name for name in ("train.jsonl", "eval.jsonl")]
            for path in files:
                path.write_text("".join(
                    json.dumps(rows[a["row"]-1]) + "\n"
                    for a in report["assignments"] if a["split"] == path.stem
                ), encoding="utf-8")
            # Even an audit that includes excerpts must not copy them to the temporal view.
            report["audit"] = audit(*files, Options(Fields("text", "id", "account"),
                                                    include_examples=True))
        return report

    def test_gap_witness_and_class_shift_in_demo(self):
        report = self.measured()
        html = temporal_html(report)
        self.assertIn("Re-audit found no direct matches", html)
        self.assertIn("32.8% → 42.1%", html)
        self.assertIn("2025-06-14 UTC", html)
        self.assertIn("2025-06-16", html)
        data = payload(html)
        rows = {row[0]: row for row in data["rows"]}
        self.assertEqual(len(rows), 32)
        self.assertEqual([rows[i][3] for i in (1, 4, 21, 24)],
                         ["purged", "purged", "gap", "eval"])
        self.assertIn([1, 4, "group", None], data["links"])
        self.assertIn([4, 21, "id", None], data["links"])
        self.assertIn([21, 24, "near", 0.854839], data["links"])
        self.assertEqual(rows[24][4:], [True, []])
        self.assertEqual(rows[25][4:], [True, [["exact", 6]]])
        self.assertIn(["L4", 3, 0, 3], data["labels"])
        self.assertEqual(html, temporal_html(json.loads(json.dumps(report, sort_keys=True))))

    def test_unpurged_and_private(self):
        report = self.measured(purge=False)
        report["source_sha256"] = "private-digest"
        report["command"] = {"identifier": "private-field"}
        html = temporal_html(report)
        self.assertIn("Re-audit found overlap", html)
        self.assertIn("Purge off", html)
        self.assertIn("32.8% → 32.8%", html)
        self.assertIn("default-src 'none'", html)
        self.assertEqual(payload(html)["rows"][0][3], "train")
        for private in ("loose lithium", "THE PARCEL", "hazmat", "D04", "alder",
                        "2025-06-01", SOURCE.name, report["input_id"],
                        "private-digest", "private-field"):
            self.assertNotIn(private, html)

    def test_no_success_badge_for_missing_or_inconsistent_audit(self):
        report = self.measured()
        baseline = report["audit"]
        for path, key, value in (("settings", "threshold", 0.8), ("train", "rows", 100),
                                 ("summary", "flagged", 4), ("summary", "by_check", {})):
            with self.subTest(path=path, key=key):
                report["audit"] = json.loads(json.dumps(baseline))
                report["audit"][path][key] = value
                self.assertIn("Re-audit mismatch", temporal_html(report))
        report.pop("audit")
        self.assertIn("No re-audit recorded", temporal_html(report))

    def test_no_label_field_and_instant_precision(self):
        report = temporal(SOURCE, TemporalOptions(
            time="date", cutoff="2025-06-14T23:00:00.000001-04:00", exact_only=True,
        ))
        html = temporal_html(report)
        self.assertIn("2025-06-15 03:00:00.000001", html)
        self.assertIn("Near matching was disabled", html)
        self.assertIn('id="labels" hidden', html)
        self.assertEqual(payload(html)["labels"], [])
        self.assertTrue(all(row[2] is None for row in payload(html)["rows"]))

    def test_escape_markup_in_text_and_inert_data(self):
        report = self.measured()
        marker = '</template><script>alert("unsafe")</script>&lt;'
        report["warnings"] = [marker]
        report["labels"][0]["label"] = marker
        report["settings"]["cutoff"] = marker
        html = temporal_html(report)
        self.assertNotIn(marker, html)
        self.assertEqual(html.count("<script>"), 1)
        self.assertEqual(html.count("</template>"), 1)
        self.assertEqual(payload(html)["labels"][0][0], marker)
