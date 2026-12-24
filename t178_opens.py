"""Ticket 178, PROOF ONLY: files written, and files read for the first time after they were written (there a virus
scanner looks at them), by test file and by the line that asks."""
import collections, os, sys
now = ["(start)"]
made, fresh, other = collections.Counter(), collections.Counter(), collections.Counter()
line_fresh, line_made = collections.Counter(), collections.Counter()
new = set(); busy = [False]
LIB = os.path.dirname(os.__file__).lower().replace("\\", "/")
def _who():
    f = sys._getframe(2); first = None
    while f:
        n = f.f_code.co_filename.replace("\\", "/")
        if not (n.lower().startswith(LIB) or n.startswith("<") or "t178_" in n or "site-packages" in n):
            return f"{'/'.join(n.split('/')[-2:])}:{f.f_code.co_name}"
        f = f.f_back
    return "?"
def hook(event, args):
    if event != "open" or busy[0]: return
    path, mode, flags = args
    if not isinstance(path, (str, bytes, os.PathLike)): return
    busy[0] = True
    try:
        p = os.path.normcase(os.path.abspath(os.fspath(path) if not isinstance(path, bytes) else os.fsdecode(path)))
        writes = any(c in (mode or "") for c in "wax+") or bool((flags or 0) & (os.O_WRONLY | os.O_RDWR))
        if writes:
            made[now[0]] += 1; new.add(p); line_made[_who()] += 1
        elif p in new:
            new.discard(p); fresh[now[0]] += 1; line_fresh[_who()] += 1
        else: other[now[0]] += 1
    finally: busy[0] = False
sys.addaudithook(hook)
def pytest_runtest_logstart(nodeid, location): now[0] = nodeid.split("::")[0]
def pytest_terminal_summary(terminalreporter):
    w = terminalreporter.write_line
    w(f"t178 opens: written {sum(made.values())}, read first after writing {sum(fresh.values())}, other reads {sum(other.values())}")
    for f, n in (made + fresh + fresh + fresh).most_common(60):
        w(f"t178 file written {made[f]:6d} read fresh {fresh[f]:6d} other {other[f]:6d}  {f}")
    for l, n in line_fresh.most_common(60): w(f"t178 fresh {n:6d}  {l}")
    for l, n in line_made.most_common(40): w(f"t178 made {n:6d}  {l}")
