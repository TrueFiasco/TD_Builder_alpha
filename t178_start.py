"""Ticket 178, PROOF ONLY: which large JSON files a starting server reads, how often, and who asks."""
import asyncio, json, os, sys, time
seen, _loads = [], json.loads
def loads(s, *a, **k):
    t = time.perf_counter(); r = _loads(s, *a, **k)
    if len(s) > 2_000_000:
        d, f, who = time.perf_counter() - t, sys._getframe(1), []
        while f and len(who) < 3:
            n = f.f_code.co_filename.replace("\\", "/")
            if not any(x in n for x in ("/json/", "t178_", "importlib", "threading.py")): who.append(f"{n.split('/')[-1]}:{f.f_lineno} {f.f_code.co_name}")
            f = f.f_back
        seen.append(who); print(f"START   read {len(s) / 1e6:5.1f} MB in {d:.2f} s, by {' < '.join(who)}", flush=True)
    return r
json.loads = loads
def step(name, call):
    t, n = time.perf_counter(), len(seen)
    try: call(); said = ""
    except BaseException as e: said = f" ({type(e).__name__}: {str(e)[:120]})"
    print(f"START {name}: {time.perf_counter() - t:.1f} s, {len(seen) - n} large reads{said}", flush=True)
sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "tests")]
box = {}
def load():
    from measure._server import load_server
    box["s"] = load_server()
step("the server's module is loaded", load)
s = box["s"]
step("the knowledge base is loaded", s._ensure_kb)
ask = lambda tool, args: (lambda: asyncio.run(s.call_tool(tool, args)))
step("get_operator_info", ask("get_operator_info", {"operator_name": "Noise TOP"}))
step("get_parameter_detail", ask("get_parameter_detail", {"operator_name": "Noise TOP", "parameter_name": "type"}))
D = {"operators": [{"name": "noise1", "type": "noise", "family": "TOP", "params": {"type": "sparse"}}], "connections": []}
step("td_validate", ask("td_validate", {"design": D}))
step("td_validate again", ask("td_validate", {"design": D}))
print(f"START all: {len(seen)} large reads")
