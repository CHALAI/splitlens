"""Compare split protocols and matched training interventions. Output counts only."""

import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import hashlib
import json
from math import fsum, log
from pathlib import Path
import platform
import random
import re
import unicodedata

from splitlens.audit import normalize

START = 73129
REPEATS = 20
THRESHOLD = Fraction(3, 4)
MIN_CHARS = 12
GROUPS = ("exact", "near_only", "chain_only", "unlinked")
MODELS = ("words", "trigrams")


def reference_graph(texts):
    """Cross-check the production partition without its prefix index or bit filter.

    Use one posting for each distinct trigram of every eligible row. A pair
    at a positive cutoff must share at least one such posting. Duplicate
    normalized texts have their own edges, including short messages.
    """
    exact = [set() for _ in texts]
    near = [set() for _ in texts]
    previous = defaultdict(list)
    postings = defaultdict(list)
    sizes = {}
    for i, text in enumerate(texts):
        for j in previous[text]:
            exact[i].add(j)
            exact[j].add(i)
        previous[text].append(i)
        if len(text) < MIN_CHARS:
            continue
        grams = {text[k:k+3] for k in range(len(text)-2)}
        sizes[i] = len(grams)
        shared = Counter()
        for gram in grams:
            shared.update(postings[gram])
            postings[gram].append(i)
        for j, common in shared.items():
            if (text != texts[j]
                    and 2 * common * THRESHOLD.denominator >=
                    THRESHOLD.numerator * (sizes[i] + sizes[j])):
                near[i].add(j)
                near[j].add(i)
    return exact, near


def components(exact, near=None):
    """Mark each row by the earliest member of its reference component."""
    keys = [None] * len(exact)
    for root in range(len(keys)):
        if keys[root] is not None:
            continue
        stack = [root]
        keys[root] = root
        while stack:
            i = stack.pop()
            for j in (exact[i] if near is None else exact[i] | near[i]):
                if keys[j] is None:
                    keys[j] = root
                    stack.append(j)
    return keys


def checked_split(report, keys):
    """Validate both the component partition and every row assignment."""
    lookup = {}
    seen = set()
    evaluation = set()
    for item in report["assignments"]:
        i = item["row"] - 1
        if i < 0 or i >= len(keys) or i in seen or item["split"] not in {"train", "eval"}:
            raise ValueError("Invalid assignment")
        seen.add(i)
        if item["split"] == "eval":
            evaluation.add(i)
        pair = (item["component"], item["split"])
        if lookup.setdefault(keys[i], pair) != pair:
            raise ValueError("Reference component split across components or subsets")
    if len(seen) != len(keys) or len({c for c, _ in lookup.values()}) != len(lookup):
        raise ValueError("Reference graph disagrees with the partition")
    return seen - evaluation, evaluation


def random_split(y, seed):
    """Round total rows and spam rows to the nearest fifth. Fill with ham."""
    rng = random.Random(seed)
    evaluation = set()
    target = (len(y) + 2) // 5
    spam = (sum(y) + 2) // 5
    for label, quota in enumerate((target - spam, spam)):
        pool = [i for i, value in enumerate(y) if value == label]
        evaluation.update(rng.sample(pool, quota))
    return set(range(len(y))) - evaluation, evaluation


def interventions(train, evaluation, y, keys, seed):
    """Freeze evaluation. Equalize training size and label counts after purging."""
    forbidden = {keys[i] for i in evaluation}
    purged = {i for i in train if keys[i] not in forbidden}
    # Sample independently from all training rows, including exposed components.
    rng = random.Random(seed + 1000000)
    control = set()
    for label in (0, 1):
        pool = sorted(i for i in train if y[i] == label)
        control.update(rng.sample(pool, sum(y[i] == label for i in purged)))
    return purged, control


def exposure(train, evaluation, keys, exact, near):
    train_keys = {keys[i] for i in train}
    strata = {name: set() for name in GROUPS}
    for i in evaluation:
        if not exact[i].isdisjoint(train):
            name = "exact"
        elif not near[i].isdisjoint(train):
            name = "near_only"
        elif keys[i] in train_keys:
            name = "chain_only"
        else:
            name = "unlinked"
        strata[name].add(i)
    return strata


def predict(features, y, train, evaluation):
    """Multinomial Naive Bayes, empirical class prior and add-one smoothing."""
    counts = [Counter(), Counter()]
    for i in train:
        counts[y[i]].update(features[i])
    positives = sum(y[i] for i in train)
    if not 0 < positives < len(train):
        raise ValueError("Both labels required in training")
    prior = log(positives / (len(train) - positives))
    ham, spam = counts
    vocabulary = ham.keys() | spam.keys()
    if not vocabulary:
        raise ValueError("Empty training vocabulary")
    offset = log((sum(ham.values()) + len(vocabulary)) / (sum(spam.values()) + len(vocabulary)))
    weights = {t: log((spam[t] + 1) / (ham[t] + 1)) + offset for t in vocabulary}
    return {i for i in evaluation if prior + fsum(weights.get(t, 0) for t in features[i]) > 0}


