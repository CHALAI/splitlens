"""Check bounded pair discovery, four-state previews, and physical evidence."""

from contextlib import redirect_stdout
from io import StringIO
from itertools import combinations
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest

from splitlens.cli import main
from splitlens.impact import impact


SAMPLE = Path(__file__).resolve().parents[1] / "examples/impact/delivery.csv"
SPLIT = dict(time="date", group="account", cutoff="2025-06-16", gap_days=2)


def decision(key, action="ignore"):
    return dict(id=key, action=action, reason="Private note")


class PairTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "trial.jsonl"
        self.out = self.source.with_suffix(".json")
        self.log = self.source.with_name("decisions.json")

    def write(self, rows):
        data = [dict(date=f"2025-06-{day:02}", account=group, text=text)
                for day, group, text in rows]
        self.source.write_text("\n".join(map(json.dumps, data)), encoding="utf-8")

    def test_delivery_search_and_paths(self):
        result = impact(SAMPLE, **SPLIT, pair=(11, 12), find_pairs=20)
        self.assertEqual(result["pair_search"], dict(limit=20, eligible=3, checked_ids=[15, 11, 12],
                         pairs_checked=3, complete=True, matches=[dict(ids=[11, 12], joint=3)]))
        self.assertEqual(result["pair"], dict(
            ids=[11, 12], ignored_elsewhere=[], at_risk_train=15, individual=[0, 0],
            joint=3, interaction=3, remaining_train=12, exposed_eval=6, remaining_exposed_eval=4,
            disconnected_rows=[11, 12, 13], joint_only_rows=[11, 12, 13], overlap_rows=[],
            witnesses=[dict(ignored=[11], rows=[11, 12, 26],
                            links=[dict(check="group"), dict(check="exact", id=12)]),
                       dict(ignored=[12], rows=[11, 25], links=[dict(check="exact", id=11)])]))
        self.assertEqual(result["summary"]["ignored"], 0)
        self.assertEqual(result["summary"]["remaining_train"], 15)
        partial = impact(SAMPLE, **SPLIT, find_pairs=2)["pair_search"]
        self.assertEqual(partial, dict(limit=2, eligible=3, checked_ids=[15, 11],
                                        pairs_checked=1, complete=False, matches=[]))

    def test_cli_preview_preserves_review_and_uses_other_ignores(self):
        command = ["impact", "--input", str(SAMPLE), "--time", "date", "--group", "account",
                   "--cutoff", "2025-06-16", "--gap-days", "2", "--limit", "1",
                   "--ignore", "1", "Private note", "--ignore", "12", "Private note",
                   "--keep", "11", "Private note", "--pair", "12", "11", "--find-pairs", "20",
                   "--json", str(self.out), "--save-review", str(self.log)]
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(command), 0)
        self.assertIn("Interaction +3", output.getvalue())
        self.assertIn("Row 11 --text 11--> 25", output.getvalue())
        self.assertNotIn("Private note", output.getvalue() + self.out.read_text())
        self.assertNotIn("Pine", output.getvalue() + self.out.read_text())
        report = json.loads(self.out.read_text())
        self.assertEqual(report["pair"]["ignored_elsewhere"], [1])
        self.assertEqual(report["pair"]["at_risk_train"], 9)
        self.assertEqual(report["pair"]["remaining_train"], 6)
        self.assertEqual(report["summary"]["remaining_train"], 9)
        self.assertEqual(report["pair_search"]["matches"], [dict(ids=[11, 12], joint=3)])
        self.assertEqual(json.loads(self.log.read_text())["choices"],
                         [decision(1), decision(11, "keep"), decision(12)])
        self.assertEqual(impact(SAMPLE, **SPLIT, pair=(12, 11), find_pairs=20, review=self.log),
                         report)

    def test_intersection_and_alternative_beyond_rank_witness_limit(self):
        self.write([(1, "A", "x"), (14, "B", "x"), (15, "B", "y"), (16, "C", "y")])
        pair = impact(self.source, **SPLIT, pair=(1, 3))["pair"]
        self.assertEqual(pair["individual"], [1, 1])
        self.assertEqual((pair["joint"], pair["interaction"]), (1, -1))
        self.assertEqual(pair["overlap_rows"], [1])
        self.assertEqual(pair["witnesses"][0]["rows"], [1, 2, 3, 4])
        self.assertEqual(pair["witnesses"][0]["ignored"], [])
        rows = [(14, i, "x") for i in range(8)]
        rows.extend([(1, "A", "x"), (16, "B", "x"), (1, "A", "y"), (16, "B", "y")])
        self.write(rows)
        data = impact(self.source, **SPLIT, pair=(1, 11))
        self.assertEqual(data["bridges"][0]["rows"], list(range(1, 9)))
        self.assertEqual(data["pair"]["witnesses"][1]["rows"], [9, 10])
        self.write(rows + [(1, "A", "z"), (16, "B", "z")])
        data = impact(self.source, **SPLIT, pair=(1, 11), find_pairs=20)
        self.assertEqual(data["pair_search"]["matches"], [])
        self.assertEqual(data["pair"]["joint"], 0)
        self.assertEqual(data["pair"]["witnesses"], [dict(ignored=[1, 11], rows=[9, 13, 14],
                         links=[dict(check="group"), dict(check="exact", id=13)])])

    def test_search_cap_and_direct_preview_outside_it(self):
        self.write([(day, f"{i}-{day}", f"{i}-{k}") for i in range(33)
                    for k in range(2) for day in (1, 16)])
        data = impact(self.source, **SPLIT, find_pairs=64, pair=(129, 131))
        search = data["pair_search"]
        self.assertEqual((search["eligible"], search["pairs_checked"]), (66, 2016))
        self.assertFalse(search["complete"])
        self.assertEqual(search["matches"], [dict(ids=[k, k + 2], joint=2) for k in range(1, 129, 4)])
        self.assertEqual(data["pair"]["joint"], 2)

    def test_invalid_pair_or_limit_leaves_no_files(self):
        cases = [dict(pair=v) for v in [(1, 1), (True, 12), (11.0, 12), (11, 999),
                                        (11,), [11, 12, 1], "11", ([], {})]]
        cases.extend(dict(find_pairs=v) for v in [False, 0, 1, 65, 2.5, "20"])
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                impact(SAMPLE, **SPLIT, save_report=self.out, save_review=self.log, **case)
            self.assertFalse(self.out.exists())
            self.assertFalse(self.log.exists())

    def test_random_pairs_against_repeated_whole_graph_queries(self):
        rng = Random(73129)
        for _ in range(50):
            rows = [(1, "a", "x"), (16, "b", "x"), (15, "a", "y"), (2, "c", "y")]
            rows += [(rng.choice([2, 14, 16]), rng.choice(["b", "c", "d", "e", "", None]),
                      rng.choice(["", "X", "y", "z", "w", "v"])) for _ in range(12)]
            self.write(rows)
            base = impact(self.source, **SPLIT, find_pairs=4)
            a, b, *rest = rng.sample([x["id"] for x in base["bridges"]], len(base["bridges"]))
            ignored = set(rest[::2])
            pair = impact(self.source, **SPLIT, choices=[decision(i) for i in ignored | {a}],
                          pair=(a, b))["pair"]

            def run(blocked):
                return impact(self.source, **SPLIT, choices=[decision(i) for i in blocked])

            def lost(*ids):
                return set(run(ignored.union(ids))["disconnected_rows"])

            prior = lost()
            first, second, both = [s - prior for s in (lost(a), lost(b), lost(a, b))]
            self.assertEqual(pair["individual"], [len(first), len(second)])
            self.assertEqual(pair["joint"], len(both))
            self.assertEqual(pair["overlap_rows"], sorted(first & second))
            self.assertEqual(pair["joint_only_rows"], sorted(both - first - second))
            self.assertEqual(pair["interaction"], len(both) - len(first) - len(second))
            self.assertEqual(pair["remaining_exposed_eval"],
                             run(ignored | {a, b})["summary"]["remaining_exposed_eval"])
            search = base["pair_search"]
            matches = []
            for ids in combinations(search["checked_ids"], 2):
                joint = run(ids)["summary"]["disconnected_train"]
                if joint:
                    matches.append(dict(ids=sorted(ids), joint=joint))
            self.assertEqual(search["matches"], sorted(matches, key=lambda m: (-m["joint"], m["ids"])))
            for witness in pair["witnesses"]:
                path = witness["rows"]
                self.assertLess(rows[path[0] - 1][0], 14)
                self.assertGreaterEqual(rows[path[-1] - 1][0], 16)
                self.assertEqual(len(path) - 1, len(witness["links"]))
                for i, j, link in zip(path, path[1:], witness["links"]):
                    left, right = rows[i - 1], rows[j - 1]
                    if link["check"] == "group":
                        self.assertTrue(left[1] and left[1] == right[1])
                    else:
                        self.assertNotIn(link["id"], ignored.union(witness["ignored"]))
                        self.assertTrue(left[2] and left[2].lower() == right[2].lower())
                        self.assertEqual(left[2].lower(), rows[link["id"] - 1][2].lower())
