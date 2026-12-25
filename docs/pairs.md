# Trace two routes to evaluation

[Open the pair comparison](https://chalai.github.io/splitlens/#pair) or choose **Test a pair** above the review queue. The preview uses the [synthetic delivery tickets](../examples/impact/delivery.csv). Every row stays in the file.

![The two arrival messages each leave 15 training rows linked. Ignoring both leaves 12.](pairs.png)

## Follow a row that contains neither message

Select **#13 · Pine** under **Affected training rows**. The ticket says the driver left before the customer could sign. Its account connects it to two other requests.

| What you ignore | One route from training row 13 | Training rows linked |
| --- | --- | ---: |
| Neither text | Same account as row 11, then the same text as evaluation row 25 | 15 |
| #11 only | Same account as row 12, then the same text as evaluation row 26 | 15 |
| #12 only | Same account as row 11, then the same text as evaluation row 25 | 15 |
| Both texts | No route remains | 12 |

Choose **Inspect path** to read the records along a route. **Inspect all** shows the three training rows that would disconnect. The evaluation set keeps all six tickets. Four of those six would still have a path to training.

## Test your own pair

Choose **Pair this text** on a queue entry, then select a second message. **Matches** shows every occurrence, including rows in the gap. A message ID is its first logical source row, starting at 1. Ignoring a message suppresses every link made by its normalized text. Group links always stay active.

The four counts vary only the two selected messages. For example, if you already ignored the status template (#1), the two arrival messages take the count from 9 to 6. The suggestions still use the original split.

- Two messages can provide alternate routes, as in the example. Both must be ignored to disconnect a row.
- Two messages can lie along the same route. If ignoring either one disconnects a row, adding the individual scores counts that row twice.
- A third route may survive. When neither text breaks the connection and a training row belongs to a linked group using either message, **Inspect surviving path** shows one such route.

## Keep a decision log

Check whether each message is a reusable template for your task. If both should be ignored, supply a separate reason for each and choose **Ignore both**. The app applies the decisions together. To keep a message or return it to undecided, use its individual queue entry.

Choose **Export review** before closing the tab. The JSON contains your reasons, field names and a data fingerprint. Keep it private. Open the same input and settings before using **Import review**, or [replay the decisions in Python](impact.md#find-and-inspect-pairs).

## Know what the suggestions cover

The browser tests all pairs among the first 20 texts with zero individual impact in the original queue. That covers at most 190 pairs. **How were pairs found?** reports the scope. A positive result means that ignoring both messages disconnects at least one training row. A missing suggestion can reflect the search limit, or a connection that takes three or more messages to break.

Manual comparisons accept any two shared texts. The [command line](impact.md#find-and-inspect-pairs) can search up to 64 zero-impact messages and report the exact rows affected. A connection is a reason to inspect the examples. It cannot establish whether the match changes a model score.
