"""Draw the two PAWS probes from the saved aggregate data using only Python."""

from html import escape
import json
from pathlib import Path


def render(paired, ranks):
    dark, secondary = "#102e39", "#475d67"
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 910 486" role="img">',
           '<title>PAWS-Wiki test results for paired classification and candidate retrieval</title>',
           '<rect width="910" height="486" fill="#f6f9fa" rx="14"/>',
           '<g font-family="system-ui, sans-serif">']

    def text(x, y, label, size=16, color=dark, weight=400, align="start"):
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
                   f'font-weight="{weight}" text-anchor="{align}">{escape(label)}</text>')

    text(28, 39, "Can similarity stand in for meaning?", 23, weight=700)
    text(28, 68, "Paired classification   /   8,000 test pairs", color=secondary)
    for i, (key, title) in enumerate([("dice_075", "Dice ≥ 0.75"), ("dice_dev", "Tuned Dice"),
                                      ("cosine_dev", "Tuned MiniLM"), ("dice_075_without_cues", "Dice ≥ 0.75, no cue")]):
        y = 139 + 41*i
        text(28, y, title, weight=500)
        for j, (name, label, color) in enumerate([("precision", "Precision", "#415ba3"),
                                                 ("recall", "Recall", "#05756a")]):
            x = 230 + 337*j
            if not i:
                text(x, 105, label, color=color, weight=650)
            value = paired["test"]["metrics"][key][name]
            for w, fill in [(225, "#e2e9eb"), (225*value, color)]:
                out.append(f'<rect x="{x}" y="{y-12}" width="{w:.2f}" height="12" rx="4" fill="{fill}"/>')
            text(x+299, y, f"{value:.1%}", align="end", weight=650)
    out.append('<path d="M28 292H882" stroke="#cbdbdc"/>')
    text(28, 331, "How often is the designated text in view?", 23, weight=700)
    text(28, 360, "Retrieval   /   3,536 positive queries with their paired texts added to the index", color=secondary)
    for i, (k, n) in enumerate(ranks["with_mates"]["designated_in_top_k"].items()):
        x = 103 + i * 176
        text(x, 406, f"Top {k}", color=secondary, align="middle")
        text(x, 448, f"{n / ranks['positive_queries']:.2%}", 27, "#00695e", 700, "middle")
    return "\n".join([*out, "</g>", "</svg>"]) + "\n"


if __name__ == "__main__":
    folder = Path(__file__).parent
    print(render(*(json.loads((folder / filename).read_text(encoding="utf-8"))
                   for filename in ("paired.json", "ranks.json"))), end="")
