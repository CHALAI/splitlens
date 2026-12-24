"""Counterfactual text links, checked against dense row comparisons and temporal."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from splitlens.bridges import bridge_sweep, bridges, bridges_html, main
from splitlens.partition import NoSplitError
from splitlens.temporal import TemporalOptions, temporal


class BridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "private-source.jsonl"
        self.options = dict(time="when", group="story", text="title",
                            cutoff="2025-01-03", gap_days=1)

    def write(self, rows):
        data = [dict(when=f"2025-01-0{d}", title=t, story=g) for d, t, g in rows]
        self.source.write_text("\n\n".join(map(json.dumps, data)), encoding="utf-8")
        return self.source

    def test_gap_only_path_and_fixed_fanout(self):
        rows = [(3, "future", 7), (2, " Ａ   B ", " 7 "), (2, "a b", "mid"),
                (2, "next", "mid"), (1, "NEXT", "past"), (2, "a b", "extra"),
                (1, "next", "past"), (1, "a", "past")]
        report = bridges(self.write(rows), **self.options)
        self.assertEqual(report["top_bridges"], [
            dict(groups=3, rows=[2, 3, 6]), dict(groups=2, rows=[4, 5])])
        self.assertEqual(report["summary"]["gap"], 4)
        group, two, three, *rest = report["policies"]
        self.assertEqual([r["largest_component"] for r in (group, two, three)], [3, 5, 8])
        self.assertEqual([r["at_risk_train"] for r in (group, two, three)], [0, 0, 3])
        self.assertEqual([r["exposed_eval"] for r in (group, two, three)], [0, 0, 1])
        self.assertEqual(three["at_risk_fraction"], 1)
        self.assertEqual(three["exposed_fraction"], 1)
        self.assertEqual(rest[-1]["components"], 1)

    def test_dense_graph_each_limit(self):
        # The same groups can be linked by multiple texts. A later text's
        # original fanout still governs when it is admitted.
        rows = [(1, "x", 1), (1, "x", 2), (2, "y", 1), (3, "y", 2), (3, "y", 3)]
        for size in (2, 3, 4, 5, 6, 10, 11):
            for i in range(size):
                rows.append((i % 3 + 1, f"title {size}", 100 * size + i))
        rows.extend([(1, "link", 400), (3, "link", 1100), (3, "duplicate", 400),
                     (1, "duplicate", 1100), (1, "x", 1), (1, "x", 1)])
        result = bridges(self.write(rows), **self.options)
        self.assertEqual([r["max_groups"] for r in result["policies"]], [1, 2, 3, 5, 10, None])
        self.assertEqual(result["top_bridges"][0]["groups"], 11)
        self.assertEqual(len(result["top_bridges"]), 10)
        self.assertEqual(len(result["top_bridges"][0]["rows"]), 8)
        spans = {t: len({g for _, title, g in rows if title == t}) for _, t, _ in rows}
        for policy in result["policies"]:
            limit = policy["max_groups"] or len(rows)
            enabled = {text for text in spans if 1 < spans[text] <= limit}
            remaining = set(range(len(rows)))
            sizes = []
            risk = exposed = crossing = 0
            while remaining:
                members = {remaining.pop()}
                while True:
                    more = {i for i in remaining for j in members
                            if rows[i][2] == rows[j][2] or
                            (rows[i][1] == rows[j][1] and rows[i][1] in enabled)}
                    if not more:
                        break
                    remaining -= more
                    members |= more
                sizes.append(len(members))
                train = sum(rows[i][0] == 1 for i in members)
                held = sum(rows[i][0] == 3 for i in members)
                if train and held:
                    risk += train
                    exposed += held
                    crossing += 1
            expected = dict(at_risk_train=risk, exposed_eval=exposed, crossing_components=crossing,
                            largest_component=max(sizes), components=len(sizes), bridge_texts=len(enabled))
            self.assertEqual({k: policy[k] for k in expected}, expected)
        self.assertEqual(result["policies"][1]["exposed_eval"], 3)

    def test_sweep_matches_temporal_and_individual_calls(self):
        rows = [(4, "same", ""), (3, "same", None), (1, " SAME ", 7), (2, "", 7),
                (1, " ", ""), (4, None, None), (3, "Title", "C"), (2, "different", "C")]
        path = self.write(rows)
        params = dict(time="when", text="title", group="story", gap_days=1)
        cuts = ["2025-01-04", "2025-01-02T19:00:00-05:00", "2025-01-03"]
        reports = bridge_sweep(path, cutoffs=cuts, **params)
        self.assertEqual(reports[1], reports[2])
        for cut, report in zip(cuts, reports):
            opts = dict(params, cutoff=cut)
            self.assertEqual(report, bridges(path, **opts))
            self.assertEqual(report["summary"]["empty_group"], 4)
            self.assertEqual(report["summary"]["empty_text"], 3)
            self.assertEqual(report["top_bridges"], [dict(groups=3, rows=[1, 2, 3])])
            self.assertEqual(report["policies"][1]["bridge_texts"], 0)
            plan = temporal(path, TemporalOptions(**opts, exact_only=True))
            self.assertEqual(report["input_id"], plan["input_id"])
            for key in ("train_before", "eval", "gap"):
                self.assertEqual(report["summary"][key], plan["summary"][key])
            for key in ("at_risk_train", "exposed_eval", "components", "largest_component",
                        "crossing_components", "at_risk_fraction"):
                self.assertEqual(report["policies"][-1][key], plan["summary"][key])

    def test_dispatch_example_ignores_ids_and_near_matching(self):
        path = Path(__file__).resolve().parents[1] / "examples/temporal/dispatch.csv"
        result = bridges(path, time="date", group="account", cutoff="2025-06-16", gap_days=2)
        self.assertEqual([p["policy"] for p in result["policies"]],
                         ["group_only", "le2", "le3", "le5", "le10", "all"])
        self.assertEqual([p["exposed_eval"] for p in result["policies"]], [1, 3, 3, 3, 3, 3])
        self.assertEqual([p["at_risk_train"] for p in result["policies"]], [1, 2, 2, 2, 2, 2])
        self.assertEqual([item["rows"] for item in result["top_bridges"]], [[6, 25], [27, 28]])

    def test_tied_fanout_uses_first_occurrence_before_second_group(self):
        self.write([(1, "first", "A"), (1, "second", "B"), (3, "second", "C"),
                    (2, "first", "A"), (3, "first", "D")])
        report = bridges(self.source, **self.options)
        self.assertEqual(report["top_bridges"], [
            dict(groups=2, rows=[1, 5]), dict(groups=2, rows=[2, 3])])

    def test_no_bridge_or_valid_window(self):
        self.write([(1, "only", 1), (3, "ONLY", 1), (2, "", 2)])
        report = bridges(self.source, **self.options)
        self.assertFalse(report["top_bridges"])
        self.assertIn("No nonempty normalized text", bridges_html(report))
        self.assertTrue(all(p["at_risk_train"] == 1 for p in report["policies"]))
        for bad in (dict(group=None), dict(group="when"), dict(gap_days=-1), dict(time="missing")):
            with self.assertRaises(ValueError):
                bridges(self.source, **dict(self.options, **bad))
        with self.assertRaises(ValueError):
            bridge_sweep(self.source, time="when", group="story", cutoffs=[])
        for day in ("2025-01-02", "2025-01-04"):
            with self.assertRaises(NoSplitError):
                bridges(self.source, **dict(self.options, cutoff=day))

    def test_cli_privacy_and_output_safety(self):
        source = self.source.with_suffix(".csv")
        source.write_text('when,story,title\n2025-01-01,secret-team,"secret\nsubject"\n\n'
                          '2025-01-03,secret-group,secret subject\n', encoding="utf-8")
        out, page = source.with_suffix(".json"), source.with_suffix(".html")
        command = ["--input", str(source), "--time", "when", "--group", "story",
                   "--text", "title", "--cutoff", "2025-01-03"]
        original = source.read_bytes()
        stream = StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            self.assertEqual(main(command), 2)
            self.assertEqual(main(command + ["--json", str(out), "--html", str(source)]), 2)
            self.assertEqual(main(command + ["--json", str(out), "--html", str(out)]), 2)
            self.assertFalse(out.exists())
            args = command + ["--json", str(out), "--html", str(page)]
            self.assertEqual(main(args), 0)
            self.assertEqual(main(args), 2)
            self.assertEqual(original, source.read_bytes())
            result = json.loads(out.read_text())
            self.assertEqual(result["top_bridges"], [dict(groups=2, rows=[1, 2])])
            self.assertEqual(bridges_html(result), page.read_text())
            self.assertNotIn("<script", page.read_text())
            source.write_text("when,story,title\nsecret-date,secret-key,secret-text\n")
            self.assertEqual(main(command + ["--json", str(self.source)]), 2)
            self.assertFalse(self.source.exists())
        for marker in ("private-source", "secret", "2025-01-01"):
            self.assertNotIn(marker, out.read_text() + page.read_text() + stream.getvalue())
