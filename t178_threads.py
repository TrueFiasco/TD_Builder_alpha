"""Ticket 178, PROOF ONLY: who starts threads, event loops and programs, by test file and by the line that does it."""
import atexit, asyncio, collections, json, os, subprocess, sys, threading, traceback
now = ["(start)"]
threads, loops, programs = collections.Counter(), collections.Counter(), collections.Counter()
by_line = collections.Counter()
_start = threading.Thread.start
def _who(skip):
    for f in reversed(traceback.extract_stack(sys._getframe(2), limit=14)):
        n = f.filename.replace("\\", "/")
        if not any(s in n for s in skip): return f"{'/'.join(n.split('/')[-2:])}:{f.name}"
    return "?"
def start(self):
    threads[now[0]] += 1; by_line["thread " + _who(("/threading.py", "/concurrent/", "/asyncio/", "t178_"))] += 1
    return _start(self)
threading.Thread.start = start
_new = asyncio.new_event_loop
def new():
    loops[now[0]] += 1; by_line["loop " + _who(("/asyncio/", "t178_"))] += 1
    return _new()
asyncio.new_event_loop = asyncio.events.new_event_loop = new
_init = subprocess.Popen.__init__
def init(self, *a, **k):
    programs[now[0]] += 1; by_line["program " + _who(("/subprocess.py", "t178_"))] += 1
    return _init(self, *a, **k)
subprocess.Popen.__init__ = init
def pytest_runtest_logstart(nodeid, location): now[0] = nodeid.split("::")[0]
def pytest_terminal_summary(terminalreporter):
    w = terminalreporter.write_line
    w(f"t178 threads {sum(threads.values())} loops {sum(loops.values())} programs {sum(programs.values())}")
    for f, n in (threads + loops + programs).most_common(45):
        w(f"t178 file {threads[f]:6d} threads {loops[f]:5d} loops {programs[f]:4d} programs  {f}")
    for l, n in by_line.most_common(45): w(f"t178 line {n:6d}  {l}")
