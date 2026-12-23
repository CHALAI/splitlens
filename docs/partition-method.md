# How SplitLens builds a protected holdout

The [partition command](partition.md) has three priorities, in order.

1. Keep every connected set of matching records together.
2. Choose a nonempty evaluation set as close as possible to the requested **row count**, leaving at least one row for training.
3. If a label field is available, try to represent classes on both sides and reduce the difference between their distributions.

The first two properties hold for every successful partition. Class balance is a heuristic. A run can satisfy every protection rule and still be unsuitable for a particular research question.

## Which records must stay together?

The [planner](../splitlens/partition.py) treats each logical row as a vertex. The first data record has number 1. CSV headers and blank lines outside records do not count. A quoted CSV field can span lines.

| Rule | When two rows belong together |
| --- | --- |
| Exact | Equal, nonempty texts after Unicode NFKC normalization, case folding and whitespace collapse |
| ID or group | The same nonempty key in the selected field after trimming, with case preserved |
| Near | Distinct normalized texts both pass the minimum length and meet the inclusive character trigram Dice threshold |

An integer key becomes its decimal string. An empty value creates no edge under that rule. A selected class label must be a nonempty trimmed string or integer and never creates an edge. Labels receive codes such as `L1` in order of first occurrence. The class table includes the number of separate components supporting each class.

