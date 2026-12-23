"""Time the bound on a paired, fixed probe. Include construction costs."""

from __future__ import annotations

import argparse
import json
import platform
import random
import statistics
import time
from fractions import Fraction
from pathlib import Path

from splitlens.audit import normalize
from splitlens.near import NearIndex

from .data import rows


def timed(refs, queries, bound):
    start = time.perf_counter()
    index = NearIndex(refs, 12, Fraction(3,4), use_bound=bound)
    output = []
    for i, q in enumerate(queries):
        for hit in index.find(q):
            output.append((i, hit.first, hit.count, hit.overlap, hit.size_sum))
    return output, {"seconds": round(time.perf_counter() - start, 4),
                    "intersections": index.comparisons, "pruned": index.pruned}


def run(cache):
    rng = random.Random(1534)
    bg = rng.sample(rows(cache, "train"), 4000)
    queries = rng.sample(rows(cache, "test"), 1000)
    refs = {}
    for i, row in enumerate(bg + queries, 1):
        rec = refs.setdefault(normalize(row["sentence1"]), [i, 0])
        rec[1] += 1
    texts = [normalize(r["sentence2"]) for r in queries]
    times = {"prefix": [], "bounded": []}
    output = None
    for turn in range(4):
        for use in (bool(turn % 2), not bool(turn % 2)):
            hits, metrics = timed(refs, texts, use)
            if output is not None and hits != output:
                raise AssertionError("The bound altered the result sequence.")
            output = hits
            times["bounded" if use else "prefix"].append(metrics)
    return {"python": platform.python_version(), "machine": platform.machine(),
            "train_distinct": len(refs), "queries": len(queries), "matches": len(output),
            "runs": times, "medians": {k: statistics.median(r["seconds"] for r in t)
                                         for k,t in times.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    print(json.dumps(run(parser.parse_args().cache), indent=2))
