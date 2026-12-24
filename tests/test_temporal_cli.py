"""Verify chronological export, post-write checks, privacy and deterministic replay."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from splitlens.audit import audit
from splitlens.cli import main
from splitlens.partition_cli import _materialize


DEMO = Path(__file__).resolve().parents[1] / "examples/temporal/dispatch.csv"


class TemporalCommandTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.source = self.folder / "private.csv"
        self.source.write_bytes(DEMO.read_bytes())
        self.out = self.folder / "created"
        self.rules = ["--time", "date", "--cutoff", "2025-06-16", "--gap-days", "2",
                      "--id", "id", "--group", "account", "--label", "label"]

    def args(self, *extra, verify=False):
        cmd = ["verify"] if verify else ["temporal", *self.rules]
        return [*cmd, "--input", str(self.source), "--out", str(self.out), *extra]

    def invoke(self, *extra, success=True, **kwargs):
        messages = StringIO()
        with redirect_stderr(messages), redirect_stdout(messages):
            code = main(self.args(*extra, **kwargs))
        self.assertEqual(code, 0 if success else 2, messages.getvalue())
        return messages.getvalue()

    def report(self):
        return json.loads((self.out / "report.json").read_bytes())

    def test_future_set_unchanged_before_and_after_purge(self):
        raw = self.source.read_bytes().splitlines(keepends=True)
        self.assertIn("4 flagged", self.invoke())
        baseline = self.report()
        self.assertEqual(baseline["after"], baseline["before"])
        self.assertEqual(baseline["before"]["by_check"], dict(id=1, group=1, near=1, exact=1))
        self.assertEqual((self.out / "train.csv").read_bytes(), b"".join(raw[:21]))
        future = (self.out / "eval.csv").read_bytes()
        self.assertEqual(future, raw[0] + b"".join(raw[24:]))
        self.invoke(verify=True)
        self.out = self.folder / "purged"
        messages = self.invoke("--purge")
        report = self.report()
        self.assertEqual(report["before"], baseline["before"])
        self.assertEqual(report["after"]["flagged"], 0)
        self.assertEqual(report["audit"]["summary"]["by_check"], report["after"]["by_check"])
        self.assertEqual(report["summary"]["exposed_eval"], 6)
        self.assertEqual(report["summary"]["train"], 14)
        self.assertEqual((self.out / "eval.csv").read_bytes(), future)
        self.assertEqual((self.out / "train.csv").read_bytes(),
                         b"".join(raw[i] for i in range(21) if i not in {1, 4, 6, 8, 9, 11}))
        log = (self.out / "assignments.jsonl").read_bytes().splitlines()
        self.assertEqual(list(map(json.loads, log)), report["assignments"])
        self.assertEqual(set(p.name for p in self.out.iterdir()),
                         {"train.csv", "eval.csv", "report.html", "report.json", "assignments.jsonl"})
        for filename in ("report.json", "report.html", "assignments.jsonl"):
            output = messages + (self.out / filename).read_text(encoding="utf-8")
            for secret in ("2025-06-01", "alder", "D04", "hazmat", "lithium", str(self.folder)):
                self.assertNotIn(secret, output)
        pin = hashlib.sha256((self.out / "report.json").read_bytes()).hexdigest()
        self.assertIn(pin, messages)
        self.assertIn("Verified", self.invoke("--report-sha256", pin, verify=True))
        self.invoke("--report-sha256", "0" * 64, verify=True, success=False)
        self.invoke("--purge", success=False)  # never replace a previous run
        self.invoke(verify=True)

    def test_jsonl_lossless_unsorted_and_cross_process_replay(self):
        self.source = self.folder / "secret.JSONL"
        records = [
            b'{"at":"2025-06-16","body":"X","amount":0.100000000000000001}\r\n',
            b'{"at":"2025-06-14","body":"z"}\n',
            b'{"at":"2025-06-10","body":"x"}\r\n',
            b'{"at":"2025-06-09","body":"Z","nested":{"k":null}}\n',
            b'  {"at":"2025-06-15T22:30:00-02:00","body":"future"}',
        ]
        self.source.write_bytes(b"\xef\xbb\xbf\n" + b"\n".join(records))
        self.rules = ["--time", "at", "--cutoff", "2025-06-16T01:00:00+01:00", "--text", "body",
                      "--gap-days", "2", "--exact-only", "--purge"]
        for verify, seed in ((False, "101"), (True, "202")):
            result = subprocess.run([sys.executable, "-m", "splitlens", *self.args(verify=verify)],
                                    cwd=DEMO.parents[2], env={**os.environ, "PYTHONHASHSEED": seed},
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.out / "train.jsonl").read_bytes(), records[3])
        self.assertEqual((self.out / "eval.jsonl").read_bytes(), records[0] + records[4])
        self.assertEqual(self.report()["before"], dict(flagged=1, by_check={"exact": 1}))

    def test_replay_detects_settings_output_and_source_changes(self):
        self.invoke("--purge")
        saved = self.out / "report.json"
        original = saved.read_bytes()
        report = self.report()
        for key, value in (("time", "missing"), ("cutoff", "2025-06-17"), ("gap_days", True),
                           ("purge", False), ("purge", 1), ("label", ["secret"])):
            changed = {**report, "command": {**report["command"], key: value}}
            saved.write_text(json.dumps(changed), encoding="utf-8")
            self.assertNotIn("secret", self.invoke(verify=True, success=False))
        saved.write_bytes(original)
        for path in self.out.iterdir():
            payload = path.read_bytes()
            path.write_bytes(payload + b" ")
            self.invoke(verify=True, success=False)
            path.write_bytes(payload)
        self.source.write_bytes(self.source.read_bytes().replace(b"lithium", b"other"))
        self.assertIn("Source bytes differ", self.invoke(verify=True, success=False))

    def test_reject_wrong_windows_and_reaudit_disagreement(self):
        def swap(source, report, folder):
            train, evaluation, log = _materialize(source, report, folder)
            return evaluation, train, log

        def mismatch(*args, **kwargs):
            result = audit(*args, **kwargs)
            # Keep the same aggregates while assigning a finding to the wrong row.
            flags = kwargs["flags"]
            flags[1] = flags.pop(2)
            return result

        for name, mock in (("_materialize", swap), ("audit", mismatch)):
            with patch("splitlens.partition_cli." + name, side_effect=mock):
                self.assertIn("Re-audit", self.invoke(success=False))
                self.assertEqual(list(self.folder.iterdir()), [self.source])

    def test_no_partial_output_on_invalid_date_or_empty_training(self):
        self.rules = ["--time", "date", "--cutoff", "2025-06-16", "--purge"]
        for stamp in ("private-field", "2025-06-16"):
            self.source.write_text(f"text,date\nx,2025-06-01\nx,{stamp}\n", encoding="utf-8")
            self.assertNotIn("private-field", self.invoke(success=False))
            self.assertFalse(self.out.exists())
