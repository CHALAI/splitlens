"""Rank shared texts by the training rows that lose every path to evaluation."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import unicodedata

from . import __version__
from .bridges import _Index, _read_index
from .partition import NoSplitError
from .records import _field, _object, _reject_constant
from .temporal import TemporalOptions, _stamp


class _Windows(_Index):
    """Weight each group by its eligible training and evaluation counts."""

    def __init__(self, options, evidence=False):
        super().__init__(options.time)
        self.start, self.end = options.boundaries()
        self.train, self.held = [0], [0]  # reserve node 0 for a virtual source
        self.training_rows = []
        self.label = options.label
        self.labels = {}
        self.evidence = evidence
        self.first_eval = {}
        self.evaluation_rows = set()
        self.witnesses = {}

    def observe(self, number, node, instant, row):
        if node == len(self.train):
            self.train.append(0)
            self.held.append(0)
        label = None
        if self.label:
            key = _field(row, self.label, "label")
            if key not in self.labels:
                self.labels[key] = dict(label=f"L{len(self.labels) + 1}", train_before=0,
                                        eval=0, unlinked_before=0, unlinked_after=0)
            label = self.labels[key]
        if instant < self.start:
            self.train[node] += 1
            self.training_rows.append((number, node, label))
            if label:
                label["train_before"] += 1
        elif instant >= self.end:
            self.held[node] += 1
            if self.evidence:
                self.first_eval.setdefault(node, number)
                self.evaluation_rows.add(number)
            if label:
                label["eval"] += 1

    def graph(self):
        if not any(self.held):
            raise NoSplitError("No evaluation rows on or after the cutoff.")
        if not self.training_rows:
            raise NoSplitError("No training rows before the cutoff and gap.")
        # One edge per distinct text/group incidence, even for redundant paths.
        graph = [[] for _ in self.train]
        for node, count in enumerate(self.held):
            if count:
                graph[0].append(node)
                graph[node].append(0)
        bridges = []
        for witnesses in self.bridges.values():
            number = len(graph)
            if self.evidence:
                # Direct pair previews can traverse groups beyond the eight
                # shown in the ranking. Retain their row numbers, not the text.
                self.witnesses[number] = witnesses
            graph.append(list(witnesses))
            for group in witnesses:
                graph[group].append(number)
            rows = list(witnesses.values())[:8]
            bridges.append(dict(id=rows[0], rows=rows, groups=len(witnesses)))
        self.bridges.clear()
        return graph, bridges


def _marginals(graph, train, blocked=None):
    """Weighted articulation points in the component of the virtual future."""
    # If a DFS child cannot reach a strict ancestor of its parent via a back
    # edge, removing the parent detaches the child's complete subtree. Summing
    # these disjoint subtrees gives each text's loss in one iterative traversal.
    discovered = [0] * len(graph)
    low = [0] * len(graph)
    loss = [0] * len(graph)
    weight = train + [0] * (len(graph) - len(train))
    discovered[0] = low[0] = clock = 1
    stack = [(0, iter(graph[0]))]
    while stack:
        node, neighbors = stack[-1]
        other = next(neighbors, None)
        if other is None:
            stack.pop()
            if stack:
                parent = stack[-1][0]
                weight[parent] += weight[node]
                low[parent] = min(low[parent], low[node])
                if low[node] >= discovered[parent]:
                    loss[parent] += weight[node]
        elif other == blocked:
            continue
        elif not discovered[other]:
            clock += 1
            discovered[other] = low[other] = clock
            stack.append((other, iter(graph[other])))
        elif len(stack) > 1 and other != stack[-2][0]:
            low[node] = min(low[node], discovered[other])
    return weight[0], discovered, loss


def _reachable(graph, sources, blocked):
    seen = bytearray(len(graph))
    pending = list(sources)
    for node in pending:
        seen[node] = 1
    while pending:
        for other in graph[pending.pop()]:
            if not seen[other] and other not in blocked:
                seen[other] = 1
                pending.append(other)
    return seen


def _exposed(index, graph, blocked):
    # Reverse the query to count exposed evaluation rows. Block the virtual
    # source so it cannot introduce links between unrelated evaluation groups.
    sources = (g for g, count in enumerate(index.train) if count)
    reached = _reachable(graph, sources, blocked | {0})
    return sum(n for g, n in enumerate(index.held) if reached[g])


def _scenario(index, graph, bridges, decisions):
    baseline, before, loss = _marginals(graph, index.train)
    ignored = set()
    for node, item in enumerate(bridges, len(index.train)):
        choice = decisions.get(item["id"])
        item.update(impact=loss[node], action=choice["action"] if choice else None)
        if item["action"] == "ignore":
            ignored.add(node)
    bridges.sort(key=lambda b: (-b["impact"], -b["groups"], b["id"]))
    after = _reachable(graph, [0], ignored) if ignored else before

    disconnected = []
    for row, group, label in index.training_rows:
        if before[group] and not after[group]:
            disconnected.append(row)
        if label:
            label["unlinked_before"] += not before[group]
            label["unlinked_after"] += not after[group]
    train, evaluation = len(index.training_rows), sum(index.held)
    exposed_eval = _exposed(index, graph, set())
    summary = dict(
        rows=index.rows, empty_text=index.empty_text, empty_group=index.empty_group,
        train_before=train, gap=index.rows - train - evaluation, eval=evaluation,
        bridge_texts=len(bridges), with_effect=sum(b["impact"] > 0 for b in bridges),
        at_risk_train=baseline, group_only_train=sum(index.train[g] for g in graph[0]),
        ignored=len(ignored), kept=len(decisions) - len(ignored),
        disconnected_train=len(disconnected), remaining_train=baseline - len(disconnected),
        exposed_eval=exposed_eval,
        remaining_exposed_eval=_exposed(index, graph, ignored) if ignored else exposed_eval,
    )
    return summary, disconnected


def _find_pairs(index, graph, bridges, nodes, limit):
    """Search the original ranking for zero-impact pairs with a joint loss."""
    eligible = [b["id"] for b in bridges if not b["impact"]]
    chosen = eligible[:limit]
    matches = []
    # Removing the first text costs zero. Every other candidate's marginal
    # in that reduced graph is therefore the exact loss for the pair.
    for offset, first in enumerate(chosen[:-1], 1):
        _, _, loss = _marginals(graph, index.train, blocked=nodes[first])
        for second in chosen[offset:]:
            joint = loss[nodes[second]]
            if joint:
                matches.append(dict(ids=sorted((first, second)), joint=joint))
    matches.sort(key=lambda m: (-m["joint"], m["ids"]))
    return dict(eligible=len(eligible), checked_ids=chosen, limit=limit,
                pairs_checked=len(chosen) * (len(chosen) - 1) // 2,
                complete=len(chosen) == len(eligible), matches=matches)


def _paths(graph, blocked):
    """Point each reachable node one hop closer to a future group."""
    toward = [None] * len(graph)
    toward[0] = 0
    queue = [0]
    for node in queue:
        for other in graph[node]:
            if toward[other] is None and other not in blocked:
                toward[other] = node
                queue.append(other)
    return toward


def _witness(index, start, toward, ignored):
    """Expand a group/text path back into a checkable chain of source rows."""
    row, group = start
    rows, links = [row], []

    def same_group(other):
        if other != rows[-1]:
            rows.append(other)
            links.append(dict(check="group"))

    while toward[group]:
        text = toward[group]
        witnesses = index.witnesses[text]
        same_group(witnesses[group])
        group = toward[text]
        rows.append(witnesses[group])
        links.append(dict(check="exact", id=next(iter(witnesses.values()))))
    if rows[-1] not in index.evaluation_rows:
        same_group(index.first_eval[group])
    return dict(ignored=ignored, rows=rows, links=links)


def _preview(index, graph, nodes, pair, decisions):
    """Compare four states while holding all other review choices fixed."""
    if (not isinstance(pair, (list, tuple)) or len(pair) != 2
            or any(type(key) is not int or key not in nodes for key in pair)
            or pair[0] == pair[1]):
        raise ValueError("Choose two distinct bridge IDs from the ranking.")
    a, b = (nodes[key] for key in pair)
    others = sorted(key for key, d in decisions.items()
                    if d["action"] == "ignore" and key not in pair)
    fixed = {nodes[k] for k in others}
    both = _paths(graph, fixed)
    single = [_paths(graph, fixed | {a}), _paths(graph, fixed | {b})]
    neither = _paths(graph, fixed | {a, b})
    linked = 0
    individual = [0, 0]
    disconnected, joint_only, overlap = [], [], []
    single_examples = [None, None]
    joint_example = overlap_example = alternative = None
    touched = set(graph[a]) | set(graph[b])
    for row, group, _ in index.training_rows:
        if both[group] is None:
            continue
        linked += 1
        if neither[group] is not None:
            if not alternative and group in touched:
                alternative = row, group
            continue
        disconnected.append(row)
        lost = [path[group] is None for path in single]
        for i, missing in enumerate(lost):
            if missing:
                individual[i] += 1
            elif not single_examples[i]:
                single_examples[i] = row, group
        if not any(lost):
            joint_only.append(row)
            joint_example = joint_example or (row, group)
        elif all(lost):
            overlap.append(row)
            overlap_example = overlap_example or (row, group)

    # Prefer the same affected row for both alternate routes. Serial cuts
    # instead show one original route crossing both texts. A third route
    # may survive even when both texts are suppressed.
    witnesses = []
    for i, path in enumerate(single):
        example = joint_example or single_examples[i]
        if example:
            witnesses.append(_witness(index, example, path, [pair[i]]))
    if overlap_example:
        witnesses.append(_witness(index, overlap_example, both, []))
    if not witnesses and alternative:
        witnesses.append(_witness(index, alternative, neither, list(pair)))
    joint = len(disconnected)
    return dict(ids=list(pair), ignored_elsewhere=others, at_risk_train=linked,
                individual=individual, joint=joint, interaction=joint - sum(individual),
                remaining_train=linked - joint, disconnected_rows=disconnected,
                exposed_eval=_exposed(index, graph, fixed),
                remaining_exposed_eval=_exposed(index, graph, fixed | {a, b}),
                joint_only_rows=joint_only, overlap_rows=overlap, witnesses=witnesses)


def _choices(items, ids):
    if not isinstance(items, (tuple, list)):
        raise ValueError("Expected a list of impact choices.")
    result = {}
    for item in items:
        if not isinstance(item, dict) or set(item) != {"id", "action", "reason"}:
            raise ValueError("Each choice requires id, action and reason.")
        key, reason = item["id"], item["reason"]
        if type(key) is not int or key not in ids or key in result:
            raise ValueError("Unknown or repeated bridge ID. Use the first source row of each text.")
        if item["action"] not in ("ignore", "keep"):
            raise ValueError("Choose ignore or keep.")
        try:
            valid = isinstance(reason, str) and reason.strip() and len(reason.encode("utf-16-le")) <= 4000
        except UnicodeEncodeError:
            valid = False
        if not valid:
            raise ValueError("Supply a nonblank reason of up to 2,000 UTF-16 code units.")
        result[key] = item
    return result


def _load(path, expected, ids):
    if not path.is_file():
        raise ValueError("Expected a regular review file.")
    try:
        log = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_object,
                         parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise ValueError("Invalid review JSON or repeated field.") from None
    if not isinstance(log, dict) or set(log) != {*expected, "choices"}:
        raise ValueError("Expected a SplitLens impact review.")
    if (any(log[k] != v for k, v in expected.items())
            or type(log["settings"]["gap_days"]) is not int):
        raise ValueError("Impact review mismatch. Check format, input, order, fields and dates.")
    return _choices(log["choices"], ids)


def _write_new(outputs):
    paths = [path for path, _ in outputs]
    if len(set(p.resolve() for p in paths)) != len(paths):
        raise ValueError("Choose distinct paths for the report and review.")
    if any(p.is_symlink() or p.exists() or not p.parent.is_dir() for p in paths):
        raise ValueError("Choose new filenames in existing directories.")
    created = []
    try:
        for path, data in outputs:
            # Exclusive creation prevents a race from overwriting another file.
            with open(path, "x", encoding="utf-8", newline="\n",
                      opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
                created.append((path, os.fstat(stream.fileno())))
                json.dump(data, stream, indent=2)
                stream.write("\n")
    except BaseException:
        for path, stat in created:
            try:
                if os.path.samestat(path.lstat(), stat):
                    path.unlink()
            except OSError:
                pass
        raise


def impact(path: Path, *, time: str, group: str, cutoff: str, text: str = "text",
           gap_days: int = 0, label: str | None = None, choices=(), review: Path | None = None,
           save_review: Path | None = None, save_report: Path | None = None,
           pair: tuple[int, int] | None = None, find_pairs: int | None = None) -> dict:
    """Rank individual texts and recompute the combined effect of ignored IDs.

    Each choice is a dict with id (first source row), action (keep or ignore)
    and reason. Explicit choices replace saved choices for the same IDs.
    Preview two IDs with pair. Search the first 2–64 original zero-impact
    texts with find_pairs. Neither option changes the saved decisions.
    No files are written unless save_review or save_report is supplied.
    """
    if not group:
        raise ValueError("Choose a group field.")
    if find_pairs is not None and (type(find_pairs) is not int or not 2 <= find_pairs <= 64):
        raise ValueError("Choose a pair search limit from 2 to 64 texts.")
    path = Path(path)
    if not path.is_file() or path.suffix.lower() not in (".csv", ".jsonl"):
        raise ValueError("Expected a regular .csv or .jsonl input.")
    options = TemporalOptions(time=time, group=group, cutoff=cutoff, text=text, gap_days=gap_days,
                              label=label, exact_only=True)
    index = _Windows(options, evidence=pair is not None)
    input_id = _read_index(path, options, index)
    graph, bridges = index.graph()
    settings = dict(time=time, group=group, text=text, cutoff=_stamp(index.end), gap_days=gap_days)
    log = dict(format="splitlens/impact-review-v1", input_id=input_id, settings=settings)
    nodes = {item["id"]: n for n, item in enumerate(bridges, len(index.train))}
    decisions = _load(Path(review), log, nodes) if review is not None else {}
    decisions.update(_choices(choices, nodes))
    summary, disconnected = _scenario(index, graph, bridges, decisions)
    report = dict(format="splitlens/impact-v1", splitlens_version=__version__,
                  unicode_version=unicodedata.unidata_version, input_id=input_id,
                  settings=settings, label_field=label, summary=summary, bridges=bridges,
                  disconnected_rows=disconnected, labels=list(index.labels.values()))
    if pair is not None:
        report["pair"] = _preview(index, graph, nodes, pair, decisions)
    if find_pairs is not None:
        report["pair_search"] = _find_pairs(index, graph, bridges, nodes, find_pairs)
    outputs = []
    if save_report is not None:
        outputs.append((Path(save_report), report))
    if save_review is not None:
        log["choices"] = [decisions[k] for k in sorted(decisions)]
        outputs.append((Path(save_review), log))
    _write_new(outputs)
    return report


def _print(report, limit):
    s = report["summary"]
    print("Counterfactual only. All source rows and group links are preserved.")
    print(f'{s["at_risk_train"]}/{s["train_before"]} training rows link to evaluation '
          f'({s["group_only_train"]} through groups alone). '
          f'{s["with_effect"]}/{s["bridge_texts"]} shared texts have individual impact.')
    print("ID     Impact  Groups  Decision  Witness rows")
    for item in report["bridges"][:limit or None]:
        rows = ", ".join(map(str, item["rows"]))
        action = item["action"] or "-"
        print(f'{item["id"]:<6} {item["impact"]:>6}  {item["groups"]:>6}  {action:<8}  {rows}')
    if 0 < limit < s["bridge_texts"]:
        print(f'Showing {limit} of {s["bridge_texts"]} shared texts. Use --limit 0 for all.')
    print(f'Ignored texts {s["ignored"]} | Training rows disconnected {s["disconnected_train"]} | '
          f'Still linked {s["remaining_train"]}/{s["train_before"]} | '
          f'Exposed evaluation rows {s["exposed_eval"]} -> {s["remaining_exposed_eval"]} of {s["eval"]}')
    recovered = [c["label"] for c in report["labels"]
                 if c["eval"] and not c["unlinked_before"] and c["unlinked_after"]]
    if recovered:
        print("Evaluation classes gaining unlinked training rows |", ", ".join(recovered))
    if "pair_search" in report:
        search = report["pair_search"]
        coverage = "complete" if search["complete"] else "partial"
        print(f'Original zero-impact texts checked {len(search["checked_ids"])}/{search["eligible"]} '
              f'({coverage}) | Pairs tested {search["pairs_checked"]} | '
              f'Pairs with joint impact {len(search["matches"])}')
        for match in search["matches"][:limit or None]:
            print(f'  IDs {match["ids"][0]} + {match["ids"][1]} | Joint impact {match["joint"]}')
        if 0 < limit < len(search["matches"]):
            print(f'Showing {limit} pairs. Use --limit 0 for all matches.')
    if "pair" in report:
        pair = report["pair"]
        a, b = pair["ids"]
        print(f'Preview IDs {a} + {b} | Other ignored texts {len(pair["ignored_elsewhere"])} | '
              f'Linked with both enabled {pair["at_risk_train"]}')
        print(f'  Ignore {a} alone {pair["individual"][0]} | Ignore {b} alone {pair["individual"][1]} '
              f'| Joint impact {pair["joint"]} | Interaction {pair["interaction"]:+d}')
        print(f'  Disconnected only together {len(pair["joint_only_rows"])} | '
              f'Disconnected by either {len(pair["overlap_rows"])}')
        print(f'  Still linked {pair["remaining_train"]} | Exposed evaluation rows '
              f'{pair["exposed_eval"]} -> {pair["remaining_exposed_eval"]}')
        if pair["disconnected_rows"]:
            affected = pair["disconnected_rows"]
            print("  Affected training rows | " + ", ".join(map(str, affected[:limit or None]))
                  + (" …" if 0 < limit < len(affected) else ""))
        for witness in pair["witnesses"]:
            excluded = ", ".join(map(str, witness["ignored"])) or "neither"
            rows = witness["rows"]
            path = str(rows[0])
            for link, row in zip(witness["links"][:12], rows[1:13]):
                via = "group" if link["check"] == "group" else f'text {link["id"]}'
                path += f" --{via}--> {row}"
            if len(rows) > 13:
                path += f" ... to {rows[-1]} (complete path in JSON)"
            print(f"  Ignoring {excluded} of this pair | Row {path}")


def _bridge_id(token):
    if not token.isascii() or not token.isdecimal():
        raise ValueError("Use an integer bridge ID from the ranking.")
    return int(token)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="splitlens impact", description=__doc__, allow_abbrev=False)
    parser.add_argument("--input", type=Path, required=True, help="CSV or JSONL source")
    parser.add_argument("--time", required=True, help="date or timestamp field")
    parser.add_argument("--group", required=True, help="group field")
    parser.add_argument("--text", default="text", help="text field (default: text)")
    parser.add_argument("--label", help="also measure unlinked training rows per class")
    parser.add_argument("--cutoff", required=True, help="inclusive start of evaluation")
    parser.add_argument("--gap-days", type=int, default=0, help="whole days before the cutoff to exclude")
    parser.add_argument("--limit", type=int, default=10, help="terminal rows, 0 for all (default: 10)")
    parser.add_argument("--pair", nargs=2, metavar=("FIRST", "SECOND"),
                        help="preview two bridge IDs while keeping other decisions fixed")
    parser.add_argument("--find-pairs", type=int, metavar="N",
                        help="search the first N original zero-impact texts for joint effects (2–64)")
    parser.add_argument("--review", type=Path, help="load saved choices before applying new ones")
    for action in ("ignore", "keep"):
        parser.add_argument("--" + action, action="append", nargs=2, metavar=("ID", "REASON"),
                            default=[], help=f"{action} this text's links (repeatable)")
    parser.add_argument("--save-review", type=Path, help="new JSON log with choices and reasons")
    parser.add_argument("--json", type=Path, help="new complete JSON report without reasons")
    args = parser.parse_args(argv)
    try:
        if args.limit < 0:
            raise ValueError("Choose a nonnegative terminal limit.")
        choices = []
        for action in ("ignore", "keep"):
            for token, reason in getattr(args, action):
                choices.append(dict(id=_bridge_id(token), action=action, reason=reason))
        report = impact(args.input, time=args.time, group=args.group, text=args.text, label=args.label,
                        cutoff=args.cutoff, gap_days=args.gap_days, choices=choices,
                        review=args.review, save_review=args.save_review, save_report=args.json,
                        pair=tuple(map(_bridge_id, args.pair)) if args.pair else None,
                        find_pairs=args.find_pairs)
    except (ValueError, OSError, RuntimeError) as error:
        message = error.strerror if isinstance(error, OSError) else str(error)
        print("splitlens:", message, file=sys.stderr)
        return 2
    _print(report, args.limit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
