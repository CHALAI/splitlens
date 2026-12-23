"""End-to-end publication and replay, including changes outside selected fields."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import json
import os
import subprocess
import sys
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from splitlens.audit import audit
from splitlens.cli import main


DEMO = Path(__file__).resolve().parents[1] / "examples/partition/dispatch.csv"


class PartitionCommandTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.source = self.folder / "data.csv"
        self.source.write_bytes(DEMO.read_bytes())
        self.out = self.folder / "split"

    def invoke(self, *extra, verify=False, success=True):
        arguments = ["verify" if verify else "partition", "--input", str(self.source),
                     "--out", str(self.out), *extra]
        output, errors = StringIO(), StringIO()
        with redirect_stderr(errors), redirect_stdout(output):
            code = main(arguments)
        messages = output.getvalue() + errors.getvalue()
        self.assertEqual(code, 0 if success else 2, messages)
        return messages

    def report(self):
        return json.loads((self.out / "report.json").read_bytes())

    def test_dispatch_replay_and_privacy(self):
        message = self.invoke("--id", "id", "--group", "account", "--label", "label",
                              "--eval-fraction", "0.25", "--seed", "73129")
        report = self.report()
        self.assertEqual(report["summary"]["rows"], 24)
        self.assertEqual((report["summary"]["train"], report["summary"]["eval"]), (18, 6))
        self.assertEqual(report["labels"][1]["eval"], 0)
        self.assertAlmostEqual(report["summary"]["label_tv"], 1 / 6)
        self.assertEqual(report["components"][0]["rows"], list(range(1, 9)))
        self.assertEqual(report["audit"]["summary"]["by_check"],
                         {"exact": 0, "id": 0, "group": 0, "near": 0})
        expected = {"train.csv", "eval.csv", "assignments.jsonl"}
        self.assertEqual(report["artifacts"].keys(), expected)
        for name, digest in report["artifacts"].items():
            self.assertEqual(digest, hashlib.sha256((self.out / name).read_bytes()).hexdigest())
        for name in ("report.html", "report.json", "assignments.jsonl"):
            content = message + (self.out / name).read_text(encoding="utf-8")
            for secret in ("alder", "hazmat", "R01", "batteries", str(self.folder)):
                self.assertNotIn(secret, content)
        pin = hashlib.sha256((self.out / "report.json").read_bytes()).hexdigest()
        self.assertIn(pin, message)
        self.assertIn("Verified", self.invoke("--report-sha256", pin, verify=True))
        self.invoke("--report-sha256", "a" * 64, verify=True, success=False)

    def test_independent_processes_and_hash_seeds_agree(self):
        run = [sys.executable, "-m", "splitlens"]
        dataset = ["--input", str(self.source), "--out", str(self.out)]
        for command, seed, extra in (("partition", "1", ["--group", "account", "--label", "label"]),
                                     ("verify", "7", [])):
            result = subprocess.run([*run, command, *dataset, *extra], cwd=DEMO.parents[2],
                                    env={**os.environ, "PYTHONHASHSEED": seed},
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Re-audit found 0 flagged rows.", result.stdout)

    def test_unexpected_input_change_is_not_published(self):
        with patch("splitlens.partition_cli._digest", side_effect=["a"*64, "b"*64]):
            self.assertIn("Input changed", self.invoke(success=False))
        self.assertFalse(self.out.exists())

    def test_lossless_csv_multiline_header_and_blank_lines(self):
        header = b'text,"memo\r\nfield"\r\n'
        rows = [b'"First, request","one\r\n\r\ntwo"\r\n',
                b'Parcel arrived late,"He said ""yes"""\r\n', b'Address unknown,0012']
        self.source.write_bytes(b"\xef\xbb\xbf" + header + b"\r\n".join(rows))
        self.invoke("--exact-only")
        self.check_materialized(rows, header)
        self.invoke(verify=True)

    def test_jsonl_preserves_numbers_whitespace_and_nested_payloads(self):
        self.source = self.folder / "payload.JSONL"
        rows = [b'{"body":"One","x":1.23456789012345678901234}\n',
                '  {"body": "雪", "x":[{"value":null}]}  \r\n'.encode("utf-8"),
                b'{"body":"Third","x":{"myNumber":1e+500}}']
        self.source.write_bytes(b"\t\n".join(rows))
        self.invoke("--text", "body", "--threshold", "0.000001", "--seed", "0")
        self.check_materialized(rows, b"")
        self.invoke(verify=True)

    def check_materialized(self, records, header):
        manifest = self.out / "assignments.jsonl"
        rows = [json.loads(line) for line in manifest.read_bytes().splitlines()]
        self.assertEqual(rows, self.report()["assignments"])
        self.assertEqual([row["row"] for row in rows], list(range(1, len(records)+1)))
        for split in ("train", "eval"):
            path = self.out / (split + self.source.suffix.lower())
            payload = b"".join(records[r["row"]-1] for r in rows if r["split"] == split)
            self.assertTrue(payload)
            self.assertEqual(path.read_bytes(), header + payload)

    def test_verify_rejects_every_modified_output_and_modified_source(self):
        self.invoke()
        for path in self.out.iterdir():
            with self.subTest(name=path.name):
                raw = path.read_bytes()
                path.write_bytes(raw + b" ")
                self.invoke(verify=True, success=False)
                self.assertEqual(path.read_bytes(), raw + b" ")
                path.write_bytes(raw)
        self.source.write_bytes(self.source.read_bytes().replace(b"alder", b"hidden-secret"))
        message = self.invoke(verify=True, success=False)
        self.assertIn("Source bytes differ", message)
        self.assertNotIn("hidden-secret", message)

    def test_verify_rejects_broken_or_modified_settings(self):
        self.invoke()
        report = self.report()
        path = self.out / "report.json"
        for bad in (None, {"text": "secret"}, {**report["command"], "seed": []},
                    {**report["command"], "eval_fraction": 0.35},
                    {**report["command"], "seed": True}, {**report["command"], "min_chars": 0}):
            path.write_text(json.dumps({**report, "command": bad}), encoding="utf-8")
            self.assertNotIn("secret", self.invoke(verify=True, success=False))

    def test_reject_existing_destinations_and_symlink_substitution(self):
        self.out.mkdir()
        self.invoke(success=False)
        self.assertEqual(list(self.out.iterdir()), [])
        self.out.rmdir()
        try:
            self.out.symlink_to(self.folder / "unoccupied", target_is_directory=True)
        except OSError:
            self.skipTest("Symbolic links unavailable")
        self.invoke(success=False)
        self.assertTrue(self.out.is_symlink())
        self.out.unlink()
        self.invoke()
        published = self.out / "train.csv"
        moved = self.folder / "moved.csv"
        published.rename(moved)
        published.symlink_to(moved)
        self.invoke(verify=True, success=False)

    def test_failed_reaudit_publishes_nothing(self):
        def fail(*args):
            report = audit(*args)
            report["summary"]["flagged"] = 1
            return report

        with patch("splitlens.partition_cli.audit", side_effect=fail) as patched:
            self.assertIn("Re-audit", self.invoke(success=False))
            patched.assert_called_once()
        self.assertEqual(list(self.folder.iterdir()), [self.source])

    def test_unsplittable_or_malformed_input(self):
        for contents in ("text\nx\nX\n", "text\n", 'text\n"oops\n', "text,text\na,b\n"):
            self.source.write_text(contents, encoding="utf-8")
            self.invoke(success=False)
            self.assertFalse(self.out.exists())

    def test_verify_requires_all_files(self):
        self.invoke()
        (self.out / "eval.csv").unlink()
        self.invoke(verify=True, success=False)
