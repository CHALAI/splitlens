"""Run with unittest, using only invented rows and aggregate counts."""
import json
from pathlib import Path
import tempfile
import unittest

from .study import DAY, SHA256, aggregate, iso, measure


class Chronology(unittest.TestCase):
    def test_gap_can_connect_a_story_without_a_direct_hit(self):
        rows = [(0, "Bridge", "b", "A"), (DAY, " BRIDGE ", "m", "B"),
                (2*DAY, "Update", "m", "B"), (2*DAY, "Elsewhere", "t", "C")]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tiny.jsonl"
            path.write_text("".join(json.dumps(dict(time=iso(t), text=text, category=c,
                                                     story=g)) + "\n"
                                    for t, text, c, g in rows), encoding="utf-8")
            b = measure(path, rows, 2*DAY, 1)
            a = measure(path, rows, 2*DAY, 0)
            self.assertEqual(measure(path, rows, 2*DAY, 2)["status"], "no_train")
            self.assertEqual(measure(path, rows, 3*DAY, 0)["status"], "no_eval")
        self.assertEqual((b["train_before"], b["gap"], b["eval"]), (1, 1, 2))
        self.assertEqual((a["direct"], b["direct"]), (1, 0))
        self.assertEqual((a["linked"], b["linked"], b["multi_category_linked"]), (1, 1, 1))
        self.assertEqual((a["earlier_linked"], b["earlier_linked"]), (2, 1))

    def test_frozen_denominators_and_policies(self):
        result = json.loads(Path(__file__).with_name("results.json").read_text())
        self.assertEqual(result["sha256"], SHA256)
        weeks = result["weeks"]
        self.assertEqual(len(weeks), 24)
        self.assertEqual(sum(w["rows"] for w in weeks) + result["omitted_partial_week"],
                         result["source_rows"])
        total = aggregate(weeks, "volume")
        self.assertEqual((total["weeks"], total["eval"], total["direct"], total["linked"]),
                         (21, 82504, 5390, 46235))
        paired = [w for w in weeks if w.get("buffer", {}).get("status") == "ok"]
        self.assertEqual(len(paired), 20)
        self.assertEqual(aggregate(paired, "volume")["eval"], aggregate(paired, "buffer")["eval"])
        for w in weeks:
            if not w["rows"]:
                continue
            for key in ("volume", "buffer", "weekend"):
                row = w[key]
                self.assertEqual(row["train_before"] + row["gap"] + row["eval"], w["rows"])
            self.assertEqual(w["volume"]["eval"], w["buffer"]["eval"])
            policies = list(w["sensitivity"].values())
            self.assertEqual(policies[0][1], w["volume"]["story_hits"])
            self.assertEqual(policies[-1][1:3], [w["volume"]["linked"], w["volume"]["earlier_linked"]])
            for values in zip(*policies):
                self.assertEqual(list(values), sorted(values))
