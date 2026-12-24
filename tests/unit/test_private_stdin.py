"""The server waits for input on a handle nothing else can touch.

On Windows a read that is waiting on the client's pipe holds that pipe: any other
thread (or child program) that asks for the position of standard input waits too,
until the next message arrives. Importing numpy does exactly that, so the knowledge
base stopped loading whenever the client went quiet.

The blocking behaviour needs a real pipe with a real waiting read, so these tests
run a small child program instead of faking it.
"""
from __future__ import annotations

import asyncio
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
SERVER_CORE = REPO / "MCP" / "server_core"
sys.path.insert(0, str(SERVER_CORE))

import stdio_input  # noqa: E402

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows pipe behaviour")

# One thread waits for a line, as the server does; another asks for the position of
# standard input, as numpy's start-up does. Says "blocked" when one question has had no
# answer for two seconds, and "free" once it gets its answers. argv: server_core,
# "private" | "shared".
_WAITING_CHILD = r"""
import os, sys, threading, time
sys.path.insert(0, sys.argv[1])
import stdio_input
source = stdio_input.take_stdin() if sys.argv[2] == "private" else sys.stdin
threading.Thread(target=source.readline, daemon=True).start()
asked = [None]  # when the open question was asked
blocked, answered = threading.Event(), threading.Event()
def ask():
    for _ in range(20):  # over two seconds, so the reader is surely waiting by then
        asked[0] = time.monotonic()
        try:
            os.lseek(0, 0, os.SEEK_CUR)
        except OSError:
            pass
        asked[0] = None
        if blocked.is_set():
            break
        time.sleep(0.1)
    answered.set()
threading.Thread(target=ask, daemon=True).start()
while not answered.wait(0.05):
    since = asked[0]
    if since and time.monotonic() - since > 2 and not blocked.is_set():
        blocked.set()
        print("blocked", flush=True)
print("free", flush=True)
os._exit(0)
"""

# Starts programs of its own, as the server does for toeexpand. Results go to a file:
# pythonw.exe has no standard output, and no console either: without the flags the server
# gives its tools, Windows opens a terminal for each program, 5 to 12 s on a busy computer,
# and the 20 s were not always enough. argv: server_core, result file, python, repository.
_PARENT_CHILD = r"""
import subprocess, sys, threading
sys.path[:0] = [sys.argv[1], sys.argv[4]]
import paths, stdio_input
source = stdio_input.take_stdin()
threading.Thread(target=source.readline, daemon=True).start()
said = []
for _ in range(4):
    try:
        done = subprocess.run([sys.argv[3], "-c", "import sys; print(len(sys.stdin.read()))"],
                              capture_output=True, text=True, timeout=20,
                              creationflags=paths.td_tool_flags())
        said.append(done.stdout.strip() or done.stderr[-200:])
    except Exception as exc:
        said.append(repr(exc))
with open(sys.argv[2], "w") as f:
    f.write(",".join(said))
"""

_ECHO_CHILD = r"""
import sys
sys.path.insert(0, sys.argv[1])
import stdio_input
source = stdio_input.take_stdin()
for line in source:
    sys.stdout.buffer.write(b"got " + line.encode("utf-8"))
sys.stdout.buffer.write(b"left for others: %d" % len(sys.stdin.read()))
"""


