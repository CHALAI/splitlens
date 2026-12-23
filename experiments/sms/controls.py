"""Repeat matched training subsampling while keeping every query and purge fixed."""
import argparse
import hashlib
import json
from pathlib import Path

from .study import (components, confusion, counts, exposure, interventions,
                    predict, random_split, read_input, reference_graph)

EXTRA = 10
STEP = 1_000_000


def run(path, baseline):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != baseline["input_sha256"]:
        raise ValueError("Input changed since the baseline experiment.")
    texts, y, features = read_input(path)
    exact, near = reference_graph(texts)
    keys = components(exact, near)
    repeats = []
    for trial in baseline["trials"]:
        seed = trial["seed"]
        train, test = random_split(y, seed)
        fixed = exposure(train, test, keys, exact, near)
        if {g: counts(y, s) for g, s in fixed.items()} != trial["random"]["exposure"]:
            raise ValueError("Test strata changed.")
        for step in range(EXTRA + 1):
            # interventions adds another 1,000,000 internally.
            purged, matched = interventions(train, test, y, keys, seed + step * STEP)
            if counts(y, purged) != counts(y, matched) or counts(y, purged) != trial["purged"]["train"]:
                raise ValueError("Training class counts differ.")
            record = {}
            for model, vectors in features.items():
                predictions = predict(vectors, y, matched, test)
                record[model] = {"all": confusion(y, predictions, test)}
                for group, subset in fixed.items():
                    record[model][group] = confusion(y, predictions, subset)
                if step == 0 and record[model] != trial["matched"][model]:
                    raise ValueError("Could not reproduce the first matched control.")
            if step:
                repeats.append({"seed": seed, "control_seed": seed + (step + 1)*STEP, **record})
    return repeats


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", type=Path)
    args = cli.parse_args()
    first = json.loads(Path(__file__).with_name("results.json").read_text(encoding="utf-8"))
    records = run(args.path, first)
    print("[\n" + ",\n".join(json.dumps(r, separators=(",", ":")) for r in records) + "\n]")
