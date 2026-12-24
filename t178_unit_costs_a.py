import asyncio, socket, threading, time
async def nothing(): pass
def ms(f, n):
    t = time.perf_counter()
    for _ in range(n): f()
    return (time.perf_counter() - t) / n * 1000
def timer():
    t = threading.Timer(600, print); t.daemon = True; t.start(); t.cancel(); t.join()
def pair():
    a, b = socket.socketpair(); a.close(); b.close()
def selector():
    loop = asyncio.SelectorEventLoop(); loop.run_until_complete(nothing()); loop.close()
one = asyncio.new_event_loop()
async def in_thread(): await asyncio.to_thread(int)
def runner():
    with asyncio.Runner() as r: r.run(nothing())
for r in range(3):
    print(f"timer thread {ms(timer, 40):6.2f}  asyncio.run {ms(lambda: asyncio.run(nothing()), 60):6.2f}  socketpair {ms(pair, 60):6.2f}  "
          f"selector loop {ms(selector, 60):6.2f}  one loop for all {ms(lambda: one.run_until_complete(nothing()), 300):6.3f}  "
          f"asyncio.run with to_thread {ms(lambda: asyncio.run(in_thread()), 30):6.2f}   (ms)", flush=True)
