"""Compare time boundaries with independent story checks. Never export headlines."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unicodedata
from zipfile import ZipFile

from splitlens.audit import normalize
from splitlens.bridges import bridges
from splitlens.temporal import TemporalOptions, temporal

SHA256 = "1f5f08691f0ce576cb0b5cfdbcb8c55e0ec14dda8f3e07933da72c500338845a"
FIRST = datetime(2014, 3, 10, tzinfo=timezone.utc)
LAST = datetime(2014, 8, 25, tzinfo=timezone.utc)
DAY = 86400000


def epoch(dt):
    return int(dt.timestamp()) * 1000


def iso(ms):
    sec, rem = divmod(ms, 1000)
    dt = datetime.fromtimestamp(sec, timezone.utc) + timedelta(milliseconds=rem)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def load(path):
    check(hashlib.sha256(path.read_bytes()).hexdigest() == SHA256, "Archive digest mismatch")
    weeks = defaultdict(list)
    total = 0
    with ZipFile(path) as z, z.open("newsCorpora.csv") as stream:
        for line in stream:
            fields = line.decode("utf-8").rstrip("\r\n").split("\t")
            check(len(fields) == 8, "Unexpected field count")
            title, category, story, stamp = fields[1], fields[4], fields[5], int(fields[7])
            check(story and title and category in {"b", "e", "m", "t"}, "Missing metadata")
            total += 1
            if epoch(FIRST) <= stamp < epoch(LAST):
                weeks[(stamp - epoch(FIRST)) // (7 * DAY)].append((stamp, title, category, story))
    check(total == 422937, "Unexpected number of headlines")
    return total, weeks


def measure(path, rows, cutoff, gap):
    start = cutoff - gap * DAY
    eligible = [i for i,r in enumerate(rows) if r[0] < start]
    future = [i for i,r in enumerate(rows) if r[0] >= cutoff]
    if not eligible or not future:
        return {"status": "no_train" if not eligible else "no_eval", "eval": len(future),
                "train_before": len(eligible), "gap": len(rows)-len(eligible)-len(future)}
    report = temporal(path, TemporalOptions(time="time", cutoff=iso(cutoff), group="story",
                                          label="category", gap_days=gap, exact_only=True))
    # Cross-check direct links and transitive closure without using the graph code.
    titles = [normalize(r[1]) for r in rows]
    stories = [r[3] for r in rows]
    train_ids = {stories[i] for i in eligible}
    train_titles = {titles[i] for i in eligible} - {""}
    by_story = {i for i in future if stories[i] in train_ids}
    by_text = {i for i in future if titles[i] in train_titles}
    connected = set(future)
    while True:
        ids = {stories[i] for i in connected}
        words = {titles[i] for i in connected} - {""}
        more = {i for i,t in enumerate(titles) if stories[i] in ids or t in words}
        if more == connected:
            break
        connected = more
    marked = {i for i in eligible if i in connected}
    a, s = report["assignments"], report["summary"]
    check(marked == {i for i,x in enumerate(a) if x["split"] == "train" and x["exposed"]},
          "Transitive mismatch")
    check(future == [i for i,x in enumerate(a) if x["split"] == "eval"], "Time mismatch")
    check(by_text | by_story == {i for i in future if a[i]["matches"]}, "Witness mismatch")
    check(len(eligible) == s["train"] and len(future) == s["eval"], "Split size mismatch")
    check(s["exposed_eval"] >= len(by_story | by_text), "Missing direct hits")
    category_sets = defaultdict(set)
    by_group = defaultdict(set)
    for r, item in zip(rows, a):
        category_sets[item["component"]].add(r[2])
        by_group[r[3]].add(r[2])
    mixed = sum(len(category_sets[a[i]["component"]]) > 1 for i in future if a[i]["exposed"])
    check(all(len(by_group[stories[i]]) <= len(category_sets[a[i]["component"]]) for i in future),
          "A mixed story must sit inside a mixed component")
    return dict(status="ok", multi_category_linked=mixed,
                mixed_stories=sum(len(labels)>1 for labels in by_group.values()), cutoff=iso(cutoff), train_before=len(eligible), eval=len(future),
                gap=s["gap"], text_hits=len(by_text), story_hits=len(by_story),
                direct=len(by_text | by_story), linked=s["exposed_eval"],
                earlier_linked=len(marked), crosses=s["crossing_components"])


def run(path):
    total, weeks = load(path)
    output = []
    with TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "titles.jsonl"
        for idx in range((LAST-FIRST).days // 7):
            monday = FIRST + timedelta(weeks=idx)
            rows = sorted(weeks[idx], key=lambda r:r[0])
            summary = dict(monday=monday.date().isoformat(), rows=len(rows))
            output.append(summary)
            if not rows:
                continue
            with scratch.open("w", encoding="utf-8") as stream:
                for ms, title, cat, story in rows:
                    print(json.dumps(dict(time=iso(ms), text=title, category=cat, story=story)), file=stream)
            # Leave all tied timestamps in evaluation.
            cut = rows[len(rows)*4//5][0]
            for name, boundary, gap in (("volume", cut, 0), ("buffer", cut, 1),
                                        ("weekend", epoch(monday)+5*DAY, 0)):
                summary[name] = measure(scratch, rows, boundary, gap)
            if summary["volume"]["status"] == "ok":
                view = bridges(scratch, time="time", group="story", cutoff=iso(cut))
                policies = view["policies"]
                check(policies[0]["exposed_eval"] == summary["volume"]["story_hits"], "Wrong baseline")
                check(policies[-1]["exposed_eval"] == summary["volume"]["linked"], "Wrong closure")
                check(policies[-1]["at_risk_train"] == summary["volume"]["earlier_linked"], "Wrong purge count")
                summary["sensitivity"] = {
                    p["policy"]: [p["bridge_texts"], p["exposed_eval"], p["at_risk_train"], p["largest_component"]]
                    for p in policies
                }
    return dict(sha256=SHA256, unicode=unicodedata.unidata_version, source_rows=total,
                omitted_partial_week=total-sum(w["rows"] for w in output), weeks=output)


def aggregate(rows, key):
    counts = Counter()
    for w in rows:
        if key in w and w[key]["status"] == "ok":
            counts.update({k:v for k,v in w[key].items() if type(v) is int})
            counts["weeks"] += 1
    return dict(counts)


if __name__ == "__main__":
    result = run(Path(sys.argv[1]))
    weeks = result["weeks"]
    for key in ("volume", "buffer", "weekend"):
        print(key, aggregate(weeks,key), file=sys.stderr)
    print(json.dumps(result, indent=2))
