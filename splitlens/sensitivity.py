"""Compare holdout policies while evaluating all splits at one reference cutoff."""

from __future__ import annotations

import argparse
from dataclasses import replace
from fractions import Fraction
import hashlib
from html import escape
import json
from pathlib import Path
import sys
import unicodedata

from . import __version__
from .cli import _threshold
from .near import NearIndex
from .partition import NoSplitError, PartitionOptions, _read, prepare


def _crossings(texts, held, options):
    # Build a fresh training index, independently of the component witnesses.
    # A repeated evaluation text contributes its multiplicity, unlike a training copy.
    train, queries = {}, {}
    for i, text in enumerate(texts, 1):
        if not text:
            continue
        if i in held:
            queries[text] = queries.get(text, 0) + 1
        else:
            train.setdefault(text, [i, 1])
    if not train.keys().isdisjoint(queries):
        raise ValueError("The split unexpectedly shares an exact text.")
    index = NearIndex(train, options.min_chars, options.threshold)
    return sum(n for text, n in queries.items()
               if len(text) >= options.min_chars and next(index.find(text), None) is not None)


def sweep(source: Path, thresholds, options: PartitionOptions = PartitionOptions()) -> dict:
    """Build an exact baseline and independent partitions. options.threshold is the audit cutoff."""
    path = Path(source)
    cuts = [replace(options, threshold=t).threshold for t in thresholds]
    if not 1 <= len(cuts) <= 20 or len(set(cuts)) != len(cuts):
        raise ValueError("Choose 1 to 20 distinct Dice thresholds.")
    if options.exact_only:
        raise ValueError("The exact baseline is already included.")
    digest = hashlib.sha256()
    texts, classes = [], set()
    for text, _, _, label in _read(path, options, digest):
        texts.append(text)
        if label:
            classes.add(label)
    n = len(texts)
    target = max(1, min(n - 1, int(n * options.eval_fraction + Fraction(1, 2))))
    results = []
    baseline = None
    for cut in [None, *sorted(cuts, reverse=True)]:
        policy = replace(options, exact_only=cut is None, threshold=cut or options.threshold)
        row = dict(threshold=float(cut) if cut is not None else None)
        results.append(row)
        try:
            plan = prepare(path, policy).partition()
        except NoSplitError:
            row.update(feasible=False, components=1, largest_component=n, linked_rows=n,
                       linked_fraction=1.0, train=None, eval=None, reference_hits=None,
                       reference_fraction=None, missing_in_train=None, missing_in_eval=None,
                       label_tv=None, retained_eval=None)
            continue
        if plan["input_id"] != digest.hexdigest() or (baseline is None and cut is not None):
            raise ValueError("The input changed between partitions.")
        held = {r["row"] for r in plan["assignments"] if r["split"] == "eval"}
        if cut is None:
            baseline = held
        hits = _crossings(texts, held, options)
        if hits and cut is not None and cut <= options.threshold:
            raise ValueError("A protected near match unexpectedly crosses the split.")
        stats = plan["summary"]
        row.update(feasible=True, components=stats["components"],
                   largest_component=stats["largest_component"], linked_rows=stats["linked_rows"],
                   linked_fraction=stats["linked_rows"] / n, train=stats["train"], eval=len(held),
                   retained_eval=len(held & baseline),
                   reference_hits=hits, reference_fraction=hits / len(held), label_tv=stats["label_tv"],
                   missing_in_train=sum(not lab["train"] for lab in plan["labels"]) if classes else None,
                   missing_in_eval=sum(not lab["eval"] for lab in plan["labels"]) if classes else None)
    if any(not row["feasible"] for row in results):
        # A single-component failure returns no report or digest of its own.
        final = hashlib.sha256()
        for _ in _read(path, options, final):
            pass
        if final.digest() != digest.digest():
            raise ValueError("The input changed between partitions.")
    return dict(format="splitlens/sensitivity-v1", splitlens_version=__version__,
                input_id=digest.hexdigest(), rows=n, target_eval=target, labels=len(classes) or None,
                empty_text=texts.count(""), short_text=sum(0 < len(t) < options.min_chars for t in texts),
                settings=dict(seed=options.seed, eval_fraction=float(options.eval_fraction),
                              reference=float(options.threshold), min_chars=options.min_chars,
                              id=bool(options.identifier), group=bool(options.group),
                              unicode_version=unicodedata.unidata_version),
                policies=results)


def _name(row):
    return "Exact only" if row["threshold"] is None else f'Dice ≥ {row["threshold"]:.6f}'.rstrip("0").rstrip(".")


