"""Regression tests for the match policy and prefix join."""

import json
import random
import unittest
from fractions import Fraction
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from splitlens.audit import Options, audit, normalize
from splitlens.near import NearIndex, trigrams
from splitlens.records import DataError, Fields, records


class MatchTests(unittest.TestCase):
    def test_normalization(self):
        self.assertEqual(normalize(" \nＳtraße\t\u00a0Cafe\u0301!"), "strasse café!")
        self.assertNotEqual(normalize("ABC?"), normalize("abc."))

    def test_index_agrees_with_cartesian_product(self):
        # Repeated grams, different lengths, Unicode and grams absent from train.
        rng = random.Random(13)
        small = ["".join(s) for n in range(3, 7) for s in product("ab", repeat=n)]
        mixed = ["".join(rng.choices("abΔ中文", k=n)) for n in range(3, 40)]
        texts = {text: [i, 1] for i, text in enumerate(small + mixed, 1)}
        for cutoff in map(Fraction, ["0.1", "0.5", "0.666667", "0.75", "0.9", "1"]):
            index = NearIndex(texts, 3, cutoff)
            for text in small + mixed + ["Δ" + t + "zz" for t in mixed]:
                a = trigrams(text)
                expected = set()
                for i, other in enumerate(texts, 1):
                    if text != other:
                        b = trigrams(other)
                        score = Fraction(2 * len(a & b), len(a) + len(b))
                        if score >= cutoff:
                            expected.add(i)
                actual = [hit.first for hit in index.find(text)]
                self.assertEqual(set(actual), expected, (text, cutoff))
                self.assertEqual(len(actual), len(expected))

    def test_float_threshold(self):
        self.assertEqual(Options(threshold=0.7).threshold, Fraction(7, 10))

    def test_inclusive_threshold(self):
        index = NearIndex({"abcdef": [1, 1]}, 3, Fraction(3, 4))
        # Three of four trigrams on each side.
        self.assertEqual(len(list(index.find("abcdeX"))), 1)
        self.assertEqual(len(list(index.find("abcdXY"))), 0)


class AuditTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.train = Path(directory.name) / "train.csv"
        self.eval = Path(directory.name) / "eval.jsonl"
        self.options = Options(fields=Fields("text", "id", "grp"))

    def write(self, train, evaluation):
        self.train.write_text(train, encoding="utf-8")
        self.eval.write_text(
            "".join(json.dumps(row) + "\n" for row in evaluation), encoding="utf-8"
        )

    def test_multiple_flags_and_duplicate_rows(self):
        self.write(
            "text,id,grp\nabcdefghijklmnop,1, A \nabcdefghijklmnop,2,b\n"
            "abcdefghijklmnox,3,b\nabcdefghijklmnoy,4,c\n",
            [dict(text="ABCDEFGHIJKLMNOP", id=2, grp=" b ")],
        )
        report = audit(self.train, self.eval, self.options)
        self.assertEqual(report["summary"]["flagged"], 1)
        matches = report["findings"][0]["matches"]
        self.assertEqual(matches["exact"], {"count": 2, "train_row": 1})
        self.assertEqual(matches["near"]["train_row"], 3)
        self.assertEqual(matches["near"]["count"], 2)
        self.assertEqual(matches["group"], {"count": 2, "train_row": 2})
        self.assertEqual(matches["id"], {"count": 1, "train_row": 2})

    def test_empty_values_skip_only_affected_checks(self):
        self.write(
            "text,id,grp\n , A ,\n,,\nyes,,team\n",
            [
                dict(text=None, id="A", grp=None),
                dict(text=" ", id="a", grp=" "),
                dict(text="YES", id=None, grp="Team"),
            ],
        )
        report = audit(self.train, self.eval, self.options)
        self.assertEqual(report["summary"]["by_check"], dict(exact=1, near=0, id=1, group=0))
        self.assertEqual(report["eval"]["empty_text"], 2)
        self.assertEqual(report["train"]["short_text"], 1)
        self.assertEqual(report["train"]["empty_group"], 2)

    def test_limit_does_not_change_counts(self):
        self.write("text\nhello\n", [{"text": "hello"}] * 4)
        report = audit(self.train, self.eval, Options(limit=1))
        self.assertEqual(report["summary"]["flagged"], 4)
        self.assertEqual(report["summary"]["omitted"], 3)
        self.assertEqual(len(report["findings"]), 1)
        self.assertEqual(len(audit(self.train, self.eval, Options(limit=0))["findings"]), 4)

    def test_csv_quoted_newline_bom_and_blank_line(self):
        self.write('\ufefftext\n"hello,\nworld"\n\nok\n', [dict(text="hello, world")])
        result = audit(self.train, self.eval)
        self.assertEqual(result["summary"]["flagged"], 1)
        self.assertEqual(result["train"]["rows"], 2)

    def test_invalid_input(self):
        for path, bad in [
            (self.train, "text,text\na,b"),
            (self.train, "text\na,b"),
            (self.train, "text\n"),
            (self.train, 'text\n"unterminated\n'),
            (self.eval, "[]"),
            (self.eval, '{"text":"abc","text":"xyz"}'),
            (self.eval, '{"text":"\\ud800"}'),
            (self.eval, '{"text":true}'),
            (self.eval, '{"text":NaN}'),
            (self.eval, '{"wrong":"key"}'),
            (self.eval, ""),
        ]:
            with self.subTest(contents=bad):
                path.write_text(bad, encoding="utf-8")
                with self.assertRaises(DataError):
                    list(records(path, Fields(), "test"))
        self.eval.write_bytes(b"\xff\n")
        with self.assertRaises(DataError):
            list(records(self.eval, Fields(), "test"))

    def test_no_text_duplicates(self):
        self.write("text\nhello\n", [{"text": "goodbye"}])
        report = audit(self.train, self.eval)
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["summary"]["flagged"], 0)
