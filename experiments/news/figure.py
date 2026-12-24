"""Print a standalone chart from the public aggregate counts."""
import json
from pathlib import Path


def chart(weeks):
    rows = [w["volume"] for w in weeks if w.get("volume", {}).get("status") == "ok"]
    n = sum(r["eval"] for r in rows)
    print("""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 820 302" role="img" aria-labelledby="title desc">
<title id="title">How many later headlines connect to training?</title>
<desc id="desc">The same evaluation rows are checked three ways. Story matches are included in direct matches, which are included in all connected rows.</desc>
<rect width="820" height="302" rx="12" fill="#f5f8fa"/>
<g font-family="system-ui,sans-serif" fill="#152c3d">
<text x="26" y="36" font-weight="bold" font-size="21">How many later headlines connect to training?</text>""")
    print(f'<text x="26" y="64" font-size="15">{n:,} evaluation rows across {len(rows)} weekly splits · UCI News Aggregator</text>')
    for i, (key, label, color) in enumerate([
        ("story_hits", "Same story", "#547797"),
        ("direct", "Same story or headline", "#167667"),
        ("linked", "Any path through both rules", "#82482f"),
    ]):
        y = 96 + i*55
        count = sum(r[key] for r in rows)
        print(f'<text x="26" y="{y+17}" font-size="16">{label}</text>')
        print(f'<rect x="264" y="{y}" width="360" height="22" rx="3" fill="#dee6ea"/>')
        print(f'<rect x="264" y="{y}" width="{360*count/n:.2f}" height="22" rx="3" fill="{color}"/>')
        print(f'<text x="792" y="{y+17}" font-size="16" text-anchor="end" font-weight="bold">{count:,}  ({count/n:.1%})</text>')
    print("""<text x="26" y="275" font-size="14">Each track spans 0–100%. The counts are nested. A connection alone cannot establish leakage.</text>
</g></svg>""")


if __name__ == "__main__":
    chart(json.loads(Path(__file__).with_name("results.json").read_text())["weeks"])
