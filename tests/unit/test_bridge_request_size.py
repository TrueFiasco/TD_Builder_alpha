"""A request over a stated size is refused before anything runs (ticket 36).

Two places:

* The webserver component (``MCP/td-webserver/modules/utils/request_limit.py``,
  used by the API controller first thing): HTTP 413 naming the size and the limit;
  no route, no script. The controller leg runs in a child process (see
  ``test_webserver_standalone_boot.py``); here the policy module, loaded by path.
* The live client: a body over the same limit is not sent at all, so an older
  component (which has no limit) is protected too.

No TouchDesigner needed.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import httpx
import pytest

REPO = Path(__file__).resolve().parents[2]
LIMIT_PY = REPO / "MCP" / "td-webserver" / "modules" / "utils" / "request_limit.py"
LIVE_PY = REPO / "MCP" / "live_client" / "td_live_client.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


limit = _load("td_request_limit_under_test", LIMIT_PY)
live = _load("td_live_client_request_size", LIVE_PY)


@pytest.fixture(autouse=True)
def no_override(monkeypatch):
    monkeypatch.delenv(limit.MAX_REQUEST_ENV, raising=False)


# --- the component's policy -------------------------------------------------------

def test_the_documented_name_and_default():
    assert limit.MAX_REQUEST_ENV == "TD_BUILDER_LIVE_MAX_REQUEST_BYTES"
    # 8 MiB: over 1000 times the largest of 22,675 recorded live tool calls (7,663 bytes).
    assert limit.max_request_bytes() == 8 * 1024 * 1024


@pytest.mark.parametrize("raw,expected", [
    ("1000", 1000), (" 2048 ", 2048), ("0", 8 * 1024 * 1024), ("-5", 8 * 1024 * 1024),
    ("lots", 8 * 1024 * 1024), ("", 8 * 1024 * 1024), ("1.5", 8 * 1024 * 1024),
])
def test_the_override_is_read_on_every_call(monkeypatch, raw, expected):
    monkeypatch.setenv(limit.MAX_REQUEST_ENV, raw)
    assert limit.max_request_bytes() == expected


@pytest.mark.parametrize("request_dict,size", [
    ({"data": b"x" * 10}, 10),
    ({"data": "é" * 10}, 20),                       # counted in UTF-8 bytes
    ({"body": "abc", "data": b""}, 3),
    ({"data": {"script": "x"}}, len(json.dumps({"script": "x"}))),
    ({}, 0), ("not a dict", 0), ({"data": None}, 0),
])
def test_body_size_as_touchdesigner_hands_it_over(request_dict, size):
    assert limit.request_bytes(request_dict) == size


def test_within_the_limit_is_not_refused(monkeypatch):
    monkeypatch.setenv(limit.MAX_REQUEST_ENV, "100")
    assert limit.refusal({"data": b"x" * 100}) is None


def test_over_the_limit_is_refused_naming_size_limit_and_the_way_out(monkeypatch):
    monkeypatch.setenv(limit.MAX_REQUEST_ENV, "100")
    why = limit.refusal({"data": b"x" * 101})
    assert "101 bytes" in why and "100-byte limit" in why
    assert "Nothing was run" in why
    assert limit.MAX_REQUEST_ENV in why


# --- the client -------------------------------------------------------------------

class _Transport(httpx.AsyncBaseTransport):
    def __init__(self):
        self.sent = []

    async def handle_async_request(self, request):
        self.sent.append(request)
        return httpx.Response(200, json={"success": True, "data": {"result": 1}})


def _client(monkeypatch, transport):
    real = httpx.AsyncClient

    def make(**kw):
        kw["transport"] = transport
        return real(**kw)

    monkeypatch.setattr(live.httpx, "AsyncClient", make)


def test_client_does_not_send_a_body_over_the_limit(monkeypatch):
    monkeypatch.setenv(live.MAX_REQUEST_ENV, "200")
    transport = _Transport()
    _client(monkeypatch, transport)
    out = asyncio.run(live.execute_python_script({"script": "x = 1\n" * 100}))
    assert isinstance(out, live.LiveFailure)
    text = out[0].text
    assert "200-byte limit" in text and "not sent" in text
    assert live.MAX_REQUEST_ENV in text
    assert transport.sent == []


def test_client_sends_a_normal_body(monkeypatch):
    transport = _Transport()
    _client(monkeypatch, transport)
    out = asyncio.run(live.execute_python_script({"script": "result = 1"}))
    assert not isinstance(out, live.LiveFailure)
    assert len(transport.sent) == 1


_TEXTS = {"japanese": "\u65e5\u672c\u8a9e" * 300, "emoji": "\U0001f642" * 200,
          "plain": "x = 1\n" * 300}


def _calls(text):
    return {
        "execute_python_script": {"script": text},                                     # POST
        "update_td_node_parameters": {"node_path": "/a", "properties": {"text": text}},  # PATCH
    }


@pytest.mark.parametrize("tool", ["execute_python_script", "update_td_node_parameters"])
@pytest.mark.parametrize("text", sorted(_TEXTS))
def test_the_client_counts_the_bytes_it_really_sends(monkeypatch, tool, text):
    """A body is counted as it goes out: Japanese text was counted at twice its size, so it
    was refused at half the limit. One byte less than the body is over, its size is not."""
    transport = _Transport()
    _client(monkeypatch, transport)
    monkeypatch.setattr(live.secrets, "token_hex", lambda n=4: "5c1d0a7e")
    call = getattr(live, tool)
    asyncio.run(call(_calls(_TEXTS[text])[tool]))
    size = len(transport.sent[0].content)
    assert int(transport.sent[0].headers["content-length"]) == size

    monkeypatch.setenv(live.MAX_REQUEST_ENV, str(size))
    asyncio.run(call(_calls(_TEXTS[text])[tool]))
    assert len(transport.sent) == 2, "a body of exactly the limit is sent"

    monkeypatch.setenv(live.MAX_REQUEST_ENV, str(size - 1))
    out = asyncio.run(call(_calls(_TEXTS[text])[tool]))
    assert len(transport.sent) == 2 and isinstance(out, live.LiveFailure)
    assert f"This request is {size:,} bytes, over the {size - 1:,}-byte limit" in out[0].text


def test_client_and_component_use_the_same_name_and_default():
    assert live.MAX_REQUEST_ENV == limit.MAX_REQUEST_ENV
    assert live.DEFAULT_MAX_REQUEST_BYTES == limit.DEFAULT_MAX_REQUEST_BYTES


def test_a_413_from_the_component_is_shown_with_its_reason():
    body = {"success": False, "data": None, "error": "Request refused: its body is 9 bytes, "
            "over the 8-byte limit of this TouchDesigner MCP webserver. Nothing was run."}
    resp = httpx.Response(413, json=body)
    text = live._status_message(resp)
    assert "413" in text and "8-byte limit" in text and "Nothing was run" in text