def _args(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--input", type=Path, required=True, help="CSV or JSONL source")
    parser.add_argument("--text", default="text")
    for name in ("id", "group", "label"):
        parser.add_argument("--" + name)
    parser.add_argument("--min-chars", type=int, default=12)
    parser.add_argument("--seed", type=int, default=73129)
    parser.add_argument("--eval-fraction", type=_threshold, default=Fraction(1, 5))
    parser.add_argument("--reference", type=_threshold, default=Fraction(3, 4),
                        help="fixed near-match cutoff applied after splitting (default 0.75)")
    parser.add_argument("--thresholds", default="0.65,0.75,0.85,0.95",
                        help="comma-separated partition cutoffs in addition to the exact baseline")
    parser.add_argument("--json", type=Path, help="new aggregate JSON file")
    parser.add_argument("--html", type=Path, help="new standalone HTML file")
    return parser.parse_args(argv)


def main(argv=None):
    args = _args(argv)
    try:
        outputs = [p for p in (args.json, args.html) if p is not None]
        if not outputs:
            raise ValueError("Choose --json, --html or both.")
        for path in outputs:
            if path.exists() or path.is_symlink() or not path.parent.is_dir():
                raise ValueError("Choose new report names in existing directories.")
        if len(set(p.resolve() for p in outputs)) != len(outputs):
            raise ValueError("Choose distinct output paths.")
        if not args.input.is_file() or args.input.suffix.lower() not in (".csv", ".jsonl"):
            raise ValueError("Expected a regular .csv or .jsonl input.")
        options = PartitionOptions(text=args.text, identifier=args.id, group=args.group, label=args.label,
                                   min_chars=args.min_chars, seed=args.seed, eval_fraction=args.eval_fraction,
                                   threshold=args.reference)
        cuts = [_threshold(x.strip()) for x in args.thresholds.split(",")]
        report = sweep(args.input, cuts, options)
        if args.json:
            with args.json.open("x", encoding="utf-8", newline="\n") as output:
                print(json.dumps(report, indent=2), file=output)
        if args.html:
            with args.html.open("x", encoding="utf-8", newline="\n") as output:
                output.write(sensitivity_html(report))
    except (ValueError, argparse.ArgumentTypeError, RuntimeError, OSError) as error:
        message = error.strerror if isinstance(error, OSError) else str(error)
        print("splitlens:", message, file=sys.stderr)
        return 2
    for row in report["policies"]:
        info = (f'{row["reference_hits"]} / {row["eval"]} exposed at Dice >= {float(args.reference):g}'
                if row["feasible"] else "no feasible split")
        print(f"{_name(row):18} {info}")
    return 0 if report["policies"][0]["feasible"] else 1


def _card(row, report, max_hit):
    name = _name(row)
    sizes = f'{row["components"]:,} components · Largest {row["largest_component"]:,} rows'
    if not row["feasible"]:
        return f"""<article class="blocked"><div><h3>{name}</h3><small>{sizes}</small></div>
        <p><b>No split possible.</b> Every row belongs to one component.</p></article>"""
    hits = row["reference_hits"]
    pct = row["reference_fraction"]
    linked = row["linked_fraction"]
    extras = ""
    if report["labels"]:
        mt, me = row["missing_in_train"], row["missing_in_eval"]
        extras = f"""<span>Labels missing from train <b>{mt}</b></span>
        <span>Missing from evaluation <b>{me}</b></span><span>Label TV <b>{row["label_tv"]:.2%}</b></span>"""
    if row["threshold"] is not None:
        extras += f'<span>Eval rows shared with baseline <b>{row["retained_eval"]:,}</b></span>'
    tag = "match" if hits else "clear"
    return f"""<article>
    <div><h3>{name}</h3><small>{sizes}</small></div>
    <div><div class="line"><span>Linked rows</span><b>{linked:.1%}</b></div>
    <div class="bar"><i style="width:{100*linked:.6f}%"></i></div></div>
    <div class="{tag}"><div class="line"><span>Exposed rows</span>
    <b>{hits:,} / {row["eval"]:,} · {pct:.2%}</b></div>
    <div class="bar"><i style="width:{100*pct/max_hit:.6f}%"></i></div></div>
    <div class="metadata"><span>Train <b>{row["train"]:,}</b></span><span>Eval <b>{row["eval"]:,}</b></span>
    {extras}</div></article>"""


def sensitivity_html(report):
    """Render numeric aggregates only. All comparisons use a common bar scale per measure."""
    options, results = report["settings"], report["policies"]
    reference = options["reference"]
    possible = [r for r in results if r["feasible"]]
    max_hit = max((r["reference_fraction"] for r in possible), default=0) or 1
    base = results[0]
    lead = ("All rows are connected, even before near matching. No policy can produce a holdout."
            if not base["feasible"] else
            f'The baseline exposes <strong>{base["reference_hits"]:,} of {base["eval"]:,}</strong> '
            f'evaluation rows to a training match at Dice ≥ {reference}.')
    fixed = ["exact text"] + [k.upper() if k == "id" else k for k in ("id", "group") if options[k]]
    labels = ""
    if report["labels"]:
        labels = (f'<p>Across {report["labels"]:,} classes, label TV measures the total variation distance '
                  'between the two label distributions. Zero means identical proportions. Missing counts '
                  'show classes absent from one side.</p>')
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>SplitLens · Holdout sensitivity</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;color:#132e39;background:#f3f7f8;font:15px/1.54 system-ui,sans-serif;font-variant-numeric:tabular-nums}}
main{{max-width:1140px;margin:auto;padding:30px 4% 50px}}header{{padding:24px;background:#112f3a;color:white;border-radius:14px}}
h1,h2,h3,p{{margin:0}}h1{{font-size:clamp(24px,4vw,32px);letter-spacing:-.03em;margin:6px 0}}
h2{{font-size:21px;margin:24px 0 4px}}h3{{font-size:17px}}strong,header b{{color:#a1ead7}}
header b{{letter-spacing:1px;font-size:13px}}header small{{color:#cbdee4;display:block;margin-top:14px}}
small,section p,footer{{color:#506776;font-size:14px}}section p{{margin-bottom:16px}}
article{{display:grid;grid-template-columns:1fr 1fr 1.3fr;gap:12px 24px;align-items:center;background:white;padding:17px 21px;
border:1px solid #d7e2e5;margin:10px 0;border-radius:12px;break-inside:avoid}}
article>*{{min-width:0}}.line,.metadata{{display:flex;flex-wrap:wrap;gap:5px 15px;font-size:14px;align-items:center}}
.line{{justify-content:space-between}}.metadata{{border-top:1px solid #e5edef;grid-column:1/-1;padding-top:10px;color:#506776;font-size:13px}}
.metadata b{{color:#132e39}}.bar,i{{height:10px;border-radius:4px;background:#e1eaef}}i{{display:block;background:#315e98}}.bar{{margin-top:6px}}
.match b,.blocked{{color:#8c4810}}.match i{{background:#ad5d16}}.clear b{{color:#096651}}.blocked p{{grid-column:2/-1}}
footer p{{margin-top:9px}}@media(max-width:840px){{article{{grid-template-columns:1fr;padding:16px}}.blocked p{{grid-column:auto}}header{{padding:18px}}}}
@media print{{body{{background:white}}header{{color:#132e39;background:white;padding:0}}header b,header strong,header small{{color:inherit}}}}
</style><main><header><b>SplitLens &nbsp; / &nbsp; HOLDOUT SENSITIVITY</b>
<h1>How much overlap reaches evaluation?</h1><p>{lead}</p>
<small>{report["rows"]:,} source rows · Target {report["target_eval"]:,} evaluation rows ·
Seed {options["seed"]} · Always protect {", ".join(fixed)}</small></header>
<section><h2>Compare the split policies at one cutoff</h2>
<p>Each policy creates its own split. Linked rows belong to a component of two or more rows.
Exposed evaluation rows have at least one training match at the same reference cutoff of {reference}.
Bars span 0–100% for linked rows and 0–{max_hit:.2%} for exposure.</p>
{"".join(_card(r, report, max_hit) for r in results)}</section>
<footer><h2>Reading the comparison</h2>
<p>Lower Dice cutoffs join more texts. Chains of matches can force whole groups to move.
A split cutoff at or below {reference} rules out exposure at the reference cutoff by construction.
Zero exposed rows cannot rule out semantic overlap.</p>
<p>Near matching requires {options["min_chars"]:,} normalized characters on both sides.
{report["empty_text"]:,} empty and {report["short_text"]:,} short texts remain in the row counts.
The seed stays fixed, but evaluation membership can change between policies.</p>
{labels}<p>SplitLens {escape(report["splitlens_version"])} · Unicode {escape(options["unicode_version"])}</p>
</footer></main></html>
"""


if __name__ == "__main__":
    raise SystemExit(main())
