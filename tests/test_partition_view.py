"""Check the offline report against materialized data and its independent audit."""

import json
import re
import unittest
from html import unescape
from pathlib import Path
from tempfile import TemporaryDirectory

from splitlens.audit import Options, audit
from splitlens.partition import PartitionOptions, partition
from splitlens.partition_view import partition_html


def payload(html):
    text = re.search(r'<template id="data">(.*?)</template>', html, re.DOTALL)
    return json.loads(unescape(text.group(1)))


class PartitionViewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "private-source.jsonl"
        self.records = [
            {"text": "isolated sample", "secret": "class-x"},
            {"text": "Freight log for depot 21.", "secret": "class-x"},
            {"text": "Freight log for depot 22.", "secret": "class-y"},
            {"text": "Freight log for depot 22.", "secret": "class-y"},
            {"text": "New request for reimbursement.", "secret": "class-z"},
        ]
        self.write(self.source, self.records)

    @staticmethod
    def write(path, rows):
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def measured(self):
        report = partition(self.source, PartitionOptions(label="secret"))
        splits = [self.root / "train.jsonl", self.root / "eval.jsonl"]
        for split in splits:
            self.write(split, [self.records[a["row"]-1] for a in report["assignments"]
                               if a["split"] == split.stem])
        report["audit"] = audit(*splits, Options())
        return report

    def test_witnesses_survive_and_private_fields_stay_out(self):
        report = self.measured()
        report["command"] = {"label": "secret"}
        report["source_sha256"] = "private-digest"
        html = partition_html(report)
        self.assertIn("Re-audit passed", html)
        self.assertIn("Target 20%", html)
        self.assertIn("Total variation", html)
        for private in ("class-x", "secret", "Freight log", self.source.name,
                        report["input_id"], "private-digest"):
            self.assertNotIn(private, html)
        visible = payload(html)
        group = next(g for g in visible["groups"] if len(g[2]) == 3)
        self.assertEqual(group[2], [2, 3, 4])
        self.assertEqual({link[2] for link in group[3]}, {"exact", "near"})
        self.assertEqual(visible["classes"]["3"], "L2")
        self.assertEqual(partition_html(json.loads(json.dumps(report, sort_keys=True))), html)

    def test_recheck_requires_matching_parameters_and_zero_counts(self):
        report = self.measured()
        settings = report["audit"]["settings"]
        settings["threshold"] = 0.5
        self.assertIn("Re-audit mismatch", partition_html(report))
        settings["threshold"] = 0.75
        report["audit"]["summary"]["by_check"]["exact"] = 1
        self.assertIn("Overlap detected", partition_html(report))
        report.pop("audit")
        self.assertIn("No re-audit recorded", partition_html(report))

    def test_escaping_and_stable_evidence(self):
        report = self.measured()
        marker = '</template><script>alert("unsafe")</script>&amp;'
        report["warnings"] = [marker]
        report["labels"][0]["label"] = marker
        html = partition_html(report)
        self.assertNotIn(marker, html)
        self.assertEqual(html.count("<script>"), 1)
        self.assertEqual(html.count("</template>"), 1)
        self.assertEqual(payload(html)["labels"][0][0], marker)
        self.assertIn("default-src 'none'", html)

    def test_audit_disabled_and_without_labels(self):
        report = partition(self.source, PartitionOptions(exact_only=True))
        html = partition_html(report)
        self.assertIn("Input links", html)
        self.assertIn("Near matching was disabled", html)
        self.assertIn("No re-audit recorded", html)
        self.assertEqual(payload(html)["classes"], {})

    def test_exact_bundle_exposes_skipped_coverage(self):
        self.write(self.source, [{"text": "short"}, {"text": "x"}, {"text": ""}])
        report = partition(self.source)
        parts = [self.root / "train.jsonl", self.root / "eval.jsonl"]
        for path, n in zip(parts, (report["summary"]["train"], report["summary"]["eval"])):
            self.write(path, [{"text": ""}] * n)
        report["audit"] = audit(*parts, Options())
        html = partition_html(report)
        self.assertIn("Skipped checks by split", html)
        self.assertIn("blank texts", html)
