# Which shared texts matter most?

A widely repeated message can have little influence on a time split. A message shared by just two groups can be the only link between many training rows and evaluation. Use `splitlens impact` to decide where to start reading.

**Impact** counts eligible training rows that would lose every path to evaluation if you ignored one shared text. All rows, dates and group relationships stay fixed. A large count calls for review. Ignoring a real duplicate can hide overlap.

## Try a local review

Run from the repository root with the [synthetic delivery tickets](../examples/impact/delivery.csv).

```sh
python3 -m splitlens impact \
  --input examples/impact/delivery.csv --time date --group account \
  --cutoff 2025-06-16 --gap-days 2 --label label --json baseline.json
```

Fifteen of the 20 eligible training rows connect to evaluation. One connects through its account alone. The ranking uses the first logical source row as a stable ID for each shared text. Count from one, skipping the CSV header and blank lines.

| ID | Groups | Individual impact | What to inspect |
| ---: | ---: | ---: | --- |
| 1 | 4 | 6 | A status message reaches the future through gap row 21 and its account. |
| 7 | 3 | 4 | Three accounts report an access problem. |
| 20 | 2 | 1 | A return message appears in both windows. |
| 15 | 5 | 0 | This text covers the most accounts. All five occur only in training. |
| 11 and 12 | 2 each | 0 each | Two accounts share both messages. Either one keeps the path open. |

Test one interpretation and record why. Each `--ignore` or `--keep` takes a bridge ID and a reason. Unreviewed and kept texts stay active. Ignoring a text suppresses its links across **all** groups, including occurrences outside the displayed witnesses.

```sh
python3 -m splitlens impact \
  --input examples/impact/delivery.csv --time date --group account \
  --cutoff 2025-06-16 --gap-days 2 --label label \
  --ignore 11 "Standard arrival instruction" \
  --ignore 12 "Standard reception instruction" \
  --keep 1 "Keep the status message for investigation" \
  --save-review choices.json --json scenario.json
```

Training rows 11, 12 and 13 disconnect. Twelve training rows remain linked, and exposed evaluation rows fall from six to four of six. All three training rows of class L4 now have no path to evaluation. The command writes no dataset or split. To replay, supply `--review choices.json`. To revise a choice, add a new action for that ID and choose a fresh filename.

```sh
python3 -m splitlens impact \
  --input examples/impact/delivery.csv --time date --group account \
  --cutoff 2025-06-16 --gap-days 2 --review choices.json \
  --keep 11 "The arrival instruction matters for this task" --save-review revised.json
```

## Why individual counts cannot be added

The two instructions have zero individual impact because the same accounts share both messages. Ignoring both disconnects three rows. The opposite can also happen when several texts lie along one path and their individual counts overlap. SplitLens checks the full selection together and keeps the original ranking for comparison.

## Exchange decisions with the [browser review](../web/index.html)

Use **Export review** to save decisions and **Import review** to resume. The browser and CLI share the review format. For the sample, use **Get sample CSV**, time field `date`, group `account`, text `text`, cutoff `2025-06-16` and a two-day gap. Run the CLI on that CSV with `--review` and your exported log. The browser accepts up to 5,000 rows and a subset of JSONL types. For larger files use the CLI.

## Python and JSON

```python
from pathlib import Path
from splitlens.impact import impact

report = impact(
    Path("examples/impact/delivery.csv"), time="date", group="account",
    cutoff="2025-06-16", gap_days=2, label="label",
    choices=[dict(id=i, action="ignore", reason="Standard instruction") for i in (11, 12)],
)
assert report["disconnected_rows"] == [11, 12, 13]
assert report["summary"]["remaining_train"] == 12
```

The Python call accepts optional `review`, `save_review` and `save_report` paths. The CLI prints the first ten ranks by default. Use `--limit 0` for all. The JSON report always includes every candidate. Choose new filenames in existing directories. Invalid data, review or file errors return exit code 2.

| Report field in `splitlens/impact-v1` | Meaning |
| --- | --- |
| `bridges` | Each entry gives `id`, `groups`, the first witness from up to eight groups in `rows`, original `impact`, and `action` or null. Sort by impact, then group count, both descending, then ascending ID. |
| `summary.at_risk_train`, `group_only_train` | Eligible training rows connected with all links or with group links alone. |
| `summary.disconnected_train`, `remaining_train` | Training rows disconnected by the combined selection and those still linked. `disconnected_rows` lists the affected source rows in order. |
| `summary.exposed_eval`, `remaining_exposed_eval` | Evaluation rows with any path to eligible training before and after the combined selection. |
| `labels` | Optional counts by first-seen class code. `unlinked_before` and `unlinked_after` show how many training rows of that class have no path to evaluation. |

The separate `splitlens/impact-review-v1` log contains the input fingerprint, field and date settings, and choices with reasons. Every reason must be nonblank and fit within 2,000 UTF-16 code units. Duplicate or unknown IDs, changed records or order, and different split settings fail validation. The optional label field affects coverage only. Reports omit reasons and raw record values. Reasons may appear in shell history and the review log. Keep both files private when the row references, field names, dates or fingerprint could identify sensitive data.

## How the count works

The [bridge rules](bridges.md) and [UTC windows](temporal.md#set-the-boundary) apply. Empty groups each form their own node. Nonempty texts undergo Unicode NFKC normalization, case folding and whitespace collapse. Gap rows still carry links. Only groups and normalized exact text participate.

The Python implementation makes one node per group and one per text shared across groups. Each text joins every group containing it. A virtual source connects to every group with an evaluation row. An iterative depth-first traversal finds every subtree whose only route to the source passes through a particular text. Summing its eligible training counts gives that text's individual impact. This calculation uses every incidence, including alternative routes. It takes linear time in graph nodes and incidences before ranking. A fresh traversal with all ignored texts blocked measures the joint result.
