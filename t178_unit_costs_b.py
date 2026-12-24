"""What one file costs here: made and closed, read, looked for, deleted; in a folder of the temp folder."""
import os, shutil, sys, tempfile, time
from pathlib import Path
def ms(f, items):
    t = time.perf_counter(); c = time.process_time()
    for i in items: f(i)
    n = len(items)
    return f"{(time.perf_counter() - t) / n * 1000:6.2f} ({(time.process_time() - c) / n * 1000:5.2f} cpu)"
data = b"x = 1\n" * 20
def low(p):
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_BINARY); os.write(fd, data); os.close(fd)
def short(p):
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_BINARY | os.O_SHORT_LIVED); os.write(fd, data); os.close(fd)
for r in range(int(sys.argv[1]) if len(sys.argv) > 1 else 3):
    d = Path(tempfile.mkdtemp(prefix="t178_")); n = 150
    a, b, c, e = ([d / f"{k}{i}.n" for i in range(n)] for k in "abce")
    print("write_bytes", ms(lambda p: p.write_bytes(data), a), " again", ms(lambda p: p.write_bytes(data), a),
          " os.open", ms(low, b), " short lived", ms(short, c), " no ending", ms(lambda p: p.with_suffix("").write_bytes(data), e),
          " read", ms(lambda p: p.read_bytes(), a), " exists", ms(lambda p: p.exists(), a), " mkdir", ms(lambda p: os.mkdir(str(p) + ".d"), a[:60]),
          " delete", ms(lambda p: os.unlink(p), a), "  (ms)", flush=True)
    shutil.rmtree(d)
