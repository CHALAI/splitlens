# How much overlap survives a time split?

[Follow-up study — Which headline should a reviewer check first?](review_budget.md)

In a weekly news evaluation, **6.5%** of later headlines directly matched training by story ID or normalized title. Following chains of those same two kinds of links raised the count to **56.0%**. Before excluding half your data, check which definition of overlap fits the prediction task.

![Same story 1.7 percent, same story or headline 6.5 percent, any connected path 56.0 percent](exposure.svg)

Consider a train article on story A and a later article on story B. If two publishers reused a title across A and B, a graph can tie the articles together even if they share no words themselves. The [bridge diagnostic](../../docs/bridges.md) tests the influence of these cross-story titles. The [temporal review](../../docs/temporal-review.md) traces individual paths and shows which training classes shrink after exclusions.

## Data and design

We reanalyzed [F. Gasparetti, News Aggregator, UCI Machine Learning Repository](https://doi.org/10.24432/C5F61C), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The repository here contains new aggregate counts. The [UCI description](https://archive.ics.uci.edu/dataset/359/news+aggregator) gives approximate publication times and lists August 10 as the end date. The downloaded file has timestamps through August 28. We use those timestamps as milliseconds since the Unix epoch. Following [Mu, Bontcheva and Aletras](https://arxiv.org/abs/2302.03147), we consider the ordering of examples during evaluation. We study connections in this dataset, without training a classifier.

- We used 412,476 of 422,937 rows from `newsCorpora.csv`. Monday-to-Monday intervals run from March 10 up to August 25, 2014 UTC. Three of the 24 calendar weeks are empty. We excluded 10,461 records in the partial final week. Weeks with rows may still have missing days.
- Within each week, sort by timestamp. Take the timestamp at zero-based index `floor(0.8 × n)` as the cutoff. All ties go to evaluation. Each row appears in only one week. Training and links reset each Monday. This can miss longer paths across weeks. A cutoff chosen from that week's volume is a retrospective benchmark.
- We link equal nonempty STORY values and equal nonempty titles after NFKC normalization, case folding and whitespace collapse. Punctuation stays. No fuzzy matching. A direct hit touches training in one step. A connected row can also reach training through other rows, including rows in the time gap. A separate fixed-point search checks the set of linked training rows.
- Rates pool counts across weeks, weighting each evaluation row equally. The weeks are related and have unequal coverage. These are descriptive results. No independence assumption or population interval is implied.

## How far should a link travel?

Among 82,504 evaluation rows, 4,080 shared a title with training and 1,399 shared a story. The union contained 5,390, including 89 that matched both. A further 40,845 were connected only indirectly. The weekly connected share ranged from 23.9% to 76.2%. Of the 46,235 linked evaluation rows, **25,253** were in components spanning more than one news category. No individual story in these weekly splits spanned categories. This is a reason to inspect the links before applying a purge.

In this sensitivity check we keep all story links and vary the maximum number of distinct stories that can share a title before it stops joining groups. A title repeated in three stories contributes no cross-story edges at a limit of two. Each row of the table uses the same 329,972 earlier and 82,504 later records.

| Titles allowed to join stories | Title bridges¹ | Later rows connected | Earlier rows at risk | Largest component |
| --- | ---: | ---: | ---: | ---: |
| None | 0 | 1,399 | 1,472 | 450 |
| Up to 2 stories | 11,748 | 41,964 | 114,500 | 4,248 |
| Up to 3 | 12,709 | 43,793 | 130,805 | 7,301 |
| Up to 5 | 12,851 | 44,616 | 139,456 | 8,420 |
| Up to 10 | 12,870 | 45,156 | 143,517 | 8,733 |
| All | 12,879 | 46,235 | 154,001 | 12,568 |

¹ Distinct normalized titles shared across groups, counted once per week. The last column is a maximum. Other columns sum over weeks. The four numeric columns match the order of each `sensitivity` array in [results.json](results.json).

Even the most restrictive title rule retained 41,964 connected evaluation records. Common headlines spanning many stories explain only part of the gap. The component rule could remove **154,001 earlier rows**. That intervention uses knowledge of the future and can change what a model learns.

## Does waiting a day help?

A 24-hour buffer leaves one week without training rows. Compare the same 82,427 future rows across the remaining 20 weeks.

| Gap before cutoff | Eligible training | Set aside | Direct | Connected |
| --- | ---: | ---: | ---: | ---: |
| None | 329,665 | 0 | 5,348 | 46,193 |
| 24 hours | 223,599 | 106,066 | 1,331 | 36,452 |

The gap removes all direct story hits here. Paths through held-aside articles can still connect records. For an alternative calendar boundary, a Saturday 00:00 UTC cutoff left **12 weeks** with both sides populated. There were 2,845 direct and 35,175 connected rows among 66,797 evaluation records. That changes the sample, so it cannot isolate a weekend effect.

For repeat coverage of ongoing events, report the chronological baseline. If the intended task requires previously unseen stories, specify what counts as the same story, inspect cross-category paths, and compare training size and label coverage against the same future examples. Neither a repeated headline nor a connection establishes that a model saw the answer.

## Reproduce

From a source checkout with Python 3.11 and Unicode 14.0.0, use the standard library and curl. The script verifies the ZIP digest before parsing. Keep the input and temporary directory on a private volume. It writes weekly inputs briefly while running.

```sh
python3 -m unittest experiments.news.test_study
data=$(mktemp -d)
curl -fL 'https://archive.ics.uci.edu/static/public/359/news+aggregator.zip' -o "$data/news.zip"
TMPDIR="$data" python3 -m experiments.news.study "$data/news.zip" > "$data/results.json"
cmp experiments/news/results.json "$data/results.json"
python3 -m experiments.news.figure > "$data/exposure.svg"
cmp experiments/news/exposure.svg "$data/exposure.svg"
```

The [script](study.py) emits summary totals to standard error. The weekly JSON preserves empty weeks and infeasible boundaries. To compare buffer effects, include only weeks where `buffer.status` is `ok` in **both** totals.
