"""Compare two fixed inspection orders on the original UCI weekly splits."""

import argparse
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from experiments.news.study import check, iso, load
from splitlens.impact import impact


def measure(path, rows, reference):
    rows = sorted(rows, key=lambda r: r[0])
    cutoff = iso(rows[len(rows) * 4 // 5][0])
    check(cutoff == reference["volume"]["cutoff"], "Cutoff drift")
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["time", "text", "story"])
        writer.writerows((iso(ms), title, story) for ms, title, _, story in rows)

    def run(items=()):
        return impact(path, time="time", group="story", cutoff=cutoff,
                      choices=[dict(id=item["id"], action="ignore", reason="Sensitivity check")
                               for item in items])

    report = run()
    s = report["summary"]
    check(s["at_risk_train"] == reference["volume"]["earlier_linked"], "Baseline drift")
    check(s["bridge_texts"] == reference["sensitivity"]["all"][0], "Candidate drift")
    result = dict(week=reference["monday"], flagged_train=s["at_risk_train"],
                  titles=s["bridge_texts"], with_effect=s["with_effect"])
    ranked = report["bridges"]
    if not ranked:
        return result
    wide = sorted(ranked, key=lambda item: (-item["groups"], item["id"]))
    for item in (wide[0], ranked[0]):
        check(run([item])["summary"]["disconnected_train"] == item["impact"], "Impact mismatch")
    # Select on the original graph, then remove all selected title links together.
    result.update(first=wide[0]["impact"], largest_in_ten=max(b["impact"] for b in wide[:10]),
                  best=ranked[0]["impact"], best_groups=ranked[0]["groups"],
                  first_groups=wide[0]["groups"],
                  most_groups_joint=run(wide[:10])["summary"]["disconnected_train"],
                  most_impact_joint=run(ranked[:10])["summary"]["disconnected_train"])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Original News Aggregator ZIP")
    args = parser.parse_args()
    _, weeks = load(args.archive)
    reference = json.loads(Path(__file__).with_name("results.json").read_text(encoding="utf-8"))
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "headlines.csv"
        print(json.dumps([measure(path, weeks[i], record)
                          for i, record in enumerate(reference["weeks"]) if record["rows"]], indent=2))


if __name__ == "__main__":
    main()
