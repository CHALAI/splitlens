# Duplicate retrieval on synthetic service requests

This small, fully labeled experiment asks which evaluation requests preserve the same information as a specific training request. The unit is an **evaluation row**. A retrieval is positive when at least one training text triggers an exact or enabled near flag. Keys and groups are disabled.

Run from the repository root with Python 3.10 or newer.

```sh
python3 -m benchmark.run
```

The script uses a temporary pair of JSONL files and prints JSON metrics. It evaluates the same rows at every cutoff using the production audit function. No models, training or random seeds are involved.

## Data and labels

[Cases](cases.csv) contains 12 original, fictional local-service requests. Each row supplies one training request and four manually written alternatives. [The generator](run.py) adds a fifth variant by uppercasing and doubling spaces. Each of the following slices contains 12 evaluation rows.

| Slice | Duplicate label | Construction |
| --- | --- | --- |
| normalized | Yes | Change case and spacing only. |
| edit | Yes | Make a light lexical edit or typo while preserving the core request. |
| rewrite | Yes | Rephrase the request using different vocabulary. |
| counterfactual | No | Change a material detail such as the requested day, location or service. |
| independent | No | Write a separate request about a related public service. |

The generated `duplicate_of` field is the training row number for positives and null for negatives. The audit reads only `text`. A row-level hit counts even if multiple training rows match. Precision is TP / (TP + FP), recall is TP / (TP + FN). TP and FN partition the 36 labeled duplicates. FP and TN partition the 24 negatives.

## Measured results

The following values were measured with Python 3.14.4, default minimum length 12 and complete detail retention. Scores are rounded to three decimal places. Comparisons count full near-score calculations after prefix and size filtering. They exclude exact equalities and index construction.

| Mode | TP | FP | FN | TN | Precision | Recall | Comparisons |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Exact only | 12 | 0 | 24 | 24 | 1.000 | 0.333 | 0 |
| Exact + near 0.60 | 24 | 12 | 12 | 12 | 0.667 | 0.667 | 230 |
| Exact + near 0.75 | 24 | 12 | 12 | 12 | 0.667 | 0.667 | 47 |
| Exact + near 0.90 | 22 | 2 | 14 | 22 | 0.917 | 0.611 | 33 |

At 0.75 all light edits were flagged. Every rewrite was missed. Every counterfactual triggered a flag and all independent requests stayed unflagged. Raising the cutoff to 0.90 lost two light edits and removed ten counterfactual flags.

An example illustrates why label policy matters. Changing “starting with zero” to “ending with zero” preserves most trigrams and changes the reported bug. This benchmark treats the pair as distinct. A study concerned about shared templates might legitimately label both as related.

These numbers characterize only this deliberately constructed English fixture. The 60 rows share 12 source requests, have artificial class proportions and were labeled by construction. They provide a reproducible regression check and a way to inspect failure modes. They cannot establish production precision, recall, runtime or the right threshold for another dataset.
