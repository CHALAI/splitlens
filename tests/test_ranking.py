"""Rank all distinct candidates independently of the index and report heap."""
from contextlib import redirect_stderr
from fractions import Fraction
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from splitlens.audit import Options, audit, normalize
from splitlens.cli import main
from splitlens.near import trigrams
from splitlens.review import report_id


class RankingTests(unittest.TestCase):
    def test_top_k_respects_score_ties_copies_and_omissions(self):
        with TemporaryDirectory() as folder:
            left, right = (Path(folder) / s for s in ("train.jsonl", "eval.jsonl"))
            base = "the delivery needs to be here by noon on Monday"
            candidates = [base + chr(i) for i in range(97, 123)]
            candidates += [base, base.upper(), candidates[0].upper(), base[:-1]]
            for file, rows in ((left, candidates), (right, [base, base])):
                file.write_text("".join(json.dumps({"text": r}) + "\n" for r in rows),
                                encoding="utf-8")
            target = trigrams(normalize(base))
            texts = [normalize(r) for r in candidates]
            expected = []
            for text in set(texts) - {normalize(base)}:
                grams = trigrams(text)
                dice = Fraction(2 * len(grams & target), len(grams) + len(target))
                self.assertGreaterEqual(dice, Fraction(3, 4))
                expected.append((-dice, texts.index(text) + 1, texts.count(text)))
            expected.sort()
            hashes = set()
            for k in (1, 2, 3, 5, 25):
                with self.subTest(depth=k):
                    report = audit(left, right, Options(top_k=k, limit=1))
                    hashes.add(report_id(report))
                    self.assertEqual(report["summary"]["omitted"], 1)
                    matches = report["findings"][0]["matches"]
                    self.assertEqual(matches["exact"]["count"], 2)
                    near = matches["near"]
                    self.assertEqual(near["count"], len(texts)-2)
                    self.assertEqual("alternatives" in near, k > 1)
                    ranked = [near, *near.get("alternatives", [])]
                    self.assertEqual(len(ranked), k)
                    for idx, (item, (score, first, copies)) in enumerate(zip(ranked, expected)):
                        self.assertEqual(item["train_row"], first)
                        self.assertEqual(Fraction(2*item["shared_trigrams"], item["size_sum"]), -score)
                        if k > 1:
                            self.assertEqual(item["count" if idx else "representative_count"], copies)
            self.assertEqual(len(hashes), 5)

    def test_invalid_depth(self):
        for depth in (False, 0, -1, 26, 1.5):
            with self.assertRaises(ValueError):
                Options(top_k=depth)
        with redirect_stderr(StringIO()) as err:
            self.assertEqual(main(["--train", "a.csv", "--eval", "b.csv", "--top-k", "3",
                                   "--exact-only"]), 2)
        self.assertIn("--top-k requires near matching", err.getvalue())
