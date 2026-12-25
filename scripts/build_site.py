"""Build the interactive playground and offline reports in a new directory."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    subprocess.run([sys.executable, "-m", *args], check=True, cwd=ROOT)


def build(site):
    site = site.resolve()
    site.mkdir(parents=True)
    for file in ("index.html", "sample.js", "input.js", "graph.js", "style.css", "review.js"):
        shutil.copyfile(ROOT / "web" / file, site / file)
    shutil.copyfile(ROOT / "LICENSE", site / "LICENSE.txt")
    shutil.copyfile(ROOT / "examples/impact/delivery.csv", site / "delivery.csv")
    (site / ".nojekyll").touch()

    common = ["--id", "id", "--group", "account", "--label", "label"]
    temporal = ["--input", "examples/temporal/dispatch.csv", "--time", "date",
                "--cutoff", "2025-06-16", "--gap-days", "2"]
    split = ["--input", "examples/partition/dispatch.csv", "--eval-fraction", "0.25",
             "--seed", "73129", *common]
    with tempfile.TemporaryDirectory() as scratch:
        for name, args in (("temporal", [*temporal, *common, "--purge"]), ("partition", split)):
            target = Path(scratch) / name
            run("splitlens", name, *args, "--out", target)
            run("splitlens", "verify", "--input", args[1], "--out", target)
            shutil.copyfile(target / "report.html", site / f"{name}.html")

        run("splitlens.bridges", *temporal, "--group", "account", "--html", site / "bridges.html")
        run("splitlens.sensitivity", *split, "--min-chars", "12",
            "--thresholds", "0.65,0.75,0.85,0.95", "--reference", "0.75",
            "--json", Path(scratch) / "sensitivity.json", "--html", site / "sensitivity.html")
    run("splitlens", "--train", "examples/dispatch/train.csv", "--eval", "examples/dispatch/eval.jsonl",
        "--id", "id", "--group", "account", "--top-k", "5", "--include-examples",
        "--html", site / "splitlens.html")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination)
