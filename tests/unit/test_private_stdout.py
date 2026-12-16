"""A print() anywhere in the server cannot land between its answers.

Standard output carries the protocol: one JSON message per line. The knowledge-base
and search modules print progress, and a single such line during a call breaks the
client's connection. The server therefore keeps the real output to itself for as long
as it runs. This starts the real server's main() with a tool handler that prints.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

_NOISY_SERVER = r"""
import asyncio, sys
sys.path.insert(0, sys.argv[1])
import bootstrap
bootstrap.setup()
import mcp_server as m
async def noisy(name, arguments):
    print("PLANTED LINE")
    sys.stdout.write("PLANTED WRITE\\n")
    return [m.TextContent(type="text", text="caf\u00e9")]
m._dispatch_tool = noisy
m._ensure_kb = lambda *a, **k: None
asyncio.run(m.main())
"""


def _message(**fields) -> str:
    return json.dumps({"jsonrpc": "2.0", **fields}) + "\n"


def test_a_print_during_a_call_never_reaches_the_client(tmp_path):
    env = dict(os.environ, TD_API_URL="http://127.0.0.1:9",
               TD_BUILDER_USER_DIR=str(tmp_path), PYTHONIOENCODING="utf-8",
               PYTHONPATH=os.pathsep.join([str(REPO), str(REPO / "MCP" / "server_core")]))
    proc = subprocess.Popen([sys.executable, "-c", _NOISY_SERVER, str(REPO)], env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)
    ask = (_message(id=1, method="initialize", params={
               "protocolVersion": "2024-11-05", "capabilities": {},
               "clientInfo": {"name": "t", "version": "0"}})
           + _message(method="notifications/initialized")
           + _message(id=2, method="tools/call",
                      params={"name": "get_server_info", "arguments": {}}))
    proc.stdin.write(ask.encode("utf-8"))
    proc.stdin.flush()
    lines = []
    try:
        while True:
            line = proc.stdout.readline().decode("utf-8")
            assert line, "server ended early: " + proc.stderr.read().decode("utf-8", "replace")[-800:]
            lines.append(line)
            if '"id":2' in line.replace(" ", ""):
                break
    finally:
        try:
            err = proc.communicate(timeout=20)[1]      # also closes its input
        except subprocess.TimeoutExpired:
            proc.kill()
            err = proc.communicate()[1]
    answers = [json.loads(line) for line in lines]      # every line is a message
    assert answers[-1]["result"]["content"][0]["text"] == "café"
    assert b"PLANTED LINE" in err and b"PLANTED WRITE" in err
