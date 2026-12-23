# When does the best text match mislead a reviewer?

On PAWS-Wiki, a high score can highlight the right words while missing who did what. The default overlap check retrieved **7,988 of 8,000** supplied pairs, including **4,454 labeled non-paraphrases**. In a second task with multiple possible matches, looking at five results instead of one exposed **2,888** additional designated texts.

![Test precision and recall for four paraphrase decisions, followed by retrieval of designated texts at five depths](paired.svg)

[PAWS](https://aclanthology.org/N19-1131/) deliberately includes pairs with high word overlap and changes in word order. Its [published labels](https://github.com/google-research-datasets/paws) concern shared meaning. They cannot establish whether training on one sentence compromises an evaluation on another. We use the labels to stress-test a shortcut a reviewer might take. None of these experiments trains a model or changes the default cutoff.

## What if every match counted as a paraphrase?

We scored **only the supplied pair** in each test example. There are 3,536 positives and 4,464 negatives. Balanced accuracy is the average of recall and specificity. Each interval below is a 95% bootstrap interval for balanced accuracy.

| Decision | True positives | False positives | Precision | Recall | Balanced accuracy |
| --- | ---: | ---: | ---: | ---: | ---: |
| Accept everything | 3,536 | 4,464 | 44.2% | 100% | 50.0% |
| Default lexical overlap | 3,534 | 4,454 | 44.2% | 99.9% | 50.08% [50.02, 50.17] |
| Dice ≥ 0.901 | 2,237 | 2,326 | 49.0% | 63.3% | 55.58% [54.58, 56.61] |
| MiniLM cosine ≥ 0.985 | 1,909 | 1,599 | 54.4% | 54.0% | 59.08% [57.89, 60.34] |
| Default overlap without an edit cue | 1,513 | 153 | 90.8% | 42.8% | 69.68% [68.53, 70.86] |

**What the reviewer sees.** Of 6,322 flagged pairs with a cue, 4,301 had different meanings and 2,021 were paraphrases. Among 1,666 without a cue, 153 still had different meanings. Automatically discarding all the pairs with cues would lose those 2,021 positives. SplitLens keeps the matches and shows the [order, number and negation cues](../docs/method.md#review-cues-and-compatibility) for inspection. The cue ablation is exploratory and particularly sensitive to the construction of this dataset.

**Scoring.** The [lexical rule](../docs/method.md#near-matching) gives normalized equality a score of 1 for nonempty strings. Other pairs require both strings to have at least 12 characters and use set Dice on character trigrams. Default cutoff is 0.75. For a comparison, we encoded original text with [frozen all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/c9745ed1d9f207416be6d2e6f8de32d1f16199bf), truncating at 256 tokens, averaging the final hidden states over unpadded positions, L2-normalizing and taking cosine similarity. One NVIDIA RTX A5000 scored 8,000 validation pairs and 8,000 test pairs. We cannot exclude earlier model exposure to these examples.

**Thresholds and uncertainty.** For the two tuned rows, we chose one inclusive cutoff per method on the validation set by maximizing balanced accuracy on a 0–1 grid in steps of 0.001, breaking ties toward the lower cutoff. We then applied those cutoffs to test. In each of 2,000 paired draws we resampled 1,616 connected components with replacement, preserving all rows within a component. Pairs sharing a normalized sentence on either side are joined transitively. With seed 73129 the percentile interval for MiniLM minus tuned Dice was **+2.15 to +4.92 percentage points**, with point estimate **+3.50**. This interval conditions on the selected cutoffs. It excludes validation uncertainty and may miss dependencies between similar sentences with no identical text. [Full confusion matrices and intervals](paired.json).

## Can a reviewer find the intended text?

We indexed first sentences, then queried all 8,000 test second sentences with the shipped audit at its default cutoff. The [retrieval script](retrieval.py) compares two libraries.

| Reference library | Rows | Distinct texts | Exact hits | Near hits | Queries flagged |
| --- | ---: | ---: | ---: | ---: | ---: |
| Training first sentences | 49,401 | 30,669 | 0 | 255 | 255 |
| Same library plus all test first sentences | 57,401 | 35,616 | 5,386 | 7,997 | 8,000 |

A query can have both kinds of hit. The 255 flags against training alone are review candidates. PAWS gives no ground truth for these arbitrary cross-pairs.

For the second library, we deliberately inserted the first sentence of **every** test pair, including negatives. For each of the 3,536 positive rows we then asked whether the designated normalized first sentence appeared among the first *k* distinct results. Any copy counts. Exact text takes the first position if present, then near matches follow by unrounded Dice with earlier rows breaking ties. The CLI's `--top-k` controls near matches alone. The measurement here also counts an exact result against the viewing budget.

| Texts inspected | 1 | 3 | 5 | 10 | 25 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Designated text recovered | 566 | 2,670 | 3,454 | 3,532 | 3,534 |
| Share of positives | 16.01% | 75.51% | 97.68% | 99.89% | 99.94% |

**Why was top one so low?** For 2,286 of the 3,536 positives, a *different* indexed sentence exactly equaled the query after normalization. It occupied the first slot even though another text was the designated partner. This is useful evidence in a split audit. It also makes the identity of the top result a poor proxy for semantic recovery.

| Positive queries by exact match | Queries | Found in first result | Found in first five | Found in first 25 |
| --- | ---: | ---: | ---: | ---: |
| Designated text equals the query | 10 | 10 | 10 | 10 |
| A different text equals the query | 2,286 | 0 | 2,208 | 2,284 |
| No exact match | 1,240 | 556 | 1,236 | 1,240 |

The two missing texts at depth 25 failed the default lexical cutoff in the paired experiment. Increasing depth cannot recover candidates the threshold filtered out.

The one-result finding prompted this depth analysis. These are exploratory observations on the same queries. A different first result may be equally useful. Rows can repeat sentences, and this deliberately enriched library differs from a routine audit. Choose a depth based on your own review workload. [Inspect the recorded counts](ranks.json) or [try the dispatch demo](../docs/review.md#compare-several-training-candidates).

## Does the new filter drop matches?

A [1,024-bit signature](../docs/method.md#skipping-impossible-intersections) supplies a conservative lower bound on the number of differing trigrams. For the full training-only run, the [earlier prefix join](prefix.json) computed 72,855,407 intersections. The new join skipped 72,849,637 and computed 5,770. In the enriched run it computed 33,970 of 83,246,466. Both runs preserved the aggregate findings, including the enriched top-one count. These aggregates alone cannot establish identical individual hits.

We separately tested the **ordered hit sequence** on a fixed sample of 4,000 background rows and 1,000 queries with their paired first sentences inserted (seed 1534). There were 4,796 distinct reference texts. Four alternating runs per method on the same CPU included index construction and search, excluding file reads and report generation. Both methods returned the same **1,626** near matches, including query indices, first training rows, copy counts and score inputs. Median run time fell from **4.702 to 1.230 seconds**, a **3.82×** speedup on this workload. Posting visits still cost time and other workloads can differ. [All eight timings](pruning.json).

## Reproduce

Use a source checkout, Python 3.11 and a fresh virtual environment. Research dependencies stay outside the installed CLI. The scripts fetch [the pinned PAWS-Wiki labeled_final files](https://huggingface.co/datasets/google-research-datasets/paws/tree/161ece9501cf0a11f3e48bd356eaa82de46d6a09/labeled_final) and verify their SHA-256 digests. Embeddings use the pinned model above. The stored run used PyTorch 2.6.0+cu124 and Transformers 4.53.3. The default CPU backend can give slightly different floating-point values near a cutoff. Use `--device cuda` for a CUDA device.

```sh
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -r experiments/requirements.txt
mkdir -p .cache-paws
python -m experiments.embed .cache-paws > .cache-paws/scores.json
python -m experiments.paired .cache-paws .cache-paws/scores.json > .cache-paws/paired.json
python -m experiments.retrieval .cache-paws > .cache-paws/ranks.json
python -m experiments.pruning .cache-paws > .cache-paws/pruning.json
cmp experiments/ranks.json .cache-paws/ranks.json
python -m experiments.figure > .cache-paws/paired.svg
cmp experiments/paired.svg .cache-paws/paired.svg
```

The figure reads the checked-in aggregates. The prefix-only run used [the earlier implementation](https://github.com/CHALAI/splitlens/tree/5ff0338) and the same retrieval command. The timing script tests both algorithms in a single checkout. The ordinary `python -m unittest discover` suite exercises miniature cases offline without any of the research packages.
