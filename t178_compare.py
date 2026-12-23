"""compare_asserts.py before.json after.json: same tests, same outcomes, same assertions?"""
import json
import sys
a, b = (json.load(open(p, encoding="utf-8")) for p in sys.argv[1:3])
only_a, only_b = sorted(set(a) - set(b)), sorted(set(b) - set(a))
other = [n for n in a if n in b and a[n][0] != b[n][0]]
diff = [n for n in a if n in b and a[n][1] != b[n][1]]
held = lambda t: sum(sum(v[1].values()) for v in t.values())
print(f"tests {len(a)} -> {len(b)}; only before {len(only_a)}, only after {len(only_b)}; "
      f"other outcome {len(other)}; assertions that held {held(a)} -> {held(b)}; "
      f"tests whose assertions differ {len(diff)}")
for n in (only_a + only_b + other)[:20]:
    print("  test:", n, a.get(n, ["-"])[0], "->", b.get(n, ["-"])[0])
for n in diff[:20]:
    x, y = a[n][1], b[n][1]
    for k in sorted(set(x) | set(y)):
        if x.get(k) != y.get(k):
            print("  ", n, "|", " ".join(k.split())[:110], "|", x.get(k), "->", y.get(k))
