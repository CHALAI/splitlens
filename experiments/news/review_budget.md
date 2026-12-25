# Which headline should a reviewer check first?

In the week starting March 17, a headline connecting **three** stories was the only path to the future for **1,111** training articles. Reviewing the headline connecting the most stories first would have picked one linking **six** stories, with an impact of **38**. Even the best single headline among the ten widest links had an impact of only 325.

We reran the [weekly News Aggregator audit](README.md) with two ways to spend a limited review budget. We kept all records, all story IDs and exactly the same train and evaluation windows. For each candidate we asked how many earlier records would lose **every** path to evaluation if that shared title stopped connecting distinct stories.

| Titles set aside per week | Rank by number of stories | Rank by individual impact |
| --- | ---: | ---: |
| First title | 12,343 | 18,086 |
| First ten together | 24,870 | 44,400 |

The table sums affected training records across weeks. The [21 nonempty weeks](review_budget.json) cover 412,476 articles. One week has no candidates. Across the other 20 weeks, 378 of 12,879 cross-story titles had nonzero individual impact. Titles count once per week. In 11 weeks, none of the ten widest links matched the highest individual impact.

## Why ten decisions can interact

When removing two links in series, either may disconnect the same records on its own. When removing parallel links, neither may matter until both are removed. We rank once on the original graph and **recompute the joint effect** for each shortlist. We break ties by number of stories, then first appearance in time order. The two strategies share this tie rule.

The impact list had higher joint impact in 19 weeks. **June 30 is the counterexample**. The widest ten disconnected 5,012 earlier articles and the impact list disconnected 5,005. Both first choices had the same impact of 3,855. Ranking by individual effect cannot guarantee the best set.

## Reproduce the comparison

From the source root, use Python 3.11 and the [original ZIP](https://archive.ics.uci.edu/static/public/359/news+aggregator.zip). The loader verifies its digest. The script checks the original weekly baselines, the candidate counts and the two first-choice effects before printing the results.

```sh
python3 -m experiments.news.review_budget news.zip > replay.json
cmp replay.json experiments/news/review_budget.json
```

In each row, `first` and `best` measure a single omission under the two rankings. `largest_in_ten` is the strongest single omission among the ten widest links. The two `_joint` fields measure the full shortlist. Counts use the same Monday boundaries, normalization, story IDs and time ordering as the original study.

These are sensitivity measurements on the development corpus. Optimizing for impact favors high impact by design. A large effect can uncover a genuinely shared story. It does not establish a mistaken connection, improved accuracy or permission to keep any row. A usefulness study would randomize the order of blinded candidates, sample outside both lists and count confirmed mistakes per hour.

Derived aggregate counts from F. Gasparetti, [News Aggregator](https://doi.org/10.24432/C5F61C), UCI Machine Learning Repository, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). No article text is included.
