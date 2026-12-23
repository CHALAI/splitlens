"""Check that the public aggregates reconcile, without downloading PAWS."""

import json
from pathlib import Path
import unittest

from .data import REVISION
from .figure import render


def saved(stem):
    return json.loads(Path(__file__).with_name(stem + ".json").read_text(encoding="utf-8"))


class PublicResults(unittest.TestCase):
    def test_compare_with_prefix_only_run(self):
        old = saved("prefix")
        new = saved("ranks")
        self.assertEqual(old["data_revision"], REVISION)
        self.assertEqual(new["data_revision"], REVISION)
        for group in ("background", "with_mates"):
            now = new[group]
            now["near_comparisons"] += now.pop("pruned_by_signature")
            for key in ("exact_strata", "designated_in_top_k"):
                now.pop(key, None)
            self.assertEqual(old[group], now)

    def test_exact_groups_cover_every_query_at_each_depth(self):
        data = saved("ranks")
        enriched = data["with_mates"]
        strata = enriched["exact_strata"].values()
        self.assertEqual(sum(s["queries"] for s in strata), data["positive_queries"])
        ranks = enriched["designated_in_top_k"]
        self.assertEqual(enriched["top_returns_designated_positive_text"], ranks["1"])
        for k, count in ranks.items():
            self.assertEqual(sum(s["hits"][k] for s in strata), count)
        for group in strata:
            hits = list(group["hits"].values())
            self.assertEqual(sorted(hits), hits)
            self.assertLessEqual(max(hits), group["queries"])
        paired = saved("paired")["test"]
        self.assertEqual(paired["positives"], data["positive_queries"])
        self.assertLessEqual(ranks["25"], paired["metrics"]["dice_075"]["tp"])

    def test_figure_uses_the_published_counts(self):
        expected = Path(__file__).with_name("paired.svg").read_text(encoding="utf-8")
        self.assertEqual(render(saved("paired"), saved("ranks")), expected)
