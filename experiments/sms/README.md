# Do shared SMS templates change spam recall?

In a stratified random holdout, **54.3% of test spam** shared an exact or near-text component with at least one training message. Keeping exact copies together still exposed **42.4%**. Holding out whole components brought exposure under this rule to zero.

The score changed much less than the exposure rate. With test messages, training size and class counts held fixed, removing linked training messages reduced mean spam recall by **0.67 percentage points** for a word model and raised it by **0.68 points** for a character model. The direction changed across seeds, too.

![Training exposure and recall under three split rules, followed by paired recall differences with fixed tests](comparison.svg)

## Change how the holdout is built

We used the [UCI SMS Spam Collection](https://archive.ics.uci.edu/dataset/228/sms%2Bspam%2Bcollection). It contains 4,827 legitimate messages and 747 spam messages. We retained duplicates. For each of 20 seeds we created three 80/20 splits. All 60 partitions placed exactly 966 legitimate messages and 149 spam messages in evaluation, leaving 4,459 rows in training.

| Split rule | Linked test rows per run | Linked test spam per run | Word recall | Word precision | Trigram recall | Trigram precision |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Stratified random rows | 187.0 | 80.95 | 92.25% | 97.55% | 93.26% | 96.91% |
| Keep exact copies together | 89.2 | 63.15 | 92.18% | 97.12% | 94.06% | 97.13% |
| Keep exact and near components intact | 0 | 0 | 91.51% | 97.36% | 93.79% | 97.39% |

Each entry is a mean across seeds. Exposure uses the same graph for all three rows. Two messages connect when their [normalized text](../../docs/method.md) matches or when both are at least 12 characters and the Dice similarity of their character trigram sets reaches 0.75. A test message counts as linked if its connected component includes a training row, even through intermediate messages. For example, two short edits of the same template can each qualify against the original while missing the cutoff against one another.

There are 999 unordered exact row pairs and 748 additional near row pairs. Exact grouping yields 5,159 components. Allowing near links yields 4,903, the largest with 39 messages. The [reference graph](study.py) builds complete trigram postings and walks the links independently of SplitLens's prefix index and partition optimizer. It shares the normalization function. Every component and row assignment was checked against that graph under the corresponding rule.

The table compares **different test messages**. The word model's recall on the component holdout ranged from 83.22% to 95.97% across seeds. Its mean fell 0.74 percentage points compared with random rows, while the trigram model's mean rose 0.54 points. The test composition can affect both the sign and size of this difference.

## Keep test messages fixed

We took each random holdout unchanged and rebuilt its training set in two ways.

1. **Purge** all training rows from components touching the test set. That removed an average of 327.95 messages, including 155.6 spam. The remaining training sets contained 4,106 to 4,160 rows.
2. **Match the training budget** by sampling without replacement from the original training rows. Draw exactly as many spam and legitimate messages as remained after purging, separately for each seed. The control can still include linked rows.

The first matched draw gave recall gaps of +0.54 points for words and −0.50 for character trigrams. We then ran [ten additional matched draws](controls.py) per holdout to check how sensitive the result was to the particular messages removed. For each holdout, we averaged recall over its 11 controls and subtracted recall after purging. Positive gaps mean that removing linked rows hurt recall.

| Features | Matched recall | Purged recall | Mean gap | Range of gaps across 20 holdouts | Positive / tied / negative |
| --- | ---: | ---: | ---: | ---: | ---: |
| Words | 90.37% | 89.70% | +0.67 pp | −1.89 to +3.05 pp | 13 / 0 / 7 |
| Character trigrams | 92.81% | 93.49% | −0.68 pp | −1.46 to +0.37 pp | 3 / 1 / 16 |

Even with the same test messages, choosing which training rows to retain mattered. The average difference between the highest and lowest recall among 11 matched draws was **2.85 points for words** and **1.44 for trigrams**. Both exceed the size of the corresponding mean gap.

### Where the change occurred

We classified each test spam message by its relationship to the **original** random training set. Each message keeps that classification throughout the removals. The denominator counts evaluation appearances across seeds. A message can recur, so the 2,980 appearances include repeats. Recall is pooled over appearances, giving each of the 11 matched draws equal weight.

| Link to original training set | Spam appearances | Word matched | Word purged | Trigram matched | Trigram purged |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exact copy, with or without near links | 655 | 99.39% | 96.64% | 99.08% | 99.08% |
| Direct near match only | 947 | 98.51% | 95.04% | 99.64% | 98.63% |
| Connected through other test messages only | 17 | 100% | 100% | 100% | 94.12% |
| No link | 1,361 | 80.25% | 82.51% | 84.95% | 87.22% |

For the word model, purging reduced recall most for spam with a direct near match. Recall on the unlinked messages rose for both models. A single average conceals these offsetting changes. The chain-only group contains only 17 appearances.

## Implementation and scope

- The random holdout samples each class separately. We round one fifth of the total count and one fifth of the spam count to the nearest integers. The other two partitions use the [production planner](../../docs/partition-method.md) with the label field for balance and the same integer seeds, 73129–73148. Each protocol produced 20 distinct evaluation sets. The optimizer is deterministic for a given input and seed.
- We fit multinomial Naive Bayes with empirical class priors and add-one smoothing, first with word tokens (Unicode `\w+`), then with overlapping character trigrams including punctuation and spaces. Each model counts repetitions and learns its vocabulary from its own training subset. Unseen features contribute nothing. Positive log odds predict spam. There was no parameter tuning.
- Recall is the share of actual spam classified as spam. Precision is the spam share of predicted spam. Both feature sets use the same normalization. [Results](results.json) give every run's class counts in legitimate/spam order and confusion counts in TP/FP/FN/TN order. [Follow-up counts](controls.json) use the same test sets with sampling seeds offset by 2–11 million. The first control used an offset of 1 million. No raw messages, tokens or individual predictions are stored.
- The same corpus appears repeatedly, so these seed ranges describe sensitivity to the chosen splits. They cannot serve as confidence intervals. Matching class counts leaves sender mix, template diversity and message length uncontrolled. A common template can be a valid signal when future inputs repeat campaigns. The [dataset description](https://archive.ics.uci.edu/dataset/228/sms%2Bspam%2Bcollection) cautions that messages lack chronological ordering. This experiment cannot establish performance on future campaigns or the prevalence of contamination elsewhere.

## How much does the cutoff change the test set?

The [sensitivity report](https://github.com/CHALAI/splitlens/releases/download/v0.3.0/sensitivity.html) uses one seed, 73129. Each split has 1,115 test rows. Here we count **direct** matches at a fixed reference of 0.75 across both classes. The earlier spam exposure statistic included indirect links across 20 seeds.

| Grouping cutoff | Test rows retained from exact split | Direct hits at 0.75 |
| --- | ---: | ---: |
| Exact only | 1,115 | 85 |
| 0.95 | 356 | 72 |
| 0.85 | 257 | 42 |
| 0.75 | 230 | 0 |
| 0.65 | 242 | 0 |

At 0.75 only 20.6% of the original test rows remain. A difference in scores between those two splits could reflect different test cases. Grouping at or below the reference guarantees zero crossings by construction. See [method and caveats](../../docs/sensitivity.md) and [machine-readable counts](sensitivity.json).

## Reproduce

From a source checkout, use Python 3.11 with the standard library. The saved run used CPython 3.11.15 and Unicode 14.0. Keep the raw and converted messages in a private temporary directory. The [converter](prepare.py) checks the downloaded ZIP digest and class counts, decodes UTF-8, separates labels at the first tab and preserves file order. It refuses to overwrite an existing JSONL file.

```sh
umask 077
cache=$(mktemp -d)
curl -fsSL 'https://archive.ics.uci.edu/static/public/228/sms+spam+collection.zip' -o "$cache/sms.zip"
python -m experiments.sms.prepare "$cache/sms.zip" "$cache/sms.jsonl"
python -m splitlens.sensitivity --input "$cache/sms.jsonl" --label label \
  --thresholds 0.65,0.75,0.85,0.95 --reference 0.75 --seed 73129 --eval-fraction 0.2 \
  --json "$cache/sensitivity.json" --html "$cache/sensitivity.html"
cmp "$cache/sensitivity.json" experiments/sms/sensitivity.json
python -m experiments.sms.study "$cache/sms.jsonl" > "$cache/results.json"
cmp "$cache/results.json" experiments/sms/results.json
python -m experiments.sms.controls "$cache/sms.jsonl" > "$cache/controls.json"
cmp "$cache/controls.json" experiments/sms/controls.json
python -m experiments.sms.summarize "$cache/results.json" "$cache/controls.json"
python -m experiments.sms.figure > "$cache/comparison.svg"
cmp "$cache/comparison.svg" experiments/sms/comparison.svg
python -m unittest experiments.sms.test_study
```

The follow-up and chart read the checked-in experiment counts. The `cmp` commands check that the regenerated files agree. Python and Unicode differences can change the results. The tests use fictional texts and aggregate counts, so they run offline.

Dataset credit goes to T. Almeida and J. Hidalgo (2011), [SMS Spam Collection](https://doi.org/10.24432/C5CC84), UCI Machine Learning Repository, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
