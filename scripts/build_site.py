"""Build the interactive playground and offline reports in a new directory."""
import argparse
import base64
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    subprocess.run([sys.executable, "-m", *args], check=True, cwd=ROOT)


def write_playground(output):
    """Inline trusted local assets so a partial asset outage cannot break the UI."""
    web = ROOT / "web"
    html = (web / "index.html").read_text(encoding="utf-8")

    def insert(tag, content):
        nonlocal html
        if html.count(tag) != 1:
            raise ValueError(f"Missing or duplicated template marker {tag}")
        html = html.replace(tag, content)

    def digest(text):
        value = hashlib.sha256(text.encode("utf-8")).digest()
        return "'sha256-" + base64.b64encode(value).decode("ascii") + "'"

    css = (web / "style.css").read_text(encoding="utf-8")
    if "</style" in css.lower():
        raise ValueError("Unsafe style end tag")
    insert('<link rel="stylesheet" href="style.css">', f"<style>{css}</style>")
    insert("style-src 'self'", "style-src " + digest(css))

    # Preserve classic script boundaries and run only after the DOM exists.
    scripts, hashes = [], []
    for file in ("sample.js", "input.js", "graph.js", "pair.js", "review.js"):
        script = (web / file).read_text(encoding="utf-8")
        if "</script" in script.lower():
            raise ValueError(f"Unsafe script end tag in {file}")
        insert(f'<script defer src="{file}"></script>', "")
        scripts.append(f"<script>{script}</script>")
        hashes.append(digest(script))
    insert("script-src 'self'", "script-src " + " ".join(hashes))
    insert("</body>", "\n".join(scripts) + "\n</body>")
    if "<script defer src=" in html or '<link rel="stylesheet"' in html:
        raise ValueError("Unbundled asset in the playground")
    output.write_text(html, encoding="utf-8", newline="\n")


def build(site):
    site = site.resolve()
    site.mkdir(parents=True)
    write_playground(site / "index.html")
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
