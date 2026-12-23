# Holdout sensitivity

How much training overlap would reach evaluation if you changed the near-match cutoff? Run a sweep **before model evaluation**. Choose what constitutes a concerning overlap in advance and keep that reference fixed across splits.

```sh
python -m splitlens.sensitivity \
  --input examples/partition/dispatch.csv --text text --id id --group account --label label \
  --seed 73129 --eval-fraction 0.25 --min-chars 12 \
  --thresholds 0.65,0.75,0.85,0.95 --reference 0.75 \
  --json sensitivity.json --html sensitivity.html
```

Open `sensitivity.html` offline. On this example, 2 of 6 evaluation rows have a training match at 0.75 under both the baseline and the 0.95 policy. At 0.85 that falls to 0 of 6. But **none of the original six evaluation rows remain** at 0.85. One class disappears from evaluation and the largest component grows from four to eight rows. The comparison shows a change in the evaluation population alongside a drop in measured exposure.

## Two separate decisions

1. **Build the split.** The baseline keeps equal nonempty normalized texts together. Every policy also keeps matching IDs or groups together when supplied. Each subsequent policy adds links with character trigram set Dice similarity at or above its cutoff. SplitLens runs the [partition planner](partition-method.md) independently at each cutoff, with the same seed and target size.
2. **Measure exposure.** SplitLens builds a fresh index of the training texts for each split. An evaluation row counts once if any training text reaches the fixed reference. Repeated evaluation rows count separately. Both texts must meet the normalized minimum length. The denominator includes **all evaluation rows**, even short and empty texts.

A partition cutoff at or below the reference guarantees zero measured exposure for a feasible split. This checks a property of the construction. Semantically equivalent texts can still cross. Above the reference, exposure can move in either direction as membership changes. A single sweep describes one seed and dataset. Repeat across prespecified seeds when stability matters. Choosing a setting based on model test performance would compromise the holdout.

## Reading the data

The JSON format is `splitlens/sensitivity-v1`. The first entry of `policies` has a null threshold for the baseline. Other entries run from highest to lowest cutoff.

| Field | Interpretation |
| --- | --- |
| `components`, `largest_component` | Number of connected components and the size of the largest in rows. Transitive links count. |
| `linked_rows`, `linked_fraction` | Rows in components of size two or more and their share of all input rows. |
| `train`, `eval`, `retained_eval` | Actual split sizes and the count of evaluation rows also in the baseline holdout. |
| `reference_hits`, `reference_fraction` | Exposed evaluation rows and their share of the actual evaluation set. |
| `missing_in_train`, `missing_in_eval` | Distinct classes absent from each side. |
| `label_tv` | Half the sum of absolute differences in class proportions. Zero means identical distributions, one means disjoint classes. |

Label metrics are null without `--label`. One connected component yields `feasible: false` and null split metrics. Reports contain aggregates and an input digest, omit paths and record values, and can still reveal small counts or identify a known input. Keep the exact command and column mapping in a private experiment log.

Use UTF-8 CSV or JSONL and 1–20 distinct cutoffs in (0, 1] with up to six decimal places. The default reference is 0.75. Supply one or both output paths as new files in existing directories. Keep the input unchanged throughout the sweep. Work scales with the number of policies, and dense near-match searches can take quadratic time.

Exit status is 0 if the baseline is feasible, 1 if all policies are infeasible and 2 for errors. To obtain assignments, rerun [partition](partition.md) with the chosen settings.
