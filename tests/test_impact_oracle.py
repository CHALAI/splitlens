"""Compare marginal and joint impact with reachability over every pair of rows."""

from itertools import combinations
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unicodedata
import unittest

from splitlens.impact import impact


def dense(rows):
    groups, texts, witnesses = {}, {}, {}
    for i, (_, group, text) in enumerate(rows, 1):
        groups[i] = ("" if group is None else str(group).strip()) or i
        texts[i] = " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())
        if texts[i]:
            witnesses.setdefault(texts[i], {}).setdefault(groups[i], i)
    bridges = {text: list(first.values()) for text, first in witnesses.items() if len(first) > 1}
    train = {i for i, (day, _, _) in enumerate(rows, 1) if day == 1}
    future = {i for i, (day, _, _) in enumerate(rows, 1) if day == 3}

    def risk(ignored):
        seen = future.copy()
        while True:
            more = {i for i in groups.keys() - seen for j in seen
                    if groups[i] == groups[j] or
                    (texts[i] and texts[i] == texts[j] and texts[i] not in ignored)}
            if not more:
                return len(train & seen)
            seen.update(more)

    base = risk(set())
    ranked = [dict(id=ids[0], rows=ids[:8], groups=len(ids), impact=base - risk({text}))
              for text, ids in bridges.items()]
    ranked.sort(key=lambda item: (-item["impact"], -item["groups"], item["id"]))
    return bridges, ranked, risk


class ImpactOracle(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "rows.jsonl"

    def compare(self, rows, rng=None):
        data = [dict(date=f"2025-01-0{day}", group=g, text=t) for day, g, t in rows]
        self.path.write_text("\n\n".join(map(json.dumps, data)), encoding="utf-8")
        bridges, ranked, risk = dense(rows)
        base = risk(set())
        if rng is None:
            selections = (s for n in range(len(bridges) + 1) for s in combinations(bridges, n))
        else:
            selections = [rng.sample(list(bridges), rng.randrange(len(bridges) + 1))]
        for selection in selections:
            decisions = [dict(id=bridges[t][0], action="ignore", reason="test") for t in selection]
            report = impact(self.path, time="date", group="group", cutoff="2025-01-03",
                            gap_days=1, choices=decisions)
            remaining = risk(selection)
            expected = dict(at_risk_train=base, group_only_train=risk(bridges),
                            remaining_train=remaining, disconnected_train=base - remaining,
                            bridge_texts=len(bridges), with_effect=sum(b["impact"] > 0 for b in ranked))
            self.assertEqual({k: report["summary"][k] for k in expected}, expected, selection)
            self.assertEqual([{k: b[k] for k in ("id", "rows", "groups", "impact")}
                              for b in report["bridges"]], ranked)

    def test_every_subset_of_parallel_and_serial_paths(self):
        rows = [(1, "A", "x"), (2, "B", "x"), (2, "A", "y"), (3, "B", "y"),
                (1, "A", "z"), (1, "C", "z"), (1, "C", "w"), (1, "D", "w")]
        self.compare(rows)

    def test_random_graphs(self):
        rng = Random(73129)
        groups = [0, "0 ", "A", "a", " B", "B", "C", "D", None, " "]
        texts = ["a", "Ａ", "a!", "b", "C d", " c   D ", "e", "ß", "ss", None, " "]
        for case in range(100):
            days = [1, 3] + rng.choices([1, 2, 3], k=rng.randrange(30))
            rng.shuffle(days)
            rows = [(d, rng.choice(groups), rng.choice(texts)) for d in days]
            with self.subTest(case=case):
                self.compare(rows, rng)
