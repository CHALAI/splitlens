import json
import random
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from splitlens.audit import Options, audit
from splitlens.cli import main
from splitlens.cues import cues
from splitlens.near import NearIndex, _signature
from splitlens.review import read_decisions, report_id


class ReviewTests(unittest.TestCase):
    def setUp(self):
        handle = tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        folder = Path(handle.name)
        self.ref, self.ev = folder/"a.csv", folder/"b.csv"
        self.ref.write_text("text\na\nb\nc\nd\n", encoding="utf-8")
        self.ev.write_text("text\na\nb\nc\nd\ne\n", encoding="utf-8")
        self.review = folder/"decisions.json"
        self.out = folder/"manifest.jsonl"
        self.args = ["--train", str(self.ref), "--eval", str(self.ev), "--limit", "3",
                     "--review", str(self.review), "--manifest", str(self.out)]
        self.report = audit(self.ref, self.ev, Options(limit=3))
        self.data = dict(format="splitlens/review-v1", report_id=report_id(self.report),
                         total_flagged=4, queue_size=3,
                         decisions=[dict(eval_row=1, decision="exclude", note="private note"),
                                    dict(eval_row=3, decision="unsure", note="")])

    def run_app(self, *extra):
        self.review.write_text(json.dumps(self.data), encoding="utf-8")
        with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            return main([*self.args, *extra])

    def test_cli_emits_all_logical_rows_and_redacts_notes(self):
        self.assertEqual(self.run_app(), 0)
        text = self.out.read_text(encoding="utf-8")
        self.assertNotIn("private note", text)
        rows = list(map(json.loads, text.splitlines()))
        self.assertEqual([r["eval_row"] for r in rows], list(range(1, 6)))
        self.assertEqual([r["decision"] for r in rows],
                         ["exclude", "pending", "unsure", "omitted", "unflagged"])

    def test_different_source_even_with_identical_evidence_is_rejected(self):
        self.ev.write_text("text\na\nb\nc\nd\nf\n", encoding="utf-8")
        other = audit(self.ref, self.ev, Options(limit=3))
        self.assertEqual(other["findings"], self.report["findings"])
        self.assertNotEqual(other["input_id"], self.report["input_id"])
        self.assertEqual(self.run_app(), 2)
        self.assertFalse(self.out.exists())

    def test_manifest_rejects_input_alias_and_report_mismatch(self):
        for target in [self.review, self.ref, self.ev]:
            self.assertEqual(self.run_app("--manifest", str(target)), 2)
        self.assertEqual(self.run_app("--threshold", "0.9"), 2)
        self.assertFalse(self.out.exists())

    def test_corrupt_review_rows_rejected(self):
        for row in [0, 4, 5, 1, True, 2.0, "2"]:
            self.data["decisions"][-1]["eval_row"] = row
            self.assertEqual(self.run_app(), 2)
        bad = self.data["decisions"][-1]
        bad.update(eval_row=2, note="🌗"*1001)
        self.assertEqual(self.run_app(), 2)
        bad.update(note="", decision="delete")
        self.assertEqual(self.run_app(), 2)
        self.review.write_text('{"x":1,"x":1}', encoding="utf-8")
        with self.assertRaises(ValueError):
            read_decisions(self.review, self.report)


class BoundTests(unittest.TestCase):
    def test_signature_collision_has_no_effect_on_hits(self):
        self.assertEqual(_signature({1,2}), _signature({1025,2}))
        rng = random.Random(81)
        # Enough distinct trigrams to force collisions, plus unseen query grams.
        texts = ["".join(rng.choices("abcde123456789", k=48)) for _ in range(100)]
        refs = {t: [i, 1] for i,t in enumerate(texts)}
        for threshold in (Fraction(1,4), Fraction(2,3), Fraction(1)):
            new = NearIndex(refs, 3, threshold)
            old = NearIndex(refs, 3, threshold, use_bound=False)
            self.assertGreater(len(new.rank), 1024)
            for t in texts:
                self.assertEqual(list(new.find("新版" + t[2:])), list(old.find("新版" + t[2:])))
            self.assertEqual(new.comparisons + new.pruned, old.comparisons)

    def test_cues_and_order_with_insertions(self):
        self.assertEqual(cues("ship to peru", "do not ship to peru"), ["negation"])
        self.assertEqual(cues("send 4 to lima from paris", "send 3 to paris from lima"),
                         ["reordered", "numbers"])
        self.assertEqual(cues("a b a", "b a a"), [])
        self.assertEqual(cues("a 12.5% charge", "a 12.50% charge"), ["numbers"])
        self.assertEqual(cues("tickets cost $5", "tickets do not cost $5"), ["negation"])