@pytest.fixture(scope="module")
def said():
    """What the waiting child says over a pipe that stays open and silent, in each mode.
    The shared one gets a message once it says "blocked"; the private one never gets any.
    Both run at the same time: each needs its seconds of silence, and they share nothing."""
    children = {mode: subprocess.Popen(
        [sys.executable, "-c", _WAITING_CHILD, str(SERVER_CORE), mode],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for mode in ("shared", "private")}
    stuck = threading.Timer(60, lambda: [child.kill() for child in children.values()])
    stuck.start()
    try:
        shared = children["shared"]
        words = [shared.stdout.readline().strip()]
        if words == ["blocked"]:
            shared.stdin.write("a message\n")
            shared.stdin.flush()
            words.append("(a message)")
        return {"shared": words + shared.stdout.read().split(),
                "private": children["private"].stdout.read().split()}
    finally:
        stuck.cancel()
        for child in children.values():
            child.kill()
            child.communicate()


@windows_only
def test_a_waiting_read_no_longer_blocks_the_rest_of_the_process(said):
    # Without a message nothing ends a real block, so a "blocked" before the "free" is only a
    # slow computer.
    assert said["private"][-1:] == ["free"]


@windows_only
def test_the_shared_handle_really_does_block(said):
    """Control: without it, the test above could pass for the wrong reason."""
    assert said["shared"] == ["blocked", "(a message)", "free"]


@windows_only
def test_every_message_still_arrives_and_others_see_empty_input():
    proc = subprocess.run([sys.executable, "-c", _ECHO_CHILD, str(SERVER_CORE)],
                          input="one\ncafé\n".encode("utf-8"), stdout=subprocess.PIPE, timeout=30)
    assert proc.stdout.replace(b"\r\n", b"\n") == \
        "got one\ngot café\nleft for others: 0".encode("utf-8")


@windows_only
def test_a_bad_byte_spoils_one_message_not_the_connection():
    proc = subprocess.run([sys.executable, "-c", _ECHO_CHILD, str(SERVER_CORE)],
                          input=b"bad \xff\ngood\n", stdout=subprocess.PIPE, timeout=30)
    assert proc.stdout.replace(b"\r\n", b"\n") == \
        "got bad \ufffd\ngot good\nleft for others: 0".encode("utf-8")


@windows_only
@pytest.mark.parametrize("program", ["python.exe", "pythonw.exe"])
def test_child_programs_get_an_empty_input(tmp_path, program):
    exe = Path(sys.executable).with_name(program)
    if not exe.exists():
        pytest.skip(f"no {program} here")
    result = tmp_path / "said.txt"
    proc = subprocess.Popen([str(exe), "-c", _PARENT_CHILD, str(SERVER_CORE), str(result),
                             str(Path(sys.executable)), str(REPO)], stdin=subprocess.PIPE)
    try:
        for _ in range(600):
            if result.exists() and result.read_text():
                break
            time.sleep(0.1)
    finally:
        proc.stdin.close()
        proc.wait(20)
    assert result.read_text() == "0,0,0,0"


def _fake_os(**calls):
    """Stand in for `os` inside stdio_input only; replacing fd 0 fails the test."""
    def never(*_a):
        pytest.fail("touched standard input")
    return SimpleNamespace(**{"dup": never, "dup2": never, "open": never, "close": never, **calls})


def test_other_systems_keep_the_default(monkeypatch):
    monkeypatch.setattr(stdio_input, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(stdio_input, "os", _fake_os())
    assert stdio_input.take_stdin() is None


def test_no_standard_input_keeps_the_default(monkeypatch):
    def no_handle(_fd):
        raise OSError("bad file descriptor")
    monkeypatch.setattr(stdio_input, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(stdio_input, "os", _fake_os(dup=no_handle))
    assert stdio_input.take_stdin() is None


@pytest.mark.parametrize("taken", [True, False])
def test_the_server_reads_from_what_take_stdin_gives(monkeypatch, taken):
    import io
    import mcp_server as srv

    source = io.StringIO("hello\n") if taken else None
    seen = {}

    @asynccontextmanager
    async def fake_stdio_server(stdin=None, stdout=None):
        seen["line"] = await stdin.readline() if stdin is not None else None
        yield None, None

    async def fake_run(*_a, **_k):
        return None

    real_stdout = sys.stdout
    monkeypatch.setattr(srv, "take_stdin", lambda: source)
    monkeypatch.setattr(srv, "stdio_server", fake_stdio_server)
    # No warm-up thread: it would outlive this test and load the real KB under later ones.
    monkeypatch.setattr(srv, "threading", SimpleNamespace(
        Thread=lambda **_k: SimpleNamespace(start=lambda: None)))
    monkeypatch.setattr(srv.app, "run", fake_run)
    try:
        asyncio.run(srv.main())
    finally:
        sys.stdout = real_stdout
    assert seen["line"] == ("hello\n" if taken else None)
