# Matching method and report contract

## Units and denominator

SplitLens compares training records with evaluation records. It does not search for duplicates confined to one split. Each summary count is the number of **evaluation rows** with at least one matching training row. The overall count is the union across enabled checks. Every displayed rate divides by the total number of evaluation rows, including those with empty or short text. Blank inputs have coverage counters so a low rate can be interpreted in context.

A report keeps the first 250 flagged evaluation records by default. Change `--limit` or set it to zero for all. This limit affects evidence retention and HTML filtering only. Every evaluation row still contributes to aggregate counts and exit gates.

## Normalization and equality

[Record parsing](../splitlens/records.py) validates each selected field. [The audit](../splitlens/audit.py) applies the following operations in order to text.

1. Normalize Unicode using NFKC. For example, full-width Latin letters become ordinary Latin letters.
2. Apply Unicode case folding. For example, “Straße” and “STRASSE” both become “strasse”.
3. Split on whitespace and rejoin with a single ASCII space. This trims leading and trailing whitespace.

Text equality requires a nonempty normalized string. Punctuation and accents generally remain, even though compatibility normalization may change individual characters. IDs and groups use stripped strings, without case folding or compatibility normalization. Integers from JSON become decimal strings. Blank keys are skipped. The JSON report records the interpreter's Unicode database version since normalized results can change across Python versions.

For exact text, ID and group checks, dictionaries map each distinct nonempty value to a first training record number and multiplicity. An evaluation row can match different training rows under different checks.

## Near matching

The [near index](../splitlens/near.py) compares **distinct normalized strings** with at least `--min-chars` code points each. Equal strings belong to the exact check. An exact hit does not prevent comparison with other strings.

Define A and B as sets of consecutive three-code-point substrings, including spaces and punctuation. Repetition does not increase a trigram's weight. The Sørensen–Dice score is

```text
D(A, B) = 2 × |A ∩ B| / (|A| + |B|)
```

For example, `abcdef` has {abc, bcd, cde, def}. Changing the final character to form `abcdex` replaces only the last trigram. The sets share three of four elements each and score 0.75. This example uses `--min-chars 3` since both strings are shorter than the default cutoff.

The CLI parses thresholds as rational numbers. For cutoff p/q, the comparison is inclusive and uses integer arithmetic.

```text
2q × |A ∩ B| ≥ p × (|A| + |B|)
```

The displayed score is rounded after the decision. Different strings can have identical sets, such as two sufficiently long runs of the same letter. Use `--exact-only` to disable near matching. A threshold of 1 still allows different texts with identical trigram sets.

### Why prefix filtering preserves threshold matches

Let a and b be the set sizes, k the intersection size and r = p / (2q − p). A qualifying pair satisfies the inequality above. Since k ≤ b, replacing b on the right with k gives (2q − p)k ≥ pa. Symmetry gives the same bound for b. Consequently,

```text
k ≥ ceil(ra)                     k ≥ ceil(rb)
ceil(ra) ≤ b ≤ floor(a/r)
```

Order all trigrams by increasing document frequency across distinct eligible training texts, breaking ties lexicographically. Unknown evaluation trigrams sort last. Every set of size n has a prefix of length n − ceil(rn) + 1 in this order. At most ceil(rn) − 1 elements lie outside the prefix. For a qualifying pair, its first shared trigram must occur within both prefixes, since each side contains at least ceil(rn) shared elements.

The index stores postings for training prefixes. Each posting list is ordered by set size, allowing binary search for the admissible size interval. Evaluation prefixes retrieve candidate documents. Unknown trigrams count toward set size but cannot produce postings. Each retrieved training text is scored once per evaluation row, using the complete intersection. There is no sampling or cap on candidate retrieval.

This argument covers the selected **set similarity** and length policy. It provides no guarantee about detecting semantic duplicates. The [test suite](../tests/test_audit.py) compares retrieval against exhaustive scoring across several thresholds, repeated trigrams, non-Latin characters and unseen evaluation trigrams.

### Resource use and failure modes

- The training side remains in memory. Memory grows with unique normalized strings and keys, stored distinct trigram memberships and prefix postings. The report retains up to the configured number of detailed findings. With `--include-examples`, representative training excerpts also consume memory.
- Training construction counts frequencies, ranks vocabulary, orders each document's grams and sorts postings. A query orders its known trigrams, visits suitable postings and computes intersections for distinct candidates. One evaluation row can temporarily require a candidate set as large as the number of distinct training texts.
- Common templates or low cutoffs can still approach the full Cartesian product. `near_comparisons` counts scored distinct-training-text/evaluation-row pairs. It excludes exact equalities, posting visits and index construction.
- When memory is constrained, run exact and key checks first. Profile a representative subset before raising the scale of the near pass. A smaller detail limit does not shrink the index. If partitioning the training side, combine results by the original evaluation row number and union the checks. Summing flagged totals across partitions double-counts rows.
- Long documents can dilute local overlap. Short strings are sensitive to minor edits. Character trigrams can miss paraphrases and translations, while templated text and repeated runs can score highly. The tool does not inspect labels, temporal order, inferred personal identity or leakage through preprocessing and model features.

## JSON schema version 1

The top level contains `schema_version`, `splitlens_version`, `settings`, `train`, `eval`, `summary` and `findings`. No timestamps or random identifiers are added.

| Section | Meaning |
| --- | --- |
| `settings` | Enabled check names in processing order, decimal `threshold`, `min_chars`, `include_examples`, `limit` and `unicode_version`. The threshold and minimum length are configuration values even in exact-only mode. |
| `train` and `eval` | Logical `rows`, `empty_text`, nonempty `short_text` below the near cutoff, `empty_id` and `empty_group`. Disabled key checks leave their counters at zero. |
| `summary.flagged` | Number of distinct evaluation rows flagged. |
| `summary.by_check` | Full evaluation-row count for each enabled check. |
| `summary.omitted` | Flagged rows absent from details due to `--limit`. |
| `summary.distinct_train_texts` | Unique normalized nonempty training texts, including short ones. |
| `summary.near_comparisons` | Number of fully scored candidate pairs. |
| `findings` | Array in evaluation order. Each object contains a one-based `eval_row` and a `matches` mapping keyed by triggered check. |

Example from the bundled fixture, without excerpts.

```json
{
  "eval_row": 3,
  "matches": {
    "near": {
      "train_row": 4,
      "count": 1,
      "score": 0.912281,
      "shared_trigrams": 52,
      "size_sum": 114
    }
  }
}
```

Each match reports `count` across all qualifying training records, including duplicate records. The representative `train_row` is the earliest match for exact text, ID and group checks. Near matches use the highest unrounded Dice score, with the earliest training row breaking ties. The evidence contains the representative score rounded to six decimal places and the exact numerator inputs. Recover the unrounded score as twice `shared_trigrams` divided by `size_sum`.

When enabled, an `excerpt` appears on the evaluation finding and each representative match. It preserves the original case, compacts whitespace, and truncates to 160 code points including a trailing ellipsis when needed. Row numbers can still reveal information to people who have access to the source files.
