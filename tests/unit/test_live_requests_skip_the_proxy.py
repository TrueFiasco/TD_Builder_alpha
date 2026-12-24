"""Whatever sends the bridge token talks to TouchDesigner directly, never through a proxy.

The live client and the scripts that measure a running TouchDesigner send the bridge
token and Python source over plain HTTP. An HTTP library left to itself follows a proxy
from the environment or from the Windows settings, also for 127.0.0.1, so the proxy would
receive both. Each test here runs a stand-in for TouchDesigner and one for the proxy on
this machine, points every proxy setting at the second, and looks at who was called.
"""
from __future__ import annotations

import asyncio
import http.server
import importlib.util
import json
import re
import subprocess
import sys
import threading
import types
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "made-up-token-for-this-test"
PROXY_NAMES = ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy")


class _StandIn:
    """An HTTP server on this machine that keeps what it was sent."""

    def __init__(self):
        seen = self.seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                seen.append((self.headers.get("Authorization"), body.decode("utf-8")))
                answer = json.dumps({"success": True, "data": {"stdout": '{"ok": 1}', "stderr": ""}})
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(answer.encode("utf-8"))

            def log_message(self, *args):
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        # Looks for the end every 10 ms, not every half second, so `close` need not wait.
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture()
def touchdesigner():
    server = _StandIn()
    yield server
    server.close()


@pytest.fixture(params=["environment", "windows settings"])
def proxy(request, monkeypatch):
    """A proxy that is set the one way or the other."""
    server = _StandIn()
    for name in (*PROXY_NAMES, "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    if request.param == "environment":
        monkeypatch.setenv("HTTP_PROXY", server.url)
        monkeypatch.setenv("ALL_PROXY", server.url)
    else:
        # What urllib answers for a fixed proxy of the Windows settings; the settings
        # themselves are not touched. httpx holds its own reference to the function.
        import httpx._utils

        def getproxies():
            return {"http": server.url, "https": server.url}

        monkeypatch.setattr(urllib.request, "getproxies", getproxies)
        monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host, proxies=None: False)
        monkeypatch.setattr(httpx._utils, "getproxies", getproxies)
    yield server
    server.close()


def _load(name: str, relative: str, monkeypatch, url: str):
    monkeypatch.setenv("TD_API_TOKEN", TOKEN)
    monkeypatch.setenv("TD_API_URL", url)
    path = ROOT / relative
    monkeypatch.syspath_prepend(str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def _by_live_client(monkeypatch, url):
    client = _load("t182_client", "MCP/live_client/td_live_client.py", monkeypatch, url)

    async def call():
        async with client.TDClient(url) as td:
            return await td.post("/api/td/server/exec", json={"script": "print('hello')"})

    asyncio.run(call())


def _by_census(monkeypatch, url):
    _load("t182_census", "scripts/capture_td_census.py", monkeypatch, url)._exec_in_td("print('hello')")


def _by_measurement(monkeypatch, url):
    _load("t182_measure", "scripts/measure_td_parameters.py", monkeypatch, url).run("print('hello')")


def _by_palette_harvest(monkeypatch, url):
    harvest = _load("t182_harvest", "kb_build/harvest_palette_components.py", monkeypatch, url)
    monkeypatch.setattr(harvest, "TOKEN_FILE", types.SimpleNamespace(read_text=lambda **kw: TOKEN))
    monkeypatch.setattr(harvest, "TD_API_URL", url)
    harvest._td_exec("print('hello')")


SENDERS = {"live client": _by_live_client, "census": _by_census, "measurement": _by_measurement,
           "palette harvest": _by_palette_harvest}


@pytest.mark.parametrize("sender", SENDERS)
def test_token_and_script_reach_touchdesigner_and_not_the_proxy(sender, touchdesigner, proxy, monkeypatch):
    SENDERS[sender](monkeypatch, touchdesigner.url)

    assert proxy.seen == [], "the proxy received the request"
    [(auth, body)] = touchdesigner.seen
    assert auth == f"Bearer {TOKEN}"
    assert "print('hello')" in body


def test_every_file_that_sends_the_token_rules_the_proxy_out():
    """A new script that sends the token has to say so too."""
    tracked = subprocess.run(["git", "ls-files", "*.py"], cwd=ROOT, capture_output=True, text=True)
    if tracked.returncode:
        pytest.skip("not a git checkout")
    sends = re.compile(r"""Authorization["']\]?\s*[,:=]\s*f?["']Bearer """)
    direct = re.compile(r"ProxyHandler\(\{\}\)|trust_env=False")
    senders = {}
    for name in tracked.stdout.splitlines():
        if name.startswith("tests/") or "/tests/" in name:
            continue
        text = (ROOT / name).read_text(encoding="utf-8", errors="replace")
        if sends.search(text):
            senders[name] = bool(direct.search(text)) and "urllib.request.urlopen(" not in text
    assert "MCP/live_client/td_live_client.py" in senders and len(senders) >= 4, senders
    assert [name for name, ok in senders.items() if not ok] == []
