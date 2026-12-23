"""Exercise the released split join under background and known-mate conditions."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from splitlens.audit import Options, audit, normalize

from .data import REVISION, rows


def save(path, texts):
    with path.open("w", encoding="utf-8") as stream:
        for text in texts:
            print(json.dumps({"text": text}, ensure_ascii=False), file=stream)


def experiment(train, test, folder):
    """Sentence 1 is indexed, sentence 2 queried. Never count unrelated labels as negatives."""
    left, right = folder / "reference.jsonl", folder / "queries.jsonl"
    save(right, (row["sentence2"] for row in test))
    positives = {i for i, row in enumerate(test, 1) if row["label"] == 1}
    result = {}
    for key, refs in (("background", train), ("with_mates", train + test)):
        save(left, (row["sentence1"] for row in refs))
        report = audit(left, right, Options(limit=0))
        summary = report["summary"]
        run = dict(training_rows=len(refs), eval_rows=len(test), **summary)
        indexed = {f["eval_row"]: f["matches"] for f in report["findings"]}
        run["flagged_positive_queries"] = len(positives.intersection(indexed))
        if key == "with_mates":
            found = 0
            for i in positives:
                matches = indexed.get(i, {})
                top = matches.get("exact") or matches.get("near")
                if top:
                    target = normalize(test[i-1]["sentence1"])
                    found += normalize(refs[top["train_row"]-1]["sentence1"]) == target
            run["top_returns_designated_positive_text"] = found
        result[key] = run
    return {"positive_queries": len(positives), **result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    cache = parser.parse_args().cache
    with TemporaryDirectory() as folder:
        values = experiment(rows(cache, "train"), rows(cache, "test"), Path(folder))
    print(json.dumps({"data_revision": REVISION, **values}, indent=2))