For each exact, ID or group key appearing *m* times, we connect the first occurrence to all later ones. These *m* − 1 edges connect the same rows as testing every pair. For near matches we index one representative of each distinct normalized text. Every above-threshold pair links the two representatives. This suffices because exact copies already form a connected group. The [index and pruning bound](method.md#near-matching) preserve all qualifying pairs. There is no candidate depth limit during partitioning.

**Why use all pairs?** Consider a chain with similarities of 0.90, 0.80 and 0.90 between consecutive records. If each row contributes only its best match, the middle edge can disappear. At a cutoff of 0.80, moving either half to evaluation would then expose a valid cross-split match. The [all-pairs tests](../tests/test_partition_oracle.py) include this example.

Each edge joins two sets of rows. The resulting connected components are the smallest indivisible units under these rules. By construction, splitting a component would cut at least one enabled edge. Conversely, a cross-split match would give an edge joining the sides, contradicting the component assignments. A connected input has no nonempty protected train/evaluation split and raises `NoSplitError`. Inputs with fewer than two rows fail validation.

### Reading the witnesses

- `component` is the first logical row of a component. `rows` lists all its members.
- `links` within a component contains only edges that actually merged separate sets. For *m* members these *m* − 1 links form a spanning tree. Follow the path between two members to see why they travel together. The endpoints of a path need not themselves match.
- A near witness records `shared_trigrams`, `size_sum` and a score rounded to six decimal places. The original score is twice the shared count divided by the sum of set sizes. Threshold decisions use integer arithmetic before rounding.
- `summary.links` counts all first-to-copy links by key type and every unordered near pair of distinct normalized texts, including redundant connections. A row can contribute to multiple counts. `linked_rows` counts rows in multirow components once each.
- `near_comparisons` and `pruned_by_signature` describe directed index work. The self-join queries the index once per distinct eligible text, so both directions can contribute to these diagnostics.

## How close can the evaluation size get?

Let *N* be the row count. Multiply it by the requested evaluation fraction, round to the nearest integer with half ties upward and clamp to 1 through *N* − 1. This is `target_eval`. For component sizes 2, 4 and 4, the nonempty proper subsets can total 2, 4, 6 or 8 rows. A target of 5 produces 4 rows because an equal distance favors the smaller holdout. The report warns when the target is unreachable.

We solve the row-count problem exactly using an integer bitset. Bit *i* means that *i* rows can be selected. Begin with only bit 0 set. Adding the choice of a bundle of *b* rows changes the reachable set by

```text
reachable = reachable OR (reachable << b)
```

Components of equal size share a pool. Split each pool count into powers of two and a final remainder. For example, a pool of ten components becomes bundles of 1, 2, 4 and 3 components. Each successive bundle contains at most one more component than the sum of previous bundles. Thus every count from zero through ten is represented. This compression affects attainable totals only. The planner can still choose individual components from the pool.

Before adding each size, save the totals possible using strictly smaller sizes. After excluding 0 and *N*, take the reachable total nearest the target. Process pools from largest to smallest and accept a count only if the remaining required rows are reachable with smaller sizes. This invariant guarantees that the chosen total is realized.

The saved bitsets cost up to order *N* × *D* bits for *D* distinct component sizes. The smallest possible sum for *D* different sizes is *D*(*D* + 1)/2. The text index, membership lists and witnesses also consume memory. Very repetitive data or permissive thresholds can still require quadratic numbers of candidate checks. Profile a representative subset before scaling up.

## Seeds and class balance

To reproduce a run, keep the input order, checks, field mapping, tool and Unicode versions, requested fraction and integer seed (0 through 4,294,967,295). The same seed does not imply the same holdout if the threshold changes the graph.

Each component gets a priority from the first 64 bits of SHA-256 of the ASCII string `seed/trial/index`, with a zero-based trial number and component position in input order. Within each size pool, sort by increasing priority. Propose as many components as have normalized priorities below the fraction of remaining rows needed for evaluation. Adjust to the closest count that allows completion, preferring the smaller count on ties.

Without labels the first components in this order fill the pool quota. With labels, we try up to eight priority orders, stopping early at perfect coverage and zero distribution shift. For a fixed quota we retain the mixed-class components in the initial selection. For the remaining slots we sort the marginal costs of adding each successive pure component of a class. Already selected rows in larger pools and the current mixed components contribute to each cost.

The primary cost is the change in the number of classes missing from either side. The secondary cost is the change in the sum of absolute deviations below. Priority resolves ties. With a fixed evaluation size *E*, class total *nᵢ* and evaluation count *eᵢ*, the reported total variation is

```text
TV = Σᵢ |N eᵢ − E nᵢ| / (2 E (N − E))
```

This equals half the sum of the absolute differences between train and evaluation class proportions. It ranges from 0 for identical proportions to 1 for disjoint classes. With no label field, `label_tv` is null. A value of 0.10 or more prompts inspection. That threshold is an advisory convention.

Both marginal costs are nondecreasing for successive pure components of the same size and class. Ordering these increments therefore solves the equal-size, pure-class case exactly. For unequal sizes or mixed classes, later choices can interact with earlier ones. Among completed proposals we keep the fewest missing classes, then lowest TV, then earliest trial. [Small-instance tests](../tests/test_partition.py) check the row optimum and the special pure-class case against exhaustive enumeration.

A class supported by just one component cannot occur on both sides. A missing class supported by multiple components may reflect other constraints or the heuristic. Consider collecting more independent data and limiting any class-specific conclusions.

## Reuse the graph across seeds

From a source checkout or an installed wheel, build the overlap graph once and rerun the allocation. This example uses the [dispatch fixture](../examples/partition/dispatch.csv) from a source checkout.

```python
from pathlib import Path
from splitlens.partition import PartitionOptions, prepare

options = PartitionOptions(identifier="id", group="account", label="label", eval_fraction=0.25)
graph = prepare(Path("examples/partition/dispatch.csv"), options)
for seed in (0, 1, 73129):
    report = graph.partition(seed=seed)
    held = [a["row"] for a in report["assignments"] if a["split"] == "eval"]
    print(seed, held, report["summary"]["label_tv"])
```

For a single plan use `partition(path, options)` from the same module. The Python API returns a dictionary and leaves input files untouched. The CLI additionally materializes the splits, re-audits them and provides byte-level verification. The core `input_id` hashes all parsed records in order as compact JSON lines with sorted keys and ASCII escapes. Parsed numeric values, quoting and whitespace can conceal differences in source bytes. Use the CLI source hash to pin the actual file. Treat row IDs, class codes and fingerprints as potentially identifying.

Different seeds produce a sensitivity analysis. These proposals can repeat or share many records, and components need not have equal inclusion probabilities. Predeclare the seeds and evaluation procedure. Avoid picking a seed based on downstream model performance. Check class, group and temporal coverage separately. The graph only guards the selected overlap definitions, which can both miss semantic relationships and merge unrelated templated records.
