# Review a support-ticket split

Suppose a classifier predicts the intent of the first support request from a previously unseen account. Example IDs identify tickets, accounts identify customers, and the message body is the only model input. The [train CSV](../examples/train.csv) and [evaluation JSONL](../examples/eval.jsonl) are fictional. Use their text excerpts to practice reviewing the results.

## 1. Set the policy before looking at scores

A ticket may appear on only one side. For this particular task, customers must also stay on one side. Repeated wording is evidence worth reviewing, since two unrelated users can submit identical short requests. Keep the original files unchanged during triage.

```sh
python3 -m splitlens --train examples/train.csv --eval examples/eval.jsonl \
  --id id --group account --include-examples \
  --html reports/tickets.html --json reports/tickets.json
```

Open the HTML file locally. The first panel shows the union of flagged evaluation rows. The bar chart counts each check independently. There are six check hits across five evaluation rows.

## 2. Inspect each kind of overlap

Select a check in the menu or type the evaluation row number. Choose the record to see its evidence. The count beside a training example includes all matching training records for that check.

| Eval | Train representative | Evidence | Decision to investigate |
| --- | --- | --- | --- |
| 2 | 2 | The café receipt request matches after accent normalization, case folding and whitespace collapse. There are two training copies. | Inspect training rows 2 and 11. Decide whether these are duplicated imports or legitimate boilerplate. |
| 3 | 4 | The shared calendar request changed “the” to “our”. Dice is about 0.91. | Compare source provenance and labels before merging anything. |
| 5 | 7 | Two training rows share the evaluation account, despite different topics. | Keep the entire account together for an unseen-account test. |
| 6 | 6 | ID and account both recur. The text moved from changing a time zone to asking whose time applies. | Check whether a ticket revision crossed the split boundary. |
| 8 | 5 | Sunday became Saturday. The score is also about 0.91. | Decide whether schedule details matter for this prediction task. A high score cannot resolve that question. |

By default each check shows its first match, except that near matching picks the highest score. Use `--top-k 5` to [compare several near matches](review.md#compare-several-training-candidates). Inspect the original files when multiple training rows match. SplitLens never edits or deletes records.

## 3. Check threshold sensitivity

```sh
python3 -m splitlens --train examples/train.csv --eval examples/eval.jsonl \
  --id id --group account --threshold 0.95 --html reports/strict.html
```

At 0.95, both near matches drop out. Three evaluation rows remain flagged. Review both the new flags and a sample just below any proposed cutoff. Raising the threshold solely to clear a release gate can conceal duplicates.

## 4. Gate an invariant

```sh
python3 -m splitlens --train examples/train.csv --eval examples/eval.jsonl \
  --id id --group account --exact-only --fail-on group --json reports/gate.json
```

This example intentionally returns exit code 1. It writes the report first. The two shared-account findings violate the chosen policy. A production pipeline could keep ID or group checks as hard requirements and use near matches for manual review.

## 5. Rebuild upstream and repeat

Resolve repeated keys and provenance in the source pipeline. For this example, assign entire accounts to a split before sampling tickets. Keep linked revisions together, reevaluate class balance and rerun the same command with the new files. If the intended test instead covers returning customers, document that policy and reconsider which checks should block release.
