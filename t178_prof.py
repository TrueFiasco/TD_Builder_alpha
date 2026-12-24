"""Ticket 178, PROOF ONLY, never merged: what a cProfile of a test lane says, in three tables."""
import pstats
import sys
from pathlib import PurePath

st = pstats.Stats(sys.argv[1])
total = st.total_tt


def name(key):
    file, line, func = key
    if file == "~":
        return func
    parts = PurePath(file.replace("\\", "/")).parts
    return "/".join(parts[-2:]) + f":{line} {func}"


rows = [(name(k), cc, nc, tt, ct, callers) for k, (cc, nc, tt, ct, callers) in st.stats.items()]
print(f"PROF total {total:.1f} s, {sum(r[2] for r in rows):,} calls")
print("PROF == own time")
for n, _cc, nc, tt, ct, _c in sorted(rows, key=lambda r: -r[3])[:70]:
    print(f"PROF {tt:7.2f} s  {nc:9,} calls  {ct:7.2f} s with what it calls  {n}")
print("PROF == time with what it calls (this repository's functions)")
mine = [r for r in rows if any(p in r[0] for p in ("core/", "execution/", "validation/", "server_core/", "live_client/",
                                                   "unit/", "engine/", "tests/", "scripts/", "kb_build/", "MCP/", "cli/"))]
for n, _cc, nc, tt, ct, _c in sorted(mine, key=lambda r: -r[4])[:90]:
    print(f"PROF {ct:7.2f} s  {nc:9,} calls  own {tt:6.2f} s  {n}")
print("PROF == who calls the slowest built-in functions")
slow = [k for k, v in sorted(st.stats.items(), key=lambda kv: -kv[1][2]) if k[0] == "~"][:22]
for k in slow:
    callers = st.stats[k][4]
    top = sorted(callers.items(), key=lambda kv: -kv[1][2])[:6]
    print(f"PROF {name(k)}")
    for c, (cc, nc, tt, ct) in top:
        print(f"PROF      {tt:6.2f} s {nc:9,}  from {name(c)}")
