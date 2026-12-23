"""Evaluate a lexical overlap detector as a proxy for paraphrase, on supplied pairs."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from splitlens.audit import normalize
from splitlens.cues import cues
from splitlens.near import trigrams

from .data import MODEL_REV, REVISION, rows


def dice(a, b):
    if a == b:
        return 1.0 if a else 0.0
    if min(len(a), len(b)) < 12:
        return 0.0
    x, y = trigrams(a), trigrams(b)
    return 2 * len(x & y) / (len(x) + len(y))


def groups(pairs):
    """Link supplied pairs sharing either normalized sentence, including transitive joins."""
    parent = list(range(len(pairs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first = {}
    for i, pair in enumerate(pairs):
        for text in pair:
            parent[find(i)] = find(first.setdefault(text, i))
    return [find(i) for i in range(len(parent))]


def metrics(labels, calls):
    if len(labels) != len(calls):
        raise ValueError("Score vector has the wrong length")
    cells = Counter(zip(labels, calls))
    tp, tn, fp, fn = [cells[x] for x in [(1, True), (0, False), (0, True), (1, False)]]
    recall = tp / (tp + fn)
    tnr = tn / (tn + fp)
    return dict(tp=tp, tn=tn, fp=fp, fn=fn, recall=recall, specificity=tnr,
                precision=tp / (tp + fp) if tp + fp else None, balanced_accuracy=(recall + tnr)/2)


def tune(labels, scores):
    # Evaluate an inclusive grid. Ties go to the lower threshold.
    return max((i / 1000 for i in range(1001)),
               key=lambda t: metrics(labels, [s >= t for s in scores])["balanced_accuracy"])


def intervals(labels, predictions, group_ids):
    import numpy as np

    # Sample connected components, not individual labels. Use the same draws
    # for each decision rule so differences retain their paired structure.
    _, g = np.unique(group_ids, return_inverse=True)
    n = int(g.max()) + 1
    totals = np.zeros((n, len(predictions), 4), dtype=np.int64)
    for k, calls in enumerate(predictions.values()):
        for i, y in enumerate(labels):
            totals[g[i], k, 2*y + int(calls[i])] += 1
    rng = np.random.default_rng(73129)
    values = []
    for _ in range(2000):
        tn, fp, fn, tp = totals[rng.integers(n, size=n)].sum(axis=0).T
        if np.all((tp+fn)>0) and np.all((tn+fp)>0):
            values.append((tn/(tn+fp) + tp/(tp+fn)) / 2)
    vals = np.array(values)
    ci = {k: np.quantile(vals[:, i], [0.025, 0.975]).tolist()
          for i, k in enumerate(predictions)}
    k = list(predictions)
    delta = vals[:, k.index("cosine_dev")] - vals[:, k.index("dice_dev")]
    return dict(components=n, valid_draws=len(vals), balanced_accuracy=ci,
                paired_cosine_minus_dice=np.quantile(delta, [0.025, 0.975]).tolist())


def analyze(cache, embeddings):
    scores = json.loads(embeddings.read_text(encoding="utf-8"))
    if scores.get("revision") != MODEL_REV or scores.get("data") != REVISION:
        raise ValueError("Model or data revision mismatch.")
    out = {k: v for k, v in scores.items() if k != "scores"}
    for split in ("validation", "test"):
        data = rows(cache, split)
        pairs = [(normalize(r["sentence1"]), normalize(r["sentence2"])) for r in data]
        y = [int(r["label"]) for r in data]
        lexical = [dice(a,b) for a,b in pairs]
        changes = [cues(a,b) for a,b in pairs]
        semantic = scores["scores"][split]
        if len(semantic) != len(y) or not all(-1.001 <= v <= 1.001 for v in semantic):
            raise ValueError("Invalid cosine scores.")
        if split == "validation":
            dt, ct = tune(y, lexical), tune(y, semantic)
            out["thresholds"] = {"dice_dev":dt, "cosine_dev":ct}
        predicted = {
            "all": [True] * len(y),
            "dice_075": [s >= 0.75 for s in lexical],
            "dice_dev": [s >= dt for s in lexical],
            "cosine_dev": [s >= ct for s in semantic],
            "dice_075_without_cues": [s >= 0.75 and not c for s, c in zip(lexical, changes)],
        }
        slices = {}
        for key in ["reordered", "numbers", "negation", "any", "none"]:
            mask = [s >= 0.75 and (bool(c) if key == "any" else
                    not c if key == "none" else key in c) for s,c in zip(lexical, changes)]
            hits = sum(mask)
            non_matches = sum(flag and label == 0 for flag,label in zip(mask,y))
            slices[key] = dict(count=hits, non_paraphrases=non_matches)
        out[split] = dict(positives=sum(y), pairs=len(pairs),
                          metrics={k:metrics(y,v) for k,v in predicted.items()}, flagged_slices=slices)
        if split == "test":
            out["uncertainty"] = intervals(y, predicted, groups(pairs))
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    cli.add_argument("embeddings", type=Path)
    args = cli.parse_args()
    print(json.dumps(analyze(args.cache, args.embeddings), indent=2))
