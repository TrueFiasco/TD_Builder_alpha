"""
TouchDesigner Live Client - HTTP Client for TD WebServer DAT

Provides async HTTP client and MCP tool implementations for visual feedback
and TD CRUD operations. Communicates with TouchDesigner via WebServer DAT.

Author: FELIX (Feature Engineer) - Consolidated from TypeScript MCP
Date: 2024-12-27
"""

import os
import re
import sys
import json
import secrets
import contextvars
import fnmatch
import difflib
import asyncio
import importlib.util
import httpx
from pathlib import Path
from typing import Sequence, Dict, Any, List, Optional, Union
from mcp.types import Tool, TextContent, ImageContent, ToolAnnotations

# Configuration
TD_API_URL = os.environ.get("TD_API_URL", "http://127.0.0.1:9981")


def _load_stall_probe():
    """td_stall_probe sits beside this file; load it by path, once, under its own
    name, because this module is itself often loaded by path (live_server, tests)."""
    mod = sys.modules.get("td_stall_probe")
    if mod is None:
        spec = importlib.util.spec_from_file_location(
            "td_stall_probe", Path(__file__).resolve().with_name("td_stall_probe.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    return mod


td_stall_probe = _load_stall_probe()

# Shared-secret auth. These env names + the token-file location MUST match the TD
# side (MCP/td-webserver/modules/utils/auth.py); kept as constants so a rename is
# a one-line change on both sides.
TD_API_TOKEN_ENV = "TD_API_TOKEN"
TD_API_TOKEN_FILE_ENV = "TD_API_TOKEN_FILE"


def _default_token_path() -> Path:
    override = os.environ.get(TD_API_TOKEN_FILE_ENV)
    if override and override.strip():
        return Path(override.strip())
    return Path.home() / ".td_builder" / "api_token"


def _resolve_token() -> Optional[str]:
    """Resolve the shared secret: TD_API_TOKEN env → token file (per request, so a
    token generated after this client started is still picked up).

    NEVER raises: any file-read error returns None. An exception in
    TDClient.__aenter__ would surface as a non-graceful "Error: ..." string that
    does not match the TD-down acceptance check, breaking the graceful path.
    """
    env = os.environ.get(TD_API_TOKEN_ENV)
    if env and env.strip():
        return env.strip()
    try:
        path = _default_token_path()
        if path.exists():
            tok = path.read_text(encoding="utf-8").strip()
            if tok:
                return tok
    except OSError:
        pass
    return None


_TLS_CONTEXT = None


def _tls_context():
    """One TLS context for every TDClient in this process. httpx builds a new one for
    each client by loading the whole certificate bundle, about 450 ms on Windows, and
    every live call makes a new client; TouchDesigner is reached over plain HTTP, where
    the context is never used. Certificates are still checked for an https URL."""
    global _TLS_CONTEXT
    if _TLS_CONTEXT is None:
        _TLS_CONTEXT = httpx.create_ssl_context()
    return _TLS_CONTEXT


# Largest request body sent (ticket 36). Mirrors the webserver component's limit
# (MCP/td-webserver/modules/utils/request_limit.py): same variable, same default,
# so a body the component would refuse is not sent, and an older component (which
# has no limit) is protected too.
MAX_REQUEST_ENV = "TD_BUILDER_LIVE_MAX_REQUEST_BYTES"
DEFAULT_MAX_REQUEST_BYTES = 8 * 1024 * 1024


def _max_request_bytes() -> int:
    raw = os.environ.get(MAX_REQUEST_ENV, "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return DEFAULT_MAX_REQUEST_BYTES


class RequestTooLarge(Exception):
    """A request body over the limit; raised before anything is sent."""


def _check_request_size(body) -> None:
    size = len(json.dumps(body).encode("utf-8"))
    limit = _max_request_bytes()
    if size > limit:
        raise RequestTooLarge(
            f"This request is {size:,} bytes, over the {limit:,}-byte limit, so it was "
            "not sent to TouchDesigner and nothing ran. Send less (a script that reads "
            "a file from disk instead of carrying the data), or raise the limit with "
            f"{MAX_REQUEST_ENV} (set it for this server and in TouchDesigner's "
            "environment)."
        )


class TDClient:
    """Async HTTP client for TouchDesigner WebServer DAT"""

    def __init__(self, base_url: str = None, read_timeout: float = 20.0):
        self.base_url = base_url or TD_API_URL
        self._read_timeout = read_timeout
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self):
        headers = {}
        token = _resolve_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(self._read_timeout, connect=5.0),
            headers=headers or None,
            verify=_tls_context(),
        )
        return self

    async def __aexit__(self, *args):
        if self._client:
            await self._client.aclose()

    async def get(self, endpoint: str, params: dict = None) -> httpx.Response:
        return _answered(await self._client.get(endpoint, params=params))

    async def post(self, endpoint: str, json: dict = None) -> httpx.Response:
        _check_request_size(json)
        return _answered(await self._client.post(endpoint, json=json))

    async def patch(self, endpoint: str, json: dict = None) -> httpx.Response:
        _check_request_size(json)
        return _answered(await self._client.patch(endpoint, json=json))

    async def delete(self, endpoint: str, params: dict = None) -> httpx.Response:
        return _answered(await self._client.delete(endpoint, params=params))


# The HTTP status of the last answer TouchDesigner gave in this call (None: no answer).
# call_live_tool reads it to tell an edit that reached TouchDesigner from one that
# did not, without looking inside the handlers.
_LAST_STATUS: contextvars.ContextVar = contextvars.ContextVar("td_live_last_status", default=None)


def _answered(response: httpx.Response) -> httpx.Response:
    _LAST_STATUS.set(response.status_code)
    return response


def _answer_budget(env_name: str, default: int) -> int:
    """Read an int byte budget from the environment, ignoring blank/garbage values."""
    raw = os.environ.get(env_name, "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    return default


# One budget for an answer a session must be able to read in full: the same env var
# and default as the offline server's ANSWER_MAX_BYTES (MCP/server_core/mcp_server.py).
# Mirrored, not imported: live_server.py does not put server_core on sys.path, so
# output_budget is not importable here. Measured in UTF-8 bytes.
ANSWER_MAX_BYTES = _answer_budget("TD_ANSWER_MAX_BYTES", 24 * 1024)
# The end of a cut answer is kept too (an error often sits there), but only a little.
_ANSWER_TAIL_BYTES = 2048


def _utf8_head(data: bytes, n: int) -> str:
    return data[:max(n, 0)].decode("utf-8", errors="ignore")


def _utf8_tail(data: bytes, n: int) -> str:
    return data[len(data) - max(n, 0):].decode("utf-8", errors="ignore") if n > 0 else ""


_SCRIPT_CUT_ADVICE = (
    "Print less (counts, a sample, the lines you need), or write the output to a "
    "file in the script and read the part you need."
)


# Ticket 68: two answers are JSON (a method's result, a class's members). Cut in the
# middle they no longer parse, and "print less" is no advice for a method call.
_JSON_CUT_NOTE = "The JSON above is cut in the middle, so it does not parse: read it as text. "
_METHOD_CUT_ADVICE = _JSON_CUT_NOTE + (
    "For less, call the method in execute_python_script and return only the part you "
    "need (a count, a slice, the names)."
)


def _cut_answer(text: str, max_bytes: int = None, advice: str = _SCRIPT_CUT_ADVICE) -> str:
    """Keep an answer under the budget: the start, a short end, and a note.

    Unchanged when it fits. Otherwise the middle is cut and the answer says how many
    bytes were cut and what to do instead (``advice``; by default the script tool's:
    print less, or write to a file).
    """
    if max_bytes is None:
        max_bytes = ANSWER_MAX_BYTES
    data = text.encode("utf-8")
    total = len(data)
    if total <= max_bytes:
        return text
    tail_n = min(_ANSWER_TAIL_BYTES, max_bytes // 8)

    def notes(cut: int):
        marker = f"\n\n[... {cut} bytes cut here ...]\n\n"
        footer = (
            f"\n\n✂️ This answer was {total} bytes, over the {max_bytes}-byte answer "
            f"limit (TD_ANSWER_MAX_BYTES), so {cut} bytes were cut from the middle; the "
            f"start and the end are shown. {advice}"
        )
        return marker, footer

    # Size the note with the widest number it can report (cut <= total).
    marker, footer = notes(total)
    room = max_bytes - len(marker.encode("utf-8")) - len(footer.encode("utf-8"))
    tail_n = min(tail_n, max(room, 0))
    head = _utf8_head(data, room - tail_n)
    tail = _utf8_tail(data, tail_n)
    marker, footer = notes(total - len(head.encode("utf-8")) - len(tail.encode("utf-8")))
    out = head + marker + tail + footer
    # A tiny budget cannot hold the note; never exceed it.
    if len(out.encode("utf-8")) > max_bytes:
        out = _utf8_head(out.encode("utf-8"), max_bytes)
    return out


def _connection_error_message() -> str:
    return (
        "TouchDesigner not running or WebServer DAT not active.\n\n"
        f"Expected: TD WebServer on {TD_API_URL}\n\n"
        "To enable visual feedback:\n"
        "1. Open TouchDesigner\n"
        "2. Import mcp_webserver_base.tox into your project\n"
        "3. The WebServer DAT will listen on port 9981"
    )


def _stall_stage(exc: BaseException) -> Optional[str]:
    """Which failure the stall check should explain, or None for no check."""
    if isinstance(exc, httpx.ConnectError):
        return "refused"
    if isinstance(exc, httpx.ConnectTimeout):
        return "connect"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.TransportError) and not isinstance(
            exc, (httpx.UnsupportedProtocol, httpx.LocalProtocolError)):
        return "lost"
    return None


def _script_note(script: bool, verdict: Optional[str], script_id: Optional[str] = None) -> str:
    """After a script call: it may still run. Not after TouchDesigner closed or
    crashed, where that advice is wrong. With ``script_id`` (execute_python_script)
    the webserver keeps the script's result under that id, so say where to collect
    it; a method call has no kept result and keeps the older sentence."""
    if not script or verdict in ("closed", "gone"):
        return ""
    if script_id:
        return (" The script may still be running or may have finished. Do not run it "
                f"again: once TouchDesigner answers, `get_mutation_status(script_id=\"{script_id}\")` "
                "returns its result and printed output.")
    return (" The script may still be running or may have finished. Call "
            "`get_mutation_status` before running it again.")


def _exception_message(exc: BaseException, read_timeout: float = 20.0, script: bool = False,
                       diagnosis=None, script_id: Optional[str] = None) -> str:
    """Turn an exception from a live call into a sentence that says what to do.

    Never returns an empty or bare ``Error:`` line: httpx timeouts carry an empty
    message, so the exception CLASS NAME is always included. Pure: ``diagnosis`` is
    the stall check's answer (td_stall_probe.Diagnosis) when one was run; without
    it the text is the one from before the check existed.
    """
    if isinstance(exc, RequestTooLarge):
        return f"Error (RequestTooLarge): {exc}"
    name = type(exc).__name__
    verdict = getattr(diagnosis, "verdict", None)
    said = getattr(diagnosis, "sentence", "") or ""
    if isinstance(exc, httpx.ConnectError):
        text = _connection_error_message()
        return f"{text}\n\n{said}" if said else text
    if isinstance(exc, httpx.TimeoutException):
        secs = f"{read_timeout:g}"
        if isinstance(exc, httpx.ConnectTimeout):
            text = (
                f"Error ({name}): could not open a connection to TouchDesigner at "
                f"{TD_API_URL} within 5 s. TouchDesigner may be starting up, frozen, "
                "or something else is holding the port."
            )
            return f"{text} {said} Do not retry in a loop." if said else (
                text + " Do not retry in a loop.")
        guesses = ("Its main thread is busy, a dialog is open, the window is "
                   "minimized, or cooking is switched off.")
        if not said:
            reason = guesses
        elif verdict == "cannot_look":
            reason = f"{guesses} {said}"
        else:
            reason = said
        text = (
            f"Error ({name}): TouchDesigner accepted the connection but did not answer "
            f"in {secs} s. {reason} Do not retry in a loop."
        )
        return text + _script_note(script, verdict, script_id)
    detail = str(exc).strip()
    if said and _stall_stage(exc) == "lost":
        lost = f"Error ({name}): the connection to TouchDesigner was lost during the call"
        lost += f" ({detail})." if detail else "."
        return f"{lost} {said} Do not retry in a loop." + _script_note(script, verdict, script_id)
    return f"Error ({name}): {detail}" if detail else f"Error ({name}): no further detail from the exception."


async def _failure_message(exc: BaseException, read_timeout: float = 20.0,
                           script: bool = False, script_id: Optional[str] = None) -> str:
    """The one place a failed live call is explained. When TouchDesigner refused,
    timed out or dropped the connection, run the stall check off the event loop
    (the server keeps serving) and name the reason. A failing check gives the old
    text."""
    diagnosis = None
    stage = _stall_stage(exc)
    if stage is not None:
        try:
            diagnosis = await asyncio.to_thread(td_stall_probe.diagnose, TD_API_URL, stage=stage)
        except Exception:
            diagnosis = None
    return _exception_message(exc, read_timeout=read_timeout, script=script, diagnosis=diagnosis,
                              script_id=script_id)


def _status_message(response: httpx.Response) -> str:
    """Turn a non-200 response into a sentence that carries the status code."""
    code = response.status_code
    body = (response.text or "").strip()
    if code == 401:
        return (
            "TD Error (401): TouchDesigner refused the request as unauthorized. Either the "
            "token is wrong (TD_API_TOKEN / ~/.td_builder/api_token does not match the one "
            "TouchDesigner holds) or cooking is switched off in TouchDesigner, which "
            "presents as a failed login."
            + (f" Body: {body}" if body else "")
        )
    if code == 413:
        try:
            said = (json.loads(body) or {}).get("error")
        except ValueError:
            said = None
        return f"TD Error (413): {said or body or 'the request was too large.'}"
    if code == 404:
        has_json_error = False
        if body:
            try:
                parsed = json.loads(body)
                has_json_error = isinstance(parsed, dict) and bool(parsed.get("error") or parsed.get("message"))
            except ValueError:
                has_json_error = False
        if not has_json_error:
            return (
                "TD Error (404): the webserver component is loaded but its Python modules "
                "were not found. The `.tox` must sit beside its `modules` folder."
                + (f" Body: {body}" if body else "")
            )
    return f"TD Error ({code}): {body}" if body else f"TD Error ({code}): empty response body."


def _why(data: dict) -> str:
    """The reason a live answer could not be shown. TouchDesigner's own error when
    it sent one; for ``success: true`` with nothing in it, say that."""
    error = data.get("error") if isinstance(data, dict) else None
    if error:
        return str(error)
    if isinstance(data, dict) and data.get("success"):
        return (
            "TouchDesigner said the call worked but sent no result back, so there is "
            "nothing to show. The webserver component in the project may not match "
            "this client: call get_td_info and compare its MCP API version."
        )
    return "TouchDesigner gave no reason."


_UNBOUND_NAME = re.compile(r"Script execution failed: name '(\w+)' is not defined")


def _script_failure(error: str) -> str:
    """A failed script's error, with one line added under the first when it failed
    on ``name 'X' is not defined``. Each script runs in a fresh namespace, so a
    module imported by an earlier call is not there; seen as ``np`` used with no
    ``import numpy as np`` (ticket 70). Any other error is returned unchanged."""
    m = _UNBOUND_NAME.match(error)
    if not m:
        return error
    first, nl, rest = error.partition("\n")
    hint = (f"`{m[1]}` is not bound in this script. A script starts with only "
            "TouchDesigner's own names (`op`, `td`, `app`, ...) and keeps nothing from an "
            "earlier call: import a module at the top of the script (`import numpy as np`), "
            "or check the spelling.")
    return f"{first}\n{hint}{nl}{rest}"


class LiveFailure(list):
    """The content of a live answer that FAILED: what was asked did not happen, or
    happened only in part. A plain list of content blocks (callers that index it keep
    working); the type is the failure flag. It is set where the failure is known
    (a refused or unanswered request, ``success: false`` from TouchDesigner, an
    argument refused here), never guessed from the words of the text.
    ``live_server.call_tool`` turns it into an MCP error result (``isError``)."""


def _fail(text: str) -> LiveFailure:
    return LiveFailure([TextContent(type="text", text=text)])


class LiveToolError(Exception):
    """Raised by ``live_server.call_tool`` for a ``LiveFailure``. The MCP library
    answers a raised exception with ``isError: true`` and ``str(exception)`` as the
    one text block, unchanged; that works on every ``mcp`` release below 2, where
    returning a ``CallToolResult`` does not. ``is_tool_error`` lets an in-process
    caller (tests/measure/probe.py) tell it from a crash."""

    is_tool_error = True


def _normalise_top_resolution(value):
    """capture_top_output size: a whole number (longest side) or "original".

    Returns the string the server route takes, or raises ValueError with a sentence.
    The three older strings ("256", "512", "1024") keep working.
    """
    if value is None or value == "original":
        return "original"
    if isinstance(value, bool):
        raise ValueError
    if isinstance(value, int):
        if value > 0:
            return str(value)
        raise ValueError
    if isinstance(value, str) and value.isdigit() and int(value) > 0:
        return str(int(value))
    raise ValueError


def _top_capture_size_note(img_data: dict) -> str:
    """capture_top_output: name the original size beside the delivered one.

    Older webservers send no original size (and never scaled), so nothing is added.
    """
    ow, oh = img_data.get("original_width"), img_data.get("original_height")
    if ow is None or oh is None:
        return ""
    if img_data.get("scaled"):
        return f" (scaled from the original {ow}x{oh})"
    asked = img_data.get("requested_resolution")
    if asked not in (None, "original"):
        return f" (the original size: {asked} is not smaller than {ow}x{oh}, and captures are never enlarged)"
    return " (the original size)"


def _restore_point_note(data: dict) -> str:
    """OBS-1 (D3): a one-line warning appended to a mutator's rendered result when
    the pre-mutation restore point was NOT taken (skipped = untitled project;
    unavailable = copy failed). The mutation already happened, so this is the
    condition under which the user should act. Mirrors the get_td_info rendering.
    Returns "" when the restore point is fine (ok / not_run) or absent.
    """
    rp = data.get("restorePoint")
    if not isinstance(rp, dict):
        return ""
    status = rp.get("status")
    if status not in ("skipped", "unavailable"):
        return ""
    if status == "skipped":
        # R3: the implicit restore point is once-per-process and never re-arms, so
        # "save to enable restore points" would be false mid-session. The working
        # remedy is an EXPLICIT checkpoint: save once, then call save_td_project.
        return (
            "\n\n⚠️ Restore point unavailable (project never saved to disk) — ask "
            "the artist to save once (Ctrl+S), then call save_td_project to create "
            "a checkpoint. This edit proceeded without a rollback point."
        )
    detail = rp.get("detail")
    return (
        f"\n\n⚠️ Restore point **unavailable**"
        f"{f' ({detail})' if detail else ''} — this edit proceeded without a "
        "rollback point."
    )


def _undo_note(data) -> str:
    """Whether Ctrl+Z in TouchDesigner takes this edit back. Since MCP API 1.9.0 the
    webserver makes each edit one undo step and says so in ``undo``; this note is
    written only when the edit is NOT one: a component older than this client
    (it sends no ``undo``), the step switched off, or the block failed. An edit that
    is a step, or that changed nothing undoable (a script that only reads), gets no
    note."""
    if not isinstance(data, dict):
        return ""
    if "undo" not in data:
        return (
            "\nNot undoable: this webserver component is older than this client (MCP API "
            "before 1.9.0), so Ctrl+Z in TouchDesigner does not take this edit back. Swap "
            "in the current mcp_webserver_base.tox to make each edit one undo step."
        )
    undo = data.get("undo")
    if not isinstance(undo, dict) or undo.get("recorded") is not False:
        return ""
    why = undo.get("why")
    if why == "off":
        return ("\nNot an undo step: TD_BUILDER_LIVE_UNDO switches undo steps off in "
                "TouchDesigner's environment.")
    if why == "touchdesigner_off":
        return ("\nNot an undo step: undo is switched off in TouchDesigner "
                "(ui.undo.globalState is False).")
    if why == "no_undo":
        return "\nNot an undo step: this TouchDesigner gives scripts no undo."
    if why == "error":
        return f"\nNot an undo step: the undo block failed ({undo.get('error') or 'no detail'})."
    return ""


_FOLLOW_HOW = ("the Follow Agent toggle on the webserver component's parameters; "
               "no restart needed")


def _follow_row(info: dict) -> str:
    """Ticket 50 (MCP API 1.13.0): whether the network editor follows the agent."""
    state = info.get("followAgent")
    if state == "on":
        return f"| Follow agent | on: the network editor moves to each node edited ({_FOLLOW_HOW}) |\n"
    if state == "off":
        return f"| Follow agent | off (the editor is never touched; to switch on: {_FOLLOW_HOW}) |\n"
    if state == "absent":
        return ("| Follow agent | not available: this component has no Follow Agent toggle "
                "(it runs 1.13.0 code from disk); drag in the current mcp_webserver_base.tox |\n")
    return ("| Follow agent | not available: this webserver component is older than 1.13.0 "
            "and cannot follow the agent |\n")


def _follow_note(data) -> str:
    """Ticket 50: where the network editor moved after an edit (Follow Agent on).
    Nothing when the switch is off: the answer then has no ``follow``."""
    if not isinstance(data, dict) or not isinstance(data.get("follow"), dict):
        return ""
    f = data["follow"]
    if f.get("moved"):
        return f"\nFollow agent: network editor {f.get('pane')} now shows {f.get('node')}."
    why = f.get("why")
    if why == "no_network_editor":
        return "\nFollow agent is on, but no network editor is open; none was opened."
    if why == "nothing_to_show":
        return ""
    return f"\nFollow agent is on, but the editor did not move: {f.get('error') or why}."


def _edit_notes(data) -> str:
    """What follows an edit's answer: a missing restore point, whether Ctrl+Z takes
    it back, where the network editor moved."""
    return _restore_point_note(data) + _undo_note(data) + _follow_note(data)


def _wire_sources(wires) -> str:
    """``[{"from", "output"}]`` as ``"/a/b (output 0), ..."``."""
    return ", ".join(f"{w.get('from')} (output {w.get('output')})" for w in wires)


def _glsl_sidecar_note(sc) -> str:
    """Create-reply note for a GLSL-family op: TD's create() ships docked shader
    DAT(s) and a `<name>_info` — name them so the agent writes shader code into
    the existing DAT (and reads compile errors from the info DAT) instead of
    hunting or creating duplicates. Returns "" for non-GLSL creates."""
    if not isinstance(sc, dict):
        return ""
    lines = []
    for d in sc.get("docked") or []:
        d_name = d.get("name") or "?"
        d_type = d.get("type") or "?"
        role = "compile errors/log" if d_type == "infoDAT" else "write shader code here"
        lines.append(f"  docked: {d_name} ({d_type}) — {role}")
    pars = sc.get("shader_source_pars") or {}
    if pars:
        wired = ", ".join(f"{k}={v}" for k, v in pars.items())
        lines.append(f"  wired shader-source pars: {wired}")
    if not lines:
        return ""
    return "\n" + "\n".join(lines)


def _glsl_status_note(gs) -> str:
    """W-A3: a one-block note appended to an update_td_node_parameters receipt when
    the edit touched a shader. LOUD on a compile failure (the whole point — the
    agent did not have to remember to check); a short confirmation on success.
    Returns "" when the mutation had nothing to do with GLSL."""
    if not isinstance(gs, dict):
        return ""
    node = gs.get("checked_node", "?")
    if gs.get("compile_failed"):
        lines = [f"\n\n❌ GLSL COMPILE FAILED on `{node}` after this edit:"]
        for ln in (gs.get("compiler_errors") or [])[:10]:
            lines.append(_bullet(ln))
        for ln in (gs.get("warnings") or [])[:10]:
            lines.append(_bullet(ln))
        # Point at what to edit: the DAT holding each shader stage, and the
        # on-disk file feeding it when the DAT is file-synced.
        lines.extend(_shader_source_lines(gs.get("shader_sources")))
        lines.append("Fix the shader before continuing — the op is running as a no-op.")
        return "\n".join(lines) + _missing_output_attrs_note(gs)
    if gs.get("is_glsl"):
        return f"\n\n✅ GLSL compile OK on `{node}`." + _missing_output_attrs_note(gs)
    return ""


def _missing_output_attrs_note(gs: dict) -> str:
    """Ticket 16 (MCP API 1.10.0): names in a GLSL POP's outputattrs that its output
    does not have. TouchDesigner ignores them with no error and no warning."""
    m = gs.get("missing_output_attributes")
    if not isinstance(m, dict) or not m.get("names"):
        return ""
    names = ", ".join(f"`{n}`" for n in m["names"])
    cls = m.get("attrclass")
    present = ", ".join(m.get("present") or []) or "none"
    return (
        f"\n⚠️ outputattrs names {names}, which the output of `{gs.get('checked_node', '?')}` "
        f"does not have{f' as a {cls} attribute' if cls else ''} (it has: {present}). "
        "TouchDesigner ignores it silently: a shader that writes it fails to compile, one "
        "that does not leaves it missing. Fix the name, or create the attribute (Create "
        "Attributes on the GLSL POP)."
    )


# =============================================================================
# VISUAL FEEDBACK TOOLS (9 tools)
# =============================================================================

async def capture_top_output(arguments: dict) -> Sequence[Union[TextContent, ImageContent]]:
    """Capture a TOP operator's rendered output as an image."""
    try:
        try:
            resolution = _normalise_top_resolution(arguments.get("resolution", "original"))
        except ValueError:
            return _fail(
                f"Invalid resolution {arguments.get('resolution')!r}: use a whole number "
                "(longest side in pixels, e.g. 640) or \"original\". Width-by-height such "
                "as \"640x400\" is not accepted."
            )
        async with TDClient(read_timeout=60.0) as client:
            response = await client.post("/api/feedback/capture/top", json={
                "operator_path": arguments["operator_path"],
                "resolution": resolution,
                "format": arguments.get("format", "jpeg"),
                "quality": arguments.get("quality", 0.85)
            })

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                img_data = data["data"]
                return [
                    ImageContent(
                        type="image",
                        data=img_data["image_base64"],
                        mimeType=f"image/{img_data['format']}"
                    ),
                    TextContent(
                        type="text",
                        text=f"Captured {img_data['width']}x{img_data['height']} {img_data['format'].upper()} from {img_data['operator_path']}"
                        + _top_capture_size_note(img_data)
                    )
                ]
            return _fail(f"Capture failed: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=60.0))


def _cook_time_lines(info: dict):
    """The Cook Time row and, when the number is not the operator's cost now, a
    note (ticket 13). An operator nothing views or uses stops cooking and keeps its
    last cook time; reading a TOP's size (as get_top_info does) makes it cook."""
    cook_time = info.get("cook_time")
    shown = f"{cook_time:.3f} ms" if isinstance(cook_time, (int, float)) else "n/a"
    if "frames_since_cook" not in info and "cook_abs_frame" not in info:
        return (f"| Cook Time | {shown} (age not reported) |\n",
                "\nThis webserver component is older than this client (MCP API before "
                "1.11.0) and does not say when the operator last cooked: the cook time may "
                "be old.\n")
    ago = info.get("frames_since_cook")
    rate = info.get("cook_rate")
    by_call = bool(info.get("cooked_by_this_call"))
    if ago is None:
        before = "never cooked before"
    else:
        before = ("this frame" if ago == 0 else
                  "the frame before" if ago == 1 else f"{ago} frames ago")
        if ago > 1 and isinstance(rate, (int, float)) and rate > 0:
            before += f", {ago / rate:.1f} s"
    if by_call:
        row = f"| Cook Time | {shown} (a cook this call made; before it: {before}) |\n"
        if info.get("cooked_recently"):
            return row, ""
        earlier = "had never cooked" if ago is None else f"had last cooked {before}"
        return row, ("\n⚠️ Reading this TOP's size made it cook, so the cook time is that "
                     f"one cook. Before this call it {earlier}: nothing views or uses it, "
                     "so in the running project it is not cooking and this is not its "
                     "cost now.\n")
    if ago is None:
        return (f"| Cook Time | {shown} (never cooked) |\n",
                "\n⚠️ The operator has never cooked, so there is no cook time; something "
                "must view or use it for it to cook.\n")
    row = f"| Cook Time | {shown} (last cooked {before}) |\n"
    if info.get("cooked_recently"):
        return row, ""
    return row, (f"\n⚠️ The operator has not cooked recently (last {before}): the cook time "
                 "is from then, not its cost now. It cooks again when something views or "
                 "uses it.\n")


def _num(v) -> str:
    return f"{v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)


def _vec(v) -> str:
    return "(" + ", ".join(_num(x) for x in v) + ")" if isinstance(v, list) else _num(v)


def _render_pop_info(info: dict) -> str:
    """Ticket 41: a POP's counts, bounds, attributes and sample values."""
    def count(key):
        v = info.get(key)
        return f"{v:,}" if isinstance(v, int) else "n/a"

    lines = [f"## POP Info: {info.get('operator_path')} ({info.get('type') or 'POP'})", "",
             f"Points: {count('num_points')} | Primitives: {count('num_prims')} | "
             f"Vertices: {count('num_verts')}"]
    b = info.get("bounds")
    if isinstance(b, dict):
        lines.append(f"Bounds: min {_vec(b.get('min'))}, max {_vec(b.get('max'))}, "
                     f"size {_vec(b.get('size'))}, center {_vec(b.get('center'))}")
    else:
        lines.append("Bounds: not read")
    cook_row, cook_note = _cook_time_lines(info)
    lines.append(cook_row.strip().strip("|").replace(" | ", ": ", 1).strip())
    if cook_note.strip():
        lines.append(cook_note.strip().replace("Reading this TOP's size made it cook",
                                               "Reading this POP made it cook"))
    sample = info.get("sample") or {}
    start, n = sample.get("start", 0), sample.get("count", 0)
    for cls, reader, word in (("point", "points", "points"), ("vert", "verts", "vertices"),
                              ("prim", "prims", "primitives")):
        attrs = info.get(f"{cls}_attributes") or []
        if not attrs:
            continue
        values = sample.get(reader) or {}
        lines += ["", f"### {cls.capitalize()} attributes ({len(attrs)})"]
        shown = [len(v) for v in values.values() if isinstance(v, list)]
        if shown and max(shown):
            last = start + max(shown) - 1
            lines.append(f"Sample: {word} {start} to {last}.")
        lines += ["| Name | Type | Components | Sample |", "|------|------|------------|--------|"]
        for a in attrs:
            name = a.get("name")
            comps = f"{a.get('size')}" + (" (array)" if a.get("is_array") else "")
            v = values.get(name)
            if isinstance(v, list):
                cell = ", ".join(json.dumps(x) for x in v) or "none in range"
            elif v is None:
                cell = "not sampled"
            else:
                cell = str(v)
            lines.append(f"| {name} | {a.get('type')} | {comps} | {cell} |")
    if sample.get("cut_values"):
        lines.append(f"\nValues cut to their first numbers: {', '.join(sample['cut_values'])}.")
    if sample.get("attributes_not_sampled"):
        lines.append("Not sampled (too many attributes): "
                     + ", ".join(sample["attributes_not_sampled"]) + ".")
    if sample.get("capped"):
        lines.append(f"\nThe sample is capped at {n} elements per attribute; pass "
                     "sample_start to read further.")
    return "\n".join(lines)


_OLD_TOP_INFO_POP_NOTE = (
    " If it is a POP: this webserver component (MCP API older than 1.13.0) reads TOPs "
    "only. Swap in the current mcp_webserver_base.tox, or read the POP with "
    "execute_python_script: `p = op(path); p.numPoints(), p.bounds(), "
    "[(a.name, str(a.type), a.size) for a in p.pointAttributes], "
    "list(p.points('P', startIndex=0, count=5))` (start and count only as keywords: "
    "given by position they are ignored and every point comes back; bounds(), not "
    "computeBounds(), which answers zeros on a POP)."
)


async def get_top_info(arguments: dict) -> Sequence[TextContent]:
    """Get metadata about a TOP operator without capturing; on a POP (MCP API 1.13.0)
    its counts, bounds, attributes and sample values (ticket 41)."""
    params = {"operator_path": arguments["operator_path"]}
    for key in ("sample_count", "sample_start"):
        if arguments.get(key) is not None:
            params[key] = arguments[key]
    try:
        async with TDClient() as client:
            response = await client.get("/api/feedback/top/info", params=params)

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data") and data["data"].get("family") == "POP":
                return [TextContent(type="text", text=_render_pop_info(data["data"]))]
            if data.get("success") and data.get("data"):
                info = data["data"]
                cook_row, cook_note = _cook_time_lines(info)
                text = f"""## TOP Info: {info['operator_path']}

| Property | Value |
|----------|-------|
| Resolution | {info['width']}x{info['height']} |
| Aspect Ratio | {info['aspect']:.3f} |
| Pixel Format | {info['pixel_format']} |
| GPU Memory | {info['gpu_memory'] / 1024:.1f} KB |
{cook_row}{cook_note}"""
                return [TextContent(type="text", text=text)]
            why = _why(data)
            if isinstance(data.get("error"), str) and data["error"].startswith(
                    "Operator is not a TOP:"):
                why += _OLD_TOP_INFO_POP_NOTE
            return _fail(f"Failed to get TOP info: {why}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


def _ago_text(row: dict, rate) -> str:
    """How long ago an operator cooked, in the words get_top_info uses."""
    ago = row.get("frames_since_cook")
    if ago is None:
        return "age unknown"
    if ago == 0:
        return "this frame"
    if ago == 1:
        return "the frame before"
    text = f"{ago} frames ago"
    if isinstance(rate, (int, float)) and rate > 0:
        text += f" ({ago / rate:.1f} s)"
    return text


def _pct(value) -> str:
    return f"{value:.1f} %" if isinstance(value, (int, float)) else "n/a"


def _render_cook_performance(d: dict) -> str:
    rate = d.get("cook_rate")
    budget = d.get("budget_ms")
    head = f"## Cook performance under {d.get('path')}"
    if d.get("filter"):
        head += f" ({d['filter'].get('family')} only)"
    lines = [head, ""]
    frame = (f"one frame = {budget:.2f} ms at {rate} fps" if isinstance(budget, (int, float))
             else "frame length unknown (no cook rate)")
    lines.append(
        f"Cooked this frame or the one before: CPU {d.get('recent_cpu_ms', 0):.3f} ms "
        f"({_pct(d.get('recent_cpu_share'))} of the frame), GPU {d.get('recent_gpu_ms', 0):.3f} ms "
        f"({_pct(d.get('recent_gpu_share'))}); {frame}. Own cook times: a component's "
        "children are rows of their own.")
    counts = [f"{d.get('scanned', 0)} operators read", f"{d.get('measured', 0)} with a cook time"]
    if d.get("stale"):
        counts.append(f"{d['stale']} not cooked recently (their numbers are old, not a cost now)")
    if d.get("never_cooked"):
        counts.append(f"{d['never_cooked']} never cooked")
    lines.append("; ".join(counts) + ".")
    if d.get("interface_left_out"):
        lines.append("TouchDesigner's own interface (/ui, /sys) is left out.")
    if d.get("bridge_left_out"):
        lines.append(f"The webserver component {d.get('bridge')} is left out "
                     f"({d['bridge_left_out']} operators): it cooks while it serves a request, "
                     "this one included.")
    if d.get("complete") is False:
        lines.append("⚠️ The scan stopped at its time limit: the list is not complete. "
                     "Read one branch at a time (path).")
    rows = d.get("rows") or []
    if rows:
        lines += ["", "| # | Operator | Type | CPU ms | GPU ms | CPU % frame | GPU % frame | Last cooked |",
                  "|---|----------|------|--------|--------|-------------|-------------|-------------|"]
        for r in rows:
            ago = _ago_text(r, rate)
            if not r.get("cooked_recently"):
                ago = f"⚠️ {ago}"
            lines.append(
                f"| {r.get('rank')} | {r.get('path')} | {r.get('type')} | {r.get('cpu_ms', 0):.3f} "
                f"| {r.get('gpu_ms', 0):.3f} | {_pct(r.get('cpu_share'))} | {_pct(r.get('gpu_share'))} "
                f"| {ago} |")
    else:
        lines += ["", "No operator here has a cook time."]
    if d.get("left_out"):
        lines.append(
            f"\n{d['left_out']} more ranked below these: call again with "
            f"offset={d['next_offset']}.")
    branches = d.get("branches") or []
    if branches:
        lines += ["", f"Components directly under {d.get('path')}: what cooked recently inside each "
                      "(itself included):",
                  "| Component | CPU ms | GPU ms | CPU % frame | GPU % frame |",
                  "|-----------|--------|--------|-------------|-------------|"]
        for b in branches:
            lines.append(f"| {b.get('path')} | {b.get('cpu_ms', 0):.3f} | {b.get('gpu_ms', 0):.3f} "
                         f"| {_pct(b.get('cpu_share'))} | {_pct(b.get('gpu_share'))} |")
        if d.get("branches_left_out"):
            lines.append(f"({d['branches_left_out']} smaller components not shown.)")
        lines.append("Pass one of them as path to rank what is inside it.")
    return "\n".join(lines)


async def get_cook_performance(arguments: dict) -> Sequence[TextContent]:
    """Ticket 40: operators ranked by cook time, CPU and GPU, share of the frame, age."""
    params = {"path": arguments.get("path") or "/"}
    for key in ("limit", "offset", "sort", "family"):
        if arguments.get(key) is not None:
            params[key] = arguments[key]
    try:
        async with TDClient() as client:
            response = await client.get("/api/feedback/cook/performance", params=params)
            if response.status_code != 200:
                return _fail(_status_message(response))
            data = response.json()
            if not data.get("success"):
                if _route_missing(data.get("error")):
                    return _fail(
                        "get_cook_performance is not in this webserver component (MCP API "
                        "older than 1.13.0). Swap in the current mcp_webserver_base.tox, or "
                        "read the times with execute_python_script (`o.cpuCookTime`, "
                        "`o.gpuCookTime`, `o.cookAbsFrame` for each `o` in "
                        "`op(path).findChildren()`; reading them does not cook).")
                return _fail(f"Cook performance not read: {_why(data)}")
            return [TextContent(type="text", text=_render_cook_performance(data.get("data") or {}))]
    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


_INTERFACE_ROOTS = ("/ui", "/sys")
_COOK_CUT_ADVICE = "Pass a source_filter (an operator path) or a smaller limit."
_SEVERITY_ICON = {"info": "ℹ️", "warning": "⚠️", "error": "❌", "fatal": "💀"}


def _is_interface_path(path) -> bool:
    """TouchDesigner's own interface networks (/ui, /sys), not the project.
    Mirrors utils/td_errors.py in the webserver component."""
    p = str(path or "")
    return any(p == root or p.startswith(root + "/") for root in _INTERFACE_ROOTS)


def _cook_error_lines(errors: list, matched=None) -> list:
    """get_cook_errors: one entry per error; the lines of one error stay together,
    indented under its operator."""
    if not errors:
        return ["No cook errors found in the project."]
    head = f"## Cook Errors ({len(errors)} shown"
    if isinstance(matched, int) and matched > len(errors):
        head += f" of {matched}; raise limit to see the rest"
    lines = [head + ")\n"]
    for err in errors:
        icon = _SEVERITY_ICON.get(err.get("severity"), "•")
        frame = err.get("frame")
        lines.append(f"{icon} **{err.get('source')}**" + (f" (frame {frame})" if frame else ""))
        message = str(err.get("message") or "").replace("\n", "\n   ")
        lines.append(f"   {message}\n")
    return lines


def _engine_note_lines(notes: dict) -> list:
    """One line when Engine COMPs are in scope: what these tools cannot see."""
    engines = notes.get("engine_comps") or []
    if not engines:
        return []
    shown = ", ".join(engines[:5]) + (f" and {len(engines) - 5} more" if len(engines) > 5 else "")
    return [f"\nEngine COMP(s) here: {shown}. {notes.get('engine_note', '')}".rstrip()]


async def get_cook_errors(arguments: dict) -> Sequence[TextContent]:
    """Get all current cook errors from TouchDesigner."""
    try:
        async with TDClient() as client:
            params = {}
            if arguments.get("source_filter"):
                params["source_filter"] = arguments["source_filter"]
            if arguments.get("severity_filter"):
                params["severity_filter"] = arguments["severity_filter"]
            if arguments.get("limit"):
                params["limit"] = arguments["limit"]
            include_interface = bool(arguments.get("include_interface"))
            params.update(_interface_params(arguments))

            response = await client.get("/api/feedback/errors/cook", params=params)

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                payload = data["data"]
                errors = payload["errors"]
                left_out = payload.get("interface_left_out")
                if left_out is None and not include_interface:
                    # An older webserver component ignores include_interface: leave
                    # TouchDesigner's own interface out here and count it.
                    kept = [e for e in errors if not _is_interface_path(e.get("source"))]
                    left_out = len(errors) - len(kept)
                    errors = kept
                matched = payload.get("matched_count")
                lines = _cook_error_lines(errors, matched)
                lines.extend(_interface_left_out_line(left_out))
                lines.extend(_engine_note_lines((payload.get("notes") or {})))
                return [TextContent(type="text", text=_cut_answer(
                    "\n".join(lines), advice=_COOK_CUT_ADVICE))]
            return _fail(f"Failed to get errors: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


def _interface_params(arguments: dict) -> dict:
    """include_interface as the error routes read it (an older component ignores it)."""
    return {"include_interface": "true" if arguments.get("include_interface") else "false"}


def _interface_left_out_line(left_out) -> list:
    if not left_out:
        return []
    return [f"{left_out} more from TouchDesigner's own interface (/ui, /sys) "
            "left out; pass include_interface=true to see them."]


async def get_error_summary(arguments: dict) -> Sequence[TextContent]:
    """Get error summary grouped by severity level."""
    try:
        async with TDClient() as client:
            response = await client.get("/api/feedback/errors/summary",
                                        params=_interface_params(arguments))

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                summary = data["data"]["summary"]
                total = data["data"]["total_count"]

                lines = [f"## Error Summary ({total} total)\n"]
                for severity in ["fatal", "error", "warning", "info"]:
                    if severity in summary:
                        count = summary[severity]["count"]
                        icon = _SEVERITY_ICON[severity]
                        lines.append(f"{icon} **{severity.upper()}**: {count}")
                lines.extend(_interface_left_out_line(data["data"].get("interface_left_out")))
                lines.extend(_engine_note_lines(data["data"].get("notes") or {}))

                return [TextContent(type="text", text="\n".join(lines))]
            return _fail(f"Failed to get summary: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


def _connection_line(conn: dict) -> str:
    """One wire of capture_network_layout: source output -> target input, and
    whether it crosses a COMP boundary (older components send neither)."""
    out = conn.get("from_output")
    src = conn.get("from_path")
    if out is not None:
        src = f"{src} (output {out})"
    line = f"- {src} → {conn.get('to_path')} (input {conn.get('to_input')})"
    if conn.get("kind") == "comp":
        line += " [COMP connector]"
    crossing = conn.get("cross_comp")
    via = conn.get("via")
    if crossing == "into":
        line += f" [into this COMP{f', inside: {via}' if via else ''}]"
    elif crossing == "out_of":
        line += f" [out of this COMP{f', inside: {via}' if via else ''}]"
    elif crossing:
        line += " [crosses a COMP boundary]"
    return line


_NODE_LAYOUT = None


def _node_layout():
    """The engine's ``node_layout`` (overlap groups and placement numbers), loaded
    by path once: this client is itself often loaded by path, and the module needs
    nothing beyond the standard library at import. None when it cannot be read."""
    global _NODE_LAYOUT
    if _NODE_LAYOUT is None:
        path = Path(__file__).resolve().parents[1] / "engine" / "core" / "node_layout.py"
        try:
            spec = importlib.util.spec_from_file_location("td_builder_node_layout", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            _NODE_LAYOUT = module
        except Exception:  # noqa: BLE001 - the overlap check is advice, never a failure
            _NODE_LAYOUT = False
    return _NODE_LAYOUT or None


def _overlap_groups_by_scope(nodes: list) -> dict:
    """Ticket 17: {container path: [[name, ...], ...]} for the nodes whose tiles
    share area, with the engine's own ``overlap_groups`` (the one td_validate and
    the build use). Only containers with an overlap are keys."""
    nl = _node_layout()
    if nl is None:
        return {}
    scopes = {}
    for n in nodes:
        try:
            tile = (float(n["x"]), float(n["y"]), float(n["w"]), float(n["h"]),
                    n.get("docked_to"))
        except (KeyError, TypeError, ValueError):
            continue
        scope = n.get("parent") or str(n.get("path") or "").rsplit("/", 1)[0] or "/"
        scopes.setdefault(scope, {})[str(n.get("name"))] = tile
    found = {}
    for scope, tiles in scopes.items():
        groups = nl.overlap_groups(tiles)
        if groups:
            found[scope] = groups
    return found


def _overlap_lines(nodes: list) -> list:
    """capture_network_layout: the nodes that sit on top of each other, docked
    helpers included. Nothing when nothing overlaps; one line when the component
    sends no node sizes (MCP API before 1.12.0)."""
    if len(nodes) < 2:
        return []
    if not any("w" in n for n in nodes):
        return ["\n(This webserver component does not send node sizes, so overlapping "
                "nodes are not checked; swap it for the current mcp_webserver_base.tox.)"]
    nl = _node_layout()
    if nl is None:
        return ["\n(Overlapping nodes are not checked: MCP/engine/core/node_layout.py "
                "could not be read beside this client.)"]
    found = _overlap_groups_by_scope(nodes)
    if not found:
        return []
    docked = {str(n.get("name")): n.get("docked_to") for n in nodes}

    def named(name):
        host = docked.get(name)
        return f"'{name}' (docked to {host})" if host else f"'{name}'"

    lines = ["\n### Overlapping nodes"]
    any_docked = False
    for scope, groups in found.items():
        parts = []
        for g in groups:
            any_docked = any_docked or any(docked.get(n) for n in g)
            parts.append(" and ".join(named(n) for n in g) if len(g) == 2
                         else f"{len(g)} nodes: " + ", ".join(named(n) for n in g))
        lines.append(f"- in `{scope}` ({len(groups)}): " + "; ".join(parts))
    if any_docked:
        lines.append(f"Docked DATs sit {nl.DOCK_DROP} below their operator, {nl.DOCK_STEP} "
                     f"apart: leave {nl.DOCK_STEP} across per docked DAT before the next "
                     "operator, or use another row; move a host and its docked DATs together.")
    else:
        lines.append("Give each node its own place (a tile is about "
                     f"{nl.TILE_W} x {nl.TILE_H}).")
    return lines


async def capture_network_layout(arguments: dict) -> Sequence[TextContent]:
    """Get network layout showing operators and connections within a COMP."""
    try:
        async with TDClient() as client:
            response = await client.get("/api/feedback/capture/network", params={
                "comp_path": arguments["comp_path"],
                "depth": arguments.get("depth", 1)
            })

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                layout = data["data"]
                nodes = layout["nodes"]
                connections = layout["connections"]

                lines = [f"## Network Layout: {layout['comp_path']}"]
                lines.append(f"**Operators**: {layout['node_count']} | **Connections**: {layout['connection_count']}\n")

                lines.append("### Operators")
                for node in nodes:
                    lines.append(f"- `{node['name']}` ({node['family']}/{node['type']}) at ({node['x']}, {node['y']})")

                if connections:
                    lines.append("\n### Connections")
                    for conn in connections:
                        lines.append(_connection_line(conn))
                    if connections and all("from_output" not in c for c in connections):
                        lines.append(
                            "\n(This webserver component does not report output "
                            "indexes or wires that cross a COMP; swap it for the "
                            "current mcp_webserver_base.tox to see them.)")
                lines.extend(_overlap_lines(nodes))

                return [TextContent(type="text", text="\n".join(lines))]
            return _fail(f"Failed to get layout: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


async def get_python_exceptions(arguments: dict) -> Sequence[TextContent]:
    """Get Python-specific exceptions from TouchDesigner."""
    try:
        async with TDClient() as client:
            response = await client.get("/api/feedback/errors/python", params={
                "limit": arguments.get("limit", 50), **_interface_params(arguments)
            })

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                exceptions = data["data"]["exceptions"]
                total = data["data"]["total_count"]
                left_out = _interface_left_out_line(data["data"].get("interface_left_out"))

                if not exceptions:
                    return [TextContent(type="text", text="\n".join(
                        ["No Python exceptions found."] + left_out))]

                lines = [f"## Python Exceptions ({total} total)\n"]
                for exc in exceptions:
                    lines.append(f"### {exc.get('type') or '?'} in `{exc.get('source')}`")
                    if exc.get("frame"):
                        lines.append(f"Frame: {exc['frame']} | Severity: {exc.get('severity')}")
                    lines.append(f"```\n{exc.get('message')}\n```\n")
                lines.extend(left_out)

                return [TextContent(type="text", text="\n".join(lines))]
            return _fail(f"Failed to get exceptions: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


def _render_op_capture(result: dict) -> Sequence[Union[TextContent, ImageContent]]:
    """Render a capture_op_viewer result dict (image / text / geometry_info / other).
    An image carries the POP numPoints/bounds sidecar (W-B) in its caption when present."""
    result_type = result.get("type")
    if result_type == "image":
        caption = (
            f"Captured {result.get('family')} {result.get('operator_path')}: "
            f"{result.get('width')}x{result.get('height')}"
        )
        if result.get("num_points") is not None:
            caption += f" | {result.get('family')} points: {result['num_points']}"
            bounds = result.get("bounds")
            if isinstance(bounds, dict):
                caption += f" | bounds min={bounds.get('min')} max={bounds.get('max')}"
        if result.get("two_phase"):
            caption += f" | pulls={result.get('pulls')} sizes={result.get('pull_sizes')}"
        if result.get("family") == "TOP":
            caption += _top_capture_size_note(result)
        return [
            ImageContent(
                type="image",
                data=result["image_base64"],
                mimeType=f"image/{result['format']}"
            ),
            TextContent(type="text", text=caption),
        ]
    elif result_type == "text":
        return [TextContent(
            type="text",
            text=f"## DAT Content: {result['operator_path']}\n\n"
                 f"Rows: {result['rows']} | Cols: {result['cols']}\n\n"
                 f"```\n{result['content']}\n```"
        )]
    elif result_type == "geometry_info":
        return [TextContent(
            type="text",
            text=f"## SOP Info: {result['operator_path']}\n\n"
                 f"Points: {result['num_points']} | Prims: {result['num_prims']} | Vertices: {result['num_vertices']}\n\n"
                 f"Note: {result.get('note', 'Use capture_top_output on a Render TOP for visual')}"
        )]
    else:
        return [TextContent(type="text", text=json.dumps(result, indent=2))]


async def capture_op_viewer(arguments: dict) -> Sequence[Union[TextContent, ImageContent]]:
    """Universal operator viewer - captures any operator type.

    W-B two-phase: the op-viewer families (POP/SOP/MAT/COMP) render progressively
    and only fully populate one real UI frame after the prime pull (proven live).
    Phase 1 primes a temp viewer and returns a handle + the prime-pull byte size;
    we wait 0.1 s on THIS (client) thread — NEVER TD's main thread — then phase 2
    pulls. The server refuses to accept a converged size that has not GROWN past
    the prime (op_viewer_warming), in which case we wait another beat and retry,
    bounded; the final attempt omits primed_bytes so the server accepts
    best-effort stability. TOP/DAT/CHOP return their full result in phase 1.
    """
    try:
        async with TDClient(read_timeout=60.0) as client:
            # Phase 1 — prime (or a full direct result for TOP/DAT/CHOP/SOP).
            prime = {
                "operator_path": arguments["operator_path"],
                "format": arguments.get("format", "jpeg"),
                "quality": arguments.get("quality", 0.85),
                "phase": "prime",
            }
            # Sent only when asked for: with no size a TOP comes back at its own
            # size and the op-viewer families at 512 (the server's defaults).
            if arguments.get("resolution") is not None:
                prime["resolution"] = arguments["resolution"]
            resp1 = await client.post("/api/feedback/capture/op", json=prime)

            if resp1.status_code != 200:
                return _fail(_status_message(resp1))

            data1 = resp1.json()
            if not (data1.get("success") and data1.get("data")):
                return _fail(f"Capture failed: {_why(data1)}")

            r1 = data1["data"]
            if not r1.get("two_phase"):
                # Direct family — full result already returned.
                return _render_op_capture(r1)

            # Phase 2 — let a real UI frame elapse on our own thread, then pull +
            # destroy. One frame suffices after the prime, so 0.1 s is plenty; the
            # warming handshake covers a hitched/slow-drawing TD.
            primed_bytes = r1.get("primed_bytes")
            attempts = 5
            data2 = {}
            for attempt in range(attempts):
                await asyncio.sleep(0.1 if attempt == 0 else 0.15)
                payload = {
                    "phase": "pull",
                    "handle": r1["handle"],
                    "operator_path": r1.get("operator_path", arguments["operator_path"]),
                    "format": arguments.get("format", "jpeg"),
                    "quality": arguments.get("quality", 0.85),
                }
                # Final attempt drops primed_bytes -> server accepts best-effort
                # stability and destroys the viewer (never leaks on our account).
                if primed_bytes is not None and attempt < attempts - 1:
                    payload["primed_bytes"] = primed_bytes
                resp2 = await client.post("/api/feedback/capture/op", json=payload)

                if resp2.status_code != 200:
                    return _fail(_status_message(resp2))

                data2 = resp2.json()
                if not (data2.get("success") and data2.get("data")):
                    return _fail(f"Capture failed: {_why(data2)}")
                if data2["data"].get("type") == "op_viewer_warming":
                    continue
                return _render_op_capture(data2["data"])
            return _fail(f"Capture failed: viewer never converged for {arguments['operator_path']}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=60.0))


def _shader_source_lines(sources) -> list:
    """Which DAT holds each shader stage, and the file it syncs to: what to edit."""
    lines = []
    for src in (sources or [])[:5]:
        dat = src.get("dat") or src.get("dat_name") or "?"
        file_ref = src.get("file") or ""
        lines.append(f"  source: {dat}" + (f" ← {file_ref}" if file_ref else ""))
    return lines


def _bullet(entry) -> str:
    """One list entry. Since MCP API 1.15.0 an error of several lines is ONE entry
    (an older component sends each line as its own): its lines stay under one
    bullet."""
    return "  - " + str(entry).replace("\n", "\n    ")


def _glsl_status_lines(s: dict) -> list:
    """One GLSL op's status, the same for node_path and file_path: the compile
    verdict apart from the op's other errors, then the lines behind it."""
    node, op_type = s.get("node_path", "?"), s.get("op_type", "?")
    if s.get("compile_failed") or s.get("compiler_errors"):
        lines = [f"❌ GLSL COMPILE FAILED: `{node}` ({op_type})"]
    elif s.get("ok"):
        lines = [f"✅ GLSL COMPILE OK: `{node}` ({op_type})"]
    else:
        lines = [f"⚠️ GLSL compiled, but the op has errors: `{node}` ({op_type})"]
    for title, key in (("Compiler errors", "compiler_errors"), ("Op errors", "errors"),
                       ("Warnings", "warnings")):
        items = s.get(key) or []
        if items:
            lines.append(f"**{title}:**")
            lines.extend(_bullet(ln) for ln in items[:20])
            if len(items) > 20:
                lines.append(f"  … and {len(items) - 20} more")
    if not s.get("ok"):
        lines.extend(_shader_source_lines(s.get("shader_sources")))
    return lines


async def get_glsl_status(arguments: dict) -> Sequence[TextContent]:
    """Report whether a GLSL op compiled (the webserver's glsl_status service does
    the reading; this only renders it).

    Accepts node_path (one op) or file_path (every GLSL op fed by a DAT synced to
    that disk file — the after-editing-a-.glsl-file check; the server force-cooks
    so the recompile actually happens before status is read)."""
    try:
        params = {}
        if arguments.get("node_path"):
            params["node_path"] = arguments["node_path"]
        if arguments.get("file_path"):
            params["file_path"] = arguments["file_path"]
        if not params:
            return _fail("Provide node_path or file_path.")
        async with TDClient() as client:
            response = await client.get("/api/feedback/glsl/status", params=params)

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                d = data["data"]
                if "statuses" in d:
                    head = ("✅ ALL SHADERS COMPILE OK" if d.get("ok")
                            else "❌ GLSL COMPILE FAILED" if d.get("compile_failed", True)
                            else "⚠️ SHADERS COMPILE, BUT AN OP HAS ERRORS")
                    lines = [f"{head} — shader file {d.get('file_path')}"]
                    lines.append(f"Checked: {', '.join(d.get('checked_ops') or [])} "
                                 f"(via {', '.join(d.get('matched_dats') or [])})")
                    for st in d.get("statuses") or []:
                        lines.append("")
                        lines.extend(_glsl_status_lines(st))
                    return [TextContent(type="text", text="\n".join(lines))]
                node = d.get("node_path", arguments.get("node_path", "?"))
                if not d.get("is_glsl"):
                    return [TextContent(
                        type="text",
                        text=f"`{node}` ({d.get('op_type', '?')}) is not a GLSL op — "
                             f"no shader to compile. errors={len(d.get('errors') or [])}, "
                             f"warnings={len(d.get('warnings') or [])}."
                    )]
                return [TextContent(type="text", text="\n".join(_glsl_status_lines(d)))]
            return _fail(f"Failed to get GLSL status: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


# =============================================================================
# CORE TD CRUD TOOLS (15 tools, incl. the D3/W6a session tools)
# =============================================================================

def _project_rows(project) -> str:
    """get_td_info: which project file is open, its save number, unsaved work.
    Older webserver components send no project block; say so in one row."""
    if not isinstance(project, dict):
        return ("| Project | not reported: this webserver component is older than this "
                "client; swap in the current mcp_webserver_base.tox to see it |\n")
    if project.get("withheld"):
        return f"| Project | withheld ({project['withheld']}) |\n"
    folder, name = project.get("folder"), project.get("name")
    where = "/".join(p for p in (folder, name) if p) or "never saved"
    rows = f"| Project file | {where} |\n"
    number = project.get("saveNumber")
    rows += f"| Save number | {number if number is not None else 'none in the file name'} |\n"
    if project.get("saveVersion") or project.get("saveBuild"):
        when = project.get("saveTime")
        rows += (f"| Last saved | by TouchDesigner {project.get('saveVersion') or '?'}."
                 f"{project.get('saveBuild') or '?'}{f', {when}' if when else ''} |\n")
    modified = project.get("modified")
    if modified is None:
        unsaved = "unknown (TouchDesigner did not say)"
    else:
        unsaved = "yes" if modified else "no"
    rows += f"| Unsaved changes | {unsaved} |\n"
    if project.get("api_dirty_since_snapshot"):
        rows += "| Edits through these tools since save_td_project | yes |\n"
    return rows


def _timeline_rows(timeline) -> str:
    """get_td_info: the root timeline and the cook rate. Nothing from a component
    that sends no timeline (older, or a caller without the token)."""
    if not isinstance(timeline, dict):
        return ""
    rows = ""
    frame, rate, playing = timeline.get("frame"), timeline.get("rate"), timeline.get("playing")
    if frame is not None or rate is not None or playing is not None:
        parts = []
        if frame is not None:
            parts.append(f"frame {frame:g}" if isinstance(frame, (int, float)) else f"frame {frame}")
        if rate is not None:
            parts.append(f"{rate:g} fps" if isinstance(rate, (int, float)) else f"{rate} fps")
        if playing is not None:
            parts.append("playing" if playing else "paused")
        rows += f"| Timeline | {', '.join(parts)} |\n"
    cook = timeline.get("cookRate")
    if cook is not None:
        rows += f"| Cook rate | {cook:g} |\n" if isinstance(cook, (int, float)) else f"| Cook rate | {cook} |\n"
    return rows


async def get_td_info(arguments: dict) -> Sequence[TextContent]:
    """Get TouchDesigner server information.

    Waits only 5 s: it is the call a session makes to see whether TouchDesigner
    answers, so a stall is named (by the stall check) within a few seconds."""
    try:
        async with TDClient(read_timeout=5.0) as client:
            response = await client.get("/api/td/server/td")

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                info = data["data"]
                text = f"""## TouchDesigner Info

| Property | Value |
|----------|-------|
| Server | {info.get('server', 'N/A')} |
| Version | {info.get('version', 'N/A')} |
| OS | {info.get('osName', 'N/A')} {info.get('osVersion', '')} |
| MCP API | {info.get('mcpApiVersion', 'N/A')} |
"""
                text += _project_rows(info.get("project"))
                text += _timeline_rows(info.get("timeline"))
                text += _follow_row(info)
                # Session restore point (pre-mutation safety copy). Surface it so the
                # AI can tell the user where rollback lives AND — critically — notice
                # when the best-effort copy did NOT happen (skipped/unavailable), i.e.
                # mutations proceeded without a rollback point.
                rp = info.get("restorePoint")
                if isinstance(rp, dict):
                    status = rp.get("status", "unknown")
                    detail = rp.get("detail")
                    text += f"| Restore point | {status if not detail else f'{status} ({detail})'} |\n"
                    if status not in ("ok", "not_run"):
                        # R3: same wording fix as _restore_point_note — the implicit
                        # copy never re-arms, so the working remedy is save once
                        # (Ctrl+S) + an explicit save_td_project checkpoint.
                        text += (
                            f"\n⚠️ Session restore point **{status}** — the pre-mutation "
                            "safety copy was not created; edits proceed without a rollback "
                            "point (ask the artist to save once (Ctrl+S), then call "
                            "save_td_project to create a checkpoint).\n"
                        )
                return [TextContent(type="text", text=text)]
            return _fail(f"Failed: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=5.0))


def _inputs_text(node: dict) -> str:
    """get_td_nodes: a node's wired inputs, short: ``0←ramp1, 1←noise1(out 1)``.
    A source beside the node goes by its name, any other by its path; ``(top)``
    marks a COMP's top connector. Empty for a node without wires or from a
    component that does not send them."""
    inputs = node.get("inputs")
    if not isinstance(inputs, list):
        return ""
    here = str(node.get("path") or "").rsplit("/", 1)[0]
    parts = []
    for w in inputs:
        if not isinstance(w, dict):
            continue
        src = str(w.get("from") or "?")
        folder, _, name = src.rpartition("/")
        text = f"{w.get('input')}←{name if folder == here else src}"
        if w.get("output"):
            text += f"(out {w['output']})"
        if w.get("kind") == "comp":
            text += "(top)"
        parts.append(text)
    return ", ".join(parts)


async def get_td_nodes(arguments: dict) -> Sequence[TextContent]:
    """List nodes under a parent path."""
    try:
        async with TDClient() as client:
            params = {"parentPath": arguments["parent_path"]}
            if arguments.get("pattern"):
                params["pattern"] = arguments["pattern"]
            if arguments.get("include_properties"):
                params["includeProperties"] = arguments["include_properties"]
            if arguments.get("limit"):
                params["limit"] = arguments["limit"]
            # Ticket 48 (MCP API 1.12.0): sent only when asked, so an older
            # component gets the request it knows.
            if arguments.get("op_type"):
                params["opType"] = arguments["op_type"]
            if arguments.get("family"):
                params["family"] = arguments["family"]
            filtered = "opType" in params or "family" in params

            response = await client.get("/api/nodes", params=params)

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                payload = data["data"]
                if filtered and not isinstance(payload.get("filter"), dict):
                    # An older component ignores the filter and lists everything:
                    # showing that list as the filtered one would mislead.
                    return _fail(
                        "This webserver component cannot filter by type or family (MCP API "
                        "older than 1.12.0): it listed every node instead, so nothing is "
                        "shown. Swap in the current mcp_webserver_base.tox, or filter with "
                        "pattern or a script (`[o.path for o in op(parent).findChildren("
                        "type=glslTOP)]`).")
                nodes = payload.get("nodes", [])
                shown = payload.get("returnedCount", len(nodes))
                total = payload.get("totalCount", len(nodes))
                truncated = payload.get("truncated", False)
                lines = []
                if truncated:
                    lines.append(
                        f"**TRUNCATED — SHOWING {shown} OF {total} CHILDREN. "
                        f"Pass limit={total} (or a pattern filter) to see the rest.**\n"
                    )
                lines.append(f"## Nodes under {arguments['parent_path']}\n")
                for node in nodes:
                    lines.append(f"- `{node['name']}` ({node.get('opType', 'unknown')}) - {node['path']}")
                    # On its own line: the node line keeps ending with the path
                    # (eval/agent_eval/score.py reads it that way).
                    wired = _inputs_text(node)
                    if wired:
                        lines.append(f"  in: {wired}")
                flt = payload.get("filter")
                if isinstance(flt, dict):
                    said = " and ".join(
                        f"{k} {flt[k]}" for k in ("type", "family") if flt.get(k))
                    left = payload.get("leftOut", total - shown)
                    lines.append(
                        f"\n_{total} matched {said}; {shown} shown"
                        + (f", {left} left out by the limit" if left else "") + "._")
                else:
                    lines.append(f"\n_{shown} of {total} node(s) shown._")
                return [TextContent(type="text", text="\n".join(lines))]
            return _fail(f"Failed: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


# A parameter value longer than this is shortened in the answer (ticket 12).
_PAR_VALUE_MAX_CHARS = 2000
# Room kept for the note that follows the JSON of a cut answer.
_PAR_NOTE_RESERVE = 1024


def _whole_argument(arguments: dict, key: str, minimum: int):
    """A whole-number argument >= minimum: (value or None, error or None)."""
    value = arguments.get(key)
    if value is None:
        return None, None
    if isinstance(value, bool) or not (
            isinstance(value, int) or (isinstance(value, float) and value.is_integer())):
        return None, f"{key} must be a whole number, got {value!r}."
    if int(value) < minimum:
        return None, f"{key} must be {minimum} or more, got {value!r}."
    return int(value), None


def _keep_parameters(node: dict, names: list) -> None:
    """Narrow ``properties`` and ``_expressions`` to ``names``, in place, keeping
    each entry whole."""
    props = node.get("properties") or {}
    node["properties"] = {k: props[k] for k in names if k in props}
    exprs = node.get("_expressions")
    if isinstance(exprs, dict):
        kept = {k: v for k, v in exprs.items() if k in node["properties"]}
        if kept:
            node["_expressions"] = kept
        else:
            node.pop("_expressions", None)


def _page_here(node: dict, pattern, limit, offset) -> None:
    """An older component sent every parameter: filter and page here, with the
    fields a 1.11.0 component sends."""
    props = node.get("properties") or {}
    names = list(props)
    patterns = [p for p in re.split(r"[\s,]+", pattern or "") if p]
    if patterns:
        names = [n for n in names if any(fnmatch.fnmatchcase(n, p) for p in patterns)]
    total = len(names)
    off = offset or 0
    end = total if limit is None else min(off + limit, total)
    _keep_parameters(node, names[off:end])
    node.update(parameterCount=total, returnedCount=len(node["properties"]), offset=off,
                truncated=end < total)
    if end < total:
        node["nextOffset"] = end
    if patterns:
        node["pattern"] = " ".join(patterns)


def _shortened(text: str) -> str:
    return (text[:_PAR_VALUE_MAX_CHARS] + f"... [{len(text)} characters; shortened here, "
            "read the whole value with a script]")


def _shorten_values(node: dict) -> None:
    """Shorten every long text of an entry: its value, and what drives it (an
    expression, a bind expression, an export source: ``_expressions``)."""
    props = node.get("properties") or {}
    for k, v in props.items():
        if isinstance(v, str) and len(v) > _PAR_VALUE_MAX_CHARS:
            props[k] = _shortened(v)
    exprs = node.get("_expressions")
    for entry in (exprs.values() if isinstance(exprs, dict) else ()):
        if not isinstance(entry, dict):
            continue
        for k, v in entry.items():
            if isinstance(v, str) and len(v) > _PAR_VALUE_MAX_CHARS:
                entry[k] = _shortened(v)


def _stand_in(node: dict, name: str) -> None:
    """Replace an entry no page can hold by a short one that says so (ticket 68)."""
    def size(value):
        try:
            return len(json.dumps(value).encode("utf-8"))
        except (TypeError, ValueError):
            return len(str(value))

    props = node["properties"]
    props[name] = (f"[this value is too large for one answer ({size(props[name])} bytes as "
                   "JSON); read it with a script]")
    exprs = node.get("_expressions")
    if isinstance(exprs, dict) and name in exprs:
        exprs[name] = {"note": f"too large for one answer ({size(exprs[name])} bytes as "
                               "JSON); read the parameter with a script"}


def _cap_parameters(node: dict, budget: int) -> bool:
    """Cut ``properties`` from the end, whole entries only, until the JSON fits
    ``budget`` bytes. Returns whether anything was cut.

    A page is never empty (ticket 68): when the first entry alone is over the budget,
    even after ``_shorten_values``, the answer said "call again with offset=N" with
    the offset it was asked with, for ever. That entry is now replaced by a short
    stand-in, and at least one entry is always kept, so ``nextOffset`` moves on.
    """
    def size(n):
        trial = dict(node)
        _keep_parameters(trial, names[:n])
        return len(json.dumps(trial, indent=2).encode("utf-8")), trial

    def most_that_fit():
        lo, hi = 0, len(names)  # the most entries that fit lies in [lo, hi)
        while lo < hi - 1:
            mid = (lo + hi) // 2
            if size(mid)[0] <= budget:
                lo = mid
            else:
                hi = mid
        return lo

    names = list(node.get("properties") or {})
    if size(len(names))[0] <= budget:
        return False
    lo = most_that_fit()
    if lo == 0 and names:
        _stand_in(node, names[0])
        if size(len(names))[0] <= budget:
            return False            # with the stand-in every entry fits: nothing cut
        lo = max(most_that_fit(), 1)
    _keep_parameters(node, names[:lo])
    off = node.get("offset") or 0
    node["returnedCount"] = lo
    node["truncated"] = True
    node["nextOffset"] = off + lo
    return True


def _parameters_note(node: dict, cut_by_size: bool, older: bool) -> str:
    lines = []
    if older:
        lines.append(
            "This webserver component is older than this client (MCP API before 1.11.0): it "
            "sent every parameter, so the filter and paging were applied here, and it does "
            "not say what drives a bound or exported parameter (bindExpr, exportOP, "
            "exportSource). Swap the component to see them.")
    if node.get("truncated"):
        total = node.get("parameterCount")
        shown = node.get("returnedCount", len(node.get("properties") or {}))
        matching = f" matching `{node['pattern']}`" if node.get("pattern") else ""
        start = node.get("offset") or 0
        text = (f"Showing {shown} of {total} parameters{matching}"
                + (f", from offset {start}" if start else "") + ".")
        if cut_by_size:
            text += (f" The rest did not fit the {ANSWER_MAX_BYTES}-byte answer limit "
                     "(TD_ANSWER_MAX_BYTES); the list was cut between whole entries.")
        text += (f" For the next ones call again with offset={node.get('nextOffset')}, or "
                 "narrow the answer with a pattern (e.g. pattern=\"t* rot*\").")
        lines.append(text)
    return "\n".join(lines)


async def get_td_node_parameters(arguments: dict) -> Sequence[TextContent]:
    """A node's parameters (ticket 12: bind and export sources, a name pattern,
    paging, and an answer cut between whole entries when it is too large)."""
    limit, error = _whole_argument(arguments, "limit", 1)
    if not error:
        offset, error = _whole_argument(arguments, "offset", 0)
    if error:
        return _fail(error + " Nothing was read.")
    pattern = arguments.get("pattern")
    params = {"nodePath": arguments["node_path"]}
    if pattern:
        params["pattern"] = pattern
    if limit is not None:
        params["limit"] = limit
    if offset:
        params["offset"] = offset
    try:
        async with TDClient() as client:
            response = await client.get("/api/nodes/detail", params=params)

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                node = data["data"]
                older = isinstance(node, dict) and "parameterCount" not in node
                cut = False
                if isinstance(node, dict) and isinstance(node.get("properties"), dict):
                    if older:
                        _page_here(node, pattern, limit, offset)
                    _shorten_values(node)
                    cut = _cap_parameters(node, ANSWER_MAX_BYTES - _PAR_NOTE_RESERVE)
                out = [TextContent(type="text", text=json.dumps(node, indent=2))]
                note = _parameters_note(node, cut, older) if isinstance(node, dict) else ""
                if note:
                    out.append(TextContent(type="text", text=note))
                return out
            return _fail(f"Failed: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


def _node_position(arguments: dict):
    """create_td_node's optional nodeX/nodeY: whole numbers. Returns (dict, error)."""
    out = {}
    for key in ("nodeX", "nodeY"):
        value = arguments.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not (
            isinstance(value, int) or (isinstance(value, float) and value.is_integer())
        ):
            return None, (
                f"{key} must be a whole number (network-editor units), got {value!r}. "
                "Nothing was created."
            )
        out[key] = int(value)
    return out, None


def _create_position_note(node: dict, asked: dict) -> str:
    """Where the created node is, from the position the SERVER returned.

    Never echoes the request: an older webserver ignores nodeX/nodeY and returns
    no position, and then the node must not be reported as placed.
    """
    x, y = node.get("nodeX"), node.get("nodeY")
    path = node.get("path", "unknown")
    how = f"place(op('{path}'), x, y) in execute_python_script"
    if x is None or y is None:
        if asked:
            return (
                "\n⚠️ Not placed: this webserver did not report a position, so it is an "
                "older version that ignores nodeX/nodeY. Place the node (and its docked "
                f"helpers) with {how}."
            )
        return (
            "\nPosition not reported by this webserver. Place the node with "
            f"nodeX/nodeY in the creating call, or with {how}."
        )
    if node.get("placed"):
        return f"\nPlaced at ({x}, {y}); docked helpers moved with it."
    text = f"\nLanded at ({x}, {y}), not placed."
    if asked:
        return text + f" The webserver did not apply nodeX/nodeY; place it with {how}."
    return text + (
        " Pass nodeX/nodeY in the creating call to place a node (docked helpers move "
        f"with it), or move it now with {how}."
    )


def _create_name_note(asked, node: dict) -> str:
    """A name asked for and not given: say so, so later calls use the real one.
    Since MCP API 1.10.0 the webserver refuses a taken name (``nameChecked``), so a
    different name means characters a node name cannot hold; an older component
    added a number to a taken name."""
    got = node.get("name")
    if not asked or not got or got == asked:
        return ""
    if node.get("nameChecked"):
        return (
            f"\n⚠️ Asked for the name `{asked}`; TouchDesigner named it `{got}` (it has "
            f"characters a node name cannot hold). Use `{got}` from now on."
        )
    return (
        f"\n⚠️ Asked for the name `{asked}`; TouchDesigner named it `{got}`. This webserver "
        "component is older than this client (MCP API before 1.10.0): it adds a number "
        "to a taken name instead of refusing, so a node with that name may already have "
        f"been there (or a timed-out earlier call made it). Use `{got}` from now on."
    )


async def create_td_node(arguments: dict) -> Sequence[TextContent]:
    """Create a new operator under a parent path."""
    position, error = _node_position(arguments)
    if error:
        return _fail(error)
    parameters = arguments.get("parameters")
    if parameters is not None and not isinstance(parameters, dict):
        return _fail(
            f"parameters must be an object of name: value, got {type(parameters).__name__}. "
            "Nothing was created."
        )
    if parameters is not None:
        position = {**position, "parameters": parameters}
    try:
        async with TDClient(read_timeout=60.0) as client:
            response = await client.post("/api/nodes", json={
                "parentPath": arguments["parent_path"],
                "nodeType": arguments["node_type"],
                "nodeName": arguments.get("node_name"),
                **position,
            })

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                node = data["data"]
                name = node.get("name", "unknown")
                op_type = node.get("type", "unknown")
                path = node.get("path", "unknown")
                text = f"Created node: {name} ({op_type}) at {path}"
                text += _create_name_note(arguments.get("node_name"), node)
                text += _create_parameters_note(node.get("parameters"), parameters, path)
                text += _create_position_note(node, position)
                text += _glsl_sidecar_note(node.get("glsl_sidecars"))
                text += _glsl_status_note(node.get("glslStatus"))
                text += _edit_notes(node)
                report = node.get("parameters")
                if isinstance(report, dict) and report.get("failed"):
                    # Created, but not every parameter asked for was set.
                    return _fail(text)
                return [TextContent(type="text", text=text)]
            return _fail(f"Failed: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=60.0))


def _read_back_note(result: dict, asked, partial: bool = False) -> str:
    """What TouchDesigner holds after the write, where it is not what was asked
    (a menu label kept as its token, a clamped number). Short when all match.
    Older webserver components do not read back: say so."""
    if "readBackChecked" not in result:
        return ("\nNot read back: this webserver component is older than this client."
                if partial else " (not read back: this webserver component is older "
                "than this client).")
    differs = result.get("readBackDiffers") or {}
    if not differs:
        if not result.get("readBackChecked"):
            return ""
        return "\nThe ones set read back as asked." if partial else ", read back as asked."
    asked = asked if isinstance(asked, dict) else {}
    lines = ["\n⚠️ Read back differently from what was asked:"]
    for name, got in list(differs.items())[:20]:
        lines.append(f"  - {name}: TouchDesigner holds {got!r} (asked {asked.get(name)!r})")
    if len(differs) > 20:
        lines.append(f"  ... and {len(differs) - 20} more")
    lines.append("Check that this is what you meant; menu parameters take their token "
                 "(get_td_node_parameters shows the values).")
    return "\n".join(lines)


def _create_parameters_note(report, asked=None, path: str = "the node") -> str:
    """create_td_node with ``parameters`` (ticket 09): the same read-back as
    update_td_node_parameters. Names each parameter not set (the node stays), and
    values read back differently. An older component that sends no report is said
    to be older."""
    if not isinstance(report, dict):
        if asked:
            return (
                "\n⚠️ The webserver component did not report on the parameters: it is "
                "older than this client (MCP API before 1.6.0). They may or may not be "
                f"set; read them with get_td_node_parameters on {path}."
            )
        return ""
    out = ""
    set_names = report.get("set") or []
    failed = report.get("failed") or []
    if failed:
        out += (f"\n⚠️ The node was created, but {len(failed)} parameter"
                f"{'s were' if len(failed) > 1 else ' was'} NOT set:")
        for f in failed:
            if isinstance(f, dict):
                out += f"\n  - {f.get('name')}: {f.get('reason')}"
        out += (f"\nThe node stays. Fix the names (get_td_node_parameters lists them) and "
                f"set them with update_td_node_parameters on {path}; do not create it again.")
    if set_names:
        out += f"\n{len(set_names)} parameter{'s' if len(set_names) > 1 else ''} set"
        if report.get("readBackDiffers"):
            out += "." + _read_back_note(report, asked, partial=True)
        elif "readBackChecked" in report:
            out += ", read back as asked."
        else:  # a component from 1.6.0 to 1.10.0 reads back without the count
            out += "."
    return out


def _partial_update_text(node_path: str, updated: list, failed: list) -> str:
    """update_td_node_parameters when some parameters were set and some were not."""
    lines = [
        f"PARTLY DONE on {node_path}: {len(updated)} of {len(updated) + len(failed)} "
        f"parameters set ({', '.join(map(str, updated))}); NOT set:"
    ]
    for f in failed:
        if isinstance(f, dict):
            lines.append(f"  - {f.get('name')}: {f.get('reason')}")
        else:
            lines.append(f"  - {f}")
    lines.append(
        "The ones set stay set. Fix the names or values not set (get_td_node_parameters "
        "lists the node's parameters) and send only those again."
    )
    return "\n".join(lines)


async def update_td_node_parameters(arguments: dict) -> Sequence[TextContent]:
    """Update parameters of an existing node."""
    try:
        async with TDClient() as client:
            response = await client.patch("/api/nodes/detail", json={
                "nodePath": arguments["node_path"],
                "properties": arguments["properties"]
            })

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                result = data["data"]
                updated = result.get("updated", [])
                failed = result.get("failed", [])
                text = f"Updated {len(updated)} parameters"
                if failed:
                    text = _partial_update_text(arguments["node_path"], updated, failed)
                text += _read_back_note(result, arguments["properties"], partial=bool(failed))
                text += _glsl_status_note(result.get("glslStatus"))
                text += _edit_notes(result)
                # Partly done is a failed call: what was asked did not all happen.
                return _fail(text) if failed else [TextContent(type="text", text=text)]
            if data.get("protected"):
                # Refused before anything was written (the webserver component).
                return _fail(f"Failed: {_why(data)}")
            asked = arguments["properties"]
            asked = ", ".join(map(str, asked)) if isinstance(asked, dict) else repr(asked)
            return _fail(
                f"Failed: {_why(data)}\nNothing was set on {arguments['node_path']} "
                f"(asked: {asked}). Check the names with get_td_node_parameters."
            )

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


async def delete_td_node(arguments: dict) -> Sequence[TextContent]:
    """Delete an operator."""
    try:
        async with TDClient() as client:
            response = await client.delete("/api/nodes", params={
                "nodePath": arguments["node_path"]
            })

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success"):
                text = f"Deleted: {arguments['node_path']}"
                text += _edit_notes(data.get("data") or {})
                return [TextContent(type="text", text=text)]
            return _fail(f"Failed: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


def _wire_refusal_notes(data: dict, node_path: str) -> str:
    """Ticket 58 (MCP API 1.13.1): what a refused wire's details add to the text.
    When TouchDesigner made no wire and raised no error, the text does not say what
    the input holds, nor that TouchDesigner may have put an empty step on the undo
    stack: say both, so nobody presses Ctrl+Z expecting it to undo a wire. A
    refusal whose text already says so, and an older component that sends no
    details, add nothing."""
    error = str(data.get("error") or "")
    out = ""
    inputs = data.get("inputs")
    if isinstance(inputs, list) and "holds" not in error:
        wired = _inputs_text({"path": node_path, "inputs": inputs})
        out += (f"\nInputs of {node_path} read back: {wired}" if wired
                else f"\n{node_path} has no wired inputs.")
    undo = data.get("undo")
    if isinstance(undo, dict) and undo.get("recorded") and "undo step" not in error:
        out += (f"\nTouchDesigner may have recorded an empty undo step ({undo.get('step')}): "
                "Ctrl+Z on it changes nothing here.")
    return out


def _route_missing(route_error) -> bool:
    """A component older than the route answers it with "No route
    matched" (HTTP 200, success false)."""
    return isinstance(route_error, str) and "No route matched" in route_error


async def wire_td_node(arguments: dict) -> Sequence[TextContent]:
    """Ticket 39: connect or disconnect one input of a node (one undo step)."""
    action = str(arguments.get("action") or "connect").strip().lower()
    if action not in ("connect", "disconnect"):
        return _fail(f'wire_td_node: action must be "connect" or "disconnect", got '
                     f"{arguments.get('action')!r}. Nothing was sent to TouchDesigner.")
    body = {"nodePath": arguments["node_path"],
            "inputIndex": arguments.get("input_index", 0),
            "action": action}
    if action == "connect":
        if not arguments.get("source_path"):
            return _fail("wire_td_node: source_path is needed to connect. Nothing was sent "
                         "to TouchDesigner.")
        body["sourcePath"] = arguments["source_path"]
        body["outputIndex"] = arguments.get("output_index", 0)
        body = {k: body[k] for k in ("nodePath", "inputIndex", "sourcePath", "outputIndex",
                                     "action")}
    try:
        async with TDClient() as client:
            response = await client.post("/api/nodes/wire", json=body)
            if response.status_code != 200:
                return _fail(_status_message(response))
            data = response.json()
            if not data.get("success"):
                if _route_missing(data.get("error")):
                    return _fail(
                        "wire_td_node is not in this webserver component (MCP API older "
                        "than 1.12.0): nothing was wired. Swap in the current "
                        "mcp_webserver_base.tox, or make the wire with execute_python_script "
                        "(`op(dst).inputConnectors[i].connect(op(src).outputConnectors[o])`).")
                return _fail(f"Not wired: {_why(data)}" + _wire_refusal_notes(
                    data, arguments["node_path"]))
            d = data.get("data") or {}
            node = d.get("node") or arguments["node_path"]
            if d.get("action") == "disconnect":
                was = _wire_sources(d.get("replaced") or [])
                head = (f"Disconnected input {d.get('input')} of {node} (was {was})."
                        if d.get("changed") else
                        f"Input {d.get('input')} of {node} had no wire; nothing changed.")
            else:
                head = (f"Connected {d.get('source')} (output {d.get('output')}) → {node} "
                        f"(input {d.get('input')}).")
                if d.get("replaced"):
                    head += " Replaced: " + _wire_sources(d["replaced"]) + "."
            wired = _inputs_text({"path": node, "inputs": d.get("inputs") or []})
            lines = [head, f"Inputs of {node} read back: {wired}" if wired
                     else f"{node} now has no wired inputs."]
            text = "\n".join(lines)
            if d.get("changed"):
                text += _edit_notes(d)
            return [TextContent(type="text", text=text)]
    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


async def execute_python_script(arguments: dict) -> Sequence[TextContent]:
    """Execute arbitrary Python script in TouchDesigner.

    Each script goes out with a fresh id: the webserver keeps the script's result
    under it, so when this wait ends before the script does, the timeout message
    names the id to collect it with instead of running the script again.
    """
    script_id = secrets.token_hex(4)
    try:
        async with TDClient(read_timeout=120.0) as client:
            response = await client.post("/api/td/server/exec", json={
                "script": arguments["script"],
                "script_id": script_id,
            })

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                result = data["data"]
                text = f"## Script Execution Result\n\n"
                if result.get("result") is not None:
                    text += f"**Result**: {result['result']}\n"
                if result.get("stdout"):
                    text += f"\n**Stdout**:\n```\n{result['stdout']}\n```\n"
                if result.get("stderr"):
                    text += f"\n**Stderr**:\n```\n{result['stderr']}\n```\n"
                text += _edit_notes(result)
                return [TextContent(type="text", text=_cut_answer(text))]
            return _fail(_cut_answer(f"Failed: {_script_failure(_why(data))}"))

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=120.0, script=True,
                                            script_id=script_id))


async def exec_node_method(arguments: dict) -> Sequence[TextContent]:
    """Call a method on a node."""
    try:
        async with TDClient() as client:
            response = await client.post("/api/td/nodes/exec", json={
                "nodePath": arguments["node_path"],
                "method": arguments["method"],
                "args": arguments.get("args", []),
                "kwargs": arguments.get("kwargs", {})
            })

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                # R5e dedupe: the full JSON dump already carries restorePoint, so on
                # the skipped/unavailable states the appended note would render it
                # twice. When the note fires, drop the raw key from the rendered
                # copy — the note is the salient form; ok/not_run keep the raw JSON.
                payload = data["data"]
                note = _restore_point_note(payload)
                if note:
                    payload = {k: v for k, v in payload.items() if k != "restorePoint"}
                # `undo` is said in words only when the edit is not an undo step.
                payload = {k: v for k, v in payload.items() if k != "undo"}
                text = json.dumps(payload, indent=2)
                text += _edit_notes(data["data"])
                return [TextContent(type="text", text=_cut_answer(
                    text, advice=_METHOD_CUT_ADVICE))]
            return _fail(_cut_answer(f"Failed: {_why(data)}"))

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0, script=True))


async def get_td_node_errors(arguments: dict) -> Sequence[TextContent]:
    """Check node and descendant errors."""
    try:
        async with TDClient() as client:
            params = {"nodePath": arguments["node_path"]}
            if arguments.get("recurse") is not None:
                params["recurse"] = arguments["recurse"]

            response = await client.get("/api/nodes/errors", params=params)

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                return [TextContent(type="text", text=json.dumps(data["data"], indent=2))]
            return _fail(f"Failed: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


async def get_td_classes(arguments: dict) -> Sequence[TextContent]:
    """List TouchDesigner Python classes.

    B25 — `mode` arg controls response size:
      "full"    (default, ~50k tokens): every class with full docstring.
      "summary" (~150 tokens):           category counts only.
      "names"   (~1-2k tokens):          sorted name list, no descriptions.
    """
    try:
        mode = (arguments.get("mode") or "full").strip().lower()
        params = {"mode": mode} if mode in ("summary", "names") else {}
        async with TDClient() as client:
            response = await client.get("/api/td/classes", params=params)

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                return [TextContent(type="text", text=json.dumps(data["data"], indent=2))]
            return _fail(f"Failed: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


_CLASS_DETAIL_MODES = ("own", "chain", "full")


def _class_cut_advice(class_name: str) -> str:
    return _JSON_CUT_NOTE + (
        f"Ask for less: get_td_class_details(class_name='{class_name}') gives its own "
        "members and its inheritance chain; mode='chain' lists every member by name "
        "under the class that defines it."
    )


def _render_class_details(details: dict, asked: str, class_name: str) -> str:
    """The answer for get_td_class_details, always under the answer limit.

    An older webserver ignores ``mode`` and sends every member with its description
    (about 80 KB for containerCOMP) with no ``mode`` key. For ``own``/``chain`` the
    client then lists the members by name only and says why.
    """
    if "mode" not in details and asked != "full":
        names = lambda key: [m.get("name") for m in details.get(key) or [] if isinstance(m, dict)]
        details = {
            "name": details.get("name", class_name),
            "type": details.get("type"),
            "description": details.get("description", ""),
            "methods": names("methods"),
            "properties": names("properties"),
        }
        note = (
            f"Note: this is an older webserver; it ignores mode='{asked}' and sends "
            "every member, inherited ones included, with no word of the class that "
            "defines each. Listed by name only to keep the answer short. Update the "
            "webserver component for the class's own members and its chain.\n\n"
        )
        return _cut_answer(note + json.dumps(details, indent=2),
                           advice=_class_cut_advice(class_name))
    return _cut_answer(json.dumps(details, indent=2), advice=_class_cut_advice(class_name))


async def get_td_class_details(arguments: dict) -> Sequence[TextContent]:
    """Get details of a specific TouchDesigner class.

    ``mode``: "own" (default) = the class's own members, its MRO chain and how to
    get the rest; "chain" = every member by defining class, names only; "full" =
    every member with its description, cut at the answer limit.
    """
    try:
        class_name = arguments["class_name"]
        mode = (arguments.get("mode") or "own").strip().lower()
        if mode not in _CLASS_DETAIL_MODES:
            return _fail(
                f"Invalid mode {mode!r}: use 'own' (default), 'chain' or 'full'."
            )
        async with TDClient() as client:
            response = await client.get(f"/api/td/classes/{class_name}", params={"mode": mode})

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                return [TextContent(type="text", text=_render_class_details(data["data"], mode, class_name))]
            return _fail(f"Failed: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


async def get_td_module_help(arguments: dict) -> Sequence[TextContent]:
    """Get Python help() for module/class.

    W6.2 (B35) — `mode` defaults to 'summary' (~1-3 KB, attribute list +
    first docstring line). Pass `mode='full'` for the complete pydoc text.
    No cap on full mode; narrow your target (e.g. 'td.OP' not 'td') to
    keep response size sane.
    """
    try:
        mode = (arguments.get("mode") or "summary").strip().lower()
        async with TDClient() as client:
            response = await client.get("/api/td/modules/help", params={
                "moduleName": arguments["target"],
                "mode": mode,
            })

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                return [TextContent(type="text", text=data["data"].get("helpText", "No help available"))]
            return _fail(f"Failed: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=20.0))


def _unnumbered_lines(d: dict) -> str:
    """What TouchDesigner did to ``<base>.toe`` (it writes it on every numbered save,
    creating it if absent; reported, not undone), and the Increment Filename
    preference. Since MCP API 1.10.0 the webserver switches that preference off for
    the save (``increment_preference``); an older component does not."""
    unnumbered = d.get("unnumbered_path")
    text = ""
    if d.get("unnumbered_rewritten") and unnumbered:
        what = "rewritten" if d.get("unnumbered_existed", True) else "created"
        text += f"- **Also {what} by TouchDesigner**: `{unnumbered}` (it now holds this save)\n"
    if "increment_preference" not in d:
        return text + (
            "- ⚠️ **Older webserver component** (MCP API before 1.10.0): it does not switch "
            "off TouchDesigner's Increment Filename preference for the save, so the number "
            "written may be one above the one asked. Swap in the current "
            "mcp_webserver_base.tox.\n"
        )
    pref = d.get("increment_preference") or {}
    if pref.get("switched_off") and pref.get("restored") is False:
        text += (
            f"- ⚠️ **TouchDesigner's Increment Filename preference is 0 now** and could not "
            f"be set back to {pref.get('before')!r} ({pref.get('restore_error') or 'no detail'}). "
            "Tell the user to set it back in Edit > Preferences > General.\n"
        )
    return text


def _render_increment_save(d: dict) -> str:
    """save_td_project(mode="increment"): the file really written, read back by the
    webserver from project.name/folder, never the one asked for."""
    text = "## Saved to the next numbered file\n\n"
    text += f"- **Written**: `{d.get('path')}` (read back from the project)\n"
    if not d.get("landed_as_asked", True):
        text += (
            f"- **Asked for**: `{d.get('asked_path')}`; TouchDesigner wrote the file "
            "above instead\n"
        )
    text += f"- **The open project is now**: `{d.get('path')}` (was `{d.get('previous_path')}`)\n"
    text += _unnumbered_lines(d)
    text += f"- **mutation_seq** (receipt): {d.get('mutation_seq')}\n"
    warnings = d.get("warnings") or []
    if warnings:
        text += "\n⚠️ Warnings (the save went ahead):\n"
        text += "".join(f"- {w}\n" for w in warnings)
    return text


async def save_td_project(arguments: dict) -> Sequence[TextContent]:
    """mode="checkpoint" (default): a dialog-proof checkpoint of the last-saved .toe
    (D3). mode="increment": save unsaved work to the next free numbered file."""
    mode = arguments.get("mode") or "checkpoint"
    if mode not in ("checkpoint", "increment"):
        return _fail(
            f"Unknown save mode {mode!r}: use \"checkpoint\" (copy the last-saved file) "
            "or \"increment\" (save unsaved work to the next numbered file)."
        )
    try:
        # The copy (or save) blocks TD's single main thread; a realistically large
        # project can take a moment. Generous read timeout so a big-project save
        # doesn't look like a hang.
        async with TDClient(read_timeout=60.0) as client:
            # Checkpoint sends an empty body, which every webserver component reads.
            body = {"mode": "increment"} if mode == "increment" else {}
            response = await client.post("/api/td/server/save", json=body)

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                d = data["data"]
                if mode == "increment":
                    if d.get("mode") == "increment":
                        return [TextContent(type="text", text=_render_increment_save(d))]
                    # An older webserver ignores the mode and copies the last-saved file.
                    return _fail(
                        "⚠️ The project was NOT saved: this webserver does not support "
                        "mode=\"increment\" (it is older than this client) and made a "
                        f"checkpoint copy of the last-saved file instead: `{d.get('path')}`. "
                        "Unsaved work is only in TouchDesigner. Ask the user to save "
                        "(Ctrl+S), or update the webserver component."
                    )
                text = "## Checkpoint saved\n\n"
                text += f"- **Snapshot**: `{d.get('path')}`\n"
                text += f"- **Source**: `{d.get('source_path')}`\n"
                text += f"- **Captures last-saved state as of**: {d.get('source_mtime')}\n"
                text += f"- **mutation_seq** (receipt): {d.get('mutation_seq')}\n"
                if d.get("warning"):
                    text += f"\n⚠️ {d['warning']}\n"
                return [TextContent(type="text", text=text)]
            return _fail(f"Failed: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=60.0))


_KEPT_RESULT_CUT_ADVICE = (
    "The kept result is longer than one answer can show. If you need the middle, run a "
    "smaller read: print counts or a sample, or write the output to a file in the script."
)


def _kept_script_text(kept: dict) -> str:
    """A kept script result, laid out like the script tool's own answer."""
    lines = ["## Kept script result", ""]
    lines.append(f"**Script** `{kept.get('id')}`: `{kept.get('script_head', '')}`")
    ran = f"**Ran**: started {kept.get('started')}, took {kept.get('seconds')} s, outcome {kept.get('outcome')}"
    if kept.get("mutation_seq") is not None:
        ran += f", mutation_seq {kept['mutation_seq']}"
    lines.append(ran)
    for field, sizes in (kept.get("cut") or {}).items():
        lines.append(f"**Cut**: {field} keeps {sizes.get('kept')} of {sizes.get('of')} "
                     "characters, its start and its end.")
    if kept.get("error"):
        lines.append(f"\n**Error**: {kept['error']}")
    if kept.get("result") is not None:
        lines.append(f"\n**Result**: {kept['result']}")
    if kept.get("stdout"):
        lines.append(f"\n**Stdout**:\n```\n{kept['stdout']}\n```")
    if kept.get("stderr"):
        lines.append(f"\n**Stderr**:\n```\n{kept['stderr']}\n```")
    return "\n".join(lines)


def _mutation_status_text(status: dict, script_id: Optional[str]) -> str:
    """The status as JSON, as it always was. When a kept script was asked for, that
    comes first in words: the script, the server's reason there is none, or (an
    older webserver component) that none are kept."""
    if not script_id:
        return json.dumps(status, indent=2)
    status = dict(status)
    if "script" not in status:
        head = ("This webserver component keeps no script results (that needs MCP API "
                "1.10.0 or newer; update the component in the project). Here is what it "
                "does report:")
    else:
        kept = status.pop("script")
        note = status.pop("script_note", None)
        head = _kept_script_text(kept) if kept else (note or "No result is kept under that id.")
    return _cut_answer(f"{head}\n\n{json.dumps(status, indent=2)}", advice=_KEPT_RESULT_CUT_ADVICE)


async def get_mutation_status(arguments: dict) -> Sequence[TextContent]:
    """Report what committed since server start — the post-timeout recovery surface (D3).
    With ``script_id`` it also collects that script's kept result."""
    script_id = arguments.get("script_id")
    script_id = str(script_id).strip() if script_id not in (None, "") else None
    # Collecting a result means the script may still be running: this request waits
    # in line behind it, so give it the script tool's own wait, not 20 s.
    read_timeout = 120.0 if script_id else 20.0
    try:
        async with TDClient(read_timeout=read_timeout) as client:
            response = await client.get("/api/td/server/mutation_status",
                                        params={"script_id": script_id} if script_id else None)

            if response.status_code != 200:
                return _fail(_status_message(response))

            data = response.json()
            if data.get("success") and data.get("data"):
                return [TextContent(type="text", text=_mutation_status_text(data["data"], script_id))]
            return _fail(f"Failed: {_why(data)}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=read_timeout))


# =============================================================================
# TOOL DEFINITIONS (for mcp_server.py list_tools)
# =============================================================================

# MCP risk annotations (W4b, audit cluster C3). Owner-decided: ship only the three
# named hints (openWorldHint omitted). destructiveHint/idempotentHint are meaningful
# only when readOnlyHint is false.
#   READ_ONLY       — reads/captures live state; no graph mutation (captures force a
#                     cook, which is not a persistent mutation).
#   WRITE_CHECKPOINT — writes a file to disk (an honest readOnlyHint=False), does NOT
#                     mutate the live graph, and overwrites a stable target
#                     (checkpoint-idempotent). D3's save_td_project only (its
#                     default mode; mode="increment" is not idempotent — see
#                     docs/TOOL_RISK_ANNOTATIONS.md, owner decision pending). Distinct
#                     from DESTRUCTIVE (no graph mutation) and from the offline
#                     WRITE_ADDITIVE (which pins idempotentHint=False).
#   DESTRUCTIVE     — mutates/destroys live graph state or runs arbitrary code
#                     (create/update/delete node, execute_python_script, exec_node_method).
# Shared singletons — never mutated. See docs/TOOL_RISK_ANNOTATIONS.md.
READ_ONLY = ToolAnnotations(readOnlyHint=True)
WRITE_CHECKPOINT = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True
)
DESTRUCTIVE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=False
)

TD_LIVE_TOOLS: List[Tool] = [
    # Visual Feedback Tools (9)
    Tool(
        annotations=READ_ONLY,
        name="capture_top_output",
        description="Capture a TOP operator's rendered output as an image. Returns base64-encoded JPEG/PNG. Requires TouchDesigner running with WebServer DAT.",
        inputSchema={
            "type": "object",
            "properties": {
                "operator_path": {
                    "type": "string",
                    "description": "Path to TOP operator (e.g., /project1/moviefilein1)"
                },
                "resolution": {
                    "anyOf": [
                        {"type": "integer", "minimum": 1},
                        {"type": "string", "enum": ["original", "256", "512", "1024"]}
                    ],
                    "default": "original",
                    "description": "Output size: a whole number (longest side in pixels, aspect kept, never enlarged beyond the TOP's own size) or \"original\". The strings \"256\"/\"512\"/\"1024\" still work. The answer states the delivered and the original size."
                },
                "format": {
                    "type": "string",
                    "enum": ["jpeg", "png"],
                    "default": "jpeg",
                    "description": "Image format"
                },
                "quality": {
                    "type": "number",
                    "minimum": 0.1,
                    "maximum": 1.0,
                    "default": 0.85,
                    "description": "JPEG quality (ignored for PNG)"
                }
            },
            "required": ["operator_path"]
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="get_top_info",
        description="Get metadata about a TOP operator (resolution, aspect, pixel format, GPU memory, cook time) without capturing. On a POP: point, primitive and vertex counts, bounds, every attribute with its type and components, and a capped sample of values, read from the POP itself (fresh right after a change, unlike a POP to CHOP). The cook time says how many frames ago the operator last cooked; an operator nothing views or uses stops cooking and keeps an old cook time.",
        inputSchema={
            "type": "object",
            "properties": {
                "operator_path": {
                    "type": "string",
                    "description": "Path to a TOP or POP operator"
                },
                "sample_count": {
                    "type": "integer", "minimum": 0, "maximum": 20, "default": 5,
                    "description": "POP only: values per attribute (at most 20)"
                },
                "sample_start": {
                    "type": "integer", "minimum": 0, "default": 0,
                    "description": "POP only: first point (vertex, primitive) sampled"
                }
            },
            "required": ["operator_path"]
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="get_cook_performance",
        description=(
            "What a component costs to run: the operators under path ranked by their own "
            "cook time (CPU + GPU, or sort by one), each with CPU and GPU ms, its share of "
            "the frame and how many frames ago it last cooked (an operator that stopped "
            "cooking keeps old numbers). Capped and paged (limit, offset) with the totals "
            "and the count left out; the components directly under path are listed with "
            "what cooked inside each, to read a large project one branch at a time. Read-only: "
            "nothing cooks."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "path": {"type": "string", "default": "/",
                         "description": "Branch to read (a component); \"/\" = the whole "
                                        "project without TouchDesigner's /ui and /sys"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                "offset": {"type": "integer", "minimum": 0, "default": 0},
                "sort": {"type": "string", "enum": ["total", "cpu", "gpu"], "default": "total"},
                "family": {"type": "string",
                           "enum": ["TOP", "CHOP", "SOP", "DAT", "MAT", "COMP", "POP"]}
            },
            "required": []
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="get_cook_errors",
        description="Get the current cook errors of the project (TouchDesigner's own /ui and /sys are left out and counted unless include_interface=true). Errors indicate operators that failed to cook. A failed Python callback (Script CHOP/DAT onCook, Execute DAT) is listed with its traceback, the DAT that holds it and the operator it is docked to; TouchDesigner shows it nowhere else.",
        inputSchema={
            "type": "object",
            "properties": {
                "source_filter": {
                    "type": "string",
                    "description": "Filter errors by source operator path"
                },
                "severity_filter": {
                    "type": "string",
                    "enum": ["info", "warning", "error", "fatal"],
                    "description": "Filter by severity level"
                },
                "limit": {
                    "type": "integer",
                    "default": 100,
                    "description": "Maximum number of errors to return"
                },
                "include_interface": {
                    "type": "boolean",
                    "default": False,
                    "description": "Also list errors in TouchDesigner's own interface (/ui, /sys); by default they are left out and counted"
                }
            },
            "required": []
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="get_error_summary",
        description="Count the project's errors by severity (info, warning, error, fatal), failed Python callbacks included. TouchDesigner's own /ui and /sys are left out and counted unless include_interface=true.",
        inputSchema={
            "type": "object",
            "properties": {
                "include_interface": {
                    "type": "boolean",
                    "default": False,
                    "description": "Also count errors in TouchDesigner's own interface (/ui, /sys); by default they are left out and counted"
                }
            },
            "required": []
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="capture_network_layout",
        description="Get network layout data showing operators and connections within a COMP. Returns node positions and connection graph: each wire with its output and input index; wires into or out of the COMP are flagged, not left out. Lists nodes that sit on top of each other, docked DATs included.",
        inputSchema={
            "type": "object",
            "properties": {
                "comp_path": {
                    "type": "string",
                    "description": "Path to COMP (e.g., /project1)"
                },
                "depth": {
                    "type": "integer",
                    "default": 1,
                    "description": "How deep to search for children"
                }
            },
            "required": ["comp_path"]
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="get_python_exceptions",
        description="Get Python exceptions in the project: failed callbacks first (traceback, the DAT that holds it, the operator it is docked to), then Python errors from Error DATs and errors(). TouchDesigner's own /ui and /sys are left out and counted unless include_interface=true.",
        inputSchema={
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "default": 50,
                    "description": "Maximum number of exceptions to return"
                },
                "include_interface": {
                    "type": "boolean",
                    "default": False,
                    "description": "Also list exceptions in TouchDesigner's own interface (/ui, /sys); by default they are left out and counted"
                }
            },
            "required": []
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="capture_op_viewer",
        description="Universal operator viewer - captures any operator type (TOP, CHOP, SOP, DAT, MAT, COMP, POP). Returns a rendered image for visual ops (POP/SOP images carry a point/prim-count + bounds sidecar), text for DATs, channel data for CHOPs. POP/SOP/MAT/COMP captures take ~0.1s (two-phase render).",
        inputSchema={
            "type": "object",
            "properties": {
                "operator_path": {
                    "type": "string",
                    "description": "Path to ANY operator"
                },
                "resolution": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "Longest side in pixels. A TOP comes back at its own size "
                        "unless a smaller size is asked for (aspect kept, never "
                        "enlarged; the answer names the original size). Other "
                        "operators render a square viewer of this size, 512 when "
                        "omitted."
                    )
                },
                "format": {
                    "type": "string",
                    "enum": ["jpeg", "png"],
                    "default": "jpeg"
                },
                "quality": {
                    "type": "number",
                    "minimum": 0.1,
                    "maximum": 1.0,
                    "default": 0.85
                }
            },
            "required": ["operator_path"]
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="get_glsl_status",
        description=(
            "Whether a GLSL op (glslTOP, glslmultiTOP, glslPOP, glslMAT) compiled. A "
            "failed compile can leave the op's errors() empty, so get_td_node_errors "
            "is not enough after a shader edit. The op is cooked first, so an edit "
            "just made is compiled. The compile log is read from the op's Info DAT "
            "(a docked one or <name>_info; with none, a temporary one is made and "
            "removed) and the op's warnings are checked. The answer gives the "
            "verdict, the compiler's ERROR lines, the op's errors and warnings and, "
            "when it is not OK, the DAT holding each shader stage and the file that "
            "DAT syncs to. Pass file_path after editing a shader file on disk: every "
            "GLSL op fed by a DAT synced to it is checked. It does not read uniform "
            "values."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "node_path": {
                    "type": "string",
                    "description": "Path to the GLSL operator to check (e.g. /project1/glsl1)"
                },
                "file_path": {
                    "type": "string",
                    "description": "Alternative: a shader file on disk — checks every GLSL op fed by a DAT synced to it"
                }
            },
            "required": []
        }
    ),

    # Core TD CRUD Tools (15, incl. the D3/W6a session tools)
    Tool(
        annotations=READ_ONLY,
        name="get_td_info",
        description="The live server's identity and health call (there is no get_server_info here; that one is on the offline td-builder server): TouchDesigner version, MCP API version, which project file is open, its save number, whether it has unsaved changes, and the timeline (frame, rate, playing or paused) with the cook rate. After a timeout, call it once: it says why TouchDesigner does not answer.",
        inputSchema={
            "type": "object",
            "properties": {},
            "required": []
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="get_td_nodes",
        description="List nodes under a parent path in TouchDesigner, each with its wired inputs (in: 0←ramp1, 1←noise1(out 1); a source in another COMP by its path). Direct children; with pattern, the whole tree below. op_type and family keep one type or family.",
        inputSchema={
            "type": "object",
            "properties": {
                "parent_path": {
                    "type": "string",
                    "description": "Parent path to list nodes from (e.g., /project1)"
                },
                "pattern": {
                    "type": "string",
                    "description": "Optional filter pattern"
                },
                "op_type": {
                    "type": "string",
                    "description": "Keep one operator type, TouchDesigner's name (glslTOP, noiseCHOP)"
                },
                "family": {
                    "type": "string",
                    "enum": ["TOP", "CHOP", "SOP", "DAT", "MAT", "COMP", "POP"],
                    "description": "Keep one family"
                },
                "include_properties": {
                    "type": "boolean",
                    "default": False
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Maximum number of nodes to return (default 200 server-side; response is count-flagged when truncated)"
                }
            },
            "required": ["parent_path"]
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="get_td_node_parameters",
        description=(
            "Get the parameters of a node: each value, and in _expressions what drives "
            "a parameter not set by hand (an expression's expr, a bind's bindExpr, an "
            "export's exportOP and exportSource channel or cell). pattern keeps matching "
            "names (TouchDesigner wildcards, case-sensitive, several separated by spaces "
            "or commas); limit and offset page the list. An answer over the answer limit "
            "is cut between whole parameters and says the offset of the next ones."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "node_path": {
                    "type": "string",
                    "description": "Full path to node"
                },
                "pattern": {
                    "type": "string",
                    "description": "Optional: parameter names to keep, e.g. \"t* rot*\" or \"amp,period\""
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Optional: most parameters to return"
                },
                "offset": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Optional: first parameter to return, counted from 0 (the nextOffset of a cut answer)"
                }
            },
            "required": ["node_path"]
        }
    ),
    Tool(
        annotations=DESTRUCTIVE,
        name="create_td_node",
        description=(
            "Create a new operator under a parent path in running TouchDesigner. "
            "GLSL-family ops (glslTOP/glslPOP/glslMAT) ship with docked sidecars "
            "TD creates automatically — the reply names the shader DAT(s) to "
            "write code into, the <name>_info DAT where compile errors land, and "
            "the pre-wired shader-source pars; use those, do not create your own. "
            "Pass nodeX/nodeY to place the node at creation (docked helpers move with "
            "it); the reply states the position the node really has. Pass parameters "
            "to set starting values in the same call; they are read back like "
            "update_td_node_parameters, and a name the node lacks is listed as not set "
            "(the node stays). A node_name that "
            "already exists in the parent (any type) is refused: nothing is created and "
            "the reply names the node there, its type and path; use it or choose another "
            "name (a retry after a timeout is told the first attempt made it)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "parent_path": {
                    "type": "string",
                    "description": "Parent path where node will be created"
                },
                "node_type": {
                    "type": "string",
                    "description": "Type of node to create (e.g., 'noiseTOP', 'mathCHOP')"
                },
                "node_name": {
                    "type": "string",
                    "description": "Optional name for the new node"
                },
                "nodeX": {
                    "type": "integer",
                    "description": "Optional network-editor X position, set at creation"
                },
                "nodeY": {
                    "type": "integer",
                    "description": "Optional network-editor Y position, set at creation"
                },
                "parameters": {
                    "type": "object",
                    "description": (
                        "Optional starting parameters, name: value, set in the same call "
                        "and the same undo step (the same values update_td_node_parameters "
                        "takes, menu tokens included)"
                    )
                }
            },
            "required": ["parent_path", "node_type"]
        }
    ),
    Tool(
        annotations=DESTRUCTIVE,
        name="update_td_node_parameters",
        description=(
            "Update parameters of an existing node in running TouchDesigner. Note: a watching "
            "Parameter Execute DAT WILL fire onValueChange on these writes — callbacks are a "
            "value diff at the frame boundary, source-blind (rewriting an unchanged value "
            "fires nothing). To fire a pulse par's onPulse, run op('/path').par.<x>.pulse() "
            "via execute_python_script (exec_node_method cannot resolve dotted par paths). "
            "GLSL-affecting writes get a compile-status receipt; if the checked GLSL op "
            "has no Info DAT, a persistent <name>_info is created and docked to it; on a "
            "GLSL POP it also names any outputattrs entry its output does not have. "
            "Refused on the TD Builder webserver component this tool talks through and "
            "anything inside it (nothing is changed; reading them works)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "node_path": {
                    "type": "string",
                    "description": "Full path to node"
                },
                "properties": {
                    "type": "object",
                    "description": "Parameter name-value pairs to update"
                }
            },
            "required": ["node_path", "properties"]
        }
    ),
    Tool(
        annotations=DESTRUCTIVE,
        name="delete_td_node",
        description=(
            "Delete an operator from running TouchDesigner. Refused for the TD Builder "
            "webserver component this tool talks through, anything inside it, and a "
            "component that contains it: deleting it cuts the live connection."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "node_path": {
                    "type": "string",
                    "description": "Full path to node to delete"
                }
            },
            "required": ["node_path"]
        }
    ),
    Tool(
        annotations=DESTRUCTIVE,
        name="wire_td_node",
        description=(
            "Connect or disconnect ONE input of a node in running TouchDesigner, as one "
            "undo step. connect: output_index of source_path into input_index of "
            "node_path (a wire already there is replaced); a component works at either "
            "end. disconnect: removes the wire into input_index. The answer lists the "
            "node's inputs read back. Several wires: one execute_python_script."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "node_path": {"type": "string",
                              "description": "Path of the node whose input is wired"},
                "input_index": {"type": "integer", "minimum": 0, "default": 0},
                "source_path": {"type": "string",
                                "description": "connect: path of the source, or the name "
                                               "of a node beside node_path"},
                "output_index": {"type": "integer", "minimum": 0, "default": 0},
                "action": {"type": "string", "enum": ["connect", "disconnect"],
                           "default": "connect"}
            },
            "required": ["node_path"]
        }
    ),
    Tool(
        annotations=DESTRUCTIVE,
        name="execute_python_script",
        description=(
            "Execute arbitrary Python script in TouchDesigner. Returns result, stdout, and stderr.\n"
            "An answer over 24 KB (TD_ANSWER_MAX_BYTES) is cut in the middle: print counts or "
            "samples, or write long output to a file and read the part you need.\n"
            "\n"
            "IF THE CALL TIMES OUT OR IS CUT OFF: TouchDesigner still finishes the script, "
            "and its result is kept. Do not run it again: call "
            "get_mutation_status(script_id=\"last\") (or the id the timeout message names) "
            "to collect the result and printed output.\n"
            "\n"
            "PERFORMANCE: prefer bulk DAT-read methods over cell-by-cell iteration.\n"
            "  Table DAT: op('/path').rows()    -> nested list of all rows\n"
            "  Text DAT:  op('/path').text      -> full text\n"
            "Measured (Wave 4 B31, 1000x24 float table):\n"
            "  - rows()                  : ~0.75 ms  (recommended)\n"
            "  - cell-by-cell 1000x24    : ~11 ms    (15x slower)\n"
            "The 1000-row case is fine in isolation, but if you're chaining many such reads\n"
            "in one script the total can compound — bulk is always safer.\n"
            "\n"
            "AVAILABLE GLOBALS (Wave 3 B16): op, ops, td, tdu, project, root, absTime, app, ui, "
            "iop, ipar, ext, mod, families, monitors, licenses, sysinfo, result. "
            "`me` and `parent` are sentinels in this context (scripts run outside any node) "
            "and raise a clear RuntimeError on access pointing you to op('/abs/path').\n"
            "\n"
            "SAVING: never ui.* (messageBox/chooseFile/chooseFolder/…), and never "
            "project.save() with no path or onto an existing file: a dialog opened by a "
            "script blocks every later request until someone clicks it (no timeout "
            "rescue). Both save forms are refused. To save work, use the save_td_project "
            "tool with mode=\"increment\" (next free numbered file, reports the file "
            "really written); a save to a new path that does not exist yet is allowed.\n"
            "\n"
            "EXECUTE DAT CALLBACKS: onValueChange fires for scripted par.val= writes from "
            "this tool, bind-driven changes, and UI edits alike — a value diff at the frame "
            "boundary, source-blind; rewriting an unchanged value fires nothing. onPulse "
            "fires on par.pulse(). On the Execute DAT: op='.' is itself, '..' is its parent; "
            "empty op/pars scope matches nothing and fails SILENTLY — a callback that never "
            "fires is a scope bug, not a source filter. The pulse-enable toggle is named "
            "'onpulse', not 'pulse'. Pulse/callback effects are not visible until the "
            "next frame — verify with a separate call."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "script": {
                    "type": "string",
                    "description": "Python script to execute. Prefer bulk DAT-read methods (rows(), text) over cell-by-cell iteration for tables ≥ 500 rows."
                },
                "check_path": {
                    "type": "string",
                    "description": "The component the script changes, e.g. /project1/comp. The error check after the script reads only there. Without it the whole project is checked (TouchDesigner's own /ui and /sys left out)."
                }
            },
            "required": ["script"]
        }
    ),
    Tool(
        annotations=DESTRUCTIVE,
        name="exec_node_method",
        description="Call a method on a node in TouchDesigner.",
        inputSchema={
            "type": "object",
            "properties": {
                "node_path": {
                    "type": "string",
                    "description": "Full path to node"
                },
                "method": {
                    "type": "string",
                    "description": "Method name to call"
                },
                "args": {
                    "type": "array",
                    "description": "Positional arguments"
                },
                "kwargs": {
                    "type": "object",
                    "description": "Keyword arguments"
                }
            },
            "required": ["node_path", "method"]
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="get_td_node_errors",
        description="Check node and descendant errors and warnings. A failed Python callback is included (isCallbackError, with the traceback and dockedTo); asked for a Script CHOP or DAT, its docked callbacks DAT is read too.",
        inputSchema={
            "type": "object",
            "properties": {
                "node_path": {
                    "type": "string",
                    "description": "Path to node to check"
                },
                "recurse": {
                    "type": "boolean",
                    "default": True,
                    "description": "Include descendant errors"
                }
            },
            "required": ["node_path"]
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="get_td_classes",
        description=(
            "List TouchDesigner Python classes from the `td` module. "
            "Use `mode='summary'` to get just category counts (~150 tokens) or "
            "`mode='names'` for a sorted name list (~1-2k tokens) instead of the "
            "default full dump (~50k tokens)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["full", "summary", "names"],
                    "description": "Response detail level. Default 'full' returns every class with its docstring. 'summary' returns category counts. 'names' returns a sorted name list with no descriptions.",
                    "default": "full"
                }
            },
            "required": []
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="get_td_class_details",
        description=(
            "Get details of a specific TouchDesigner Python class. Default "
            "`mode='own'`: the members the class defines itself plus the chain of "
            "classes it inherits from (e.g. containerCOMP -> PanelCOMP -> COMP -> OP). "
            "`mode='chain'` lists every member by name under the class that defines "
            "it; `mode='full'` returns every member with its description (about 80 KB "
            "for containerCOMP, cut at the answer limit). Ask for a base class by name "
            "(e.g. 'OP') to read its members once."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "class_name": {
                    "type": "string",
                    "description": "Name of the class (e.g., 'OP', 'CHOP', 'TOP')"
                },
                "mode": {
                    "type": "string",
                    "enum": ["own", "chain", "full"],
                    "default": "own",
                    "description": "own: the class's own members and its inheritance chain. chain: every member, names only, grouped by defining class. full: every member with its description."
                }
            },
            "required": ["class_name"]
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="get_td_module_help",
        description=(
            "Get Python help() for a module or class. "
            "Default `mode='summary'` returns ~1-3 KB overview (type + first "
            "docstring line + first 20 public attributes). Pass `mode='full'` "
            "for the complete pydoc text. No cap on full mode; narrow the target "
            "(e.g. 'td.OP' rather than bare 'td' which measures ~35 MB)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "description": "Module or class to get help for (e.g., 'td', 'td.OP', 'td.tdu')"
                },
                "mode": {
                    "type": "string",
                    "enum": ["summary", "full"],
                    "default": "summary",
                    "description": "Response detail. 'summary' (default) gives a short overview; 'full' returns the complete pydoc text with no cap. For bare 'td', use summary (full would be ~35 MB)."
                }
            },
            "required": ["target"]
        }
    ),
    Tool(
        annotations=WRITE_CHECKPOINT,
        name="save_td_project",
        description=(
            "Save the running project, never through a dialog. Two modes.\n"
            "\n"
            "mode=\"checkpoint\" (default): a pure filesystem copy of the last-saved .toe "
            "to the project's Backup/ folder (falls back to ~/.td_builder/restore_points/). "
            "Never rebinds the project; safe to call unattended before a risky edit batch. "
            "CAPTURES LAST-MANUAL-SAVE STATE ONLY, not unsaved in-memory edits; the "
            "returned `source_mtime` tells you how stale the snapshot is.\n"
            "\n"
            "mode=\"increment\": saves the project WITH unsaved work to the next free "
            "numbered file beside it (<name>.<N>.toe, N above every number on disk), and "
            "the open project MOVES to that file. Refused for an untitled project, a "
            "missing folder, or a target that exists. TouchDesigner's Increment Filename "
            "preference is off for the save (else it writes N+1) and put back after. "
            "TouchDesigner also writes the unnumbered <name>.toe on every numbered save "
            "(it then holds this save); the reply says so. Reports the file really "
            "written (read back from the project) and warns, without blocking, about "
            "components with cooking off, large operator storage and the webserver "
            "component being saved in the project. Use this, not project.save() in a "
            "script, to save work.\n"
            "\n"
            "FRESH-CHECKPOINT RECIPE (before a risky exec batch): save with "
            "mode=\"increment\", or ask the artist to save (Ctrl+S) and call "
            "save_td_project; VERIFY that `source_mtime` advanced, else re-ask.\n"
            "\n"
            "On timeout/recovery, poll get_mutation_status. Rolling back to a snapshot "
            "restores that saved state and loses EVERY API mutation since it — surface "
            "that (source_mtime + seq delta) before recommending it."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["checkpoint", "increment"],
                    "default": "checkpoint",
                    "description": (
                        "checkpoint: copy the last-saved file (default). increment: save "
                        "unsaved work to the next numbered file; the project moves to it."
                    ),
                }
            },
            "required": []
        }
    ),
    Tool(
        annotations=READ_ONLY,
        name="get_mutation_status",
        description=(
            "Report what has committed since the server started — the post-timeout "
            "recovery surface. Returns the last committed mutation seq, the last "
            "mutation, whether the session is dirty since the last explicit checkpoint, "
            "and both the explicit (save_td_project) and implicit (pre-mutation) snapshot "
            "metadata incl. how stale each is. RETRY it after a client timeout: it queues "
            "behind TD's busy main thread and answers once TD is free. Atomic mutators "
            "(create/update/delete): seq advanced => committed, unchanged => not. Exec "
            "tools cannot self-distinguish partial success — on a TIMEOUT *or* an "
            "in-band script/method ERROR the graph may be half-mutated even when seq "
            "did not advance (the failure shows as last_mutation.outcome='error' with "
            "api_dirty_since_snapshot=true). Treat rollback as the default posture in "
            "both cases, disclosing what would be lost first.\n"
            "\n"
            "COLLECT A SCRIPT RESULT: after execute_python_script timed out or was cut "
            "off, do not run the script again. Pass script_id (the id from the timeout "
            "message, or \"last\" for the newest script) to get its result and printed "
            "output; the answer starts with the script's first words, so check it is "
            "yours. With script_id the call waits up to 120 s for a script that is still "
            "running. The last 8 scripts since TouchDesigner started are kept; very long "
            "output keeps its start and end. Without script_id the answer only names the "
            "last script (last_script) and the kept ids."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "script_id": {
                    "type": "string",
                    "description": "Collect a kept script result: the id from a script timeout message, an id from kept_script_ids, or \"last\" for the newest script."
                }
            },
            "required": []
        }
    ),
]


# Handler dispatch map
TD_LIVE_HANDLERS = {
    # Visual Feedback
    "capture_top_output": capture_top_output,
    "get_top_info": get_top_info,
    "get_cook_errors": get_cook_errors,
    "get_error_summary": get_error_summary,
    "capture_network_layout": capture_network_layout,
    "get_python_exceptions": get_python_exceptions,
    "capture_op_viewer": capture_op_viewer,
    "get_glsl_status": get_glsl_status,
    # Core TD CRUD
    "get_td_info": get_td_info,
    "get_td_nodes": get_td_nodes,
    "get_td_node_parameters": get_td_node_parameters,
    "create_td_node": create_td_node,
    "update_td_node_parameters": update_td_node_parameters,
    "delete_td_node": delete_td_node,
    "execute_python_script": execute_python_script,
    "exec_node_method": exec_node_method,
    "wire_td_node": wire_td_node,
    "get_td_node_errors": get_td_node_errors,
    "get_cook_performance": get_cook_performance,
    "get_td_classes": get_td_classes,
    "get_td_class_details": get_td_class_details,
    "get_td_module_help": get_td_module_help,
    # Session management (D3 / W6a)
    "save_td_project": save_td_project,
    "get_mutation_status": get_mutation_status,
}


# =============================================================================
# ARGUMENT NAMES (one check for every live tool, before anything is sent)
# =============================================================================

# Other spellings taken for an argument, per tool: {tool: {other: real}}. Only where
# a wrong spelling is really likely: the offline network design names a node "name".
ARGUMENT_ALIASES = {
    "create_td_node": {"name": "node_name", "properties": "parameters"},
}

# What to say for a wrong name that no near spelling explains.
_ARGUMENT_HINTS = {
    "create_td_node": {
        "position": "use nodeX and nodeY",
    },
    "update_td_node_parameters": {
        "parameters": "the argument is `properties` (a JSON object of name: value)",
    },
}

_TOOLS_BY_NAME = {t.name: t for t in TD_LIVE_TOOLS}


# =============================================================================
# THE ERROR CHECK AFTER AN EDIT
# =============================================================================
# After an edit that reached TouchDesigner, the client reads the errors and warnings
# of the edited component and reports only those that were not there just before
# the edit. Two read requests (one before, one after); results land a frame later,
# so the read after is its own request. Renames and deletes read the whole project,
# leaving out TouchDesigner's own /ui and /sys (about 32,000 operators of its own
# interface: reading them costs a frame each time). Measured on TouchDesigner
# 2025.33550: under 0.2 ms inside TouchDesigner for a 400-node component.

ERROR_CHECK_TOOLS = ("create_td_node", "update_td_node_parameters", "delete_td_node",
                     "wire_td_node", "exec_node_method", "execute_python_script")
ERROR_CHECK_ENV = "TD_LIVE_ERROR_CHECK"     # "0" / "off" / "false" / "no" switches it off
ERROR_CHECK_TIMEOUT = 5.0                   # seconds for each read of the check
ERROR_CHECK_SHOWN = 10                      # new problems listed; the rest are counted
_ERROR_CHECK_MESSAGE_CHARS = 300
_PROJECT_SCOPE = "/"                        # the project, without /ui and /sys
_INTERFACE_COMPS = ("ui", "sys")

_ERROR_CHECK_SENTENCE = (
    "\n\nAfter the edit the tool checks for new errors and warnings: in the edited "
    "component, or in the whole project for a rename or delete. It adds only problems "
    "that were not there before the edit; nothing is added when there is nothing new. "
    "A node that nothing uses shows its errors only once it cooks."
)
for _tool in TD_LIVE_TOOLS:
    if _tool.name in ERROR_CHECK_TOOLS:
        _tool.description = (_tool.description or "") + _ERROR_CHECK_SENTENCE

_NOT_COVERED_NOTE = (
    "Not covered by this check: an expression elsewhere that still uses the old name "
    "shows as an error only once its node cooks. Search for the old name to be sure."
)


class _CheckFailed(Exception):
    """The check could not read the errors; the text says why, in a few words."""


def _error_check_on() -> bool:
    return os.environ.get(ERROR_CHECK_ENV, "").strip().lower() not in ("0", "off", "false", "no")


def _parent_scope(path) -> str:
    """The component an operator sits in; the project for one at the top."""
    if not isinstance(path, str) or not path.startswith("/"):
        return _PROJECT_SCOPE
    head = path.rstrip("/").rsplit("/", 1)[0]
    return head or _PROJECT_SCOPE


def _error_check_plan(tool_name: str, args: dict):
    """``(scope, renames_or_deletes)`` for an edit tool; None for any other tool."""
    if tool_name == "create_td_node":
        parent = args.get("parent_path")
        ok = isinstance(parent, str) and parent.startswith("/") and parent != "/"
        return (parent.rstrip("/") if ok else _PROJECT_SCOPE), False
    if tool_name == "update_td_node_parameters":
        properties = args.get("properties")
        if isinstance(properties, dict) and "name" in properties:
            return _PROJECT_SCOPE, True
        return _parent_scope(args.get("node_path")), False
    if tool_name == "delete_td_node":
        return _PROJECT_SCOPE, True
    if tool_name == "wire_td_node":
        return _parent_scope(args.get("node_path")), False
    if tool_name == "exec_node_method":
        if args.get("method") == "destroy":
            return _PROJECT_SCOPE, True
        return _parent_scope(args.get("node_path")), False
    if tool_name == "execute_python_script":
        where = args.get("check_path")
        return (where.rstrip("/") or _PROJECT_SCOPE) if where else _PROJECT_SCOPE, False
    return None


def _check_path_refusal(args: dict) -> Optional[str]:
    if "check_path" not in args:
        return None
    where = args["check_path"]
    if isinstance(where, str) and where.startswith("/"):
        return None
    return (
        f"execute_python_script was not run: check_path={where!r} is not an operator "
        "path. Give the component the script changes, like /project1/comp, or leave "
        "check_path out to check the whole project. Nothing was sent to TouchDesigner."
    )


def _check_reason(exc: BaseException) -> str:
    if isinstance(exc, _CheckFailed):
        return str(exc)
    if isinstance(exc, httpx.TimeoutException):
        return f"TouchDesigner did not answer within {ERROR_CHECK_TIMEOUT:g} s"
    if isinstance(exc, httpx.TransportError):
        return "TouchDesigner did not answer"
    return f"{type(exc).__name__} in the check"


def _problem_key(entry: dict, severity: str):
    message = " ".join(str(entry.get("message") or "").split())
    return (severity, str(entry.get("nodePath") or ""), message)


async def _scan_errors(scope: str):
    """``({key: entry}, missing_paths)`` for every error and warning in scope.
    Raises _CheckFailed (or a transport error) when it could not read them."""
    async with TDClient(read_timeout=ERROR_CHECK_TIMEOUT) as client:
        if scope == _PROJECT_SCOPE:
            listing = await client.get("/api/nodes", params={"parentPath": "/"})
            if listing.status_code != 200:
                raise _CheckFailed(f"the webserver answered HTTP {listing.status_code}")
            body = listing.json()
            if not body.get("success"):
                raise _CheckFailed("the webserver could not list the project")
            paths = [n.get("path") for n in (body.get("data") or {}).get("nodes") or []
                     if n.get("path") and n.get("name") not in _INTERFACE_COMPS]
        else:
            paths = [scope]
        answers = await asyncio.gather(*(
            client.get("/api/nodes/errors", params={"nodePath": where}) for where in paths
        ))
    found, missing = {}, []
    for where, response in zip(paths, answers):
        if response.status_code != 200:
            raise _CheckFailed(f"the webserver answered HTTP {response.status_code}")
        body = response.json()
        if not body.get("success"):
            if "not found" in str(body.get("error") or "").lower():
                missing.append(where)
                continue
            raise _CheckFailed("the webserver could not read the errors")
        data = body.get("data") or {}
        for severity, entries in (("error", data.get("errors")), ("warning", data.get("warnings"))):
            for entry in entries or []:
                if isinstance(entry, dict):
                    found[_problem_key(entry, severity)] = dict(entry, severity=severity)
    return found, missing


def _problem_line(entry: dict) -> str:
    message = " | ".join(line.strip() for line in str(entry.get("message") or "").splitlines()
                         if line.strip())
    path = str(entry.get("nodePath") or "")
    if path and message.startswith(path + ":"):      # TouchDesigner repeats the path
        message = message[len(path) + 1:].strip()
    if len(message) > _ERROR_CHECK_MESSAGE_CHARS:
        message = message[:_ERROR_CHECK_MESSAGE_CHARS - 3] + "..."
    return f"- {entry['severity']} in {entry.get('nodePath')}: {message}"


async def _error_check_after(scope: str, renames: bool, before) -> str:
    """The text to add after an edit that reached TouchDesigner: the new problems,
    one line when the check could not run, or nothing."""
    notes = [_NOT_COVERED_NOTE] if renames else []
    if isinstance(before, BaseException):
        return "\n".join([f"Error check not run: {_check_reason(before)} before the edit."] + notes)
    try:
        after, missing = await _scan_errors(scope)
    except Exception as exc:  # noqa: BLE001 - never let the check break the edit's answer
        return "\n".join([f"Error check not run: {_check_reason(exc)} after the edit."] + notes)
    if scope != _PROJECT_SCOPE and scope in missing:
        return "\n".join([f"Error check: {scope} does not exist after this edit, so nothing "
                          "there was checked."] + notes)
    new = [entry for key, entry in after.items() if key not in before]
    if not new:
        return "\n".join(notes)
    new.sort(key=lambda e: (e["severity"] != "error", str(e.get("nodePath")), str(e.get("message"))))
    where = ("the project (TouchDesigner's own /ui and /sys left out)"
             if scope == _PROJECT_SCOPE else scope)
    count = f"{len(new)} new problem{'s' if len(new) != 1 else ''}"
    lines = [f"Error check: {count} in {where} since this edit:"]
    lines += [_problem_line(entry) for entry in new[:ERROR_CHECK_SHOWN]]
    if len(new) > ERROR_CHECK_SHOWN:
        ask = scope if scope != _PROJECT_SCOPE else "/project1"
        lines.append(f"... and {len(new) - ERROR_CHECK_SHOWN} more: "
                     f'get_td_node_errors(node_path="{ask}") lists them all.')
    return "\n".join(lines + notes)


def _unknown_argument_text(tool_name: str, key: str, known: list) -> str:
    hint = _ARGUMENT_HINTS.get(tool_name, {}).get(key)
    if hint:
        return f"`{key}` ({hint})"
    near = difflib.get_close_matches(key, known, n=1, cutoff=0.6)
    if not near:
        near = [k for k in known if k.lower() == key.lower().replace("_", "")]
    return f"`{key}` (did you mean `{near[0]}`?)" if near else f"`{key}`"


def check_arguments(tool_name: str, arguments: dict):
    """Check argument names against the tool's schema. Returns
    ``(arguments_to_use, refusal, note)``; at most one of refusal and note is set.

    A known other spelling (ARGUMENT_ALIASES) is renamed; given beside the real
    name with a different value, it is refused. An unknown name is refused on a
    tool that changes the project (a dropped argument changes what is written),
    and reported in a note on a read-only tool, which runs without it. A missing
    required argument is refused (older ``mcp`` releases do not check the schema).
    """
    tool = _TOOLS_BY_NAME.get(tool_name)
    if tool is None:
        return arguments, None, None
    args = dict(arguments)
    schema = tool.inputSchema or {}
    known = list((schema.get("properties") or {}).keys())
    for other, real in ARGUMENT_ALIASES.get(tool_name, {}).items():
        if other not in args:
            continue
        value = args.pop(other)
        if real in args and args[real] != value:
            return arguments, (
                f"{tool_name} was not run: it got both {other}={value!r} and "
                f"{real}={args[real]!r}, which differ. Pass only {real}. Nothing was "
                "sent to TouchDesigner."
            ), None
        args.setdefault(real, value)
    unknown = [k for k in args if k not in known]
    missing = [k for k in schema.get("required") or [] if k not in args]
    if not unknown and not missing:
        return args, None, None
    takes = ", ".join(known) if known else "no arguments"
    parts = []
    if unknown:
        named = ", ".join(_unknown_argument_text(tool_name, k, known) for k in unknown)
        parts.append(f"unknown argument{'s' if len(unknown) > 1 else ''} {named}")
    if missing:
        parts.append("missing " + ", ".join(f"`{k}`" for k in missing))
    what = "; ".join(parts)
    read_only = bool(tool.annotations and tool.annotations.readOnlyHint)
    if missing or not read_only:
        return arguments, (
            f"{tool_name} was not run: {what}. It takes: {takes}. Nothing was sent to "
            "TouchDesigner; call it again with the right names."
        ), None
    for k in unknown:
        args.pop(k)
    return args, None, (
        f"Note: {what} was ignored; this answer was made without it. "
        f"{tool_name} takes: {takes}."
    )


async def call_live_tool(tool_name: str, arguments: dict):
    """Run one live tool: check the argument names, then call its handler.

    Returns the handler's content; a ``LiveFailure`` when the call failed (see
    ``live_server.call_tool``, which marks it as an MCP error).
    """
    handler = TD_LIVE_HANDLERS.get(tool_name)
    if handler is None:
        hint = ""
        if tool_name == "get_server_info":
            hint = (" get_server_info is on the offline td-builder server; here, "
                    "get_td_info gives the version, the open project and its save state.")
        return _fail(
            f"Unknown live tool: {tool_name}.{hint} The live tools are: "
            f"{', '.join(sorted(TD_LIVE_HANDLERS))}."
        )
    args, refusal, note = check_arguments(tool_name, arguments or {})
    if refusal:
        return _fail(refusal)
    if tool_name == "execute_python_script":
        refusal = _check_path_refusal(args)
        if refusal:
            return _fail(refusal)
    plan = _error_check_plan(tool_name, args) if _error_check_on() else None
    before = None
    if plan is not None:
        try:
            before, _missing = await _scan_errors(plan[0])
        except Exception as exc:  # noqa: BLE001 - the edit goes ahead; the answer says why
            before = exc
    token = _LAST_STATUS.set(None)
    try:
        content = await handler(args)
        reached = _LAST_STATUS.get() == 200
    finally:
        _LAST_STATUS.reset(token)
    if plan is not None and reached:
        report = await _error_check_after(plan[0], plan[1], before)
        if report:
            content = type(content)(list(content) + [TextContent(type="text", text=report)])
    if note:
        content = type(content)(list(content) + [TextContent(type="text", text=note)])
    return content
