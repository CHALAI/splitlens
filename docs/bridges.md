# Which exact texts connect groups?

A repeated headline, reply template or error message can join many groups. If even one of those groups reaches the future, the whole chain can put earlier rows at risk. Use this diagnostic to see how much the result depends on texts shared across groups.

**Every comparison keeps the same records, dates and group links.** The command writes reports only. A lower count can mean that a rule hid genuine overlap. Inspect the source records before drawing conclusions.

## Try the dispatch example

```sh
python3 -m splitlens.bridges \
  --input examples/temporal/dispatch.csv --time date --group account --text text \
  --cutoff 2025-06-16 --gap-days 2 --json bridges.json --html bridges.html
```

Open `bridges.html` offline. All six comparisons use 20 eligible training rows, 3 gap rows and 9 evaluation rows. The [dispatch data](../examples/temporal/dispatch.csv) has two texts shared across accounts. Each spans two accounts, so every limit of two or more gives the same result.

| Exact texts allowed to link groups | Training rows at risk | Exposed evaluation rows | Largest component |
| --- | ---: | ---: | ---: |
| None | 1 of 20 | 1 of 9 | 2 rows |
| Up to 2, 3, 5 or 10 groups | 2 of 20 | 3 of 9 | 3 rows |
| All | 2 of 20 | 3 of 9 | 3 rows |

Rows 6 and 25 match after case folding. The second pair, rows 27 and 28, both occur in evaluation. Row 27 shares an account with training row 9. That makes row 28 indirectly connected to training, even though no eligible earlier row contains its text.

## What each comparison measures

- Training ends strictly before the cutoff minus `--gap-days` whole days (default 0). Evaluation includes every row at or after the cutoff. Gap rows can connect groups and count toward component size. They enter neither exposure denominator.
- Each distinct nonempty group forms one node. Group values are trimmed and case sensitive. Each missing or blank group creates its own singleton, so two missing groups cannot match by group alone.
- Texts undergo Unicode NFKC normalization, case folding and whitespace collapse. Punctuation stays. Empty texts create no text links.
- A **bridge text** occurs in two or more original group nodes anywhere in the input. Count distinct nodes once per text, including nodes represented only in the gap. Repeating a text many times within one group counts as one group. This count stays fixed even as links join groups.
- With a limit of three, for example, a text spanning four groups contributes zero links. A text spanning three links all three groups. Other texts can still connect the same groups. The comparison counts all paths through the resulting graph.
- A component spanning both windows contributes every eligible earlier member to `at_risk_train` and every evaluation member to `exposed_eval`. Each row counts once. These measures can only grow or stay unchanged as links are added. The number of crossing components can fall when two chains join.

The final rule matches [temporal](temporal.md) with `--exact-only --group account` on the same example and dates. The diagnostic does not use ID or near matches. To investigate a group or exact match in the [temporal viewer](temporal-review.md), rerun the temporal command with these same checks.

## Reports and Python API

Use UTF-8 CSV or JSONL and the [temporal timestamp formats](temporal.md#set-the-boundary). Supply at least one of `--json` and `--html`. Choose fresh filenames in existing directories. The command exits with 0 on success and 2 for invalid input, an empty training or evaluation window, or file errors.

`splitlens/bridges-v1` contains the fixed window sizes in `summary`. Each item of `policies` records its limit, enabled bridge text count, component counts, maximum size in rows and both exposure counts and fractions. The order is `group_only`, `le2`, `le3`, `le5`, `le10`, `all`. A `max_groups` value of 1 prevents all cross-group text links and null allows all of them.

`top_bridges` lists up to ten texts by descending group count, breaking ties by earliest appearance. Each entry gives the full group count and the first source row for up to eight distinct groups. Row numbers start at one and skip blank lines and the CSV header. A highly shared text may have no effect on exposure if other paths already connect those groups. Reports omit text, group values and paths. Row references, counts, timestamps for the boundaries and the input digest can still identify data.

```python
from pathlib import Path
from splitlens.bridges import bridges, bridge_sweep

path = Path("examples/temporal/dispatch.csv")
fields = dict(time="date", group="account", gap_days=2)
report = bridges(path, cutoff="2025-06-16", **fields)
print(report["policies"][-1]["exposed_eval"])  # 3

reports = bridge_sweep(path, cutoffs=["2025-06-15", "2025-06-16"], **fields)
assert reports[-1] == report
```

The sweep reads the input once. A union-find structure joins each text's groups to one representative as limits rise. Sorted component timestamps support multiple cutoffs without building a graph for each date. Results follow the supplied cutoff order. Every cutoff must leave both windows nonempty.
