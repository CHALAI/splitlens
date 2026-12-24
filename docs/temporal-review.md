# Why did an earlier ticket leave training?

A clean overlap check can hide a change in the task. In the [fictional dispatch log](../examples/temporal/dispatch.csv), removing earlier tickets linked to evaluation takes **every hazardous-materials example out of training**. Three of the nine evaluation tickets still ask about hazardous materials.

![Temporal review with a path through a gap row and class L4 missing from final training](temporal.png)

## Reproduce the review

From a source checkout, choose a new output directory for each run.

```sh
python3 -m splitlens temporal --input examples/temporal/dispatch.csv \
  --time date --cutoff 2025-06-16 --gap-days 2 --purge \
  --id id --group account --label label --out reports/temporal
python3 -m splitlens verify --input examples/temporal/dispatch.csv --out reports/temporal
```

Open `reports/temporal/report.html` with JavaScript enabled. It works offline. The bar divides the 32 source rows by outcome. Its widths represent counts, so they say nothing about the duration of each period.

- **20 eligible.** Training candidates precede June 14 at midnight UTC. Of these, 14 remain in training and six are purged.
- **Three in the gap.** Tickets dated June 14 or 15 enter neither split. They can still link other tickets.
- **Nine in evaluation.** Every ticket on or after June 16 stays in evaluation.

## Follow the evidence

**Row #1** opens by default. Source numbers count records from 1, excluding the CSV header. Row #1 and row #4 share an account. Row #4 has the same ID as gap row #21. Near text links #21 to evaluation row #24 with a trigram Dice score of about 0.855. This chain explains why #1 and #4 both left training. A shared account can link different topics, so read the original records before treating a path as evidence of duplication.

Try **Eval · indirect only** in the row filter. Both #24 and #28 reach eligible training data without matching it directly. Enter `25` in **Source row #** to jump outside the filters. It matches #6 directly after text normalization. Open **Matching rules and direct counts** to see all four checks.

- **Direct** counts evaluation rows matching at least one eligible training row. One evaluation row can trigger multiple checks. The example has four direct matches and two additional indirect links.
- **Final** uses the exported training split. The CLI checks those files again. Here it finds zero direct matches. A zero applies only to the enabled checks and usable fields.
- The path follows links saved when components joined. Other matches can give shorter paths. Direct witnesses appear separately under the path for evaluation rows. Long paths repeat the last endpoint on the next page.

## Measure the change in labels

Choose **Show counts**, then **L4**. The row filter now includes all seven L4 tickets. Three were eligible, one fell in the gap and three are in evaluation. All three eligible tickets were purged. The evaluation share of L4 exceeds its final training share by **33.3 percentage points**.

Total variation is half the sum of absolute differences in class shares. Comparing the same nine evaluation tickets against the 20 eligible tickets gives **32.8%**. Against the final 14 training tickets it rises to **42.1%**. Bars always show shares within their column. Labels are ordered by absolute difference between final training and evaluation shares.

To see how much the purge changed the task, repeat the [temporal command](temporal.md) without `--purge` and use a different directory, such as `reports/chronological`. The evaluation tickets stay fixed. The chronological run retains all 20 training candidates, including the six linked to future tickets. Purging uses those future links to decide which examples to keep, which can change both training size and class mix.

Label codes follow first appearance in the source. The HTML omits original text, raw labels, key values and per-row timestamps. It includes cutoff boundaries, row numbers, class codes and connections. Those can identify records. Keep reports and exported data within the same access boundary as the source.
