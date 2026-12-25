"""Runs one live tool call against scripted replies and writes down what happened.

Shared by ``test_live_answers_recorded.py`` (which compares with the recorded
files) and ``record_live_answers.py`` (which writes them). Not a test module.

A case is a dict: ``id``, ``tool``, ``arguments``, ``replies`` (what TouchDesigner
answers, in order) and optional ``set`` (the answer limit, the error check, the
request size limit, the stall check's answer, the KB's menu hints). The call goes through
``call_live_tool``, so the argument check and the error check after an edit are
inside. The client's real ``TDClient`` talks to ``httpx.MockTransport``, so the
request as sent is seen: method, path, query, body and the read wait.

What comes out (``outcome``): every request and every pause in order, whether
the answer was a failure, and every content block. A text over ``LONG_TEXT``
bytes is kept as its hash, length, start and end; an image as its type and the
hash of its data.

Nothing here reads the bridge token or a real address: the token is a fixed test
word and the URL is a made-up host.
"""
from __future__ import annotations

import asyncio
import contextlib
import copy
import functools
import hashlib
import importlib.util
import json
import os
import sys
import types
from pathlib import Path
from unittest import mock

import httpx

REPO = Path(__file__).resolve().parents[2]
CLIENT_PY = REPO / "MCP" / "live_client" / "td_live_client.py"
FIXTURES = REPO / "tests" / "fixtures" / "live_answers"
TOOLS_JSON = FIXTURES / "tools.json"
ANSWERS_JSON = FIXTURES / "answers.json"

HOST = "http://td.invalid:9981"
LONG_TEXT = 4096
KEEP = 600                      # bytes kept from each end of a long text
DEFAULT_ANSWER_MAX_BYTES = 24 * 1024
DEFAULT_STALL = {"verdict": "busy",
                 "sentence": "The stall check says: its main thread is busy (test stand-in)."}

_REAL_ASYNC_CLIENT = httpx.AsyncClient
_SCAN_PATHS = ("/api/nodes/errors", "/api/td/server/td")
# Read tools whose own request goes to a route the error check also reads; they
# have no check, so their request is never one of its reads.
_READS_THE_SCAN_ROUTES = ("get_td_node_errors", "get_td_nodes", "get_td_info")


class Unscripted(AssertionError):
    """The client sent a request the case has no reply for."""


def load_client(path: Path = CLIENT_PY, name: str = "td_live_client_recorded"):
    """The client module, loaded by path under ``name`` (once per name)."""
    mod = sys.modules.get(name)
    if mod is None:
        spec = importlib.util.spec_from_file_location(name, str(path))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return mod


def _response(spec: dict, request: httpx.Request) -> httpx.Response:
    """One scripted reply as an httpx response (or a raised transport error)."""
    if "raise" in spec:
        cls = getattr(httpx, spec["raise"])
        raise cls(spec.get("message", ""), request=request)
    status = spec.get("status", 200)
    if "data" in spec:
        body = {"success": True, "data": spec["data"]}
        body.update(spec.get("extra") or {})
        return httpx.Response(status, json=body)
    if "error" in spec:
        body = {"success": False, "data": None, "error": spec["error"]}
        body.update(spec.get("extra") or {})
        return httpx.Response(status, json=body)
    if "json" in spec:
        return httpx.Response(status, json=spec["json"])
    return httpx.Response(status, text=spec.get("text", ""))


class _Script:
    """The stand-in TouchDesigner for one case."""

    def __init__(self, case: dict):
        self.case = case
        self.events = []
        self.replies = list(case.get("replies") or [])
        check = (case.get("set") or {}).get("check")
        self.check = check if isinstance(check, dict) else None
        self.scan_errors = list((self.check or {}).get("errors") or [])
        self.timelines = list((self.check or {}).get("timeline") or [None])
        self.unscripted = None

    def _is_scan(self, request: httpx.Request) -> bool:
        if self.check is None or request.method != "GET":
            return False
        if self.case["tool"] in _READS_THE_SCAN_ROUTES:
            return False
        path = request.url.path
        if path in _SCAN_PATHS:
            return True
        return path == "/api/nodes"     # the project listing, or a path looked up

    def handle(self, request: httpx.Request) -> httpx.Response:
        timeout = request.extensions.get("timeout") or {}
        body = request.content.decode("utf-8") if request.content else None
        self.events.append({
            "method": request.method,
            "url": request.url.raw_path.decode("ascii"),
            "body": body,
            "read_timeout": timeout.get("read"),
        })
        if self._is_scan(request):
            asked = request.url.params.get("parentPath")
            if request.url.path == "/api/td/server/td":     # the last one again when used up
                timeline = self.timelines.pop(0) if len(self.timelines) > 1 else self.timelines[0]
                spec = {"data": {"timeline": timeline} if timeline else {}}
            elif asked in (self.check.get("nowhere") or ()):
                spec = {"error": f"Parent node not found at path: {asked}"}
            elif request.url.path == "/api/nodes":
                spec = self.check.get("listing") or {"data": {"nodes": []}}
            elif self.scan_errors:
                spec = self.scan_errors.pop(0) if len(self.scan_errors) > 1 else self.scan_errors[0]
            else:
                spec = {"data": {"errors": [], "warnings": []}}
            return _response(spec, request)
        if not self.replies:
            self.unscripted = f"{request.method} {request.url.raw_path.decode('ascii')}"
            raise Unscripted(self.unscripted)
        return _response(self.replies.pop(0), request)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _block(block) -> dict:
    kind = getattr(block, "type", None)
    if kind == "image":
        raw = (block.data or "").encode("utf-8")
        return {"type": "image", "mimeType": block.mimeType, "sha256": _digest(raw),
                "chars": len(block.data or "")}
    text = getattr(block, "text", "")
    raw = text.encode("utf-8")
    if len(raw) <= LONG_TEXT:
        return {"type": kind, "text": text}
    return {"type": kind, "sha256": _digest(raw), "bytes": len(raw),
            "start": raw[:KEEP].decode("utf-8", errors="ignore"),
            "end": raw[-KEEP:].decode("utf-8", errors="ignore")}


