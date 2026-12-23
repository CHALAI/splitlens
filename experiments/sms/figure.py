"""Draw split summaries and paired holdout differences from aggregate counts."""

import json
import math
from pathlib import Path
from html import escape

from .summarize import paired, summarize


def render(data, extra):
    study = summarize(data)
    contrasts = paired(data, extra)
    trials = data["trials"]
    ink, muted, green, blue = "#102e39", "#48616a", "#007361", "#465da9"
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 932 510" role="img">',
           '<title>SMS classification across holdout rules and training removals</title>',
           '<rect width="932" height="510" fill="#f4f8f9" rx="16"/>',
           '<g font-family="system-ui, sans-serif">']

    def write(x, y, text, size=16, color=ink, bold=400, anchor="start"):
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
                   f'font-weight="{bold}" text-anchor="{anchor}">{escape(text)}</text>')

    def line(x1, x2, y, color, width):
        out.append(f'<path d="M{x1:.2f} {y}H{x2:.2f}" fill="none" stroke="{color}" '
                   f'stroke-width="{width}" stroke-linecap="round"/>')

    write(30, 38, "How much does the evaluation change?", 23, bold=700)
    write(30, 67, f'UCI SMS   /   {len(trials)} split seeds   /   Word model   /   Different test sets', color=muted)
    write(30, 106, "Split rule", bold=650)
    write(240, 106, "Test spam linked to training", bold=650)
    write(570, 106, "Mean spam recall", bold=650)
    for i, (key, name) in enumerate([("random", "Stratified random"), ("exact", "Keep copies together"),
                                     ("protected", "Keep clusters intact")]):
        x = study[key]
        y = 143 + i * 39
        write(30, y, name)
        exposed = 100 * x["exposed_spam"]["mean"] / x["eval_spam"]["mean"]
        for left, value, color in [(245, exposed, blue), (575, x["words"]["recall"]["mean"], green)]:
            line(left, left + 215, y - 6, "#dce7e9", 10)
            if value > 0:
                line(left, left + 2.15*value, y - 6, color, 10)
            write(left+290, y, f"{value:.1f}%", color=color, bold=650, anchor="end")
    line(30, 902, 252, "#ccd9db", 1)
    write(30, 289, "Keep the test messages fixed", 23, bold=700)
    write(30, 318, "Spam recall difference in points   /   Matched random removal minus removing linked rows", color=muted)
    series = [contrasts[model]['gaps'] for model in ('words', 'trigrams')]
    low = math.floor(min(0, *series[0], *series[1])) - 1
    high = math.ceil(max(0, *series[0], *series[1])) + 1

    def coord(d):
        return 227 + 470 * (d - low) / (high - low)

    out.append(f'<path d="M{coord(0):.2f} 345V435" stroke="{muted}" stroke-dasharray="3 3"/>')
    write(878, 345, "Mean gap", color=muted, anchor="end")
    for i, (model, name, color) in enumerate([("words", "Word model", green),
                                              ("trigrams", "Trigram model", blue)]):
        y = 377 + 49*i
        s = contrasts[model]["matched_minus_purged"]
        write(30, y, name)
        line(coord(low), coord(high), y - 5, "#dce7e9", 2)
        for j, d in enumerate(series[i]):
            cy = y - 15 + j * 20 / max(1, len(trials) - 1)
            out.append(f'<circle cx="{coord(d):.2f}" cy="{cy:.2f}" r="4.5" fill="{color}" opacity=".53"/>')
        write(878, y, f'{s["mean"]:+.2f} pp', bold=650, color=color, anchor="end")
    for tick in (low, 0, high):
        write(f"{coord(tick):.2f}", 458, f"{tick:+d}" if tick else "0", 15, muted, anchor="middle")
    write(30, 490, "Each dot averages 11 controls at one seed. Positive values mean lower recall after purging.", color=muted)
    return "\n".join([*out, "</g>", "</svg>"]) + "\n"


if __name__ == "__main__":
    results = Path(__file__).with_name("results.json")
    extra = results.with_name("controls.json")
    print(render(*(json.loads(path.read_text(encoding="utf-8")) for path in (results, extra))), end="")
