"""Exercise the actual module command, report rendering and release fixture."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmark.run import evaluate

ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.html = self.directory / "report.html"
        self.json = self.directory / "report.json"
        self.train = ROOT / "examples/train.csv"
        self.eval = ROOT / "examples/eval.jsonl"

    def run_cli(self, *args, seed="1"):
        result = subprocess.run(
            [sys.executable, "-m", "splitlens", "--train", self.train, "--eval", self.eval,
             "--json", self.json, "--html", self.html, *args],
            capture_output=True, text=True, cwd=ROOT, env={**os.environ, "PYTHONHASHSEED": seed},
        )
        self.assertNotIn("Traceback", result.stderr)
        return result

    def test_quickstart_and_reproducibility(self):
        args = ("--id", "id", "--group", "account")
        result = self.run_cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("5 of 10", result.stdout)
        artifacts = self.html.read_text(encoding="utf-8"), self.json.read_text(encoding="utf-8")
        self.assertEqual(json.loads(artifacts[1])["summary"]["by_check"],
                         {"exact": 1, "near": 2, "id": 1, "group": 2})
        for content in (*artifacts, result.stdout):
            for secret in ("resend", "req-105", "elm-19", str(self.train)):
                self.assertNotIn(secret, content)
        self.assertEqual(self.run_cli(*args, seed="2").returncode, 0)
        self.assertEqual(artifacts[0], self.html.read_text(encoding="utf-8"))
        self.assertEqual(artifacts[1], self.json.read_text(encoding="utf-8"))

    def test_escaping(self):
        self.train = self.directory / "train.csv"
        self.eval = self.directory / "eval.jsonl"
        payload = '</blockquote><script>alert(1)</script>&"'
        self.train.write_text("text\n" + payload, encoding="utf-8")
        self.eval.write_text(json.dumps({"text": payload}), encoding="utf-8")
        result = self.run_cli("--include-examples")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = self.html.read_text(encoding="utf-8")
        self.assertNotIn(payload, report)
        self.assertIn("&lt;script&gt;alert(1)", report)
        self.assertIn(payload, json.loads(self.json.read_text(encoding="utf-8"))["findings"][0]["excerpt"])
        self.assertNotIn(payload, result.stdout)

    def test_gate_and_validation(self):
        result = self.run_cli("--fail-on", "near", "--limit", "1")
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.html.is_file())
        result = self.run_cli("--threshold", "1", "--fail-on", "near")
        self.assertEqual(result.returncode, 0)
        for args in [
            ("--threshold", "0"), ("--threshold", "nan"), ("--min-chars", "2"),
            ("--limit", "-2"), ("--exact-only", "--fail-on", "near"),
            ("--fail-on", "group"), ("--id", "text"), ("--html", self.json),
            ("--text", "other"),
        ]:
            with self.subTest(args=args):
                self.assertEqual(self.run_cli(*args).returncode, 2)

    def test_conflicting_outputs_leave_no_partial_report(self):
        result = self.run_cli("--html", self.json / "nested.html")
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.json.exists())
        blocked = self.directory / "blocked"
        blocked.touch()
        result = self.run_cli("--html", blocked / "nested.html")
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.json.exists())

    def test_reject_input_overwrite(self):
        self.train = self.directory / "input.csv"
        self.train.write_text("text\nhello\n", encoding="utf-8")
        self.assertEqual(self.run_cli("--json", self.train).returncode, 2)
        self.assertEqual(self.train.read_text(encoding="utf-8"), "text\nhello\n")

    def test_data_errors_redact_private_content(self):
        self.eval = self.directory / "bad.jsonl"
        self.eval.write_text('{"text":"ok"}\nSECRET', encoding="utf-8")
        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("eval record 2", result.stderr)
        self.assertNotIn("SECRET", result.stderr)
        self.assertFalse(self.json.exists())

    def test_benchmark(self):
        results = list(evaluate())
        self.assertEqual([(r["tp"], r["fp"], r["fn"], r["tn"]) for r in results],
                         [(12, 0, 24, 24), (24, 12, 12, 12), (24, 12, 12, 12), (22, 2, 14, 22)])
