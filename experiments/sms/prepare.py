"""Validate the pinned SMS corpus and write a private copy outside the checkout."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

URL = "https://archive.ics.uci.edu/static/public/228/sms+spam+collection.zip"
DIGEST = "1587ea43e58e82b14ff1f5425c88e17f8496bfcdb67a583dbff9eefaf9963ce3"


def prepare(source, dest):
    if sha256(source.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Expected the original UCI SMS Spam Collection zip file.")
    with ZipFile(source) as corpus:
        lines = corpus.read("SMSSpamCollection").decode("utf-8").split("\n")
    rows = []
    for line in lines:
        if line:
            label, text = line.split("\t", 1)
            rows.append({"label": label, "text": text.rstrip("\r")})
    counts = Counter(row["label"] for row in rows)
    if counts != {"ham": 4827, "spam": 747}:
        raise ValueError("Unexpected class counts.")
    with dest.open("x", encoding="utf-8", newline="\n") as out:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False), file=out)
    return {"source": URL, "sha256": DIGEST, "rows": len(rows), "counts": counts}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("zip", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    print(json.dumps(prepare(args.zip, args.output), indent=2))
