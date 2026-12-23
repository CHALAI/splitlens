"""Small offline tests with no optional dependencies or source corpus."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from .paired import groups, metrics, tune
from .retrieval import experiment


class Verification(unittest.TestCase):
    def test_shared_sentences_on_either_side_link_transitively(self):
        a,b,c,d = groups([("a","b"),("e","c"),("g","h"),("c","a")])
        self.assertTrue(a == b == d and a != c)

    def test_inclusive_threshold_ties(self):
        self.assertEqual(tune([1,0], [0.82,0.5]), 0.501)
        self.assertEqual(metrics([1,1,0,0],[True,False,False,False])["balanced_accuracy"], 0.75)

    def test_positive_query_with_wrong_top_match(self):
        train = [dict(sentence1="the unrelated reference")]
        test = [dict(sentence1="an entirely different phrase",
                     sentence2="the unrelated reference", label=1)]
        with TemporaryDirectory() as work:
            data = experiment(train, test, Path(work))
        self.assertEqual(data["with_mates"]["flagged_positive_queries"], 1)
        self.assertEqual(data["with_mates"]["top_returns_designated_positive_text"], 0)
