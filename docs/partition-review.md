# Inspect a proposed split

A split can pass every enabled overlap check and still miss an entire class. Open `report.html` from the [dispatch example](partition.md#try-the-dispatch-example). The report works offline with JavaScript enabled and never edits the exported files.

![The dispatch split passes re-audit while class L2 is absent from evaluation](partition.png)

## Decide what the split can measure

1. **Check the evaluation size.** The example reached the requested 25% with six of 24 rows. The target also shows a whole-row count. A single component can be too large to reach that count.
2. **Read the re-audit result.** SplitLens reopened both exported splits and checked evaluation rows against the training index. A pass means zero hits under the selected rules. Look for skipped checks, disabled rules and missing keys. Use [verify](partition.md#verify-a-saved-run) to check the files again after copying them.
3. **Inspect label balance.** Each percentage uses the size of that split. The gap is the evaluation percentage minus the training percentage, measured in percentage points. Total variation is half the sum of absolute gaps, before rounding. Missing classes appear first, then the largest absolute gaps. Without a label field, the panel instead shows input link counts.
4. **Select L2.** All three rows with that label belong to component 1, an eight-row unit. That component cannot fit into the six-row evaluation split. The evaluation cannot measure performance on this class. Changing the seed will never separate its members.

Label codes follow the order in which classes first appeared in the source. Keep the assignment file with the original rows to interpret them. The HTML stores membership and label codes without source text, raw keys or class names. Row numbers and rare classes can still identify records.

## Find the evidence behind an assignment

- **Source row #** starts at 1, ignoring the CSV header and blank lines. Search for `3` to find the component containing the third input record. Filters apply to whole components. Choosing L2 retains the other classes connected to L2.
- **Trace path** shows the saved links between two rows in the same component. Try 2 to 5. The ID connects 2 to 3, near text connects 3 to 4, and the group connects 4 to 5. Near scores show trigram Dice on normalized full text. Threshold comparisons use the unrounded score.
- **Longest path** finds the most links between any two rows in the saved tree. Source search starts a path at the selected row instead. On narrow screens, choose **Next** below the path. Each page repeats the preceding endpoint so no link falls between pages.
- **All source rows** lists every member and the links that tied previously separate groups together. A component with N rows needs only N − 1 such links. Additional matching pairs may exist. The link filter checks the saved tree, so a redundant match can be absent from this view. See the [partition method](partition-method.md) for details.

The explorer orders components by decreasing size, then by their first row. On a phone, scroll the list sideways to choose another component on the same page. Reset filters to return to the largest component.
