# Evaluate on future records

Use `splitlens temporal` when your model will predict examples that arrive after a fixed date. The cutoff fixes the evaluation set. You can compare two training sets against **exactly the same future records**.

- The default run keeps every eligible earlier row. This models a system that may see returning users or repeated requests.
- With `--purge`, SplitLens removes every eligible earlier row connected to evaluation by the selected checks. This measures sensitivity to training history that overlaps the holdout. The selection uses future information, so treat it as a separate experiment.

Choose the clock, gap and checks before inspecting model scores. Use the timestamp when the information would have been available to the training pipeline. If labels arrive late, account for that delay. An event timestamp alone cannot establish that every feature or label was known then.

## Compare two runs

Run these commands from the repository root using the [fictional dispatch data](../examples/temporal/dispatch.csv).

```sh
python3 -m splitlens temporal \
  --input examples/temporal/dispatch.csv --time date --cutoff 2025-06-16 \
  --gap-days 2 --id id --group account --label label \
  --out reports/time-baseline

python3 -m splitlens temporal \
  --input examples/temporal/dispatch.csv --time date --cutoff 2025-06-16 \
  --gap-days 2 --id id --group account --label label --purge \
  --out reports/time-purged

python3 -m splitlens verify \
  --input examples/temporal/dispatch.csv --out reports/time-purged
```

| Measure | Baseline | With purge |
| --- | ---: | ---: |
| Eligible training rows before purge | 20 | 20 |
| Rows excluded by the gap | 3 | 3 |
| Training rows kept | 20 | 14 |
| Evaluation rows kept | 9 | 9 |
| Evaluation rows matching final training directly | 4 | 0 |
| Evaluation rows connected to final training by any path | 6 | 0 |
| Training examples for class L4 | 3 | 0 |
| Label total variation | 32.8% | 42.1% |

Open `reports/time-purged/report.html` and [trace row 24](temporal-review.md). Row 24 has no direct match among eligible training rows. Its text resembles row 21, which falls in the gap. Row 21 shares an ID with training row 4, and row 4 shares an account with training row 1. The purge removes rows 1 and 4. Row 21 stays in the gap and row 24 stays in evaluation.

The purge also removes all three eligible examples of L4, leaving three L4 requests in evaluation. A score change could reflect less training data, the loss of a class, or the removal of related requests. Report these changes alongside both scores.

## Set the boundary

Supply one UTF-8 CSV with a header or JSONL file, a new output directory, a time field and a cutoff. Input order can be arbitrary. SplitLens converts each timestamp to UTC and keeps source order within each file.

| Option | Meaning |
| --- | --- |
| `--input FILE`, `--out DIR` | Read one source file and create a new directory. An existing destination is refused. |
| `--time FIELD` | Required date or timestamp field on every record. |
| `--cutoff C` | Required first evaluation instant. Every row at or after C goes to evaluation, including every tie. |
| `--gap-days G` | Exclude the G whole 24-hour periods immediately preceding C. G is a nonnegative integer, default 0. |
| `--purge` | Remove all eligible training rows in components containing evaluation rows. Off by default. |
| `--text FIELD` | Text to normalize and compare. Defaults to `text`. |
| `--id FIELD`, `--group FIELD` | Also link rows with the same nonempty ID or group. |
| `--label FIELD` | Measure class coverage and drift. Each label must be a nonempty string or integer. Labels never influence the split. |
| `--threshold D`, `--min-chars N` | Inclusive character trigram Dice threshold in (0, 1], default 0.75, up to six decimal places. Each text needs at least N normalized characters for near matching, default 12, minimum 3. |
| `--exact-only` | Disable near matching. Exact text and selected ID and group checks remain active. |

Both the cutoff and input accept `YYYY-MM-DD` (midnight UTC) or `YYYY-MM-DDTHH:MM:SS[.ffffff]` with `Z` or a numeric `±HH:MM` offset. The optional fractional part takes one to six digits. For example, `2025-06-15T20:00:00-04:00` is exactly the example cutoff. Missing dates, impossible dates, numeric epochs, timestamps without offsets and excess precision fail the run. Selected field names must be distinct.

With a two-day gap, training requires a timestamp **strictly before** June 14 at midnight UTC. The gap includes that instant and continues up to June 16 at midnight UTC, when evaluation begins. A gap of zero leaves no excluded interval. The command fails if either output would be empty, including when purging would remove all training rows.

## Interpret exposure and drift

