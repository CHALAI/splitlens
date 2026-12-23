"""Check the output graph against an independent all-pairs calculation."""

from collections import Counter
from fractions import Fraction
from itertools import combinations, product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unicodedata
import unittest

from splitlens.partition import PartitionOptions, partition


def dense_graph(rows, options):
    """Keep every valid check on every pair, including redundant edges."""
    keys = {}
    grams = {}
    for i, row in enumerate(rows, 1):
        raw = unicodedata.normalize("NFKC", row[options.text] or "")
        text = " ".join(raw.casefold().split())
        keys[i] = {"exact": text}
        for check, field in (("id", options.identifier), ("group", options.group)):
            if field is not None and row[field] is not None:
                keys[i][check] = str(row[field]).strip()
        if not options.exact_only and len(text) >= options.min_chars:
            grams[i] = set(zip(text, text[1:], text[2:]))

    # Repeated keys contribute a star centered on their first occurrence.
    counts = {}
    for check in ("exact", "id", "group"):
        values = [k[check] for k in keys.values() if k.get(check)]
        counts[check] = len(values) - len(set(values))
    distinct_pairs = set()
    edges = {}
    for a, b in combinations(keys, 2):
        reasons = {k: None for k, v in keys[a].items() if v and v == keys[b].get(k)}
        if a in grams and b in grams and "exact" not in reasons:
            x, y = grams[a], grams[b]
            score = Fraction(2 * len(x & y), len(x) + len(y))
            if score >= options.threshold:
                reasons["near"] = score
                distinct_pairs.add(frozenset((keys[a]["exact"], keys[b]["exact"])))
        if reasons:
            edges[a, b] = reasons
    counts["near"] = len(distinct_pairs)
    return edges, counts


def reachable(start, edges):
    seen = {start}
    while True:
        neighbors = {i for a, b in edges if a in seen or b in seen for i in (a, b)}
        if neighbors <= seen:
            return seen
        seen.update(neighbors)


class PartitionOracle(unittest.TestCase):
    def compare(self, rows, **kwargs):
        options = PartitionOptions(**kwargs)
        edges, counts = dense_graph(rows, options)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.jsonl"
            path.write_text("\n\n".join(json.dumps(r) for r in rows), encoding="utf-8")
            if len(reachable(1, edges)) == len(rows):
                with self.assertRaises(ValueError):
                    partition(path, options)
                return
            report = partition(path, options)

        summary = report["summary"]
        self.assertEqual(summary["links"], counts)
        self.assertEqual(summary["rows"], len(rows))
        self.assertEqual(summary["linked_rows"], len({i for pair in edges for i in pair}))
        assigned = report["assignments"]
        self.assertEqual([a["row"] for a in assigned], list(range(1, len(rows) + 1)))
        self.assertEqual({a["split"] for a in assigned}, {"train", "eval"})
        for split in ("train", "eval"):
            self.assertEqual(summary[split], sum(a["split"] == split for a in assigned))
        index = {a["row"]: (a["component"], a["split"]) for a in assigned}
        for a, b in edges:
            self.assertEqual(index[a], index[b], (a, b, edges[a, b]))

        # Connectivity plus n-1 valid edges certifies a spanning tree.
        covered = []
        parts = report["components"]
        self.assertEqual(len({p["component"] for p in parts}), len(parts))
        for part in parts:
            ids = part["rows"]
            covered.extend(ids)
            self.assertCountEqual(ids, reachable(ids[0], edges))
            self.assertEqual(part["component"], min(ids))
            for i in ids:
                self.assertEqual(index[i], (part["component"], part["split"]))
            witness = []
            for link in part["links"]:
                a, b = sorted((link["a"], link["b"]))
                self.assertIn((a, b), edges)
                self.assertIn(link["check"], edges[a, b])
                if link["check"] == "near":
                    score = Fraction(2 * link["shared_trigrams"], link["size_sum"])
                    self.assertEqual(score, edges[a, b]["near"])
                    self.assertEqual(link["score"], round(float(score), 6))
                witness.append((a, b))
            self.assertEqual(len(witness), len(ids) - 1)
            self.assertCountEqual(ids, reachable(ids[0], witness))
        self.assertCountEqual(covered, index.keys())
        sizes = Counter(len(p["rows"]) for p in parts)
        self.assertEqual(summary["largest_component"], max(sizes))
        self.assertEqual(summary["components"], len(parts))
        return sizes

    def test_mixed_transitive_chain_and_single_component_refusal(self):
        # A duplicate, two Dice links at exactly 3/4, a group and an ID.
        # The two endpoints of the Dice chain have score 1/2.
        chain = [
            dict(text="  Ｘbcdef", g=None, k="A"),
            dict(text="xbcdef", g=None, k="a"),
            dict(text="abcdef", g="", k=None),
            dict(text="abcdex", g=" Team", k=None),
            dict(text=None, g="Team ", k=0),
            dict(text="z", g="team", k=" 0 "),
        ]
        settings = dict(identifier="k", group="g", min_chars=3)
        self.compare(chain, **settings)
        rows = chain + [dict(text=" ", g=None, k=""), dict(text="", g=" ", k=None)]
        self.assertEqual(self.compare(rows, **settings), {6: 1, 1: 2})
        for cutoff in (Fraction(750001, 1000000), Fraction(1)):
            with self.subTest(cutoff=cutoff):
                self.assertEqual(self.compare(rows, threshold=cutoff, **settings),
                                 {3: 1, 2: 1, 1: 3})

    def test_all_binary_strings_through_length_six(self):
        texts = ["".join(s) for n in range(3, 7) for s in product("ab", repeat=n)]
        # Include extra copies to exercise distinct-text near link accounting.
        rows = [{"text": t} for t in texts + texts[::7] + ["aaaa", "aaaa", "☂"]]
        for cutoff in (Fraction(1, 4), Fraction(2, 3), Fraction(3, 4), Fraction(1)):
            with self.subTest(cutoff=cutoff):
                self.compare(rows, threshold=cutoff, min_chars=3)
        self.compare(rows, exact_only=True, min_chars=3)
        self.compare(rows, min_chars=5)

    def test_weaker_match_is_the_only_bridge(self):
        # The middle edge scores .8, both outer edges .9. Taking only each
        # row's best match would incorrectly leave two components of size two.
        rows = [{"text": t} for t in ("abcdefghijkl", "abcdefghijkm", "XYcdefghijkm",
                                      "XYcdefghijkn", "independent")]
        self.assertEqual(self.compare(rows, threshold=Fraction(4, 5)), {4: 1, 1: 1})
        self.assertEqual(self.compare(rows, threshold=Fraction(9, 10)), {2: 2, 1: 1})

    def test_keys_and_labels_do_not_invent_links(self):
        samples = ["", None, "灯台の灯り", "灯台の灯り", "灯台の光", "🧭🧭🧭", "🧭🧭🧭🧭",
                   "\nStraße\t", "STRASSE", "ＣＡＦÉ", "cafe\u0301", "OK"]
        rows = [dict(doc=text, account=i // 3, source="x" if i % 2 else "", topic=i % 2)
                for i, text in enumerate(samples)]
        rows.append(dict(doc="independent", account=None, source=None, topic=1))
        for identifier, group in product((None, "account"), (None, "source")):
            with self.subTest(identifier=identifier, group=group):
                self.compare(rows, text="doc", identifier=identifier, group=group,
                             label="topic", min_chars=3, threshold=Fraction(1))
