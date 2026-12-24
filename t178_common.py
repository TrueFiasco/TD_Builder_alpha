"""Ticket 178, PROOF ONLY: several runs of two commits: the whole run, and the tests both have.

    python t178_common.py before-1.json before-2.json -- after-1.json after-2.json
"""
import json, sys
from collections import Counter
cut = sys.argv.index("--")
sides = {"before": [json.load(open(p, encoding="utf-8")) for p in sys.argv[1:cut]],
         "after": [json.load(open(p, encoding="utf-8")) for p in sys.argv[cut + 1:]]}
common = set.intersection(*(set(r["each"]) for runs in sides.values() for r in runs))
mean = {}
for side, runs in sides.items():
    for n, r in enumerate(runs, 1):
        print(f"COMMON {side} {n}: {len(r['each'])} tests, whole run {r['wall']:.1f} s, collecting {r['collected']:.1f} s, "
              f"all tests {sum(r['each'].values()):.1f} s, the {len(common)} tests both have {sum(r['each'][t] for t in common):.1f} s; "
              f"{dict(Counter(r['result'].values()))}")
    mean[side] = {t: sum(r["each"][t] for r in runs) / len(runs) for t in common}
a, b = (sum(mean[s].values()) for s in ("before", "after"))
print(f"COMMON mean of the tests both have: {a:.1f} -> {b:.1f} s ({100 * b / a:.0f} %)")
for side in sides:
    files = Counter()
    for t, s in mean[side].items(): files[t.split("::")[0]] += s
    print(f"COMMON largest files {side}: " + ", ".join(f"{f.split('/')[-1]} {s:.1f}" for f, s in files.most_common(14)))
gone = set(sides["before"][0]["each"]) - set(sides["after"][0]["each"])
print(f"COMMON tests of before that are not in after under the same name: {len(gone)}")
per = {}
for side in sides:
    for t, s in mean[side].items(): per.setdefault(t.split("::")[0], {"before": 0.0, "after": 0.0})[side] += s
diff = sorted(per.items(), key=lambda kv: kv[1]["after"] - kv[1]["before"])
for f, v in diff[:14] + diff[-8:]: print(f"COMMON file {v['before']:7.2f} -> {v['after']:7.2f}  {f}")