The [overlap graph](partition-method.md#which-records-must-stay-together) includes every input row. Nonempty normalized text, ID and group equalities and all qualifying [near pairs](method.md#near-matching) connect rows. The gap excludes examples from both outputs while preserving evidence of relationships. Deleting a gap row before building the graph could hide a chain of revisions. A gap row alone never counts as a training match.

1. A **direct match** links an evaluation row to an eligible training row in one step. Count each evaluation row once overall. A row can contribute to several per-check counts.
2. A **connected** evaluation row has some path to eligible training. This includes direct matches and paths through any combination of training, gap and evaluation records. An indirect link can join dissimilar endpoints.
3. A **crossing component** contains at least one evaluation and one eligible training record. The purge removes exactly its training members. All surviving training records are therefore disconnected from evaluation under the enabled rules.

These checks measure relationships. A returning customer may be expected in production. Shared boilerplate can also join many otherwise unrelated records. Inspect the paths before deciding which result to use. SplitLens warns when more rows are linked only indirectly than directly, including when there are zero direct matches. The warning reports the fraction of eligible training in crossing components. The threshold is an advisory convention.

With a label field, codes `L1`, `L2`, … follow first appearance in the input. Total variation is half the sum, over classes, of the absolute differences between training and evaluation class proportions. Zero means identical proportions and one means disjoint class support. The report compares eligible and final training with the same evaluation set. Gap rows enter neither denominator. Warnings flag any evaluation class absent from training and any final total variation of at least 0.10. No labels means both measures are null.

## Inspect and reproduce a result

All processing is local. The CLI writes five files in a private staging directory. It checks the source digest, reopens both splits, validates time windows and counts, then reruns the overlap audit and compares the enabled findings for each evaluation row. It renames the directory only after these checks pass. Expected matches in a baseline run are allowed. Success returns 0 and failures return 2.

- `train.csv` and `eval.csv`, or their JSONL equivalents, contain **all original fields**. Source quoting, numeric precision and multiline records are preserved. File-leading UTF-8 byte order marks and blank lines outside records are skipped. There is no raw export of gap or purged rows.
- `assignments.jsonl` has one entry per source row with `row`, `component`, `label`, `split`, `exposed` and `matches`. Splits are `train`, `eval`, `gap` or `purged`. Row numbers start at one after the CSV header. Exposure means membership in a crossing component **before purge**, even for gap rows. Evaluation matches map checks to eligible training **source row numbers**. Equal keys use the earliest source row. Near matches use the highest unrounded Dice score, with ties going to the earliest row. A direct near match also adds a `near` object with its score and trigram counts, even if the edge is absent from the component tree. Other rows have empty matches.
- `report.html` is an [offline review](temporal-review.md) with the time boundary, overlap evidence and class counts.
- `report.json` contains the complete plan, assignment log, settings, CLI options, source and artifact digests, and final audit. Reports omit source paths, text excerpts, row timestamps and raw key and label values. Field names, cutoff, row numbers, relationships, counts and fingerprints may still identify data. Keep the entire output private when appropriate.

Record the printed report SHA-256 separately. Pass `--report-sha256 "$SAVED_DIGEST"` to `verify` to pin that exact report. Replay uses the original source bytes and saved command to rebuild and compare all five outputs in a temporary directory. Keep the same SplitLens and Python versions. Without an independent digest, verification checks internal consistency only.

### Python and JSON

```python
from pathlib import Path
from splitlens.temporal import TemporalOptions, temporal

plan = temporal(
    Path("examples/temporal/dispatch.csv"),
    TemporalOptions(time="date", cutoff="2025-06-16", gap_days=2, purge=True,
                    identifier="id", group="account", label="label"),
)
print(plan["before"]["flagged"], plan["summary"]["indirect_eval"])  # 4 2
```

The Python call returns a plan without writing files. The `splitlens/temporal-v1` format uses these conventions.

| Key | Interpretation |
| --- | --- |
| `settings.train_before`, `settings.cutoff` | Exclusive training end and inclusive evaluation start as UTC instants. |
| `summary.train_before`, `train`, `purged`, `gap`, `eval` | Eligible training count and the four final, mutually exclusive assignment counts. |
| `summary.exposed_eval`, `indirect_eval` | All connected evaluation rows and the subset without a direct match, measured before purge. |
| `summary.at_risk_train`, `at_risk_fraction` | Eligible training rows in crossing components and their share of eligible training. |
| `before`, `after` | Direct evaluation counts, both overall (`flagged`) and per rule (`by_check`). Before means after excluding the gap. The counts agree when purge is off. |
| `components` | Members and a spanning tree of witness links. The smallest source row identifies the component. A path explains connectivity even when a shorter path also exists. Near links include the shared trigram count, sum of set sizes and rounded score. |
| `summary.label_tv_before`, `label_tv`, `labels` | Class distribution distances and per-code counts. The `labels` array is at the top level. |
| `audit` | CLI only. The final [audit](method.md#json-schema-version-1) uses row numbers local to each exported file. Summary counts cover every evaluation row. The audit retains at most one example finding. The assignments give a representative for each direct check on every matched row. |

Graph construction retains the input index and witnesses in memory. A permissive threshold on repetitive text can yield quadratic candidate work. The [temporal tests](../tests/test_temporal.py) compare assignments and direct witnesses against an exhaustive pairwise calculation for all 243 placements of five linked records across the three time windows.

## Research context

[Lazaridou et al. (NeurIPS 2021)](https://proceedings.nips.cc/paper_files/paper/2021/hash/f5bf0ba0a17ef18f9607774722f5698c-Abstract.html) measured how prediction degraded as language-model evaluation moved further into the future. [Ji et al. (TOIS 2023)](https://arxiv.org/abs/2010.11060) showed how holding out each user's last interaction can still let future information enter training through other users. Both motivate using one global time boundary. [Lee et al. (ACL 2022)](https://aclanthology.org/2022.acl-long.577/) documented overlap between language-model training and validation data and studied deduplication. SplitLens uses its own matching rules and conservative treatment of gap rows. It cannot detect all paraphrases, infer missing identities, or establish the availability of derived features.