def input_digest(case: dict) -> str:
    """A short hash of what goes into a case, so an edited case shows up."""
    blob = json.dumps({k: case.get(k) for k in ("tool", "arguments", "replies", "set")},
                      sort_keys=True, ensure_ascii=False, default=repr)
    return _digest(blob.encode("utf-8"))[:16]


@contextlib.contextmanager
def _pinned(live, script: _Script, settings: dict):
    """Everything outside the client that an answer could depend on, fixed."""
    env = {
        "TD_API_TOKEN": "recorded-test-token",
        "TD_LIVE_ERROR_CHECK": "1" if settings.get("check") else "0",
        "TD_API_TOKEN_FILE": None,
        "TD_BUILDER_LIVE_MAX_REQUEST_BYTES": None,
    }
    if settings.get("max_request_bytes"):
        env["TD_BUILDER_LIVE_MAX_REQUEST_BYTES"] = str(settings["max_request_bytes"])
    stall = settings.get("stall", DEFAULT_STALL)

    def diagnose(url, stage="timeout", **_kwargs):
        script.events.append({"stall_check": stage})
        if stall is None:
            raise RuntimeError("the stall check could not run (test stand-in)")
        return types.SimpleNamespace(**stall)

    async def sleep(seconds, *args, **kwargs):
        script.events.append({"pause": seconds})

    transport = httpx.MockTransport(script.handle)
    with contextlib.ExitStack() as stack:
        stack.enter_context(_environment(env))
        stack.enter_context(mock.patch.object(live, "TD_API_URL", HOST))
        # The component has answered before: the question before the first call is no part of
        # a tool's exchange (test_who_is_on_the_port.py).
        listeners = settings.get("listeners")       # the programs a case puts on the port
        pids = frozenset(range(len(listeners))) if listeners else None
        stack.enter_context(mock.patch.object(live.port_check, "_ANSWERED", {HOST: pids}))
        stack.enter_context(mock.patch.object(
            live, "ANSWER_MAX_BYTES", settings.get("answer_max_bytes", DEFAULT_ANSWER_MAX_BYTES)))
        stack.enter_context(mock.patch.object(
            live.httpx, "AsyncClient", functools.partial(_REAL_ASYNC_CLIENT, transport=transport)))
        stack.enter_context(mock.patch.object(live.td_stall_probe, "diagnose", diagnose))
        # No question to the Windows of the computer that records or tests; the programs on
        # the port are the case's own (ticket 318).
        stack.enter_context(mock.patch.object(live.td_stall_probe, "_system", lambda: None))
        if listeners:
            stack.enter_context(mock.patch.object(
                live.td_stall_probe, "who_listens",
                lambda url: live.td_stall_probe.Listeners(9981, "", pids, list(listeners))))
        stack.enter_context(mock.patch.object(live.secrets, "token_hex", lambda n=4: "5c1d0a7e"))
        stack.enter_context(mock.patch.object(live.asyncio, "sleep", sleep))
        # What the installed KB knows about menus (ticket 108): none, or the case's own
        # table. A client older than that has no such function.
        stack.enter_context(mock.patch.object(
            live, "_menu_hints", lambda: copy.deepcopy(settings.get("menu_hints") or {}),
            create=True))
        yield


def _set(values: dict):
    for name, value in values.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


@contextlib.contextmanager
def _environment(values: dict):
    """These variables set, or taken out (None), and at the end as they were before.

    ``mock.patch.dict`` does it by taking out and putting back every variable there is, twice
    a case: 300,000 calls of the system in a run of the quick lane (ticket 178)."""
    before = {name: os.environ.get(name) for name in values}
    try:
        _set(values)
        yield
    finally:
        _set(before)


def run_case(live, case: dict) -> dict:
    """Run one case on the given client module; return its outcome."""
    script = _Script(case)
    settings = case.get("set") or {}
    outcome = {"input": input_digest(case)}
    with _pinned(live, script, settings):
        try:
            content = asyncio.run(live.call_live_tool(case["tool"], case.get("arguments")))
        except Exception as exc:  # noqa: BLE001 - a raise is an outcome too
            outcome["events"] = script.events
            outcome["raised"] = f"{type(exc).__name__}: {exc}"
            content = None
    if script.unscripted:
        raise Unscripted(f"case {case['id']}: no reply scripted for {script.unscripted}")
    if content is not None:
        outcome["events"] = script.events
        outcome["failure"] = isinstance(content, live.LiveFailure)
        outcome["content"] = [_block(b) for b in content]
    if script.replies:
        outcome["replies_not_used"] = len(script.replies)
    return outcome


def describe_tools(live) -> dict:
    """The tool list as a session sees it, and the lists derived from it."""
    tools = []
    for tool in live.TD_LIVE_TOOLS:
        ann = tool.annotations
        tools.append({
            "name": tool.name,
            "description": tool.description,
            "inputSchema": tool.inputSchema,
            "annotations": {
                "readOnlyHint": ann.readOnlyHint,
                "destructiveHint": ann.destructiveHint,
                "idempotentHint": ann.idempotentHint,
            },
        })
    return {
        "tools": tools,
        "handlers": sorted(live.TD_LIVE_HANDLERS),
        "argument_aliases": live.ARGUMENT_ALIASES,
        "argument_hints": live._ARGUMENT_HINTS,
        "error_check_tools": sorted(live.ERROR_CHECK_TOOLS),
    }


def dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"
