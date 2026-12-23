"""Review report safety and the browser-to-CLI contract."""

from html import unescape
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from splitlens.audit import Options, audit
from splitlens.render import html_report
from splitlens.review import read_decisions, report_id


def embedded_queue(html):
    match = re.search(r'<template id="payload">(.*?)</template>', html, re.DOTALL)
    return json.loads(unescape(match.group(1)))["rows"]


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.train = self.root / "training.jsonl"
        self.evaluation = self.root / "evaluation.jsonl"

    def compare(self, left, right, **settings):
        for path, rows in ((self.train, left), (self.evaluation, right)):
            payload = "".join(json.dumps({"text": row}) + "\n" for row in rows)
            path.write_text(payload, encoding="utf-8")
        return audit(self.train, self.evaluation, Options(**settings))

    def test_inert_template_preserves_excerpts(self):
        attack = '</template><script>alert(1)</script>&quot; "x" $cost \\ 🛶'
        report = self.compare([attack], [attack], include_examples=True)
        html = html_report(report)
        self.assertEqual(html.count("<script>"), 1)
        self.assertEqual(html.count("</template>"), 1)
        self.assertNotIn(attack, html)
        self.assertEqual(embedded_queue(html), report["findings"])

    def test_cues_visible_without_exposing_words(self):
        left = "Send this glacial dispatch from Oslo to Lyon by 17 April."
        right = "Send this glacial dispatch from Lyon to Oslo by 19 April."
        report = self.compare([left], [right], threshold=0.6)
        html = html_report(report)
        for secret in ["glacial", "Lyon", self.train.name, self.evaluation.name]:
            self.assertNotIn(secret, html)
        selected = embedded_queue(html)[0]["matches"]["near"]
        self.assertCountEqual(selected["cues"], ["reordered", "numbers"])
        self.assertNotIn("excerpt", selected)
        self.assertIn(report_id(report), html)
        self.assertNotIn(report["input_id"], html)

    def test_different_hidden_sources_invalidate_review(self):
        source = "A rare edition of a field guide"
        first = self.compare([source], [source])
        second = self.compare(["Revised draft"], ["Revised draft"])
        self.assertEqual(first["findings"], second["findings"])
        self.assertNotEqual(report_id(first), report_id(second))
        saved = self.root / "review.json"
        saved.write_text(json.dumps({
            "format": "splitlens/review-v1",
            "report_id": report_id(first),
            "queue_size": 1,
            "total_flagged": 1,
            "decisions": [{"eval_row": 1, "decision": "keep", "note": "Version checked."}],
        }), encoding="utf-8")
        self.assertEqual(read_decisions(saved, first), {1: "keep"})
        with self.assertRaises(ValueError):
            read_decisions(saved, second)

    def test_detailed_queue_excludes_omitted_rows(self):
        train = ["Included entry", "Omitted sample"]
        report = self.compare(train, train, include_examples=True, limit=1)
        html = html_report(report)
        self.assertIn("Included entry", html)
        self.assertNotIn("Omitted sample", html)
        self.assertEqual(len(embedded_queue(html)), 1)
        self.assertIn("total_flagged:2", html)
        self.assertIn("Rerun with --limit 0", html)

    def test_all_saved_candidates_reach_the_picker_without_excerpt_leaks(self):
        left = ["Please send the parcel from Oslo to Seattle on Tuesday.",
                "Please send the parcel from Seattle to Paris on Tuesday."]
        right = ["Please send the parcel from Seattle to Oslo on Tuesday."]
        for include in (False, True):
            with self.subTest(include_examples=include):
                report = self.compare(left * 2, right, threshold=0.7, top_k=2, include_examples=include)
                html = html_report(report)
                near = embedded_queue(html)[0]["matches"]["near"]
                self.assertEqual(near["count"], 4)
                self.assertEqual(near["representative_count"], 2)
                self.assertEqual(len(near["alternatives"]), 1)
                self.assertEqual(near["alternatives"][0]["count"], 2)
                self.assertNotEqual(near["cues"], near["alternatives"][0]["cues"])
                self.assertEqual("Paris" in html, include)
                self.assertEqual("excerpt" in near["alternatives"][0], include)
                self.assertIn(report_id(report), html)
                self.assertIn('id="candidate"', html)

    def test_empty_and_exact_only(self):
        report = self.compare(["text"], ["other"], exact_only=True)
        html = html_report(report)
        self.assertEqual(embedded_queue(html), [])
        self.assertIn("No overlaps detected with these settings.", html)
        self.assertRegex(html, r'<select id="cue" [^>]*hidden>')
        self.assertRegex(html, r'<select id="score" [^>]*hidden>')