def confusion(y, predictions, subset):
    positive = sum(y[i] for i in subset)
    tp = sum(y[i] for i in subset if i in predictions)
    fp = len(subset & predictions) - tp
    return [tp, fp, positive - tp, len(subset) - positive - fp]


def counts(y, subset):
    spam = sum(y[i] for i in subset)
    return [len(subset) - spam, spam]


def read_input(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]
    texts = [normalize(row["text"]) for row in rows]
    if not all(texts) or {row["label"] for row in rows} != {"ham", "spam"}:
        raise ValueError("Expected nonblank labeled SMS messages")
    y = [int(row["label"] == "spam") for row in rows]
    features = {
        "words": [re.findall(r"\w+", s) for s in texts],
        "trigrams": [[s[i:i+3] for i in range(len(s)-2)] for s in texts],
    }
    return texts, y, features


def run(path, seeds):
    from splitlens.partition import PartitionOptions, prepare

    texts, y, features = read_input(path)
    exact, near = reference_graph(texts)
    exact_keys = components(exact)
    keys = components(exact, near)
    plans = {
        name: prepare(path, PartitionOptions(label="label", exact_only=name == "exact",
                                             threshold=THRESHOLD, min_chars=MIN_CHARS,
                                             eval_fraction=0.2))
        for name in ("exact", "protected")
    }
    trials = []
    membership = defaultdict(set)
    for seed in seeds:
        train, test = random_split(y, seed)
        purged, matched = interventions(train, test, y, keys, seed)
        if counts(y, purged) != counts(y, matched):
            raise ValueError("Training controls have unequal class counts")
        splits = {
            "random": (train, test),
            "exact": checked_split(plans["exact"].partition(seed=seed), exact_keys),
            "protected": checked_split(plans["protected"].partition(seed=seed), keys),
            "matched": (matched, test),
            "purged": (purged, test),
        }
        fixed = exposure(train, test, keys, exact, near)
        trial = {"seed": seed}
        for name, (fitting, evaluation) in splits.items():
            if fitting & evaluation or min(counts(y, evaluation)) == 0:
                raise ValueError("Invalid split or missing label in the evaluation set")
            membership[name].add(frozenset(evaluation))
            groups = exposure(fitting, evaluation, keys, exact, near)
            if name in ("protected", "purged") and groups["unlinked"] != evaluation:
                raise ValueError("Protected split has links")
            if name == "exact" and groups["exact"]:
                raise ValueError("Exact protection failed")
            record = {"train": counts(y, fitting), "eval": counts(y, evaluation),
                      "exposure": {k: counts(y, v) for k, v in groups.items()}}
            for model, vectors in features.items():
                predictions = predict(vectors, y, fitting, evaluation)
                record[model] = {"all": confusion(y, predictions, evaluation)}
                # Keep stratum membership unchanged for the matched comparison.
                if name in ("random", "purged", "matched"):
                    for k, v in fixed.items():
                        record[model][k] = confusion(y, predictions, v)
            trial[name] = record
        trials.append(trial)
    return {
        "input_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "python": platform.python_version(),
        "unicode": unicodedata.unidata_version,
        "parameters": {"threshold": float(THRESHOLD), "min_chars": MIN_CHARS, "eval_fraction": 0.2,
                       "smoothing": 1, "matched_seed_offset": 1000000},
        "counts": ["ham", "spam"],
        "confusion": ["tp", "fp", "fn", "tn"],
        "rows": counts(y, range(len(y))),
        "graphs": {"exact_components": len(set(exact_keys)), "protected_components": len(set(keys)),
                   "largest_protected": max(Counter(keys).values()),
                   "exact_row_pairs": sum(map(len, exact)) // 2,
                   "near_row_pairs": sum(map(len, near)) // 2},
        "distinct_evaluations": {k: len(v) for k, v in membership.items()},
        "trials": trials,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", type=Path, help="private JSONL from experiments.sms.prepare")
    args = cli.parse_args()
    study = run(args.path, range(START, START + REPEATS))
    trials = study.pop("trials")
    # One trial per line for an inspectable diff.
    print(json.dumps(study, indent=2).removesuffix("\n}") + ',\n  "trials": [')
    print(",\n".join("    " + json.dumps(t) for t in trials))
    print("  ]\n}")
