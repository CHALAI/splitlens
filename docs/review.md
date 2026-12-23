# Review a flagged evaluation split

A flag identifies an overlap. The reviewer decides whether that overlap compromises the evaluation. Before opening the report, write down which units must stay separate. Predicting for new accounts can require a stricter split than predicting future requests from existing accounts.

## Start with a small example

Run the command below from the project root. The included records are fictional. Excerpts are optional and can expose sensitive text on real data.

```sh
python3 -m splitlens --train examples/train.csv --eval examples/eval.jsonl \
  --id id --group account --include-examples --html reports/audit.html
```

1. Open the downloaded or generated HTML in a modern browser with JavaScript enabled. Choose **Near text** and **Dice ≥ 0.90**. Compare rows 3 and 8. One revises a possessive. The other changes the named day. A high lexical score alone cannot tell you which change matters for the label.
2. Check the full source records. Highlights align word and punctuation tokens from the visible excerpts. Capitalization and truncation can introduce differences, and a critical edit can fall beyond the visible excerpt.
3. **Reset filters**, search for row 6 and switch between **Shared ID** and **Shared group**. Each tab shows a representative training record. When the count exceeds one, inspect the remaining records in the source as well.
4. Choose a decision for the evaluation row. **Keep** means the overlap is acceptable for this task. **Exclude** recommends removal from the evaluation. **Unsure** records a case requiring another review. One decision covers every matching check on that evaluation row.
5. After deciding, add an optional note. **Clear** makes that row pending again. A status filter may remove a row immediately after a decision. Reset the filter to revisit the row and add a note.
6. Click **Save review** and keep the JSON file. To continue, open the same HTML and select **Load review**. Loading replaces the current decisions after confirmation. The browser never uploads findings or modifies the datasets.

## Compare several training candidates

Use `--top-k 3` to retain up to three distinct near matches on every displayed evaluation row. The default is one. The accepted range is 1 through 25.

```sh
python3 -m splitlens --train examples/dispatch/train.csv --eval examples/dispatch/eval.jsonl \
  --top-k 3 --include-examples --html reports/dispatch.html
```

Select **Near text**. When multiple candidates were retained, the **Near match** menu lists their rank, representative training row and Dice score. Switch candidates to see the chosen wording and its change cues. The match count includes all qualifying training rows, including duplicate copies and candidates outside the requested limit. For example, three training rows can yield only two distinct texts in the menu.

For example, select evaluation row 9 in the dispatch report. Candidate 1 shares every character trigram with the request. Check who paid whom. Switch to candidate 3, which has a lower score but preserves the payment direction.

Review all relevant candidates before choosing a decision. One decision covers the evaluation row across all matches, even when the open tab shows a single candidate. If one alternative changed your decision, record its training row in your note. The saved review omits your menu position. Use the same `--top-k` when applying that review with the CLI.

## Queue behavior

Rows with change cues come first, followed by remaining near matches, then other checks. Within each category, higher near scores come first and ties use evaluation row number. The score and cue filters always use the highest scoring near match, even when you inspect a different candidate. Score filtering uses the unrounded Dice value. A score or cue filter requires a near match even if other checks also flagged the row.

The cues concern reordered shared words, changed numeric values and counts of recognized English negations. They examine the normalized full text. They can miss important edits or flag harmless rearrangements. A queue with no cue still merits inspection.

| Shortcut | Action |
| --- | --- |
| J / K | Next or previous row in the current filters |
| N | Next pending row in the filtered list, wrapping to the start |
| 1 / 2 / 3 | Keep, Exclude or Unsure |
| / | Focus the evaluation row search |
| Escape | Leave an input to resume keyboard review |

On a phone, swipe the list horizontally or use **Previous** and **Next**. The progress counter counts all decided rows in the loaded queue, including Unsure. Changing a filter never discards decisions. A limited audit includes only the first flagged rows in evaluation order before prioritization. The full totals above the queue also cover omitted findings. Use `--limit 0` when every flagged row must be reviewed. A new limit requires a fresh review.

## Use the decisions from Python or a pipeline

Save the downloaded review as `reports/review.json` and run the same audit settings again.

```sh
python3 -m splitlens --train examples/train.csv --eval examples/eval.jsonl \
  --id id --group account --include-examples \
  --review reports/review.json --manifest reports/manifest.jsonl
```

The manifest contains one JSON object per logical evaluation record. Join using `eval_row`, which starts at 1 and omits the CSV header and blank lines. For example, a case can have both a group match and an ID match.

```json
{"eval_row":6,"checks":["id","group"],"decision":"unsure"}
```

Only `keep`, `exclude` and `unsure` reflect explicit decisions. A flagged row with no decision is `pending` if available to review or `omitted` if beyond the detail limit. An `unflagged` row passed the enabled checks and may still merit review. Decide how to handle each status before computing metrics. Preserve the source order when applying the manifest.

## Privacy and compatibility

The JSON review stores the format version, a report fingerprint, total flagged count, queue size and decided row numbers with decisions and notes. Notes are limited to 2,000 UTF-16 code units. Neither excerpts nor source paths are copied automatically. Notes may contain private data. Row numbers and matching fingerprints can link related reports, so treat all exports as sensitive.

The fingerprint covers the audit report, including a digest of the inspected input records and their order. A different tool or Unicode version, setting, excerpt mode, detail limit or inspected record can invalidate a review. Retain the original HTML, input files and invocation. Fingerprints help prevent accidental mix-ups. They do not authenticate the reviewer.

If a file is rejected, compare the report versions and parameters before retrying. Save a new copy after editing. Reloading the page loses unsaved decisions.
