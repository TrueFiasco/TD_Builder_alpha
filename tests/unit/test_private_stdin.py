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
# standard input, as numpy's start-up does. argv: server_core, "private" | "shared".
_WAITING_CHILD = r"""
import os, sys, threading, time
sys.path.insert(0, sys.argv[1])
import stdio_input
source = stdio_input.take_stdin() if sys.argv[2] == "private" else sys.stdin
threading.Thread(target=source.readline, daemon=True).start()
time.sleep(0.5)
answered = threading.Event()
def ask():
    try:
        os.lseek(0, 0, os.SEEK_CUR)
    except OSError:
        pass
    answered.set()
threading.Thread(target=ask, daemon=True).start()
print("free" if answered.wait(3) else "blocked", flush=True)
os._exit(0)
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


def _ask_while_waiting(mode: str) -> str:
    """Run the waiting child with a pipe that stays open and silent."""
    proc = subprocess.Popen([sys.executable, "-c", _WAITING_CHILD, str(SERVER_CORE), mode],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        return proc.stdout.readline().strip()
    finally:
        proc.stdin.close()
        proc.stdout.close()
        try:
            proc.wait(20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


@windows_only
def test_a_waiting_read_no_longer_blocks_the_rest_of_the_process():
    assert _ask_while_waiting("private") == "free"


@windows_only
def test_the_shared_handle_really_does_block():
    """Control: without it, the test above could pass for the wrong reason."""
    assert _ask_while_waiting("shared") == "blocked"


@windows_only
def test_every_message_still_arrives_and_others_see_empty_input():
    proc = subprocess.run([sys.executable, "-c", _ECHO_CHILD, str(SERVER_CORE)],
                          input="one\ncafé\n".encode("utf-8"), stdout=subprocess.PIPE, timeout=30)
    assert proc.stdout.replace(b"\r\n", b"\n") == \
        "got one\ngot café\nleft for others: 0".encode("utf-8")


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
    monkeypatch.setattr(srv, "_ensure_kb", lambda: None)
    monkeypatch.setattr(srv.app, "run", fake_run)
    try:
        asyncio.run(srv.main())
    finally:
        sys.stdout = real_stdout
    assert seen["line"] == ("hello\n" if taken else None)
