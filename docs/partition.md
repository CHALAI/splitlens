# Create a reproducible evaluation split

Start with one file of labeled examples. Decide which units must stay together before choosing the evaluation sample. If the model must work for new customers, protect customer identity as a group. If the model will see future orders for existing customers, consider a chronological holdout instead. Never replace an established public test split without clearly reporting that change.

## Try the dispatch example

The [fictional CSV](../examples/partition/dispatch.csv) has 24 support requests. We want about six evaluation rows. Orders and accounts must stay on one side, even across edits to a request.

```sh
python3 -m splitlens partition \
  --input examples/partition/dispatch.csv --id id --group account --label label \
  --eval-fraction 0.25 --seed 73129 --out reports/dispatch-v1
python3 -m splitlens verify \
  --input examples/partition/dispatch.csv --out reports/dispatch-v1
```

The run yields **18 training rows, 6 evaluation rows and 13 connected components**. The re-audit reports zero matching evaluation rows, yet the class distributions differ by 16.7% in total variation. Open `reports/dispatch-v1/report.html` in a browser. Inspect the component containing row 1. It spans eight records, although the first and last concern different topics.

| Linked rows | Evidence |
| --- | --- |
| 1–2 | Both requests belong to the same account. |
| 2–3 | Two phrasings share an order ID. |
| 3–4 | The request changes from regional to international air shipment. The wording still clears the default overlap threshold. |
| 4–5 | The same account submitted two different requests. |
| 5–6 | The normalized texts are equal. |
| 6–7 | The account links a tracking inquiry to a billing request. |
| 7–8 | One fee description changes. The texts still have high overlap. |

This is the consequence of applying all four rules together. All three hazardous-material requests (class L2) occur inside that component, which is too large to fit the six-row evaluation split. A holdout cannot represent that class on both sides without breaking at least one constraint. Collect more independent examples or explicitly restrict the claims you make about the evaluation.

## Configure the split

| Option | Effect |
| --- | --- |
| `--input FILE` | Required. One UTF-8 CSV with a header or JSONL with an object per line. |
| `--out DIR` | Required. Choose a new directory for each build. Even an empty existing directory is refused. |
| `--text FIELD` | Text to normalize and compare. Default `text`. |
| `--id FIELD`, `--group FIELD` | Enable equality links on nonempty keys. Whitespace around keys is stripped. |
| `--label FIELD` | Try to preserve the class mix. Each row must have a nonempty string or integer label. Reports show class codes in order of first appearance. |
| `--threshold D` | Minimum character trigram Dice, inclusive. Default 0.75. Use up to six decimal places. |
| `--min-chars N` | Near matching requires two normalized strings of at least N characters. Default 12, minimum 3. |
| `--exact-only` | Disable near matches. Exact text and selected ID and group checks remain enabled. |
| `--eval-fraction D` | Desired evaluation share, strictly between 0 and 1. Default 0.2. |
| `--seed N` | Integer from 0 to 4294967295 for reproducible assignment. Default 73129. |

A connected component is an indivisible unit. The requested share and label balance are targets. The command refuses an input whose rows must all remain together. Empty keys cannot link rows, and text below the minimum length can still match exactly. See the [partition method](partition-method.md) and [similarity definition](method.md#near-matching).

## What gets written

The command stages the new directory beside its final destination. It reopens the materialized splits through the normal audit engine, using the same selected keys, threshold and length rule. Row counts must match and no evaluation record may match training on an enabled check. Only then does it publish the directory by renaming it. Use a stable input and a private output location during the run.

| File | Contents |
| --- | --- |
| `train.csv` and `eval.csv`, or `train.jsonl` and `eval.jsonl` | Original records in source order on each side, including all unselected fields. CSV headers are repeated. File-leading UTF-8 byte order marks and blank lines outside records are omitted. Quoting, nested JSON, numeric precision and embedded line endings are preserved. |
| `assignments.jsonl` | One line per original logical row with `row`, `component`, `split` and the generated label code if available. Numbering starts at 1 after the CSV header. |
| `report.json` | Assignment, component membership, selected links, class counts, warnings, full audit result, replay options and SHA-256 digests of the source, both splits and assignments. |
| `report.html` | Offline review of the same split, using logical row numbers and label codes. |

The two splits contain **all original columns**. Keep them private. Even reports can be identifying through row numbers, rare class counts, fingerprints and field names. All file processing is local.

A passing re-audit demonstrates separation under the configured checks. Check the warnings and class coverage before fitting a model. These rules can miss paraphrases, shared sources without a recorded key and leakage through features. Component links can also overgroup unrelated messages that share wording.

## Verify a saved run

Record the printed **Report SHA-256** value in your experiment log. Preserve the original input bytes and the SplitLens and Python versions used to generate the split. To check the run later, use the `verify` command above. For a comparison against an independently saved digest, include `--report-sha256`.

```sh
python3 -m splitlens verify --input examples/partition/dispatch.csv \
  --out reports/dispatch-v1 --report-sha256 "$SAVED_DIGEST"
```

Verification uses the saved field names and options to rebuild in a temporary directory. It compares all five generated files byte for byte via their SHA-256 digests. Extra unrelated files are ignored. Verification leaves the saved run untouched. Without a separately stored digest, verification checks internal consistency only. A release rebuilt with changed options could pass if the entire directory was replaced.

Both commands return 0 on success and 2 on invalid input, failed checks or output errors. Class representation warnings do not block publication.
