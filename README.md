# SplitLens

**Build a text holdout and check what crossed the split.** SplitLens keeps related examples together, explains why records belong to the same group, and verifies a saved split against its source. Already have train and test files? Audit them and review near matches in a browser. Everything runs locally with Python 3.10+ and its standard library.

**[Try SplitLens in your browser](https://chalai.github.io/splitlens/)** · [Example CSV](examples/impact/delivery.csv) · [Replay a review in Python](docs/impact.md) · [News experiment](experiments/news/review_budget.md)

## How can two messages with zero individual impact matter together?

[**Test a pair**](https://chalai.github.io/splitlens/#pair) in the delivery sample. Ignoring **Please call on arrival** (#11) leaves a route through **Leave at reception** (#12). Ignoring #12 alone leaves the first route open. Try both and the linked training count falls from **15 to 12**. Select row 13 to see how its account connects it to both messages, even though it contains neither.

[Inspect the affected rows and record two reasons](docs/pairs.md) · [Find pairs with Python](docs/impact.md#find-and-inspect-pairs)

## Only have time to inspect one match?

Start with **Delivery status unavailable**. Six training tickets reach evaluation through this message. Inspect the path through the two-day gap. If it looks like boilerplate, choose **Ignore text**, enter a reason and apply it. The linked count drops from **15 to 9 of 20**. A purge would now retain two more labels. The source data stays intact.

[![A shared message connects a training ticket to an evaluation account through the gap](docs/impact.png)](https://chalai.github.io/splitlens/)

A large effect tells you where to look. It cannot tell you whether a match is safe to ignore.

Choose **Open data** for your own UTF-8 CSV or flat JSONL. The browser handles up to 5,000 rows and 2 MiB locally. Use **Export review** before closing the tab. You can reopen the decisions with **Import review** or replay them in Python against the same input and settings. Keep exported reasons private.

```sh
python3 -m splitlens impact --input examples/impact/delivery.csv \
  --time date --group account --label label --cutoff 2025-06-16 --gap-days 2 \
  --ignore 1 'Treat as a status template' --save-review choices.json --json scenario.json
```

To build the site from a checkout, run `python3 scripts/build_site.py dist/site` with a fresh destination. It embeds the app and styles in one HTML file, generates five example reports and verifies both splits. Open `dist/site/index.html` locally or serve that directory as static files.

[Open the split demo](https://github.com/CHALAI/splitlens/releases/download/v0.6.0/partition.html) · [Review existing files](https://github.com/CHALAI/splitlens/releases/download/v0.6.0/splitlens.html) · [Get the wheel](https://github.com/CHALAI/splitlens/releases/latest) · [SMS study](experiments/sms/) · [PAWS-Wiki study](experiments/README.md)

## Will your evaluation predict future performance?

[Try a chronological split](https://github.com/CHALAI/splitlens/releases/download/v0.6.0/temporal.html) · [Inspect shared text](https://github.com/CHALAI/splitlens/releases/download/v0.6.0/bridges.html) · [News study](experiments/news/)

When dates matter, **hold the future fixed**. In this dispatch example, removing six earlier tickets connected to later ones leaves all nine evaluation tickets in place. It also removes every hazardous-materials example from training. The report shows which rows were lost and how they were connected.

![A timeline, evidence path and training coverage in a temporal review](docs/temporal.png)

```sh
python3 -m splitlens temporal --input examples/temporal/dispatch.csv \
  --time date --cutoff 2025-06-16 --gap-days 2 --id id --group account \
  --label label --purge --out reports/future
python3 -m splitlens verify --input examples/temporal/dispatch.csv --out reports/future
```

Open `reports/future/report.html`. Run again without `--purge` in a new directory for a chronological baseline. Purging uses future connections to select earlier rows. Keep both runs private, as their CSVs contain source records.

[Choose a cutoff](docs/temporal.md) · [Read the report](docs/temporal-review.md) · [Test shared titles and templates](docs/bridges.md)

On [21 weeks of news](experiments/news/), **6.5%** of future rows shared a story ID or exact normalized headline with earlier articles. Following chains of those links raised the share to **56.0%**. Review the bridges before excluding an entire component.

## Build a test set from one file

![Inspecting a chain of links and class coverage in a SplitLens holdout](docs/partition.png)

Run these commands in a source checkout. Pick a new output directory and keep it private. The split files contain your original rows.

```sh
python3 -m splitlens partition --input examples/partition/dispatch.csv \
  --id id --group account --label label --eval-fraction 0.25 --seed 73129 \
  --out reports/dispatch-v1
python3 -m splitlens verify --input examples/partition/dispatch.csv --out reports/dispatch-v1
```

Open `reports/dispatch-v1/report.html`. The split has 18 training and 6 evaluation rows. Follow row 1 through a chain of eight linked records. A shared account can connect two tickets even when they describe different problems. **All three L2 tickets stay together**, leaving that class untested. A clean overlap check by itself says little about class coverage.

The planner finds the closest possible evaluation size under the links you specified. It then tries to balance classes, with no guarantee of an optimal class mix. Verification rebuilds the split. Keep the printed report digest separately if you need to check against a trusted copy.

[Partition a CSV or JSONL](docs/partition.md) · [Read the report](docs/partition-review.md) · [Algorithm and limits](docs/partition-method.md) · [Sweep similarity cutoffs](docs/sensitivity.md)

## Does overlap change a model score?

In [20 splits of the UCI SMS corpus](experiments/sms/), **54.3% of spam test appearances** in random splits were linked to training, counting indirect paths. Holding the test set fixed and matching training size and class counts, removing linked training rows changed recall by −0.67 percentage points for a word model and +0.68 for a trigram model. Exposure alone did not predict the direction of the change.

The [offline cutoff comparison](https://github.com/CHALAI/splitlens/releases/download/v0.6.0/sensitivity.html) asks a separate question. For each new split, how many test rows of **either class** match training directly at a fixed threshold, and how many of the same rows remain in evaluation?

## Audit an existing split

**The carrier paid the customer. The customer paid the carrier.** Two records can share every character trigram and still reverse who paid whom. Inspect edits and save a decision for each evaluation row.

![Reviewing the direction of a payment in SplitLens](docs/preview.png)

## Try a review in one minute

Open the [offline review demo](https://github.com/CHALAI/splitlens/releases/download/v0.6.0/splitlens.html). It compares [12 fictional dispatch requests with 15 training records](examples/dispatch/). Look at **Eval #9**. Its similarity is 1.000, yet swapping two nouns changes the payment direction. Choose candidate **3** in **Near match** to see a lower-scoring sentence that preserves who paid whom. Press **3** to mark it unsure, add a note and choose **Save review**. Reload the page, choose **Load review** and check that the decision survived. Try the negation in #2 and the weight change in #3.

The tool checks normalized text, character trigrams, optional IDs and optional group keys. Its local Python CLI has no runtime dependencies beyond the standard library. Reports omit text, paths and key values unless you opt in to text excerpts. An audit never edits your data.

## Why ask a human?

On [8,000 difficult sentence pairs](experiments/README.md), 4,454 pairs with different meanings met our default overlap threshold. This benchmark deliberately favors high lexical overlap. It shows what can go wrong when similarity is treated as proof of duplication. A changed number, a negation or reordered shared words move a near match up the review queue. They never trigger automatic deletion.

In a separate retrieval test, we inserted the paired sentences into the reference set. The first result contained the designated text for **566 of 3,536** positive queries. The first five results contained it for **3,454**. When several texts share a template, try `--top-k 5` and check the alternatives. [See the ranking experiment and its limits](experiments/README.md#can-a-reviewer-find-the-intended-text).

## Run a first audit

Use Python 3.10 or newer. From the project root, run the included synthetic support-ticket example.

```sh
python3 -m splitlens \
  --train examples/train.csv --eval examples/eval.jsonl \
  --text text --id id --group account \
  --html reports/audit.html --json reports/audit.json
```

```text
SplitLens   12 train  /  10 eval
5 of 10 eval rows flagged (50.0%)

  Exact text            1    10.0%
  Near text             2    20.0%
  Shared ID             1    10.0%
  Shared group          2    20.0%

Each row counts once overall. Checks can overlap.
  eval #2  exact -> train #2
  eval #3  near -> train #4
  eval #5  group -> train #7
```

Open `reports/audit.html` in a browser. Choose **Shared ID** and select **Eval #6**. The same ID and account occur in train row 6, even though the wording changed considerably. This single evaluation row contributes to two check totals and one overall flag.

For a walkthrough with safe example excerpts, a second threshold and an example release gate, see the [review tutorial](docs/tutorial.md).

## Install the command

Running from a source checkout requires only Python. To put the `splitlens` command on your path, install the local project into a virtual environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
splitlens --help
```

Building a wheel can require downloading build tools. On an offline machine, use `python3 -m splitlens` directly from this directory.

## Bring your data

Use UTF-8 `.csv` files with a header or `.jsonl` files with one object per line. Formats may differ between splits. Choose the same field names on each side. Additional fields, including labels, are ignored.

```json
{"key":"s-127","customer":"team-42","message":"Can a guest reschedule my weekly report?"}
```

```sh
python3 -m splitlens --train training.jsonl --eval validation.csv \
  --text message --id key --group customer --fail-on exact
```

| Option | Behavior |
| --- | --- |
| `--train FILE`, `--eval FILE` | Required. Train is indexed, evaluation is read one record at a time. |
| `--text FIELD` | Text column, default `text`. |
| `--id FIELD`, `--group FIELD` | Enable independent cross-split checks on a record ID or a grouping key such as author, document or customer. |
| `--threshold D` | Inclusive near-match Dice cutoff. Default `0.75`. Accepts decimals greater than zero through one, up to six decimal places. |
| `--min-chars N` | Both normalized strings need at least this many code points for near matching. Default `12`, minimum `3`. |
| `--top-k N` | Save up to N distinct near matches per detailed row, ranked by unrounded Dice. Default 1, maximum 25. Exact copies stay separate. |
| `--review FILE` | Load judgments from this report. Requires `--manifest`. |
| `--manifest FILE` | Export one JSONL status per evaluation row, in input order. |
| `--exact-only` | Skip near matching. Any selected ID and group checks still run. |
| `--json FILE`, `--html FILE` | Write either or both formats. Create missing parent directories and replace existing regular report files. |
| `--limit N` | Keep the first N flagged evaluation rows for drill-down. Default `250`. Use `0` for every finding. Counts and gates always cover the entire split. |
| `--include-examples` | Include up to 160 characters of original text per displayed row in report files. Keys stay hidden. |
| `--fail-on CHECK` | Choose `none` (default), `any`, `exact`, `near`, `id` or `group`. The selected check must be enabled. |

**Exit codes** are `0` for a completed run with no gate violation, `1` when a requested gate fires after report generation, and `2` for invalid options or input/output errors. A successful run with the default gate may have findings.

### Input quality and privacy

- Row numbers are one-based logical records. CSV headers and empty lines do not count. Quoted CSV fields can span multiple lines.
- Text must be a string or JSON null. IDs and groups also accept JSON integers. Keys are trimmed and compared case-sensitively. Integer `7` matches `"7"`, while `"007"` stays distinct.
- Null, empty and whitespace-only values skip the affected check. A blank message can still trigger an ID alert. Check coverage warnings and the JSON counters before interpreting a zero.
- Missing selected fields, malformed records, duplicate column names or JSON keys, invalid types and empty splits stop the run. CSV input uses the Python interpreter's field-size limit.
- Reports use row numbers and counts. Someone with access to the source files can link them back to real records. Excerpts may contain names, identifiers and other sensitive text. The HTML contains its own styles and scripts. Keep reports inside your data access boundary.

## Turn judgments into a row manifest

Generate your own copy of the dispatch report to ensure a matching tool and Unicode version. Downloaded release demos can have a different Python version.

```sh
python3 -m splitlens --train examples/dispatch/train.csv --eval examples/dispatch/eval.jsonl \
  --id id --group account --top-k 5 --include-examples --html reports/dispatch.html
```

Review the HTML, choose **Save review** and save the decisions as `reports/decisions.json`. Reuse the same inputs and options.

```sh
python3 -m splitlens --train examples/dispatch/train.csv --eval examples/dispatch/eval.jsonl \
  --id id --group account --top-k 5 --include-examples \
  --review reports/decisions.json --manifest reports/rows.jsonl
```

Each line corresponds to one evaluation record. Only `keep`, `exclude` and `unsure` come from a reviewer. The other statuses are `pending`, `omitted` and `unflagged`. An omitted row passed the report detail limit. Rebuild with `--limit 0` from the start for complete review. The manifest omits excerpts and notes. See the [review guide](docs/review.md) for filters, keyboard controls and how to resume.

## Interpret the findings

**Exact** means equality after Unicode NFKC, case folding and whitespace collapse. Punctuation stays. **Near** compares sets of consecutive three-character sequences in different normalized strings. A row can have an exact copy in training and a near match in a different training row. ID and group checks operate independently.

Treat flags as a review queue. A shared customer may be appropriate when forecasting repeat usage and problematic when evaluating new-customer performance. A date or one negation can change the answer despite a very high score. Lexical matching can miss paraphrases, translations, long documents containing short excerpts and semantic leakage through features.

On the [included synthetic benchmark](benchmark/README.md), exact matching found 12 of 36 labeled duplicates. Adding near matching at 0.75 found 24 and also flagged 12 meaning-changing edits. Use a labeled sample from your own task to choose a review threshold.

The training index lives in memory. Repetitive templates can force comparisons across almost every pair. For large corpora, start with `--exact-only`, then profile near matching on a representative subset. See [method, complexity and JSON reference](docs/method.md) for the prefix filtering guarantee and resource tradeoffs.

## Verify locally

```sh
python3 -m unittest discover -v
python3 -m benchmark.run
```

Tests exercise the real CLI, report privacy, exit codes, parser errors and agreement between the index and an exhaustive reference calculation. The benchmark uses fixed labeled cases, no downloads and no sampling.
