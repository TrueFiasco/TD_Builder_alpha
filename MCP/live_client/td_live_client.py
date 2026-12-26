"""
TouchDesigner Live Client - HTTP Client for TD WebServer DAT

Provides async HTTP client and MCP tool implementations for visual feedback
and TD CRUD operations. Communicates with TouchDesigner via WebServer DAT.

How this file is laid out (ticket 60):

  * Each live tool is one row of ``LIVE_TOOLS`` (near the end): its name,
    description, arguments, risk class, the webserver route it calls and the
    function that writes its answer. The tool list a session sees
    (``TD_LIVE_TOOLS``), the argument check and the request are made from the rows.
    To add an argument, add its ``Arg`` line to the tool's row.
  * ``_run_tool`` does a tool's exchange with TouchDesigner from its row. The
    ``_answer_<tool>`` functions write the answers; each sits with its helpers, above
    the rows.
  * What an older webserver component lacks, and the sentence said then, is one row
    each in ``bridge_contract.py`` beside this file (``bridge_contract.CAPABILITIES``).
    Where an answer depends on a part of the reply that an older component does not
    send, ask the row (``bridge_contract.has``); do not test the field here a second
    time. The row types ``LiveTool`` and ``Arg`` are there too; read its docstring first.
  * Every answer text is pinned by ``tests/unit/test_live_answers_recorded.py``.

Author: FELIX (Feature Engineer) - Consolidated from TypeScript MCP
Date: 2024-12-27
"""

import ast
import os
import posixpath
import re
import sys
import json
import codecs
import secrets
import contextvars
import fnmatch
import difflib
import asyncio
import importlib.util
import httpx
from pathlib import Path
from typing import Sequence, Dict, Any, List, NamedTuple, Optional, Tuple, Union
from mcp.types import Tool, TextContent, ImageContent, ToolAnnotations

# Configuration
TD_API_URL = os.environ.get("TD_API_URL", "http://127.0.0.1:9981")


def _load_beside(name: str):
    """A module that sits beside this file: load it by path, once, under its own
    name, because this module is itself often loaded by path (live_server, tests)."""
    mod = sys.modules.get(name)
    if mod is None:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).resolve().with_name(name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    return mod


td_stall_probe = _load_beside("td_stall_probe")
# Who is on the port: asked before a call goes out with the token.
port_check = _load_beside("port_check")
# What an older webserver component lacks (one row each, with its sentence) and what
# each live tool is: see that module's docstring.
bridge_contract = _load_beside("bridge_contract")
LiveTool, Arg = bridge_contract.LiveTool, bridge_contract.Arg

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


def _token_in(raw: bytes) -> str:
    """The token in the bytes of a token file, "" when it is empty. ValueError for
    anything else than one line of printable ASCII, saved as UTF-8 (with a byte order mark
    or without) or as UTF-16 (Windows PowerShell's ``>``). The same rule as ``token_in``
    of the TD side (MCP/td-webserver/modules/utils/auth.py)."""
    wide = raw[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)
    token = raw.decode("utf-16" if wide else "utf-8-sig").strip()
    if not (token.isascii() and token.isprintable()):
        raise ValueError("not a token")
    return token


def _shown_path(path: Path) -> str:
    """A path as an answer shows it: without the name of the account."""
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except (ValueError, RuntimeError):
        return str(path)


def _token_or_fault() -> Tuple[Optional[str], str]:
    """``(token, "")``; ``(None, sentence)`` when there is one that cannot be used;
    ``(None, "")`` when there is none. The variable TD_API_TOKEN first, then the file, read
    per request, so a token written after this client started is still picked up."""
    env = (os.environ.get(TD_API_TOKEN_ENV) or "").strip()
    if env:
        if env.isascii() and env.isprintable():
            return env, ""
        return None, (f"The environment variable {TD_API_TOKEN_ENV} holds no token: it must be one "
                      "line of plain ASCII text. Correct it, or remove it so that the token file "
                      "is read, and restart this client.")
    path = _default_token_path()
    try:
        token = _token_in(path.read_bytes())
    except FileNotFoundError:
        return None, ""
    except OSError as exc:
        return None, (f"The token file {_shown_path(path)} could not be read "
                      f"({exc.strerror or type(exc).__name__}). Check whether another program "
                      "holds it and whether this account may read it; the next call reads it again.")
    except ValueError:
        return None, (f"The token file {_shown_path(path)} holds no token: it must be one line of "
                      "plain ASCII text, saved as UTF-8 or UTF-16. Put TouchDesigner's token in it "
                      "again, or delete it and restart TouchDesigner, which writes a new one.")
    if not token:
        return None, (f"The token file {_shown_path(path)} is empty. Restart TouchDesigner, which "
                      "writes a new token.")
    return token, ""


def _resolve_token() -> Optional[str]:
    """The shared secret, or None. A fault of the file is no exception here: the request
    goes out without a token, so that an answer still tells whether TouchDesigner runs, and
    ``_status_message`` and ``get_td_info`` say what is wrong with the file."""
    return _token_or_fault()[0]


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


def _check_request_size(body: bytes) -> None:
    """``body`` as it goes out, so what is counted is what TouchDesigner receives."""
    size = len(body)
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
            await port_check.check(self.base_url, self._read_timeout, verify=_tls_context(),
                                   explain=_status_message)
            headers["Authorization"] = f"Bearer {token}"
        # trust_env=False: never through a proxy of the environment or the Windows
        # settings, which would receive the token and every script in plain text.
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(self._read_timeout, connect=5.0),
            headers=headers or None,
            verify=_tls_context(),
            trust_env=False,
        )
        return self

    async def __aexit__(self, *args):
        if self._client:
            await self._client.aclose()

    async def _send(self, request: httpx.Request) -> httpx.Response:
        try:
            return _answered(await self._client.send(request))
        except httpx.TransportError as exc:
            if isinstance(exc, httpx.ConnectTimeout) or not isinstance(exc, httpx.TimeoutException):
                port_check.forget(self.base_url)
            raise

    async def get(self, endpoint: str, params: dict = None) -> httpx.Response:
        return await self._send(self._client.build_request("GET", endpoint, params=params))

    async def _send_body(self, method: str, endpoint: str, body) -> httpx.Response:
        # httpx makes the bytes (how it writes text differs between its versions), then
        # they are counted, then those same bytes are sent.
        request = self._client.build_request(method, endpoint, json=body)
        _check_request_size(request.content)
        return await self._send(request)

    async def post(self, endpoint: str, json: dict = None) -> httpx.Response:
        return await self._send_body("POST", endpoint, json)

    async def patch(self, endpoint: str, json: dict = None) -> httpx.Response:
        return await self._send_body("PATCH", endpoint, json)

    async def delete(self, endpoint: str, params: dict = None) -> httpx.Response:
        return await self._send(self._client.build_request("DELETE", endpoint, params=params))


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


def _edit_note(edit: Optional[str], verdict: Optional[str]) -> str:
    """After an edit or a save without an answer (ticket 194): TouchDesigner has the
    request and may still act on it, so a second one could do it twice. ``edit`` is the
    word for it, None for a tool that writes nothing. ``get_mutation_status`` has an edit
    under ``last_mutation`` and a save under ``last_snapshot``. Nothing after
    TouchDesigner closed or crashed, as for a script."""
    if not edit or verdict in ("closed", "gone"):
        return ""
    field = "last_snapshot" if edit == "save" else "last_mutation"
    return (f" The {edit} may still be carried out, or may have been already. Do not send it "
            "again before you know: once TouchDesigner answers, `get_mutation_status` tells "
            f"whether it was (`{field}`).")


def _edit_word(row: LiveTool) -> Optional[str]:
    """What ``_edit_note`` calls this tool's request; None for a read, and for a script
    or a method, which have their own sentence (``_script_note``)."""
    if row.risk == "READ_ONLY" or row.script:
        return None
    return "save" if row.risk == "WRITE_CHECKPOINT" else "edit"


def _exception_message(exc: BaseException, read_timeout: float = 20.0, script: bool = False,
                       diagnosis=None, script_id: Optional[str] = None,
                       edit: Optional[str] = None) -> str:
    """Turn an exception from a live call into a sentence that says what to do.

    Never returns an empty or bare ``Error:`` line: httpx timeouts carry an empty
    message, so the exception CLASS NAME is always included. Pure: ``diagnosis`` is
    the stall check's answer (td_stall_probe.Diagnosis) when one was run; without
    it the text is the one from before the check existed.
    """
    if isinstance(exc, (RequestTooLarge, port_check.NotSent)):
        return f"Error ({type(exc).__name__}): {exc}"
    name = type(exc).__name__
    verdict = getattr(diagnosis, "verdict", None)
    said = getattr(diagnosis, "sentence", "") or ""
    may_still_run = _script_note(script, verdict, script_id) or _edit_note(edit, verdict)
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
        return text + may_still_run
    detail = str(exc).strip()
    if said and _stall_stage(exc) == "lost":
        lost = f"Error ({name}): the connection to TouchDesigner was lost during the call"
        lost += f" ({detail})." if detail else "."
        return f"{lost} {said} Do not retry in a loop." + may_still_run
    return f"Error ({name}): {detail}" if detail else f"Error ({name}): no further detail from the exception."


async def _failure_message(exc: BaseException, read_timeout: float = 20.0,
                           script: bool = False, script_id: Optional[str] = None,
                           edit: Optional[str] = None) -> str:
    """The one place a failed live call is explained. When TouchDesigner refused,
    timed out or dropped the connection, run the stall check off the event loop
    (the server keeps serving) and name the reason. A failing check gives the old
    text."""
    diagnosis = None
    waited = getattr(exc, "waited", None)       # set: the question before the call failed
    if waited is not None:
        read_timeout, script, edit = waited, False, None
    stage = _stall_stage(exc)
    if stage is not None:
        try:
            diagnosis = await asyncio.to_thread(td_stall_probe.diagnose, TD_API_URL, stage=stage)
        except Exception:
            diagnosis = None
    said = _exception_message(exc, read_timeout=read_timeout, script=script, diagnosis=diagnosis,
                              script_id=script_id, edit=edit)
    if waited is not None and stage in ("timeout", "lost"):
        said += " The call was not sent."
    return said


def _status_message(response: httpx.Response) -> str:
    """Turn a non-200 response into a sentence that carries the status code."""
    code = response.status_code
    body = (response.text or "").strip()
    fault = _token_or_fault()[1] if code == 401 else ""
    if fault:
        return ("TD Error (401): TouchDesigner refused the request, since it came without a token. "
                + fault + (f" Body: {body}" if body else ""))
    if code == 401:
        return (
            "TD Error (401): TouchDesigner refused the request as unauthorized. The token is most "
            "likely wrong (TD_API_TOKEN / ~/.td_builder/api_token does not match the one "
            "TouchDesigner holds). TouchDesigner 2025.32820 was also seen to answer so while "
            "cooking was switched off (the power button)."
            + (f" Body: {body}" if body else "")
        )
    if code == 413:
        try:
            said = (json.loads(body) or {}).get("error")
        except ValueError:
            said = None
        return f"TD Error (413): {said or body or 'the request was too large.'}"
    older = bridge_contract.note_for("embedded_modules", body, status=code)
    if older:
        return f"TD Error (404): {older}" + (f" Body: {body}" if body else "")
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


# The word directly before the bracket: `self.points.append[p]` is a list's method.
_POP_READS = r"\.(?:points|prims|verts|bounds|numPoints|numPrims|numVerts)\s*\["

# Where TouchDesigner's Python differs from what a model remembers (ticket 223): the error,
# a word that must stand in the failing line too (None: the error says enough), and the one
# sentence that goes under it. ``{0}`` is the error's first group. The first row that fits is
# used, so a narrow one stands before a wide one. Each row has its case in
# tests/unit/test_script_error_table.py, in both forms an error comes in.
_SCRIPT_HINTS = tuple(
    (re.compile(error), word and re.compile(word), says) for error, word, says in (
        (r"'NoneType' object has no attribute 'name'", r"\.page\.name\b",
         "`Par.page` is None for some built-in parameters: test `p.page` before its name."),
        (r"source code not available", r"\bgetsource\b",
         "`inspect.getsource` cannot read the module of a DAT: its text is `op('x').text`."),
        (r"module 'td' has no attribute '(ParMode|PaneType)'", None,
         "A script has this name by itself: write `{0}`, not `td.{0}`."),
        # A Perform CHOP has parameters `performmode` and `cookrate`: no sentence may send a
        # script that means one of them to the whole program's setting.
        (r"(?:module 'td'|'td\.(?!ParCollection'|performCHOP')\w+' object) has no attribute "
         r"'performMode'", None,
         "Perform mode is `ui.performMode`."),
        (r"'td\.(?:AbsTime' object has no attribute '(?:rate|fps)|"
         r"\w+' object has no attribute 'cook[rR]ate)'", None,
         "The project's frame rate is `project.cookRate`; only a Perform CHOP has a parameter "
         "`cookrate`."),
        (r"'td\.script(?:TOP|CHOP|SOP|POP)' object has no attribute 'module'", None,
         "`.module` belongs to a DAT. A Script operator's code is in its callbacks DAT: "
         "`op('x').par.callbacks.eval().module`."),
        (r"'td\.Connector' object has no attribute '(?!\w*[cC]onnect)", None,
         "This is a connector, not an operator: the operator is its `.owner`. "
         "`op('x').inputs` and `op('x').outputs` hold the operators themselves."),
        (r"'td\.\w+(?:TOP|CHOP|SOP|POP|DAT|MAT|COMP)' object has no attribute 'owner'",
         r"\.inputs\b",
         "`op('x').inputs` holds operators already, and an operator has no `.owner`."),
        (r"'builtin_function_or_method' object is not subscriptable", _POP_READS,
         "On a POP these are calls: `points('P')`, `numPoints()`, `bounds()`."),
        (r"'td\.\w+POP' object has no attribute '(?:point|vert|prim)\w*Attrib\w*'", None,
         "A POP's attributes are `pointAttributes`, `vertAttributes` and `primAttributes`."),
        # Read in TouchDesigner for an input's connector only, so the line must hold one.
        (r"Invalid number or type of arguments\..*Type:<class 'td\.\w+COMP'>",
         r"\.inputConnectors\[[^\]]*\]\.connect\(",
         "A component has no output of its own: `inputConnectors[0].connect()` takes its "
         "`outputConnectors[0]`, once it has an Out operator inside."),
        (r"Object of type (?:[a-z]\w*(?:TOP|CHOP|SOP|POP|DAT|MAT|COMP)|Par|Cell) "
         r"is not JSON serializable", None,
         "JSON holds none of TouchDesigner's objects: give an operator's `.path`, a parameter's "
         "`.eval()`, a cell's `.val`, or `str()` of it."),
        (r"'td\.ParCollection' object has no attribute '(\w+)'", None,
         "The operator has no parameter `{0}` now. `op('x').par['{0}']` gives None instead of an "
         "error; `[p.name for p in op('x').pars('*part*')]` lists the names that hold a part."),
    ))
_SCRIPT_PLACE = re.compile(r" \(\w+ at line (\d+)(?: in [^()`]+\(\))?( of )?")


def _failing_code(first: str, script: str):
    """(what Python said, the code it failed on). Since MCP API 1.20.0 the error's first line
    goes on with its place (ticket 193): the code is that line of the script, and "" when the
    place is in other code, a DAT's module for example. An older component says no place, and
    the code is the whole script."""
    at = _SCRIPT_PLACE.search(first)
    if not at:
        return first, script
    lines = re.split(r"\r\n|\r|\n", script)      # as Python counts them
    own = not at[2] and int(at[1]) <= len(lines)
    return first[:at.start()], lines[int(at[1]) - 1] if own else ""


def _script_hint(first: str, script: str):
    """(the row of ``_SCRIPT_HINTS`` that explains this error line, its sentence), or
    (None, "")."""
    said, code = _failing_code(first, script)
    for row in _SCRIPT_HINTS:
        error, word, says = row
        m = error.search(said)
        if m and (word is None or word.search(code)):
            return row, says.format(*m.groups())
    return None, ""


def _script_failure(error: str, script: str = "") -> str:
    """A failed script's error, with one line added under the first where it fails on
    something we can explain: ``name 'X' is not defined`` (each script runs in a fresh
    namespace, so a module imported by an earlier call is not there; seen as ``np`` used with
    no ``import numpy as np``, ticket 70), or a row of ``_SCRIPT_HINTS``. Any other error is
    returned unchanged."""
    first, nl, rest = error.partition("\n")
    m = _UNBOUND_NAME.match(error)
    if m:
        hint = (f"`{m[1]}` is not bound in this script. A script starts with only "
                "TouchDesigner's own names (`op`, `td`, `app`, ...) and keeps nothing from an "
                "earlier call: import a module at the top of the script (`import numpy as np`), "
                "or check the spelling.")
    else:
        _row, hint = _script_hint(first, script)
    return f"{first}\n{hint}{nl}{rest}" if hint else error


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


# Upper limits of a capture (ticket 199). The webserver component has the same two
# (MCP/td-webserver/modules/mcp/services/capture_service.py); they are refused here too,
# since an older component takes any number.
MAX_CAPTURE_SIZE = 4096     # longest side in pixels; "original" is a TOP's own size
MAX_LAYOUT_DEPTH = 10


def _normalise_top_resolution(value):
    """capture_top_output size: a whole number (longest side) or "original".

    Returns the string the server route takes, or raises ValueError with a sentence.
    The three older strings ("256", "512", "1024") keep working.
    """
    if value is None or value == "original":
        return "original"
    if isinstance(value, bool):
        raise ValueError
    if isinstance(value, str) and value.isdecimal():
        value = int(value)
    if isinstance(value, int) and 0 < value <= MAX_CAPTURE_SIZE:
        return str(value)
    raise ValueError


def _top_capture_size_note(img_data: dict) -> str:
    """capture_top_output: name the original size beside the delivered one.

    Older webservers send no original size (and never scaled), so nothing is added.
    """
    if not bridge_contract.has("capture_original_size", img_data):
        return ""
    ow, oh = img_data["original_width"], img_data["original_height"]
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
    if not bridge_contract.has("restore_point", data):
        return ""
    rp = data["restorePoint"]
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
    older = bridge_contract.note_for("undo_steps", data)
    if older:
        return "\n" + older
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
    older = (bridge_contract.note_for("follow_agent", info)
             or bridge_contract.note_for("follow_agent_toggle", info))
    return f"| Follow agent | {older} |\n"


def _follow_note(data) -> str:
    """Ticket 50: where the network editor moved after an edit (Follow Agent on).
    Nothing when the switch is off: the answer then has no ``follow``."""
    if not isinstance(data, dict) or not bridge_contract.has("follow_note", data):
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


# The project file that was open at the last call whose answer names it: an edit,
# get_td_info or save_td_project (ticket 201, F20).
_last_project: Optional[str] = None


def _project_key(path: str) -> str:
    """The same for every numbered file of one project: ``show.3.toe``, ``show.toe``."""
    return re.sub(r"\.\d+(?=\.toe$)", "", path.replace("\\", "/").lower())


def _remember_project(path) -> Optional[str]:
    """Take note of the open project's file. Returns the one before when it was another
    project's, else None."""
    global _last_project
    if not isinstance(path, str) or not path:
        return None
    before, _last_project = _last_project, path
    if before is None or _project_key(before) == _project_key(path):
        return None
    return before


def _other_project_note(data: dict) -> str:
    before = _remember_project(data.get("openProject"))
    if before is None:
        return ""
    return (f"\n\n⚠️ Another project is open than at the last call: `{data['openProject']}` "
            f"(then: `{before}`). This edit went into the open one: check that it belongs there.")


# --- what an edit did that TouchDesigner does not say (ticket 227, MCP API 1.25.0) ---
_NOTICED_MOST = 400     # characters an answer may grow by
_NOTICED_PATHS = {"shadersNotRead", "cookingOff"}    # their entries are paths alone
_SHADER_STATES = {
    "compiled": "compiles",
    "failed": "does NOT compile",
    "missing": "has no shader (its DAT is not there or is empty)",
    "cooking_off": "was not compiled: cooking is off on `{at}`",
    "not_run": "does not run the changed DAT in its present `mode`",
    "no_result": "gives no compile result",
    "no_info_dat": "was not checked (no Info DAT)",
}
# (project, component, file) already said to be loaded from a file. One client process is
# one session.
_said_loaded: set = set()


class _Entry(dict):
    """One thing noticed. A field that is not there, or is no text, reads as ``?``: the edit
    is done, and its answer must not be lost over a remark (ticket 227)."""

    def __getitem__(self, field: str) -> str:
        value = self.get(field)
        return value if isinstance(value, str) and value else "?"


def _noticed_entries(noticed: dict, kind: str) -> list:
    """What was noticed of one kind: ``_Entry``s, or texts. Anything else is left out."""
    entries = noticed.get(kind)
    return [_Entry(entry) if isinstance(entry, dict) else entry
            for entry in (entries if isinstance(entries, list) else [])
            if entry and isinstance(entry, str if kind in _NOTICED_PATHS else dict)]


def _noticed_parts(noticed: dict, most: int, project) -> list:
    """One text per kind, the edit's own doing first, each naming at most ``most``."""
    parts = []
    left_out = noticed.get("more") if isinstance(noticed.get("more"), dict) else {}

    def add(kind: str, head: str, shown, tail: str = "") -> None:
        entries = _noticed_entries(noticed, kind)
        if not entries:
            return
        more = len(entries) - most if len(entries) > most else 0
        more += left_out[kind] if isinstance(left_out.get(kind), int) else 0
        parts.append(head + "; ".join(shown(entry) for entry in entries[:most])
                     + (f" and {more} more" if more else "") + tail)

    add("noWire", "⚠️ `connect()` made no wire: ", lambda e: f"`{e['from']}` and `{e['to']}`", ".")
    add("deadReferences", "⚠️ Finds no operator, and TouchDesigner does not say so: ",
        lambda e: f"`{e['path']}` {e['parameter']} = `{e['value']}`", ".")
    add("endedExpressions", "⚠️ A plain value ended what drove ",
        lambda e: f"`{e['path']}` {e['parameter']} ({e['was']}"
                  + (f" `{e['text']}`)" if e.get("text") else ")"), ".")
    failed = any(e["state"] == "failed" for e in _noticed_entries(noticed, "shaders"))
    add("shaders", "Shaders after a forced cook: ",
        lambda e: f"`{e['path']}` " + _SHADER_STATES.get(
            e["state"], "was not checked").format(at=e["at"]),
        ". get_glsl_status gives the compiler's lines." if failed else ".")
    add("shadersNotRead", "Shaders changed and not read, call get_glsl_status: ",
        lambda path: f"`{path}`", ".")
    fresh = [e for e in _noticed_entries(noticed, "loadedFromFile")
             if (project, e["path"], e["file"]) not in _said_loaded]
    if fresh:
        parts.append("⚠️ Loaded from a file at every start, so this edit inside is gone then "
                     "unless the file is saved too: " + "; ".join(
                         f"`{e['path']}` ({e['file']})" for e in fresh[:most])
                     + (f" and {len(fresh) - most} more" if len(fresh) > most else "") + ".")
    add("cookingOff", "⚠️ Cooking is off on ", lambda path: f"`{path}`",
        ": what is read inside is from the last cook, or black.")
    if isinstance(noticed.get("lookedAt"), int):
        parts.append(f"Only the first {noticed['lookedAt']} changes of the script were looked at.")
    return parts


def _noticed_note(data) -> str:
    """What the component noticed about an edit, in at most ``_NOTICED_MOST`` characters:
    fewer names first, then whole kinds left out and counted. A component before MCP API
    1.25.0 sends nothing. That a component is loaded from a file is said once in a session,
    and counts as said only when it stood in the answer."""
    noticed = data.get("noticed") if isinstance(data, dict) else None
    if not isinstance(noticed, dict):
        return ""
    project = str(data.get("openProject"))
    for most in (5, 3, 2, 1):
        parts = _noticed_parts(noticed, most, project)
        text = "\n\n" + "\n".join(parts)
        if len(text) <= _NOTICED_MOST:
            break
    left = 0
    while len(text) > _NOTICED_MOST and parts:
        parts.pop()
        left += 1
        text = "\n\n" + "\n".join(
            parts + [f"({left} more {'remark' if left == 1 else 'remarks'} did not fit here.)"])
    if not parts and not left:
        return ""
    for entry in _noticed_entries(noticed, "loadedFromFile"):
        if f"`{entry['path']}` ({entry['file']})" in text:
            _said_loaded.add((project, entry["path"], entry["file"]))
    return text


def _edit_notes(data) -> str:
    """What follows an edit's answer: a missing restore point, whether Ctrl+Z takes
    it back, where the network editor moved, whether another project is open, and what the
    edit did that TouchDesigner does not say."""
    return (_restore_point_note(data) + _undo_note(data) + _follow_note(data)
            + _other_project_note(data) + _noticed_note(data))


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


def _glsl_status_note(gs, edited: Optional[str] = None) -> str:
    """W-A3: a one-block note appended to an update_td_node_parameters receipt when
    the edit touched a shader. LOUD on a compile failure (the whole point — the
    agent did not have to remember to check); a short confirmation on success.
    Returns "" when the mutation had nothing to do with GLSL. ``edited`` is the path of
    the operator the edit was on: a shader DAT the checked operator does not run is
    said so, and a pass of its other shader is no answer then (ticket 183)."""
    if not isinstance(gs, dict):
        return ""
    node = gs.get("checked_node", "?")
    if _is_other_path(edited, node):
        needed = _glsl_idle_mode(gs, {posixpath.normpath(edited)})
        if needed:
            note = (f"\n\n⚠️ NOT COMPILED: `{node}` does not run the shader in `{edited}`, so "
                    f"this edit was not checked. Set its `mode` to `{needed}` to run it. If "
                    "another operator runs this shader, call get_glsl_status on that one.")
            return note + ("" if _glsl_verdict(gs, receipt=True) == "ok"
                           else _glsl_status_note(gs))
    gaps = _glsl_shader_gaps(gs)
    if gs.get("compile_failed") and gaps:
        # The missing shader is the cause, so it is named first (see _glsl_verdict).
        shown = (gs.get("compiler_errors") or gs.get("warnings") or [])[:10]
        lines = [f"\n\n⚠️ MISSING SHADER on `{node}` after this edit: " + " ".join(gaps)
                 + " TouchDesigner also reports a compile error, so this is not a pass"
                 + (":" if shown else ".")]
        lines.extend(_bullet(ln) for ln in shown)
        lines.extend(_glsl_receipt_lines_note(gs))
        stage = _glsl_receipt_stage_note(gs)
        if stage:
            lines.append(stage)
        return "\n".join(lines) + _missing_output_attrs_note(gs)
    if gs.get("cooking_off") and not gaps:
        lines = [f"\n\n⚠️ Cooking is switched off on `{gs['cooking_off']}`, so `{node}` was not "
                 "compiled after this edit. This is not a pass. Switch cooking on and read it "
                 "with get_glsl_status."]
        old = (gs.get("compiler_errors") or gs.get("warnings") or [])[:10]
        if gs.get("compile_failed") and old:
            lines.append("The last compile, perhaps of an older shader, reported:")
            lines.extend(_bullet(ln) for ln in old)
        return "\n".join(lines) + _missing_output_attrs_note(gs)
    if gs.get("compile_failed"):
        lines = [f"\n\n❌ GLSL COMPILE FAILED on `{node}` after this edit:"]
        for ln in (gs.get("compiler_errors") or [])[:10]:
            lines.append(_bullet(ln))
        for ln in (gs.get("warnings") or [])[:10]:
            lines.append(_bullet(ln))
        lines.extend(_glsl_receipt_lines_note(gs))
        # Point at what to edit: the DAT holding each shader stage, and the
        # on-disk file feeding it when the DAT is file-synced.
        lines.extend(_shader_source_lines(_glsl_sources(gs)))
        lines.append("Fix the shader before continuing — the op is running as a no-op.")
        return "\n".join(lines) + _missing_output_attrs_note(gs)
    if not gs.get("is_glsl"):
        return ""
    # Ticket 79: "no failure" is not "compiled". OK only on the Info DAT's own word.
    verdict = _glsl_verdict(gs, receipt=True)
    if verdict == "missing":
        gaps = gaps or [_glsl_none_set(gs, capital=False)]
        note = f"⚠️ MISSING SHADER on `{node}` after this edit: " + " ".join(gaps)
        compiled = _glsl_compiled(gs)
        if compiled is False:
            note += " Nothing shows that a shader was compiled: this is not a pass."
        elif compiled:
            note += " " + _GLSL_SOME_COMPILED
        stage = _glsl_receipt_stage_note(gs)
        if stage:
            note += " " + stage
    elif verdict == "no_result":
        note = (f"⚠️ No compile result on `{node}` after this edit: {_GLSL_NO_RESULT} "
                "This is not a pass; read it with get_glsl_status.")
    elif verdict == "older":
        note = bridge_contract.sentence("glsl_receipt_compiled", node=node)
    elif verdict == "unchecked":
        # No shader DAT parameter on it and no compile result: nothing to say.
        return _missing_output_attrs_note(gs)
    else:
        note = f"✅ GLSL compile OK on `{node}`."
    return "\n\n" + note + _missing_output_attrs_note(gs)


# ---- What a GLSL status says about its shader (ticket 79) -----------------------------
# Measured on 2025.33550 (ticket 80): a GLSL POP whose Compute Shader DAT is not there
# has no error and no compile error, only a warning, and its Info DAT holds no compile
# result. "No failure" was read as OK. Only the Info DAT's "Compiled Successfully"
# shows that a shader was compiled.
#
# Measured on 2025.33550 for each family (ticket 79, 23 December 2026; the replies are
# tests/fixtures/glsl_status_measured/replies_2025_33550.json):
# - Compiled: the Info DAT says "Compiled Successfully" once per stage (a GLSL TOP and
#   Multi TOP for vertex and pixel, or for compute; a GLSL POP, Advanced POP and Copy
#   POP for compute; a GLSL MAT for vertex and pixel, then "Linked Successfully").
# - A GLSL TOP or Multi TOP whose pixel DAT is gone, is empty, or whose parameter is
#   cleared: the error "A pixel shader must be specified." and "Shader Compiling..." in
#   the Info DAT. With the DAT gone or empty the Info DAT held, after a later cook,
#   "ERROR: At least both a Vertex and a Pixel shader must be provided."
# - A GLSL POP: compute DAT gone or parameter cleared, no error and no compile result;
#   compute DAT empty, a compile error at once ("Missing entry point"); no input, the
#   error "No input POP" and no compile result.
# - A GLSL MAT whose pixel DAT is gone, is empty, or whose parameter is cleared: the
#   error "Both a vertex and a pixel shader must be specified." and an empty Info DAT.
# So a missing shader comes with or without a compile error, by family and by moment.

_GLSL_NO_RESULT = ('the Info DAT says neither "Compiled Successfully" nor an error, so '
                   "nothing shows that the shader was compiled.")
_GLSL_NOT_A_PASS = ("Nothing shows that a shader was compiled: the Info DAT holds no "
                    '"Compiled Successfully". This is not a pass.')
_GLSL_SOME_COMPILED = 'The Info DAT does say "Compiled Successfully" for what it compiled.'
_GLSL_ALSO_FAILED = "TouchDesigner also reports a compile error (below). This is not a pass."


def _glsl_compiled(s: dict):
    """Whether the Info DAT says the shader compiled: True or False, or None when the
    reply cannot tell. A component since MCP API 1.16.0 says it ("compiled"). For an
    older one the client reads the Info DAT text a status carries; a receipt after an
    edit carries none."""
    if bridge_contract.has("glsl_compiled", s):
        return bool(s.get("compiled"))
    log = s.get("compiler_log")
    if not isinstance(log, str):
        return None
    return ("compiled successfully" in " ".join(log.lower().split())
            and not (s.get("compile_failed") or s.get("compiler_errors")))


def _glsl_compiler_errors(s: dict) -> list:
    """The compiler errors of a status or a receipt, each with the lines that belong to
    it. A component since MCP API 1.19.0 sends them so. An older one cuts "ERROR: ...
    Types must match:" off at the colon; the indented lines after it, which name the
    varying and its two types, are in the Info DAT text a status carries (measured on
    2025.33550, ticket 165). A receipt after an edit carries no such text."""
    entries = list(s.get("compiler_errors") or [])
    log = s.get("compiler_log")
    if bridge_contract.has("glsl_error_lines", s) or not isinstance(log, str):
        return entries
    held = log.splitlines()
    at = 0
    for n, entry in enumerate(entries):
        first = str(entry).strip()
        at = next((i for i in range(at, len(held)) if held[i].strip() == first), None)
        if at is None:
            break           # the entries follow the text's order: nothing left to match
        at += 1
        if not first.endswith(":"):
            continue
        while (at < len(held) and held[at].strip() and held[at][0].isspace()
               and "ERROR:" not in held[at] and "Compile Failed" not in held[at]):
            entries[n] = f"{entries[n]}\n{held[at].strip()}"
            at += 1
    return entries


def _glsl_receipt_lines_note(gs: dict) -> list:
    """For a receipt whose errors an older component cut off: where the rest is."""
    note = bridge_contract.note_for("glsl_receipt_error_lines", gs)
    return [note] if note else []


def _glsl_source_gap(src) -> Optional[str]:
    """The sentence for a shader DAT that a parameter names and that is not there, or
    that is there and holds no text; None for any other source."""
    if not isinstance(src, dict):
        return None
    par = src.get("par")
    if "dat" in src and src["dat"] is None and src.get("dat_name"):
        named = f"`{par}` names" if par else "A shader DAT parameter names"
        return f"{named} `{src['dat_name']}`, and no such DAT exists."
    if src.get("empty") and src.get("dat"):
        by = f" (named by `{par}`)" if par else ""
        synced = f"; it is synced to {src['file']}" if src.get("file") else ""
        return f"`{src['dat']}`{by} is empty{synced}."
    return None


# ---- The stage in use (ticket 135) ----------------------------------------------------
# A GLSL TOP and a GLSL Multi TOP have a pixel DAT (with a vertex DAT) and a compute
# DAT and run one kind by their Mode. A component since MCP API 1.18.0 sends only the
# sources of the stage in use and names the parameters it left out. An older one sends
# every parameter that names a DAT, so a TOP in pixel mode whose compute DAT was
# deleted read as a missing shader though its shader compiled.
#
# For an older one the client reads which kind was compiled from the Info DAT text a
# status carries. TouchDesigner heads each stage it compiled (2025.33550, the measured
# replies): "Vertex Shader Compile Results:" and "Pixel Shader Compile Results:", or
# "Compute Shader Compile Results:". A text that names neither kind, or both, says
# nothing, and neither does a receipt after an edit, which carries no such text.
_GLSL_PIXEL_STAGE_PARS = frozenset({"pixeldat", "vertexdat", "pdat", "vdat"})
_GLSL_COMPUTE_STAGE_PARS = frozenset({"computedat"})


def _glsl_pars_not_in_use(s: dict) -> frozenset:
    """The shader DAT parameters of the stage the op does not run, as far as the
    client has to work that out itself: empty for a component that says it."""
    if bridge_contract.has("glsl_stage_in_use", s):
        return frozenset()
    log = s.get("compiler_log")
    if not isinstance(log, str):
        return frozenset()
    text = " ".join(log.lower().split())
    compute = "compute shader compile results" in text
    pixel = ("pixel shader compile results" in text
             or "vertex shader compile results" in text)
    if compute == pixel:
        return frozenset()
    return _GLSL_PIXEL_STAGE_PARS if compute else _GLSL_COMPUTE_STAGE_PARS


def _glsl_sources(s: dict) -> list:
    """The shader sources of the stage in use."""
    sources = list(s.get("shader_sources") or [])
    unused = _glsl_pars_not_in_use(s)
    if not unused:
        return sources
    return [src for src in sources
            if not (isinstance(src, dict) and src.get("par") in unused)]


def _glsl_mode_for(par: str) -> str:
    """The Mode of a GLSL TOP or Multi TOP that runs the shader DAT parameter ``par``
    (the component's utils/glsl.py, _NOT_RUN_IN_MODE)."""
    return "compute" if par in _GLSL_COMPUTE_STAGE_PARS else "vertexpixel"


def _is_other_path(path, node) -> bool:
    """Whether ``path`` is an absolute operator path, and not that of ``node``."""
    return (isinstance(path, str) and path.startswith("/")
            and posixpath.normpath(path) != node)


def _glsl_idle_mode(s: dict, dats: set) -> Optional[str]:
    """Ticket 183: the Mode that would run the shader in ``dats``, when the operator
    names these DATs only by parameters of the stage it does not run. The component
    found the operator through one of its shader DAT parameters, so a DAT that is not
    among the sources of the stage in use is named by one of the others.

    None when the shader runs, and when nothing tells: a component older than MCP API
    1.18.0 sends every source, and only the Info DAT text a status carries says which
    stage was compiled (_glsl_pars_not_in_use)."""
    if any(isinstance(src, dict) and src.get("dat") in dats for src in _glsl_sources(s)):
        return None
    if bridge_contract.has("glsl_stage_in_use", s):
        idle = list(s.get("unused_shader_pars") or [])
    else:
        not_in_use = _glsl_pars_not_in_use(s)
        idle = [src["par"] for src in s.get("shader_sources") or []
                if isinstance(src, dict) and src.get("dat") in dats
                and src.get("par") in not_in_use]
    return _glsl_mode_for(idle[0]) if idle else None


def _glsl_gap_left_out(s: dict) -> bool:
    """Whether the client left out a DAT that is gone or empty as one of a stage not
    in use. The component counted it, so its "ok" is false for that alone."""
    used = _glsl_sources(s)
    return any(_glsl_source_gap(src) for src in s.get("shader_sources") or []
               if src not in used)


def _glsl_receipt_stage_note(gs: dict) -> str:
    """For a receipt that names a missing or empty shader DAT, from a component older
    than MCP API 1.18.0: a receipt carries no Info DAT text, so the client cannot tell
    which stage the op runs. Said when the DAT named is of one kind of stage and the op
    has a parameter of the other kind as well; "" otherwise."""
    sources = [src for src in gs.get("shader_sources") or [] if isinstance(src, dict)]
    named = {src.get("par") for src in sources if _glsl_source_gap(src)}
    pars = gs.get("shader_pars")
    has = set(pars if isinstance(pars, list) else ()) | {src.get("par") for src in sources}
    for kind, other in ((_GLSL_PIXEL_STAGE_PARS, _GLSL_COMPUTE_STAGE_PARS),
                        (_GLSL_COMPUTE_STAGE_PARS, _GLSL_PIXEL_STAGE_PARS)):
        if named & kind and has & other:
            return bridge_contract.note_for("glsl_receipt_stage_in_use", gs) or ""
    return ""


def _glsl_shader_gaps(s: dict) -> list:
    return [gap for gap in map(_glsl_source_gap, _glsl_sources(s)) if gap]


def _glsl_none_set(s: dict, capital: bool = True) -> str:
    """The sentence for a GLSL op none of whose shader DAT parameters names a DAT,
    with the parameters that were read when the component names them."""
    pars = [str(p) for p in s.get("shader_pars") or []]
    if len(pars) == 1:
        said = f"its shader DAT parameter `{pars[0]}` names no DAT."
    else:
        named = " (" + ", ".join(f"`{p}`" for p in pars) + ")" if pars else ""
        said = f"none of its shader DAT parameters{named} names a DAT."
    return said[0].upper() + said[1:] if capital else said


def _glsl_verdict(s: dict, receipt: bool = False) -> str:
    """What one GLSL status comes to: ``missing`` (a shader DAT is not there or is
    empty, or no parameter names one), ``cooking_off`` (what the Info DAT says may be of
    an older shader, MCP API 1.19.0), ``failed``, ``unchecked`` (the op has no
    shader DAT parameter and no compile result), ``no_result`` (the Info DAT says
    neither success nor failure), ``older`` (a receipt that cannot tell),
    ``op_errors`` or ``ok``.

    A DAT that is not there or is empty comes first, also when TouchDesigner reports
    a compile error: the same GLSL TOP reads "Shader Compiling..." at one moment and
    a compile error at the next, and the missing shader is the cause of both."""
    if _glsl_shader_gaps(s):
        return "missing"
    if s.get("cooking_off"):
        return "cooking_off"
    if s.get("compile_failed") or s.get("compiler_errors"):
        return "failed"
    compiled = _glsl_compiled(s)
    if compiled is None and receipt:
        return "older"
    if not compiled:
        # "No parameter names a DAT" can only be said of the parameters the component
        # names (shader_pars, since MCP API 1.16.0): an older one read five names,
        # and an operator may have others.
        pars = s.get("shader_pars")
        if (s.get("shader_sources") == [] and isinstance(pars, list)
                and bridge_contract.has("glsl_empty_dat", s)):
            return "missing" if pars else "unchecked"
        return "no_result"
    if receipt:
        return "ok"     # the edit tools report the op's other errors in their own check
    if _glsl_gap_left_out(s):
        # The component's "ok" is false for the DAT the client left out.
        return "op_errors" if s.get("errors") else "ok"
    return "ok" if s.get("ok") else "op_errors"


def _missing_output_attrs_note(gs: dict) -> str:
    """Ticket 16 (MCP API 1.10.0): names in a GLSL POP's outputattrs that its output
    does not have. TouchDesigner ignores them with no error and no warning."""
    if not bridge_contract.has("missing_output_attributes", gs):
        return ""
    m = gs["missing_output_attributes"]
    if not m.get("names"):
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

def _top_resolution(value, arguments: dict):
    try:
        return _normalise_top_resolution(value)
    except ValueError:
        return bridge_contract.Refusal(
            f"Invalid resolution {arguments.get('resolution')!r}: use a whole number "
            f"up to {MAX_CAPTURE_SIZE} (longest side in pixels, e.g. 640) or \"original\". "
            "Width-by-height such as \"640x400\" is not accepted."
        )


def _layout_depth(value, arguments: dict):
    if isinstance(value, (int, float)) and value > MAX_LAYOUT_DEPTH:
        return bridge_contract.Refusal(
            f"Invalid depth {value!r}: use a whole number from 1 to {MAX_LAYOUT_DEPTH}. For "
            "what lies deeper, ask for the layout of a component inside it.")
    return value


def _answer_capture_top_output(data: dict, arguments: dict, sent: dict):
    """Capture a TOP operator's rendered output as an image."""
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


def _cook_time_lines(info: dict):
    """The Cook Time row and, when the number is not the operator's cost now, a
    note (ticket 13). An operator nothing views or uses stops cooking and keeps its
    last cook time; reading a TOP's size (as get_top_info does) makes it cook."""
    cook_time = info.get("cook_time")
    shown = f"{cook_time:.3f} ms" if isinstance(cook_time, (int, float)) else "n/a"
    older = bridge_contract.note_for("cook_age", info)
    if older:
        return f"| Cook Time | {shown} (age not reported) |\n", f"\n{older}\n"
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


def _top_info_refused(data: dict, arguments: dict):
    """A component that reads TOPs only refuses a POP: say how to read it."""
    older = bridge_contract.note_for("pop_in_top_info", data)
    return f"Failed to get TOP info: {_why(data)} {older}" if older else None


def _answer_get_top_info(data: dict, arguments: dict, sent: dict):
    """Get metadata about a TOP operator without capturing; on a POP (MCP API 1.13.0)
    its counts, bounds, attributes and sample values (ticket 41)."""
    if data["data"].get("family") == "POP":
        return [TextContent(type="text", text=_render_pop_info(data["data"]))]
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


def _cook_performance_refused(data: dict, arguments: dict):
    """A component without the route says "No route matched": say what to do."""
    return bridge_contract.note_for("cook_performance_route", data)


def _answer_get_cook_performance(data: dict, arguments: dict, sent: dict):
    """Ticket 40: operators ranked by cook time, CPU and GPU, share of the frame, age."""
    return [TextContent(type="text", text=_render_cook_performance(data.get("data") or {}))]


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
    if matched is not None and matched > len(errors):
        head += f" of {matched}; raise limit to see the rest"
    lines = [head + ")\n"]
    for err in errors:
        icon = _SEVERITY_ICON.get(err.get("severity"), "•")
        frame = err.get("frame")
        lines.append(f"{icon} **{err.get('source')}**" + (f" (frame {frame})" if frame else ""))
        message = str(err.get("message") or "").replace("\n", "\n   ")
        lines.append(f"   {message}\n")
    return lines


def _engine_notes(payload: dict) -> dict:
    """The notes of an error answer; none from a component that sends none."""
    if not bridge_contract.has("engine_notes", payload):
        return {}
    return payload["notes"] or {}


def _engine_note_lines(notes: dict) -> list:
    """What these tools cannot see: one line when Engine COMPs are in scope, one when the
    shader of a GLSL COMP was not checked (MCP API 1.19.0) and one when cooking is off
    somewhere in scope (MCP API 1.25.0)."""
    lines = []
    for title, key, note in (("Engine COMP(s) here", "engine_comps", "engine_note"),
                             ("GLSL COMP(s) not checked", "glsl_not_checked", "glsl_note"),
                             ("Cooking is off on", "cooking_off", "cooking_off_note")):
        # A GLSL COMP comes with the reason it was not checked.
        paths = [f"{p.get('path')} ({p.get('why')})" if isinstance(p, dict) else p
                 for p in notes.get(key) or []]
        if paths:
            shown = ", ".join(paths[:5]) + (f" and {len(paths) - 5} more" if len(paths) > 5
                                            else "")
            lines.append(f"\n{title}: {shown}. {notes.get(note, '')}".rstrip())
    return lines


def _answer_get_cook_errors(data: dict, arguments: dict, sent: dict):
    """Get all current cook errors from TouchDesigner."""
    include_interface = bool(arguments.get("include_interface"))
    payload = data["data"]
    errors = payload["errors"]
    left_out = payload.get("interface_left_out")
    if not include_interface and not bridge_contract.has("interface_filter", payload):
        # An older webserver component ignores include_interface: leave
        # TouchDesigner's own interface out here and count it.
        kept = [e for e in errors if not _is_interface_path(e.get("source"))]
        left_out = len(errors) - len(kept)
        errors = kept
    matched = payload["matched_count"] if bridge_contract.has("matched_count", payload) else None
    lines = _cook_error_lines(errors, matched)
    lines.extend(_interface_left_out_line(left_out))
    lines.extend(_engine_note_lines(_engine_notes(payload)))
    return [TextContent(type="text", text=_cut_answer(
        "\n".join(lines), advice=_COOK_CUT_ADVICE))]


def _interface_flag(value, arguments: dict) -> str:
    """include_interface as the error routes read it (an older component ignores it)."""
    return "true" if value else "false"


def _summary_left_out(payload: dict):
    """How much of TouchDesigner's own interface a summary left out; None from a
    component that counts the interface in and says nothing."""
    if not bridge_contract.has("summary_interface_count", payload):
        return None
    return payload["interface_left_out"]


def _interface_left_out_line(left_out) -> list:
    if not left_out:
        return []
    return [f"{left_out} more from TouchDesigner's own interface (/ui, /sys) "
            "left out; pass include_interface=true to see them."]


def _answer_get_error_summary(data: dict, arguments: dict, sent: dict):
    """Get error summary grouped by severity level."""
    summary = data["data"]["summary"]
    total = data["data"]["total_count"]

    lines = [f"## Error Summary ({total} total)\n"]
    for severity in ["fatal", "error", "warning", "info"]:
        if severity in summary:
            count = summary[severity]["count"]
            icon = _SEVERITY_ICON[severity]
            lines.append(f"{icon} **{severity.upper()}**: {count}")
    lines.extend(_interface_left_out_line(_summary_left_out(data["data"])))
    lines.extend(_engine_note_lines(_engine_notes(data["data"])))

    return [TextContent(type="text", text="\n".join(lines))]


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


def _tiles_by_scope(nodes: list) -> dict:
    """{container path: {name: (x, y, w, h, docked to)}}: the engine's tiles."""
    scopes = {}
    for n in nodes:
        try:
            tile = (float(n["x"]), float(n["y"]), float(n["w"]), float(n["h"]),
                    n.get("docked_to"))
        except (KeyError, TypeError, ValueError):
            continue
        scope = n.get("parent") or str(n.get("path") or "").rsplit("/", 1)[0] or "/"
        scopes.setdefault(scope, {})[str(n.get("name"))] = tile
    return scopes


def _overlap_groups_by_scope(nodes: list) -> dict:
    """Ticket 17: {container path: [[name, ...], ...]} for the nodes whose tiles
    share area, with the engine's own ``overlap_groups`` (the one td_validate and
    the build use). Only containers with an overlap are keys."""
    nl = _node_layout()
    if nl is None:
        return {}
    found = {}
    for scope, tiles in _tiles_by_scope(nodes).items():
        groups = nl.overlap_groups(tiles)
        if groups:
            found[scope] = groups
    return found


# Where place() of a component before MCP API 1.28.0 leaves the first docked DAT on its own
# operator: their DATs are higher than the 120 it goes down.
_LIES_ON_ITS_OWN = ("glslCOMP", "engineCOMP")


def _place_of_an_older_component(nodes: list, found: dict) -> str:
    """What place() does not do there, where the overlaps hold such an operator or a DAT of
    one. The layout reply does not show which component sent it, so the sentence says it."""
    hosts = {(scope, name) for scope, groups in found.items() for g in groups for name in g}
    hosts |= {(scope, tile[4]) for scope, tiles in _tiles_by_scope(nodes).items()
              for name, tile in tiles.items() if (scope, name) in hosts}
    at = list(dict.fromkeys(
        str(n.get("name")) for n in nodes if n.get("type") in _LIES_ON_ITS_OWN
        and (n.get("parent") or str(n.get("path") or "").rsplit("/", 1)[0] or "/",
             str(n.get("name"))) in hosts))
    if not at:
        return ""
    since = bridge_contract.CAPABILITIES["docked_places_in_scripts"].since
    shown = ", ".join(f"'{name}'" for name in at[:3]) + (f" and {len(at) - 3} more" if len(at) > 3 else "")
    return (f" Not so at a GLSL COMP or an Engine COMP ({shown}) with a webserver component of MCP "
            f"API before {since} (get_td_info gives the number): there the first one lies on the "
            "operator after place(). Swap in the current mcp_webserver_base.tox first.")


def _overlap_lines(nodes: list) -> list:
    """capture_network_layout: the nodes that sit on top of each other, docked
    helpers included. Nothing when nothing overlaps; one line when the component
    sends no node sizes (MCP API before 1.12.0)."""
    if len(nodes) < 2:
        return []
    older = bridge_contract.note_for("node_sizes", nodes)
    if older:
        return ["\n" + older]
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
        tiles = _tiles_by_scope(nodes)
        steps = {scope: ", ".join(nl.clearing_steps(tiles[scope], groups))
                 for scope, groups in found.items()}
        steps = [f"in `{scope}`: {said}" if len(found) > 1 else said
                 for scope, said in steps.items() if said]
        lines.append("Docked DATs lie in a row under their operator. "
                     + (f"What clears them: {'; '.join(steps)}; or another row. " if steps else "")
                     + "Move an operator with place(op('<path>'), x, y) in "
                     "execute_python_script: its docked DATs go with it, clear of it and of "
                     "each other." + _place_of_an_older_component(nodes, found))
    else:
        lines.append("Give each node its own place (a tile is about "
                     f"{nl.TILE_W} x {nl.TILE_H}).")
    return lines


def _layout_cut_advice(comp_path: str, depth) -> str:
    deep = f"depth=1 (this one went {depth} deep), " if depth != 1 else ""
    return (
        "It lists the operators, then the connections, then any nodes that overlap. Ask for "
        f"less: {deep}a component inside as comp_path, or get_td_nodes(parent_path={comp_path!r}) "
        "with op_type, family, pattern or limit: it gives each operator with its wired inputs."
    )


def _answer_capture_network_layout(data: dict, arguments: dict, sent: dict):
    """Get network layout showing operators and connections within a COMP."""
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
        older = bridge_contract.note_for("layout_output_indexes", connections)
        if older:
            lines.append("\n" + older)
    lines.extend(_overlap_lines(nodes))

    return [TextContent(type="text", text=_cut_answer(
        "\n".join(lines), advice=_layout_cut_advice(arguments["comp_path"], sent["depth"])))]


def _answer_get_python_exceptions(data: dict, arguments: dict, sent: dict):
    """Get Python-specific exceptions from TouchDesigner."""
    exceptions = data["data"]["exceptions"]
    total = data["data"]["total_count"]
    left_out = _interface_left_out_line(_summary_left_out(data["data"]))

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

    return [TextContent(type="text", text=_cut_answer("\n".join(lines), advice=(
        f"{len(exceptions)} of {total} exceptions were in it. Ask for less: a smaller limit, or "
        "get_td_node_errors(node_path=...) for one component.")))]


_VIEWER_CUT_ADVICE = ("Read the part you need in execute_python_script: some rows and columns of "
                      "the DAT, some channels of the CHOP.")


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
        older = bridge_contract.note_for("chop_numbers_of_all_samples", result)
        return [TextContent(type="text", text=_cut_answer(
            json.dumps(result, indent=2), advice=_VIEWER_CUT_ADVICE)
            + (f"\n\n{older}" if older else ""))]


async def _exchange_capture_op_viewer(row: LiveTool, arguments: dict
                                      ) -> Sequence[Union[TextContent, ImageContent]]:
    """Universal operator viewer - captures any operator type.

    The one tool whose exchange is written out by hand (it takes two requests or
    more). The route, the wait and the failure words are its row's; the two request
    bodies below are held to the row by tests/unit/test_bridge_contract.py.

    W-B two-phase: the op-viewer families (POP/SOP/MAT/COMP) render progressively
    and only fully populate one real UI frame after the prime pull (proven live).
    Phase 1 primes a temp viewer and returns a handle + the prime-pull byte size;
    we wait 0.1 s on THIS (client) thread — NEVER TD's main thread — then phase 2
    pulls. The server refuses to accept a converged size that has not GROWN past
    the prime (op_viewer_warming), in which case we wait another beat and retry,
    bounded; the final attempt omits primed_bytes so the server accepts
    best-effort stability. TOP/DAT/CHOP return their full result in phase 1.
    """
    wait = bridge_contract.read_timeout(row, {})
    size = arguments.get("resolution")
    if isinstance(size, (int, float)) and size > MAX_CAPTURE_SIZE:
        return _fail(f"Invalid resolution {size!r}: use a whole number up to "
                     f"{MAX_CAPTURE_SIZE} (longest side in pixels).")
    try:
        async with TDClient(read_timeout=wait) as client:
            send = getattr(client, row.method.lower())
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
            resp1 = await send(row.route, json=prime)

            if resp1.status_code != 200:
                return _fail(_status_message(resp1))

            data1 = resp1.json()
            if not (data1.get("success") and data1.get("data")):
                return _fail(f"{row.failed}: {_why(data1)}")

            r1 = data1["data"]
            if not bridge_contract.has("two_phase_capture", r1):
                # Direct family (or an older component): the full result already returned.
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
                resp2 = await send(row.route, json=payload)

                if resp2.status_code != 200:
                    return _fail(_status_message(resp2))

                data2 = resp2.json()
                if not (data2.get("success") and data2.get("data")):
                    return _fail(f"{row.failed}: {_why(data2)}")
                if data2["data"].get("type") == "op_viewer_warming":
                    continue
                return _render_op_capture(data2["data"])
            return _fail(f"{row.failed}: viewer never converged for {arguments['operator_path']}")

    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=wait))


def _shader_source_lines(sources) -> list:
    """Which DAT holds each shader stage, and the file it syncs to: what to edit."""
    lines = []
    for src in [s for s in sources or [] if _glsl_source_gap(s) is None][:5]:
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
    where = f"`{s.get('node_path', '?')}` ({s.get('op_type', '?')})"
    verdict = _glsl_verdict(s)
    if verdict == "failed":
        lines = [f"❌ GLSL COMPILE FAILED: {where}"]
    elif verdict == "cooking_off":
        old_errors = s.get("compile_failed") or s.get("compiler_errors")
        lines = [f"⚠️ NOT COMPILED, COOKING IS OFF: {where}",
                 f"  Cooking is switched off on `{s['cooking_off']}`, so TouchDesigner has not "
                 "compiled what changed since. This is not a pass. Switch cooking on and ask "
                 "again.",
                 "  The last compile, perhaps of an older shader, reported "
                 + ("the errors below." if old_errors else "no error.")]
    elif verdict == "missing":
        lines = [f"⚠️ MISSING SHADER: {where}"]
        lines.extend("  " + gap for gap in _glsl_shader_gaps(s) or [_glsl_none_set(s)])
        lines.append("  " + (_GLSL_ALSO_FAILED
                             if s.get("compile_failed") or s.get("compiler_errors")
                             else _GLSL_SOME_COMPILED if _glsl_compiled(s)
                             else _GLSL_NOT_A_PASS))
    elif verdict == "unchecked":
        lines = [f"ℹ️ NO SHADER TO CHECK: {where}",
                 "  It has none of the shader DAT parameters this check reads, and its "
                 'Info DAT holds no "Compiled Successfully". Nothing was compiled here '
                 "that this check can see."]
    elif verdict == "no_result":
        lines = [f"⚠️ NO COMPILE RESULT: {where}",
                 f"  T{_GLSL_NO_RESULT[1:]} This is not a pass."]
        lines.extend(_info_dat_lines(s))
    elif verdict == "ok":
        lines = [f"✅ GLSL COMPILE OK: {where}"]
    else:
        lines = [f"⚠️ GLSL compiled, but the op has errors: {where}"]
    for title, key in (("Compiler errors", "compiler_errors"), ("Op errors", "errors"),
                       ("Warnings", "warnings")):
        items = _glsl_compiler_errors(s) if key == "compiler_errors" else s.get(key) or []
        if items:
            lines.append(f"**{title}:**")
            lines.extend(_bullet(ln) for ln in items[:20])
            if len(items) > 20:
                lines.append(f"  … and {len(items) - 20} more")
    if verdict != "ok":
        lines.extend(_shader_source_lines(_glsl_sources(s)))
    return lines


def _info_dat_lines(s: dict, limit: int = 8) -> list:
    """What the Info DAT holds, for a status that has no compile result in it."""
    log = s.get("compiler_log")
    if not isinstance(log, str):
        return []
    held = [ln.rstrip() for ln in log.splitlines() if ln.strip()]
    if not held:
        return ["  Info DAT: (empty)"]
    lines = ["  Info DAT:"] + ["    " + ln for ln in held[:limit]]
    if len(held) > limit:
        lines.append(f"  … and {len(held) - limit} more lines")
    return lines


def _glsl_status_refuse(arguments: dict):
    if not arguments.get("node_path") and not arguments.get("file_path"):
        return "Provide node_path or file_path."
    return None


def _answer_get_glsl_status(data: dict, arguments: dict, sent: dict):
    """Report whether a GLSL op compiled (the webserver's glsl_status service does
    the reading; this only renders it).

    Accepts node_path (one op) or file_path (every GLSL op fed by a DAT synced to
    that disk file — the after-editing-a-.glsl-file check; the server force-cooks
    so the recompile actually happens before status is read)."""
    d = data["data"]
    if "statuses" in d:
        # Each status is read here, so that a component older than MCP API 1.16.0,
        # whose "ok" only means "nothing failed", gets the same headline.
        # An operator that names the file's DAT only for the stage it does not run did
        # not compile it: what its other shader says is not this file's (ticket 183).
        dats = set(d.get("matched_dats") or [])
        modes = [_glsl_idle_mode(st, dats) for st in d.get("statuses") or []]
        verdicts = ["idle" if mode else _glsl_verdict(st)
                    for st, mode in zip(d.get("statuses") or [], modes)]
        # The component's "ok" for the file is false for a DAT the client left out as
        # one of a stage not in use (ticket 135): each status is read here anyway.
        all_ok = d.get("ok") or any(_glsl_gap_left_out(st) for st in d.get("statuses") or [])
        # A compile error that came with a missing shader is read as the missing shader.
        head = ("❌ GLSL COMPILE FAILED"
                if "failed" in verdicts
                or (d.get("compile_failed", not verdicts)
                    and not {"missing", "cooking_off", "idle"} & set(verdicts))
                else "⚠️ THIS SHADER WAS NOT COMPILED"
                if verdicts and all(v == "idle" for v in verdicts)
                else "✅ ALL SHADERS COMPILE OK"
                if all_ok and verdicts and all(v == "ok" for v in verdicts)
                else "⚠️ NOT EVERY SHADER WAS COMPILED"
                if any(v in ("missing", "cooking_off", "idle", "unchecked", "no_result")
                       for v in verdicts)
                else "⚠️ SHADERS COMPILE, BUT AN OP HAS ERRORS")
        lines = [f"{head} — shader file {d.get('file_path')}"]
        lines.append(f"Checked: {', '.join(d.get('checked_ops') or [])} "
                     f"(via {', '.join(d.get('matched_dats') or [])})")
        for st, mode in zip(d.get("statuses") or [], modes):
            lines.append("")
            if mode:
                lines += [f"⚠️ NOT COMPILED: `{st.get('node_path', '?')}` "
                          f"({st.get('op_type', '?')}) does not run this shader. Set its "
                          f"`mode` to `{mode}` to run it.", "  What it does run:"]
                lines.extend("  " + line for line in _glsl_status_lines(st))
            else:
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


# =============================================================================
# CORE TD CRUD TOOLS (15 tools, incl. the D3/W6a session tools)
# =============================================================================

def _project_rows(project) -> str:
    """get_td_info: which project file is open, its save number, unsaved work.
    Older webserver components send no project block; say so in one row."""
    older = bridge_contract.note_for("project_block", project)
    if older:
        return f"| Project | {older} |\n"
    if project.get("withheld"):
        fault = _token_or_fault()[1]
        return f"| Project | withheld ({project['withheld']}) |\n" + (
            f"| Token | {fault} |\n" if fault else "")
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
        unsaved = "not known (TouchDesigner does not say what was changed by hand)"
    else:
        # TouchDesigner does not mark such a change either (read in 2025.33550, component 1.27.0).
        unsaved = "yes" if modified else "no (a change the project makes by itself does not show here)"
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


def _answer_get_td_info(data: dict, arguments: dict, sent: dict):
    """Get TouchDesigner server information.

    Waits only 5 s: it is the call a session makes to see whether TouchDesigner
    answers, so a stall is named (by the stall check) within a few seconds."""
    info = data["data"]
    text = f"""## TouchDesigner Info

| Property | Value |
|----------|-------|
| Server | {info.get('server', 'N/A')} |
| Version | {info.get('version', 'N/A')} |
| OS | {info.get('osName', 'N/A')} {info.get('osVersion', '')} |
| MCP API | {info.get('mcpApiVersion', 'N/A')} |
"""
    project = info.get("project")
    text += _project_rows(project)
    file = None
    if isinstance(project, dict) and project.get("folder") and project.get("name"):
        file = f"{project['folder']}/{project['name']}"
        _remember_project(file)
    if bridge_contract.has("timeline", info):
        text += _timeline_rows(info["timeline"])
    text += _follow_row(info)
    # Ticket 318: which project it is, before an edit goes into the wrong one.
    shared = port_check.shared(TD_API_URL, file)
    not_done = port_check.not_done(TD_API_URL)
    if not_done and not shared:
        text += f"| Port check | not done: {not_done} |\n"
    # Session restore point (pre-mutation safety copy). Surface it so the
    # AI can tell the user where rollback lives AND — critically — notice
    # when the best-effort copy did NOT happen (skipped/unavailable), i.e.
    # mutations proceeded without a rollback point.
    if bridge_contract.has("restore_point", info):
        rp = info["restorePoint"]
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
    if shared:
        text += f"\n{shared}\n"
    return [TextContent(type="text", text=text)]


def _inputs_text(node: dict) -> str:
    """get_td_nodes: a node's wired inputs, short: ``0←ramp1, 1←noise1(out 1)``.
    A source beside the node goes by its name, any other by its path; ``(top)``
    marks a COMP's top connector. Empty for a node without wires or from a
    component that does not send them."""
    if not bridge_contract.has("node_inputs", node):
        return ""
    inputs = node["inputs"]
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


def _answer_get_td_nodes(data: dict, arguments: dict, sent: dict):
    """List nodes under a parent path."""
    filtered = "opType" in sent or "family" in sent
    payload = data["data"]
    older = filtered and bridge_contract.note_for("node_filter", payload)
    if older:
        # An older component ignores the filter and lists everything:
        # showing that list as the filtered one would mislead.
        return _fail(older)
    nodes = payload.get("nodes", [])
    counted = len(nodes)
    if bridge_contract.has("node_counts", payload):
        shown = payload.get("returnedCount", counted)
        total = payload.get("totalCount", counted)
    else:
        # An older component sends the list and no counts: count the list here.
        shown = total = counted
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
        lines.append(bridge_contract.sentence("parameter_paging"))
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


def _parameters_limit(value, arguments: dict):
    limit, error = _whole_argument(arguments, "limit", 1)
    if error:
        return bridge_contract.Refusal(error + " Nothing was read.")
    return bridge_contract.SKIP if limit is None else limit


def _parameters_offset(value, arguments: dict):
    offset, error = _whole_argument(arguments, "offset", 0)
    if error:
        return bridge_contract.Refusal(error + " Nothing was read.")
    return offset or bridge_contract.SKIP


def _answer_get_td_node_parameters(data: dict, arguments: dict, sent: dict):
    """A node's parameters (ticket 12: bind and export sources, a name pattern,
    paging, and an answer cut between whole entries when it is too large)."""
    pattern = arguments.get("pattern")
    limit, _ = _whole_argument(arguments, "limit", 1)
    offset, _ = _whole_argument(arguments, "offset", 0)
    node = data["data"]
    older = isinstance(node, dict) and not bridge_contract.has(
        "parameter_paging", node)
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


def _position_to_wire(key: str):
    """create_td_node's optional nodeX / nodeY: a whole number, or the call is refused."""
    def to_wire(value, arguments: dict):
        if isinstance(value, bool) or not (
            isinstance(value, int) or (isinstance(value, float) and value.is_integer())
        ):
            return bridge_contract.Refusal(
                f"{key} must be a whole number (network-editor units), got {value!r}. "
                "Nothing was created."
            )
        return int(value)
    return to_wire


# =============================================================================
# MENU VALUES (ticket 108, MCP API 1.17.0)
# =============================================================================
# The webserver component judges a value for a menu before it writes it, with
# TouchDesigner's own list at that moment and the engine's rule (its copy of
# MCP/engine/core/menu_rule.py). The client's part is small:
#
#   * ``{"raw": value}`` goes out as the plain value, with its name in ``menuRaw``:
#     the component writes it as it is, and an older component, which reads no
#     ``menuRaw``, writes the plain value as it always did.
#   * ``menuHints``: what the KB knows about the menus being written that
#     TouchDesigner's own list cannot say (a menu's old words, that the machine fills
#     it, that it keeps any word). The client does not know the operator's type on an
#     update, so it sends every row of the table that names a parameter of the call,
#     cut down to those parameters; the component takes its own row.
#   * the answer: a line for each value written as another word than the one asked,
#     and what an older component, or one with another rule, leaves open.
#
# The table is read from KB/operators.json at the first write that carries a value
# the component judges, once per process: 2 to 3 s and a peak of some 340 MB that is
# released (measured in the live server at full machine load, 23 December 2026; a
# worker thread gains nothing, the parse holds the interpreter). Not at start: there
# it would delay the tool list of every session, also those that never write.

ENGINE_MODULE = "td_builder_live_"      # the engine modules loaded here are sys.modules[this + name]


def _engine_core(name: str):
    """A module of ``MCP/engine/core`` that needs only the standard library at import
    (``menu_index``, ``menu_rule``), loaded by path once for the process: the live
    server has neither the engine nor the repository root on its path. None when it
    cannot be loaded, which stops no write."""
    key = ENGINE_MODULE + name
    module = sys.modules.get(key)
    if module is None:
        path = Path(__file__).resolve().parents[1] / "engine" / "core" / f"{name}.py"
        try:
            spec = importlib.util.spec_from_file_location(key, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[key] = module
            spec.loader.exec_module(module)
        except Exception:  # noqa: BLE001 - hints and the rule's number are advice
            sys.modules.pop(key, None)
            return None
    return module


def _kb_operators_file() -> Path:
    """``paths.KB_OPERATORS``: the repository's ``paths.py`` is read by path, so
    TD_BUILDER_ROOT counts here as everywhere."""
    root = Path(__file__).resolve().parents[2]
    try:
        spec = importlib.util.spec_from_file_location(ENGINE_MODULE + "paths", root / "paths.py")
        paths = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(paths)
        return Path(paths.KB_OPERATORS)
    except Exception:  # noqa: BLE001
        return root / "KB" / "operators.json"


def _menu_hints() -> dict:
    """``{operator key: {"old": {parameter: {old word: current word}}, "machine":
    [parameter, ...], "any": [parameter, ...]}}`` from the installed KB
    (``menu_index.live_hints``, which reads the file once and keeps the table). Empty
    without a KB, and on a KB whose records carry no marks (0.2.2)."""
    index = _engine_core("menu_index")
    if index is None:
        return {}
    try:
        return index.live_hints(_kb_operators_file())
    except Exception:  # noqa: BLE001 - a write goes out without hints rather than not at all
        return {}


def _menu_rule() -> Optional[int]:
    """The number of the rule this client has (``menu_rule.RULE_VERSION``), which the
    offline build judges by; None when the file cannot be loaded."""
    rule = _engine_core("menu_rule")
    return getattr(rule, "RULE_VERSION", None)


def _is_raw(value) -> bool:
    """``{"raw": value}``: write the value as it is, unjudged."""
    return isinstance(value, dict) and set(value) == {"raw"}


def _plain_values(values):
    """``(values with each {"raw": value} replaced by its value, the names that were
    raw)``; anything that is not an object comes back as it is."""
    if not isinstance(values, dict):
        return values, []
    raw = [name for name, value in values.items() if _is_raw(value)]
    if not raw:
        return values, raw
    return {name: (value["raw"] if _is_raw(value) else value)
            for name, value in values.items()}, raw


def _constant_value(value):
    """The plain value a write sets: itself, or the constant object's (spelled ``val``
    or ``value``). ``_NOT_CONSTANT`` for an expression, a bind, an export."""
    if isinstance(value, dict):
        if "mode" in value and str(value["mode"]).upper() == "CONSTANT":
            return value.get("val", value.get("value"))
        return _NOT_CONSTANT
    return value


_NOT_CONSTANT = object()


def _judged(value) -> bool:
    """Whether the component's rule judges this value on a menu: a text or a number,
    plain or as the constant object (true and false are no numbers here)."""
    value = _constant_value(value)
    return isinstance(value, (str, int, float)) and not isinstance(value, bool)


def _word_or_position(value) -> bool:
    """Whether a value can be meant as a menu's word or its position: a text or a
    whole number."""
    value = _constant_value(value)
    return isinstance(value, (str, int)) and not isinstance(value, bool)


def _plain_properties(value, arguments: dict):
    return _plain_values(value)[0]


def _makes_menu_raw(argument: str):
    """``menuRaw``: the names the call wrote as ``{"raw": value}``."""
    def make(arguments: dict, sent: dict):
        return _plain_values(arguments.get(argument))[1] or bridge_contract.SKIP
    return make


def _makes_menu_hints(argument: str):
    """``menuHints``: the rows of the KB's table that name a parameter this call sets
    to a value the component judges, cut down to those parameters. The table is not
    read for a call that has no such value."""
    def make(arguments: dict, sent: dict):
        values, raw = _plain_values(arguments.get(argument))
        if not isinstance(values, dict):
            return bridge_contract.SKIP
        names = {name for name, value in values.items()
                 if name not in raw and _judged(value)}
        if not names:
            return bridge_contract.SKIP
        table = _menu_hints()
        hints = {}
        for key, row in (table.items() if isinstance(table, dict) else ()):
            if not isinstance(row, dict):
                continue
            cut = {}
            old = row.get("old")
            if isinstance(old, dict):
                words = {name: old[name] for name in old if name in names}
                if words:
                    cut["old"] = words
            for mark in ("machine", "any"):
                marked = row.get(mark)
                if isinstance(marked, list):
                    marked = [name for name in marked if name in names]
                    if marked:
                        cut[mark] = marked
            if cut:
                hints[key] = cut
        return hints or bridge_contract.SKIP
    return make


def _menu_rule_note(result: dict, values) -> str:
    """The sentence for a component that judges by another rule than this client has,
    where a text or a whole number was at stake; else ""."""
    ours = _menu_rule()
    if ours is None or not any(map(_word_or_position, values)):
        return ""
    theirs = result.get("menuRule")
    newer = isinstance(theirs, int) and not isinstance(theirs, bool) and theirs > ours
    said = bridge_contract.note_for(
        "menu_rule_current", result, ours=ours, theirs=theirs,
        older="this client" if newer else "the component")
    return "\n" + said if said else ""


def _menu_notes(result: dict, values) -> str:
    """What the menu check adds to a write's answer. ``values`` are the plain values
    that were written (never those marked raw).

    A line for each value written as another word than the one asked. Where a text or
    a whole number was written: that a component older than MCP API 1.17.0 does not
    check menu values, or that the component's rule is not this client's. Nothing
    when no menu was involved, so those answers are what they were before."""
    out = ""
    repaired = result.get("menuRepaired")
    for name, how in (repaired.items() if isinstance(repaired, dict) else ()):
        if not isinstance(how, dict):
            continue
        asked = how.get("asked")
        asked = repr(asked) if isinstance(asked, str) else str(asked)
        out += f"\n{name}: {asked} written as {how.get('written')!r} ({how.get('by')})."
    if not bridge_contract.has("menu_check", result):
        if any(map(_word_or_position, values)):
            out += "\n" + bridge_contract.sentence("menu_check")
        return out
    return out + _menu_rule_note(result, values)


def _written(sent: dict, argument: str, names) -> list:
    """The plain values a write set under ``names``, leaving out those marked raw."""
    values = sent.get(argument)
    if not isinstance(values, dict) or not isinstance(names, list):
        return []
    raw = sent.get("menuRaw") or ()
    return [values[name] for name in names
            if isinstance(name, str) and name in values and name not in raw]


# =============================================================================
# VALUES GIVEN AS AN OBJECT (ticket 190)
# =============================================================================
# The component reads a missing ``expr`` as an empty text and writes it. Measured on
# TouchDesigner 2025.33550 (ticket 202): ``par.expr = ''`` raises nothing, the expression
# is gone and the mode is constant. A constant without a value sets the mode first; the
# missing value then fails on a number and empties a text. An object as a value fails on a
# number, but a text parameter takes it and holds the text ``{'a': 1}``. The client does
# not know the parameter's type, so an object that does not say what to write is refused
# here whatever the parameter, before anything is sent. What get_td_node_parameters gives
# under ``_expressions`` passes as it is: other keys beside the one that counts are left
# alone.

# Per mode: the keys the component reads, the first one that is there counts, and the
# form a refusal shows. An export has no text: the component sets the mode alone.
_VALUE_MODES = {
    "expression": (("expr",), '{"mode": "expression", "expr": "<text>"}'),
    "bind": (("bindExpr", "expr"), '{"mode": "bind", "bindExpr": "<text>"}'),
    "constant": (("val", "value"), '{"mode": "constant", "val": <value>}'),
}
_VALUE_FORMS = ", ".join(form for _keys, form in _VALUE_MODES.values()) + ' or {"raw": <value>}'
_VALUE_FAULTS_SHOWN = 10        # wrong objects listed in a refusal; the rest are counted
_VALUE_SHOWN_CHARS = 200


def _value_fault(value) -> Optional[str]:
    """The right form for an object that does not say what to write; None for one that
    does, and for a value that is no object."""
    if not isinstance(value, dict):
        return None
    mode = str(value.get("mode")).lower()       # the component takes any case
    if mode == "export":
        return None
    if mode not in _VALUE_MODES:
        return f"an object is {_VALUE_FORMS}"
    keys, form = _VALUE_MODES[mode]
    given = next((value[key] for key in keys if key in value), None)
    if mode == "constant":
        right = given is not None and not isinstance(given, dict)
    else:
        right = isinstance(given, str)          # an empty text counts: its key is there
    return None if right else f"the form for mode {mode} is {form}"


def _refuses_wrong_objects(tool: str, argument: str):
    """The ``refuse`` of a tool that writes parameters: every wrong object is named."""
    def refuse(arguments: dict) -> Optional[str]:
        values = _plain_values(arguments.get(argument))[0]      # as they would go out
        if not isinstance(values, dict):
            return None
        lines = []
        for name, value in values.items():
            fault = _value_fault(value)
            if fault:
                got = json.dumps(value, ensure_ascii=False, default=repr)
                if len(got) > _VALUE_SHOWN_CHARS:
                    got = got[:_VALUE_SHOWN_CHARS - 3] + "..."
                lines.append(f"  - {name}: {fault}; got {got}")
        if not lines:
            return None
        more = len(lines) - _VALUE_FAULTS_SHOWN
        if more > 0:
            lines[_VALUE_FAULTS_SHOWN:] = [f"  ... and {more} more"]
        return "\n".join([f"{tool} was not run: a value given as an object does not say what "
                          "to write.", *lines, "Nothing was sent to TouchDesigner."])
    return refuse


def _create_parameters(value, arguments: dict):
    if not isinstance(value, dict):
        return bridge_contract.Refusal(
            f"parameters must be an object of name: value, got {type(value).__name__}. "
            "Nothing was created."
        )
    return _plain_values(value)[0]


def _create_position_note(node: dict, asked: dict) -> str:
    """Where the created node is, from the position the SERVER returned.

    Never echoes the request: an older webserver ignores nodeX/nodeY and returns
    no position, and then the node must not be reported as placed.
    """
    x, y = node.get("nodeX"), node.get("nodeY")
    path = node.get("path", "unknown")
    how = f"place(op('{path}'), x, y) in execute_python_script"
    older = bridge_contract.note_for(
        "create_position_asked" if asked else "create_position", node, how=how)
    if older:
        return "\n" + older
    if node.get("placed"):
        return f"\nPlaced at ({x}, {y}); docked helpers moved with it."
    text = f"\nLanded at ({x}, {y}), not placed."
    if asked:
        return text + f" The webserver did not apply nodeX/nodeY; place it with {how}."
    return text + (
        " Pass nodeX/nodeY in the creating call to place a node (docked helpers move "
        f"with it), or move it now with {how}."
    )


# The operators whose docked DATs a component before MCP API 1.28.0 places otherwise than the
# offline build does (ticket 337): a test holds the list to KB/docked_dats.json.
_DOCKED_OTHERWISE = ("glslTOP", "glslmultiTOP", "glslMAT", "glslCOMP", "glslcopyPOP",
                     "dmxoutPOP", "blobtrackTOP", "engineCOMP")


def _docked_places_note(node: dict) -> str:
    """Where the docked DATs of the created node lie, and from where on the next operator of
    the row is clear of them (more than one lie wider than the operator)."""
    if not bridge_contract.has("docked_places", node):
        if node.get("placed") and node.get("type") in _DOCKED_OTHERWISE:
            return "\n" + bridge_contract.sentence("docked_places")
        return ""
    places = [d for d in node.get("dockedPlaces") or [] if isinstance(d, dict)]
    if not places:
        return ""
    text = "\nDocked DATs: " + ", ".join(
        f"{d.get('name')} ({d.get('nodeX')}, {d.get('nodeY')}{'' if d.get('shown', True) else ', hidden'})"
        for d in places) + "."
    try:
        free = max(d["nodeX"] + d["w"] for d in places) + 30    # node_layout.DOCK_GAP
    except (KeyError, TypeError):
        return text
    return text + (f" The next operator in this row is clear of them from nodeX {free} on."
                   if len(places) > 1 else "")


def _create_name_note(asked, node: dict) -> str:
    """A name asked for and not given: say so, so later calls use the real one.
    Since MCP API 1.10.0 the webserver refuses a taken name (``nameChecked``), so a
    different name means characters a node name cannot hold; an older component
    added a number to a taken name."""
    got = node.get("name")
    if not asked or not got or got == asked:
        return ""
    older = bridge_contract.note_for("taken_name_refused", node, asked=asked, got=got)
    if older:
        return "\n" + older
    return (
        f"\n⚠️ Asked for the name `{asked}`; TouchDesigner named it `{got}` (it has "
        f"characters a node name cannot hold). Use `{got}` from now on."
    )


def _answer_create_td_node(data: dict, arguments: dict, sent: dict):
    """Create a new operator under a parent path."""
    parameters = arguments.get("parameters")
    # The position the call asked for, as sent. Parameters are not a position
    # (ticket 79): counted in, a create with parameters only was told that its
    # position was not applied.
    position = {key: sent[key] for key in ("nodeX", "nodeY") if key in sent}
    node = data["data"]
    name = node.get("name", "unknown")
    op_type = node.get("type", "unknown")
    path = node.get("path", "unknown")
    text = f"Created node: {name} ({op_type}) at {path}"
    text += _create_name_note(arguments.get("node_name"), node)
    text += _create_parameters_note(node.get("parameters"), sent.get("parameters", parameters),
                                    path, sent)
    text += _create_position_note(node, position)
    text += _docked_places_note(node)
    if bridge_contract.has("glsl_sidecars", node):
        text += _glsl_sidecar_note(node["glsl_sidecars"])
    if bridge_contract.has("glsl_receipt_on_create", node):
        text += _glsl_status_note(node["glslStatus"])
    text += _edit_notes(node)
    report = node.get("parameters")
    if isinstance(report, dict) and report.get("failed"):
        # Created, but not every parameter asked for was set.
        return _fail(text)
    return [TextContent(type="text", text=text)]


def _read_back_note(result: dict, asked, partial: bool = False) -> str:
    """What TouchDesigner holds after the write, where it is not what was asked
    (a menu label kept as its token, a clamped number). Short when all match.
    Older webserver components do not read back: say so."""
    older = bridge_contract.note_for("read_back_partial" if partial else "read_back", result)
    if older:
        return ("\n" if partial else " ") + older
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


def _create_parameters_note(report, asked=None, path: str = "the node", sent=None) -> str:
    """create_td_node with ``parameters`` (ticket 09): the same read-back as
    update_td_node_parameters. Names each parameter not set (the node stays), and
    values read back differently. An older component that sends no report is said
    to be older. ``sent`` is the request, for what the menu check adds (ticket 108)."""
    if not bridge_contract.has("create_parameter_report", report):
        if asked:
            return "\n" + bridge_contract.sentence("create_parameter_report", path=path)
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
        elif bridge_contract.has("create_read_back_count", report):
            out += ", read back as asked."
        else:  # a component from 1.6.0 to 1.10.0 reads back without the count
            out += "."
    return out + _menu_notes(report, _written(sent or {}, "parameters", set_names))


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


def _update_refused(data: dict, arguments: dict):
    if data.get("protected"):
        # Refused before anything was written (the webserver component).
        return None
    asked = arguments["properties"]
    values, raw = _plain_values(asked)
    asked = ", ".join(map(str, asked)) if isinstance(asked, dict) else repr(asked)
    text = (
        f"Failed: {_why(data)}\nNothing was set on {arguments['node_path']} "
        f"(asked: {asked}). Check the names with get_td_node_parameters."
    )
    if bridge_contract.has("menu_check", data) and isinstance(values, dict):
        # Refused by a component that judges menu values: say so if its rule is
        # not this client's.
        text += _menu_rule_note(data, [v for name, v in values.items() if name not in raw])
    return text


def _answer_update_td_node_parameters(data: dict, arguments: dict, sent: dict):
    """Update parameters of an existing node."""
    result = data["data"]
    updated = result.get("updated", [])
    failed = result.get("failed", [])
    text = f"Updated {len(updated)} parameters on {result.get('path') or arguments['node_path']}"
    if failed:
        text = _partial_update_text(arguments["node_path"], updated, failed)
    text += _read_back_note(result, sent["properties"], partial=bool(failed))
    text += _menu_notes(result, _written(sent, "properties", updated))
    if bridge_contract.has("glsl_receipt", result):
        # The path the component gives back is the node's own; a caller can write it otherwise.
        text += _glsl_status_note(result["glslStatus"],
                                  result.get("path") or arguments["node_path"])
    text += _edit_notes(result)
    # Partly done is a failed call: what was asked did not all happen.
    return _fail(text) if failed else [TextContent(type="text", text=text)]


def _answer_delete_td_node(data: dict, arguments: dict, sent: dict):
    """Delete an operator."""
    text = f"Deleted: {arguments['node_path']}"
    text += _edit_notes(data.get("data") or {})
    return [TextContent(type="text", text=text)]


def _wire_refusal_notes(data: dict, node_path: str) -> str:
    """Ticket 58 (MCP API 1.13.1): what a refused wire's details add to the text.
    When TouchDesigner made no wire and raised no error, the text does not say what
    the input holds, nor that TouchDesigner may have put an empty step on the undo
    stack: say both, so nobody presses Ctrl+Z expecting it to undo a wire. A
    refusal whose text already says so, and an older component that sends no
    details, add nothing."""
    if not bridge_contract.has("wire_refusal_details", data):
        return ""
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


def _wire_action(arguments: dict) -> str:
    return str(arguments.get("action") or "connect").strip().lower()


def _wire_refuse(arguments: dict):
    action = _wire_action(arguments)
    if action not in ("connect", "disconnect"):
        return (f'wire_td_node: action must be "connect" or "disconnect", got '
                f"{arguments.get('action')!r}. Nothing was sent to TouchDesigner.")
    if action == "connect" and not arguments.get("source_path"):
        return ("wire_td_node: source_path is needed to connect. Nothing was sent "
                "to TouchDesigner.")
    return None


def _only_to_connect(value, arguments: dict):
    """source_path and output_index go out with a connect only."""
    return value if _wire_action(arguments) == "connect" else bridge_contract.SKIP


def _wire_refused(data: dict, arguments: dict):
    older = bridge_contract.note_for("wire_route", data)
    if older:
        return older
    return f"Not wired: {_why(data)}" + _wire_refusal_notes(data, arguments["node_path"])


def _answer_wire_td_node(data: dict, arguments: dict, sent: dict):
    """Ticket 39: connect or disconnect one input of a node (one undo step)."""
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


def _script_refused(data: dict, arguments: dict):
    return _cut_answer(f"Failed: {_script_failure(_why(data), str(arguments.get('script') or ''))}")


def _answer_execute_python_script(data: dict, arguments: dict, sent: dict):
    """Execute arbitrary Python script in TouchDesigner.

    Each script goes out with a fresh id: the webserver keeps the script's result
    under it, so when this wait ends before the script does, the timeout message
    names the id to collect it with instead of running the script again.
    """
    result = data["data"]
    text = f"## Script Execution Result\n\n"
    if result.get("resultError"):
        # The script ran, and reading its `result` raised (a generator with a fault
        # in it). Not a failed call: its edits are in the project.
        text += (f"**Result**: could not be read ({result['resultError']}). The script "
                 "ran to its end, so what it changed is in the project: do not run it "
                 "again for the result. Give `result` a plain value (a number, a text, "
                 "a list or a dict of those).\n")
    elif result.get("result") is not None:
        text += f"**Result**: {result['result']}\n"
    if result.get("stdout"):
        text += f"\n**Stdout**:\n```\n{result['stdout']}\n```\n"
    if result.get("stderr"):
        text += f"\n**Stderr**:\n```\n{result['stderr']}\n```\n"
    if result.get("loading") is True:
        text += ("\nTouchDesigner loads the project after this answer: it closes and starts again as "
                 "a new process, which can take minutes. Call `get_td_info` then; \"Project file\" "
                 "says what is open.\n")
    text += _edit_notes(result)
    return [TextContent(type="text", text=_cut_answer(text))]


def _method_refused(data: dict, arguments: dict):
    return _cut_answer(f"Failed: {_why(data)}")


def _answer_exec_node_method(data: dict, arguments: dict, sent: dict):
    """Call a method on a node."""
    # R5e dedupe: the full JSON dump already carries restorePoint, so on
    # the skipped/unavailable states the appended note would render it
    # twice. When the note fires, drop the raw key from the rendered
    # copy — the note is the salient form; ok/not_run keep the raw JSON.
    payload = data["data"]
    note = _restore_point_note(payload)
    if note:
        payload = {k: v for k, v in payload.items() if k != "restorePoint"}
    # These are said in words, only when there is something to say.
    payload = {k: v for k, v in payload.items() if k not in ("undo", "openProject", "noticed")}
    text = json.dumps(payload, indent=2)
    if payload.get("resultError"):
        text += ("\nThe method ran, so what it changed is in the project: do not call it "
                 "again for the result. Its return value could not be read "
                 f"({payload['resultError']}); call it in execute_python_script and "
                 "return a plain value.")
    text += _edit_notes(data["data"])
    return [TextContent(type="text", text=_cut_answer(
        text, advice=_METHOD_CUT_ADVICE))]


def _node_errors_cut_advice(payload, node_path: str, recurse) -> str:
    """The numbers too: warningCount and glslNotChecked stand behind the list of errors,
    where the cut can take them."""
    if not isinstance(payload, dict):
        return _JSON_CUT_NOTE.strip()
    def many(n, one, more):
        return f"{n} {one if n == 1 else more}"
    holds = [many(payload.get("errorCount"), "error", "errors"),
             many(payload.get("warningCount"), "warning", "warnings")]
    unread = len(payload.get("glslNotChecked") or [])
    if unread:
        holds.append(many(unread, "GLSL COMP that was not checked", "GLSL COMPs that were not checked"))
    less = ("a node_path further down, or recurse=false for this node alone." if recurse is not False
            else f"op({node_path!r}).errors() or .warnings() in execute_python_script, of which you "
                 "print the part you need.")
    return f"{_JSON_CUT_NOTE}It holds {', then '.join(holds)}. Ask for less: {less}"


def _answer_get_td_node_errors(data: dict, arguments: dict, sent: dict):
    """Check node and descendant errors."""
    payload = data["data"]
    return [TextContent(type="text", text=_cut_answer(
        json.dumps(payload, indent=2),
        advice=_node_errors_cut_advice(payload, arguments["node_path"], sent.get("recurse"))))]


def _classes_mode(value, arguments: dict):
    """Sent only for the two short forms; without it the webserver sends them all."""
    mode = (value or "full").strip().lower()
    return mode if mode in ("summary", "names") else bridge_contract.SKIP


def _answer_get_td_classes(data: dict, arguments: dict, sent: dict):
    """List TouchDesigner Python classes.

    B25 — `mode` arg controls response size:
      "full"    (default, ~50k tokens): every class with full docstring.
      "summary" (~150 tokens):           category counts only.
      "names"   (~1-2k tokens):          sorted name list, no descriptions.
    """
    return [TextContent(type="text", text=json.dumps(data["data"], indent=2))]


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
    if asked != "full" and not bridge_contract.has("class_detail_modes", details):
        names = lambda key: [m.get("name") for m in details.get(key) or [] if isinstance(m, dict)]
        details = {
            "name": details.get("name", class_name),
            "type": details.get("type"),
            "description": details.get("description", ""),
            "methods": names("methods"),
            "properties": names("properties"),
        }
        note = bridge_contract.sentence("class_detail_modes", asked=asked) + "\n\n"
        return _cut_answer(note + json.dumps(details, indent=2),
                           advice=_class_cut_advice(class_name))
    return _cut_answer(json.dumps(details, indent=2), advice=_class_cut_advice(class_name))


def _class_details_mode(value, arguments: dict):
    mode = (value or "own").strip().lower()
    if mode not in _CLASS_DETAIL_MODES:
        return bridge_contract.Refusal(
            f"Invalid mode {mode!r}: use 'own' (default), 'chain' or 'full'."
        )
    return mode


def _answer_get_td_class_details(data: dict, arguments: dict, sent: dict):
    """Get details of a specific TouchDesigner class.

    ``mode``: "own" (default) = the class's own members, its MRO chain and how to
    get the rest; "chain" = every member by defining class, names only; "full" =
    every member with its description, cut at the answer limit.
    """
    class_name, mode = arguments["class_name"], sent["mode"]
    return [TextContent(type="text", text=_render_class_details(data["data"], mode, class_name))]


def _help_mode(value, arguments: dict) -> str:
    return (value or "summary").strip().lower()


_HELP_CUT_ADVICE = (
    "Ask for less: mode='summary', a narrower target (one class, 'td.OP', or one member of it, "
    "'td.OP.cook'), or get_td_class_details, which lists one class's own members."
)


def _answer_get_td_module_help(data: dict, arguments: dict, sent: dict):
    """Get Python help() for module/class.

    W6.2 (B35) — `mode` defaults to 'summary' (~1-3 KB, attribute list +
    first docstring line). Pass `mode='full'` for the complete pydoc text, cut at
    the answer limit like every other answer; narrow the target ('td.OP', not 'td')
    to see all of it.
    """
    return [TextContent(type="text", text=_cut_answer(
        data["data"].get("helpText", "No help available"), advice=_HELP_CUT_ADVICE))]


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
    older = bridge_contract.note_for("increment_preference", d)
    if older:
        return text + f"- {older}\n"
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


def _save_mode(value, arguments: dict):
    mode = value or "checkpoint"
    if mode not in ("checkpoint", "increment"):
        return bridge_contract.Refusal(
            f"Unknown save mode {mode!r}: use \"checkpoint\" (copy the last-saved file) "
            "or \"increment\" (save unsaved work to the next numbered file)."
        )
    # Checkpoint sends an empty body, which every webserver component reads.
    return mode if mode == "increment" else bridge_contract.SKIP


def _answer_save_td_project(data: dict, arguments: dict, sent: dict):
    """mode="checkpoint" (default): a dialog-proof checkpoint of the last-saved .toe
    (D3). mode="increment": save unsaved work to the next free numbered file."""
    mode = sent.get("mode") or "checkpoint"
    d = data["data"]
    if mode == "increment":
        # An older webserver ignores the mode and copies the last-saved file.
        older = bridge_contract.note_for("save_increment", d, path=d.get("path"))
        if older:
            return _fail(older)
        _remember_project(d.get("path"))
        return [TextContent(type="text", text=_render_increment_save(d))]
    text = "## Checkpoint saved\n\n"
    text += f"- **Snapshot**: `{d.get('path')}`\n"
    text += f"- **Source**: `{d.get('source_path')}`\n"
    text += f"- **Captures last-saved state as of**: {d.get('source_mtime')}\n"
    if d.get("not_in_copy"):
        text += f"- **Not in it**: {d['not_in_copy']}\n"
    text += f"- **mutation_seq** (receipt): {d.get('mutation_seq')}\n"
    if d.get("warning"):
        text += f"\n⚠️ {d['warning']}\n"
    return [TextContent(type="text", text=text)]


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
    older = bridge_contract.note_for("kept_script_results", status)
    if older:
        head = older
    else:
        kept = status.pop("script")
        note = status.pop("script_note", None)
        head = _kept_script_text(kept) if kept else (note or "No result is kept under that id.")
    return _cut_answer(f"{head}\n\n{json.dumps(status, indent=2)}", advice=_KEPT_RESULT_CUT_ADVICE)


def _status_script_id(value, arguments: dict):
    """The id as text; nothing is sent for none or a blank one."""
    script_id = str(value).strip() if value not in (None, "") else None
    return script_id or bridge_contract.SKIP


def _answer_get_mutation_status(data: dict, arguments: dict, sent: dict):
    """Report what committed since server start — the post-timeout recovery surface (D3).
    With ``script_id`` it also collects that script's kept result."""
    script_id = sent.get("script_id")
    return [TextContent(type="text", text=_mutation_status_text(data["data"], script_id))]


# =============================================================================
# THE LIVE TOOLS (one row each; the types are in bridge_contract.py)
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
_ANNOTATIONS = {"READ_ONLY": READ_ONLY, "WRITE_CHECKPOINT": WRITE_CHECKPOINT,
                "DESTRUCTIVE": DESTRUCTIVE}

# Where the error check after an edit reads, per edit tool:
# ``(the component, whether the edit renames or deletes)``. A rename or a delete
# reads the whole project (see THE ERROR CHECK AFTER AN EDIT below).
_PROJECT_SCOPE = "/"                        # the project, without /ui and /sys


def _parent_scope(path) -> str:
    """The component an operator sits in; the project for one at the top."""
    if not isinstance(path, str) or not path.startswith("/"):
        return _PROJECT_SCOPE
    head = path.rstrip("/").rsplit("/", 1)[0]
    return head or _PROJECT_SCOPE


def _create_scope(args: dict):
    parent = args.get("parent_path")
    ok = isinstance(parent, str) and parent.startswith("/") and parent != "/"
    return (parent.rstrip("/") if ok else _PROJECT_SCOPE), False


def _update_scope(args: dict):
    properties = args.get("properties")
    if isinstance(properties, dict) and "name" in properties:
        return _PROJECT_SCOPE, True
    return _parent_scope(args.get("node_path")), False


def _delete_scope(args: dict):
    return _PROJECT_SCOPE, True


def _wire_scope(args: dict):
    return _parent_scope(args.get("node_path")), False


def _method_scope(args: dict):
    if args.get("method") == "destroy":
        return _PROJECT_SCOPE, True
    return _parent_scope(args.get("node_path")), False


def _may_close_the_project(script, methods=("quit", "load")) -> bool:
    """Whether a script reads one of ``methods`` of ``project``, or of something else while
    it hands ``project`` around under another name. Only decides whether the component is asked
    something; what is held back is the component's own rule (``utils/unsaved_work.py``)."""
    try:
        nodes = list(ast.walk(ast.parse(script)))
    except (SyntaxError, TypeError, ValueError):
        return False

    def is_project(node) -> bool:
        return (isinstance(node, ast.Name) and node.id == "project"
                or isinstance(node, ast.Attribute) and node.attr == "project"
                or isinstance(node, ast.ImportFrom)
                and any(a.name == "project" and a.asname for a in node.names))
    asked_of = [node.value for node in nodes if isinstance(node, ast.Attribute)]
    closes = [node.value for node in nodes
              if isinstance(node, ast.Attribute) and node.attr in methods]
    handed_on = any(is_project(node) and node not in asked_of for node in nodes)
    return any(map(is_project, closes)) or bool(closes) and handed_on


async def _script_ask_first(arguments: dict) -> Optional[str]:
    """Ticket 195: a script that closes or replaces the project goes to an older component only
    with the statement that unsaved work may be lost. It would close at once, and whoever
    tried it to see the list of unsaved work has lost that work. Ticket 326: with the
    statement a load does not go to a component that takes it for one."""
    stated = arguments.get("unsaved_work_is_lost") is True
    if not _may_close_the_project(arguments.get("script"), ("load",) if stated else ("quit", "load")):
        return None
    try:
        async with TDClient(read_timeout=_ASK_FIRST_SECONDS) as client:
            response = await client.get("/api/td/server/td")
        if response.status_code == 200:
            info = response.json().get("data") or {}
            looks = bridge_contract.has("closing_over_unsaved_work", info)
            if not stated:
                return None if looks else bridge_contract.sentence("closing_over_unsaved_work")
            return bridge_contract.note_for("load_waits_for_a_save", info) if looks else None
        why = _status_message(response)
    except Exception as e:  # noqa: BLE001 - whatever it is, the script is not sent
        why = await _failure_message(e, read_timeout=_ASK_FIRST_SECONDS)
    return ("The script was NOT sent: it closes or replaces the project, and TouchDesigner could "
            f"not be asked whether its component looks for unsaved work first. {why}")


def _script_scope(args: dict):
    where = args.get("check_path")
    return (where.rstrip("/") or _PROJECT_SCOPE) if where else _PROJECT_SCOPE, False


_ASK_FIRST_SECONDS = 5.0

# Every live tool, declared once. To add an argument, add its Arg line here (see
# bridge_contract.py for what an Arg says); the tool list a session sees, the
# argument check and the request are all made from these rows.
LIVE_TOOLS: Tuple[LiveTool, ...] = (
    # Visual feedback (9)
    LiveTool(
        name="capture_top_output",
        risk="READ_ONLY",
        operation="captureTopOutput", method="POST", route="/api/feedback/capture/top",
        description="Capture a TOP operator's rendered output as an image. Returns base64-encoded JPEG/PNG. Requires TouchDesigner running with WebServer DAT.",
        args=(
            Arg("operator_path", {
                "type": "string",
                "description": "Path to TOP operator (e.g., /project1/moviefilein1)"
            }, required=True, send="always"),
            Arg("resolution", {
                "anyOf": [
                    {"type": "integer", "minimum": 1},
                    {"type": "string", "enum": ["original", "256", "512", "1024"]}
                ],
                "default": "original",
                "description": "Output size: a whole number up to 4096 (longest side in pixels, aspect kept, never enlarged beyond the TOP's own size) or \"original\". The strings \"256\"/\"512\"/\"1024\" still work. The answer states the delivered and the original size."
            }, send="always", default="original", to_wire=_top_resolution),
            Arg("format", {
                "type": "string",
                "enum": ["jpeg", "png"],
                "default": "jpeg",
                "description": "Image format"
            }, send="always", default="jpeg"),
            Arg("quality", {
                "type": "number",
                "minimum": 0.1,
                "maximum": 1.0,
                "default": 0.85,
                "description": "JPEG quality (ignored for PNG)"
            }, send="always", default=0.85),
        ),
        answer=_answer_capture_top_output,
        read_timeout=60.0,
        failed="Capture failed",
    ),
    LiveTool(
        name="get_top_info",
        risk="READ_ONLY",
        operation="getTopInfo", method="GET", route="/api/feedback/top/info",
        description="Get metadata about a TOP operator (resolution, aspect, pixel format, GPU memory, cook time) without capturing. On a POP: point, primitive and vertex counts, bounds, every attribute with its type and components, and a capped sample of values, read from the POP itself (fresh right after a change, unlike a POP to CHOP). The cook time says how many frames ago the operator last cooked; an operator nothing views or uses stops cooking and keeps an old cook time.",
        args=(
            Arg("operator_path", {
                "type": "string",
                "description": "Path to a TOP or POP operator"
            }, required=True, send="always"),
            Arg("sample_count", {
                "type": "integer", "minimum": 0, "maximum": 20, "default": 5,
                "description": "POP only: values per attribute (at most 20)"
            }),
            Arg("sample_start", {
                "type": "integer", "minimum": 0, "default": 0,
                "description": "POP only: first point (vertex, primitive) sampled"
            }),
        ),
        answer=_answer_get_top_info,
        failed="Failed to get TOP info",
        refused=_top_info_refused,
    ),
    LiveTool(
        name="get_cook_performance",
        risk="READ_ONLY",
        operation="getCookPerformance", method="GET", route="/api/feedback/cook/performance",
        description="What a component costs to run: the operators under path ranked by their own "
            "cook time (CPU + GPU, or sort by one), each with CPU and GPU ms, its share of "
            "the frame and how many frames ago it last cooked (an operator that stopped "
            "cooking keeps old numbers). Capped and paged (limit, offset) with the totals "
            "and the count left out; the components directly under path are listed with "
            "what cooked inside each, to read a large project one branch at a time. Read-only: "
            "nothing cooks.",
        args=(
            Arg("path", {"type": "string", "default": "/",
                     "description": "Branch to read (a component); \"/\" = the whole "
                                    "project without TouchDesigner's /ui and /sys"},
                send="or", default="/"),
            Arg("limit", {"type": "integer", "minimum": 1, "maximum": 100, "default": 20}),
            Arg("offset", {"type": "integer", "minimum": 0, "default": 0}),
            Arg("sort", {"type": "string", "enum": ["total", "cpu", "gpu"], "default": "total"}),
            Arg("family", {"type": "string",
                       "enum": ["TOP", "CHOP", "SOP", "DAT", "MAT", "COMP", "POP"]}),
        ),
        answer=_answer_get_cook_performance,
        failed="Cook performance not read",
        refused=_cook_performance_refused,
        data_optional=True,
    ),
    LiveTool(
        name="get_cook_errors",
        risk="READ_ONLY",
        operation="getCookErrors", method="GET", route="/api/feedback/errors/cook",
        description="Get the current cook errors of the project (TouchDesigner's own /ui and /sys are left out and counted unless include_interface=true). Errors indicate operators that failed to cook. A failed Python callback (Script CHOP/DAT onCook, Execute DAT) is listed with its traceback, the DAT that holds it and the operator it is docked to; TouchDesigner shows it nowhere else.",
        args=(
            Arg("source_filter", {
                "type": "string",
                "description": "Filter errors by source operator path"
            }, send="truthy"),
            Arg("severity_filter", {
                "type": "string",
                "enum": ["info", "warning", "error", "fatal"],
                "description": "Filter by severity level"
            }, send="truthy"),
            Arg("limit", {
                "type": "integer",
                "default": 100,
                "description": "Maximum number of errors to return"
            }, send="truthy"),
            Arg("include_interface", {
                "type": "boolean",
                "default": False,
                "description": "Also list errors in TouchDesigner's own interface (/ui, /sys); by default they are left out and counted"
            }, send="always", default=None, to_wire=_interface_flag),
        ),
        answer=_answer_get_cook_errors,
        failed="Failed to get errors",
    ),
    LiveTool(
        name="get_error_summary",
        risk="READ_ONLY",
        operation="getErrorSummary", method="GET", route="/api/feedback/errors/summary",
        description="Count the project's errors by severity (info, warning, error, fatal), failed Python callbacks included. TouchDesigner's own /ui and /sys are left out and counted unless include_interface=true.",
        args=(
            Arg("include_interface", {
                "type": "boolean",
                "default": False,
                "description": "Also count errors in TouchDesigner's own interface (/ui, /sys); by default they are left out and counted"
            }, send="always", default=None, to_wire=_interface_flag),
        ),
        answer=_answer_get_error_summary,
        failed="Failed to get summary",
    ),
    LiveTool(
        name="capture_network_layout",
        risk="READ_ONLY",
        operation="captureNetworkLayout", method="GET", route="/api/feedback/capture/network",
        description="Get network layout data showing operators and connections within a COMP. Returns node positions and connection graph: each wire with its output and input index; wires into or out of the COMP are flagged, not left out. Lists nodes that sit on top of each other, docked DATs included.",
        args=(
            Arg("comp_path", {
                "type": "string",
                "description": "Path to COMP (e.g., /project1)"
            }, required=True, send="always"),
            Arg("depth", {
                "type": "integer",
                "default": 1,
                "minimum": 1,
                "maximum": MAX_LAYOUT_DEPTH,
                "description": f"How many levels of children to read, up to {MAX_LAYOUT_DEPTH}"
            }, send="always", default=1, to_wire=_layout_depth),
        ),
        answer=_answer_capture_network_layout,
        failed="Failed to get layout",
    ),
    LiveTool(
        name="get_python_exceptions",
        risk="READ_ONLY",
        operation="getPythonExceptions", method="GET", route="/api/feedback/errors/python",
        description="Get Python exceptions in the project: failed callbacks first (traceback, the DAT that holds it, the operator it is docked to), then Python errors from Error DATs and errors(). TouchDesigner's own /ui and /sys are left out and counted unless include_interface=true.",
        args=(
            Arg("limit", {
                "type": "integer",
                "default": 50,
                "description": "Maximum number of exceptions to return"
            }, send="always", default=50),
            Arg("include_interface", {
                "type": "boolean",
                "default": False,
                "description": "Also list exceptions in TouchDesigner's own interface (/ui, /sys); by default they are left out and counted"
            }, send="always", default=None, to_wire=_interface_flag),
        ),
        answer=_answer_get_python_exceptions,
        failed="Failed to get exceptions",
    ),
    LiveTool(
        name="capture_op_viewer",
        risk="READ_ONLY",
        operation="captureOpViewer", method="POST", route="/api/feedback/capture/op",
        description="Universal operator viewer - captures any operator type (TOP, CHOP, SOP, DAT, MAT, COMP, POP). Returns a rendered image for visual ops (POP/SOP images carry a point/prim-count + bounds sidecar), text for DATs (the first 100 rows, 50 columns and 5,000 characters; the answer says what was left out), channel data for CHOPs. POP/SOP/MAT/COMP captures take ~0.1s (two-phase render).",
        args=(
            Arg("operator_path", {
                "type": "string",
                "description": "Path to ANY operator"
            }, required=True, send="always"),
            Arg("resolution", {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_CAPTURE_SIZE,
                "description": (
                    f"Longest side in pixels, up to {MAX_CAPTURE_SIZE}. A TOP comes back at its own size "
                    "unless a smaller size is asked for (aspect kept, never "
                    "enlarged; the answer names the original size). Other "
                    "operators render a square viewer of this size, 512 when "
                    "omitted."
                )
            }),
            Arg("format", {
                "type": "string",
                "enum": ["jpeg", "png"],
                "default": "jpeg"
            }, send="always", default="jpeg"),
            Arg("quality", {
                "type": "number",
                "minimum": 0.1,
                "maximum": 1.0,
                "default": 0.85
            }, send="always", default=0.85),
        ),
        exchange=_exchange_capture_op_viewer,
        # What the exchange puts into its requests beside the arguments: the phase of
        # each, and in the second the handle and the size the first reply gave.
        also_sends=("phase", "handle", "primed_bytes"),
        read_timeout=60.0,
        failed="Capture failed",
    ),
    LiveTool(
        name="get_glsl_status",
        risk="READ_ONLY",
        operation="getGlslStatus", method="GET", route="/api/feedback/glsl/status",
        description="Whether a GLSL op (glslTOP, glslmultiTOP, glslPOP, glslMAT) compiled. A "
            "failed compile can leave the op's errors() empty, so get_td_node_errors "
            "is not enough after a shader edit. The op is cooked first, so an edit "
            "just made is compiled. The compile log is read from the op's Info DAT "
            "(a docked one or <name>_info; with none, a temporary one is made and "
            "removed) and the op's warnings are checked. The answer gives the "
            "verdict, the compiler's ERROR lines, the op's errors and warnings and, "
            "when it is not OK, the DAT holding each shader stage and the file that "
            "DAT syncs to. Pass file_path after editing a shader file on disk: every "
            "GLSL op fed by a DAT synced to it is checked. It does not read uniform "
            "values.",
        args=(
            Arg("node_path", {
                "type": "string",
                "description": "Path to the GLSL operator to check (e.g. /project1/glsl1)"
            }, send="truthy"),
            Arg("file_path", {
                "type": "string",
                "description": "Alternative: a shader file on disk — checks every GLSL op fed by a DAT synced to it"
            }, send="truthy"),
        ),
        answer=_answer_get_glsl_status,
        failed="Failed to get GLSL status",
        refuse=_glsl_status_refuse,
    ),
    # Nodes, scripts, classes and the session (15)
    LiveTool(
        name="get_td_info",
        risk="READ_ONLY",
        operation="get_td_info", method="GET", route="/api/td/server/td",
        description="The live server's identity and health call (there is no get_server_info here; that one is on the offline td-builder server): TouchDesigner version, MCP API version, which project file is open (also when a second TouchDesigner listens on the same port), its save number, whether it has unsaved changes, and the timeline (frame, rate, playing or paused) with the cook rate. After a timeout, call it once: it says why TouchDesigner does not answer.",
        answer=_answer_get_td_info,
        read_timeout=5.0,
    ),
    LiveTool(
        name="get_td_nodes",
        risk="READ_ONLY",
        operation="get_nodes", method="GET", route="/api/nodes",
        description="List nodes under a parent path in TouchDesigner, each with its wired inputs (in: 0←ramp1, 1←noise1(out 1); a source in another COMP by its path). Direct children; with pattern, the whole tree below. op_type and family keep one type or family.",
        args=(
            Arg("parent_path", {
                "type": "string",
                "description": "Parent path to list nodes from (e.g., /project1)"
            }, required=True, wire="parentPath", send="always"),
            Arg("pattern", {
                "type": "string",
                "description": "Optional filter pattern"
            }, send="truthy"),
            # Ticket 48 (MCP API 1.12.0): op_type and family are sent only when asked,
            # so an older component gets the request it knows.
            Arg("op_type", {
                "type": "string",
                "description": "Keep one operator type, TouchDesigner's name (glslTOP, noiseCHOP)"
            }, wire="opType", send="truthy"),
            Arg("family", {
                "type": "string",
                "enum": ["TOP", "CHOP", "SOP", "DAT", "MAT", "COMP", "POP"],
                "description": "Keep one family"
            }, send="truthy"),
            Arg("include_properties", {
                "type": "boolean",
                "default": False
            }, wire="includeProperties", send="truthy"),
            Arg("limit", {
                "type": "integer",
                "minimum": 1,
                "description": "Maximum number of nodes to return (default 200 server-side; response is count-flagged when truncated)"
            }, send="truthy"),
        ),
        answer=_answer_get_td_nodes,
        wire_order=("parentPath", "pattern", "includeProperties", "limit"),
    ),
    LiveTool(
        name="get_td_node_parameters",
        risk="READ_ONLY",
        operation="get_node_detail", method="GET", route="/api/nodes/detail",
        description="Get the parameters of a node: each value, and in _expressions what drives "
            "a parameter not set by hand (an expression's expr, a bind's bindExpr, an "
            "export's exportOP and exportSource channel or cell). pattern keeps matching "
            "names (TouchDesigner wildcards, case-sensitive, several separated by spaces "
            "or commas); limit and offset page the list. An answer over the answer limit "
            "is cut between whole parameters and says the offset of the next ones.",
        args=(
            Arg("node_path", {
                "type": "string",
                "description": "Full path to node"
            }, required=True, wire="nodePath", send="always"),
            Arg("pattern", {
                "type": "string",
                "description": "Optional: parameter names to keep, e.g. \"t* rot*\" or \"amp,period\""
            }, send="truthy"),
            Arg("limit", {
                "type": "integer",
                "minimum": 1,
                "description": "Optional: most parameters to return"
            }, send="always", default=None, to_wire=_parameters_limit),
            Arg("offset", {
                "type": "integer",
                "minimum": 0,
                "description": "Optional: first parameter to return, counted from 0 (the nextOffset of a cut answer)"
            }, send="always", default=None, to_wire=_parameters_offset),
        ),
        answer=_answer_get_td_node_parameters,
    ),
    LiveTool(
        name="create_td_node",
        risk="DESTRUCTIVE",
        operation="create_node", method="POST", route="/api/nodes",
        description="Create a new operator under a parent path in running TouchDesigner. "
            "GLSL-family ops (glslTOP/glslPOP/glslMAT) ship with docked sidecars "
            "TD creates automatically — the reply names the shader DAT(s) to "
            "write code into, the <name>_info DAT where compile errors land, and "
            "the pre-wired shader-source pars; use those, do not create your own. "
            "Pass nodeX/nodeY to place the node at creation (docked helpers move with "
            "it); the reply states the position the node really has. Pass parameters "
            "to set starting values in the same call; they are read back like "
            "update_td_node_parameters, with the same check of menu values, and a name "
            "the node lacks is listed as not set (the node stays). A node_name that "
            "already exists in the parent (any type) is refused: nothing is created and "
            "the reply names the node there, its type and path; use it or choose another "
            "name (a retry after a timeout is told the first attempt made it).",
        args=(
            Arg("parent_path", {
                "type": "string",
                "description": "Parent path where node will be created"
            }, required=True, wire="parentPath", send="always"),
            Arg("node_type", {
                "type": "string",
                "description": "Type of node to create (e.g., 'noiseTOP', 'mathCHOP')"
            }, required=True, wire="nodeType", send="always"),
            Arg("node_name", {
                "type": "string",
                "description": "Optional name for the new node"
            }, wire="nodeName", send="always", default=None),
            Arg("nodeX", {
                "type": "integer",
                "description": "Optional network-editor X position, set at creation"
            }, to_wire=_position_to_wire("nodeX")),
            Arg("nodeY", {
                "type": "integer",
                "description": "Optional network-editor Y position, set at creation"
            }, to_wire=_position_to_wire("nodeY")),
            Arg("parameters", {
                "type": "object",
                "description": (
                    "Optional starting parameters, name: value, set in the same call "
                    "and the same undo step (the same values update_td_node_parameters "
                    "takes, menu tokens, expressions and binds included)"
                )
            }, to_wire=_create_parameters),
        ),
        makes={"menuRaw": _makes_menu_raw("parameters"),
               "menuHints": _makes_menu_hints("parameters")},
        error_check=_create_scope,
        aliases={"name": "node_name", "properties": "parameters"},
        hints={"position": "use nodeX and nodeY"},
        answer=_answer_create_td_node,
        refuse=_refuses_wrong_objects("create_td_node", "parameters"),
        read_timeout=60.0,
    ),
    LiveTool(
        name="update_td_node_parameters",
        risk="DESTRUCTIVE",
        operation="update_node", method="PATCH", route="/api/nodes/detail",
        description="Update parameters of an existing node in running TouchDesigner. Note: a watching "
            "Parameter Execute DAT WILL fire onValueChange on these writes — callbacks are a "
            "value diff at the frame boundary, source-blind (rewriting an unchanged value "
            "fires nothing). To fire a pulse par's onPulse, run op('/path').par.<x>.pulse() "
            "via execute_python_script (exec_node_method cannot resolve dotted par paths). "
            "GLSL-affecting writes get a compile-status receipt; if the checked GLSL op "
            "has no Info DAT, a persistent <name>_info is created and docked to it; on a "
            "GLSL POP it also names any outputattrs entry its output does not have. "
            "A value for a menu is checked against the menu's own words in the running "
            "TouchDesigner before it is written: a label, another case or a position is "
            "written as the word (the reply says so); any other value is NOT written and "
            "comes back as not set, with the menu's words. {\"raw\": value} writes a "
            "value unchecked. "
            "To drive a parameter instead of setting it: {\"mode\": \"expression\", \"expr\": "
            "\"...\"} or {\"mode\": \"bind\", \"bindExpr\": \"...\"}; back to a plain value: "
            "{\"mode\": \"constant\", \"val\": ...}. "
            "Refused on the TD Builder webserver component this tool talks through and "
            "anything inside it (nothing is changed; reading them works).",
        args=(
            Arg("node_path", {
                "type": "string",
                "description": "Full path to node"
            }, required=True, wire="nodePath", send="always"),
            Arg("properties", {
                "type": "object",
                "description": "Parameter name-value pairs to update"
            }, required=True, send="always", to_wire=_plain_properties),
        ),
        makes={"menuRaw": _makes_menu_raw("properties"),
               "menuHints": _makes_menu_hints("properties")},
        error_check=_update_scope,
        hints={"parameters": "the argument is `properties` (a JSON object of name: value)"},
        answer=_answer_update_td_node_parameters,
        refuse=_refuses_wrong_objects("update_td_node_parameters", "properties"),
        refused=_update_refused,
    ),
    LiveTool(
        name="delete_td_node",
        risk="DESTRUCTIVE",
        operation="delete_node", method="DELETE", route="/api/nodes",
        description="Delete an operator from running TouchDesigner. Refused for the TD Builder "
            "webserver component this tool talks through, anything inside it, and a "
            "component that contains it: deleting it cuts the live connection.",
        args=(
            Arg("node_path", {
                "type": "string",
                "description": "Full path to node to delete"
            }, required=True, wire="nodePath", send="always"),
        ),
        error_check=_delete_scope,
        answer=_answer_delete_td_node,
        data_optional=True,
    ),
    LiveTool(
        name="wire_td_node",
        risk="DESTRUCTIVE",
        operation="wireNode", method="POST", route="/api/nodes/wire",
        description="Connect or disconnect ONE input of a node in running TouchDesigner, as one "
            "undo step. connect: output_index of source_path into input_index of "
            "node_path (a wire already there is replaced); a component works at either "
            "end. disconnect: removes the wire into input_index. The answer lists the "
            "node's inputs read back. Several wires: one execute_python_script.",
        args=(
            Arg("node_path", {"type": "string",
                          "description": "Path of the node whose input is wired"}, required=True,
                wire="nodePath", send="always"),
            Arg("input_index", {"type": "integer", "minimum": 0, "default": 0},
                wire="inputIndex", send="always", default=0),
            Arg("source_path", {"type": "string",
                            "description": "connect: path of the source, or the name "
                                           "of a node beside node_path"},
                wire="sourcePath", send="always", default=None, to_wire=_only_to_connect),
            Arg("output_index", {"type": "integer", "minimum": 0, "default": 0},
                wire="outputIndex", send="always", default=0, to_wire=_only_to_connect),
            Arg("action", {"type": "string", "enum": ["connect", "disconnect"],
                       "default": "connect"},
                send="always", default=None, to_wire=lambda value, arguments: _wire_action(arguments)),
        ),
        error_check=_wire_scope,
        answer=_answer_wire_td_node,
        failed="Not wired",
        refuse=_wire_refuse,
        refused=_wire_refused,
        data_optional=True,
    ),
    LiveTool(
        name="execute_python_script",
        risk="DESTRUCTIVE",
        operation="exec_python_script", method="POST", route="/api/td/server/exec",
        description="Execute arbitrary Python script in TouchDesigner. Returns result, stdout, and stderr.\n"
            "An answer over 24 KB (TD_ANSWER_MAX_BYTES) is cut in the middle: print counts or "
            "samples, or write long output to a file and read the part you need.\n"
            "\n"
            "IF THE CALL TIMES OUT OR IS CUT OFF: TouchDesigner still finishes the script, "
            "and its result is kept. Do not run it again: call "
            "get_mutation_status(script_id=\"last\") (or the id the timeout message names) "
            "to collect the result and printed output.\n"
            "\n"
            "WHERE MEMORY MISLEADS:\n"
            "- findChildren(depth=2) finds exactly the second level. Down to it: maxDepth=2. "
            "All levels: neither.\n"
            "- Par.page is None for some built-in parameters.\n"
            "- inputConnectors[0].connect(): of a component give its outputConnectors[0].\n"
            "- op.inputs holds operators. inputConnectors[i].connections holds connectors; "
            "the operator is their owner.\n"
            "- On a POP numPoints() and points('P') are calls.\n"
            "- op('x').par['Name'] is None when there is no such parameter; .par.Name raises.\n"
            "- An operator's name in a parameter is looked up in the network the operator stands "
            "in; ../ goes one network up from there, ./ is the operator itself: mat1 for the mat1 "
            "beside it, not ../mat1.\n"
            "- me and parent raise: use op('/path').\n"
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
            "next frame — verify with a separate call.",
        args=(
            Arg("script", {
                "type": "string",
                "description": "Python script to execute. Prefer bulk DAT-read methods (rows(), text) over cell-by-cell iteration for tables ≥ 500 rows."
            }, required=True, send="always"),
            Arg("check_path", {
                "type": "string",
                "description": "The component the script changes, e.g. /project1/comp. The error check after the script reads only there. Without it the whole project is checked (TouchDesigner's own /ui and /sys left out)."
            }, wire=None),
            Arg("unsaved_work_is_lost", {
                "type": "boolean",
                "description": "Only for repeating a held-back script with project.quit(). With component 1.26.0 or newer, one with project.quit() or project.load(path) does not run over unsaved work, and the answer lists that work; right after save_td_project(mode=\"increment\") it runs at once. To an older component such a script is not sent without this, since it would close at once and list nothing. true says you know unsaved work will be lost, for this call only. It does not cover project.load: save first."
            }, send="truthy"),
        ),
        error_check=_script_scope,
        answer=_answer_execute_python_script,
        read_timeout=120.0,
        ask_first=_script_ask_first,
        refused=_script_refused,
        script=True, keeps_result=True,
    ),
    LiveTool(
        name="exec_node_method",
        risk="DESTRUCTIVE",
        operation="exec_node_method", method="POST", route="/api/td/nodes/exec",
        description="Call a method on a node in TouchDesigner.",
        args=(
            Arg("node_path", {
                "type": "string",
                "description": "Full path to node"
            }, required=True, wire="nodePath", send="always"),
            Arg("method", {
                "type": "string",
                "description": "Method name to call"
            }, required=True, send="always"),
            Arg("args", {
                "type": "array",
                "description": "Positional arguments"
            }, send="always", default=[]),
            Arg("kwargs", {
                "type": "object",
                "description": "Keyword arguments"
            }, send="always", default={}),
        ),
        error_check=_method_scope,
        answer=_answer_exec_node_method,
        refused=_method_refused,
        script=True,
    ),
    LiveTool(
        name="get_td_node_errors",
        risk="READ_ONLY",
        operation="get_node_errors", method="GET", route="/api/nodes/errors",
        description="Check node and descendant errors and warnings. A failed Python callback is included (isCallbackError, with the traceback and dockedTo); asked for a Script CHOP or DAT, its docked callbacks DAT is read too.",
        args=(
            Arg("node_path", {
                "type": "string",
                "description": "Path to node to check"
            }, required=True, wire="nodePath", send="always"),
            Arg("recurse", {
                "type": "boolean",
                "default": True,
                "description": "Include descendant errors"
            }),
        ),
        answer=_answer_get_td_node_errors,
    ),
    LiveTool(
        name="get_td_classes",
        risk="READ_ONLY",
        operation="get_td_python_classes", method="GET", route="/api/td/classes",
        description="List TouchDesigner Python classes from the `td` module. "
            "Use `mode='summary'` to get just category counts (~150 tokens) or "
            "`mode='names'` for a sorted name list (~1-2k tokens) instead of the "
            "default full dump (~50k tokens).",
        args=(
            Arg("mode", {
                "type": "string",
                "enum": ["full", "summary", "names"],
                "description": "Response detail level. Default 'full' returns every class with its docstring. 'summary' returns category counts. 'names' returns a sorted name list with no descriptions.",
                "default": "full"
            }, send="always", default=None, to_wire=_classes_mode),
        ),
        answer=_answer_get_td_classes,
    ),
    LiveTool(
        name="get_td_class_details",
        risk="READ_ONLY",
        operation="get_td_python_class_details", method="GET", route="/api/td/classes/{className}",
        description="Get details of a specific TouchDesigner Python class. Default "
            "`mode='own'`: the members the class defines itself plus the chain of "
            "classes it inherits from (e.g. containerCOMP -> PanelCOMP -> COMP -> OP). "
            "`mode='chain'` lists every member by name under the class that defines "
            "it; `mode='full'` returns every member with its description (about 80 KB "
            "for containerCOMP, cut at the answer limit). Ask for a base class by name "
            "(e.g. 'OP') to read its members once.",
        args=(
            Arg("class_name", {
                "type": "string",
                "description": "Name of the class (e.g., 'OP', 'CHOP', 'TOP')"
            }, required=True, wire="className", send="always", in_path=True),
            Arg("mode", {
                "type": "string",
                "enum": ["own", "chain", "full"],
                "default": "own",
                "description": "own: the class's own members and its inheritance chain. chain: every member, names only, grouped by defining class. full: every member with its description."
            }, send="always", default=None, to_wire=_class_details_mode),
        ),
        answer=_answer_get_td_class_details,
    ),
    LiveTool(
        name="get_td_module_help",
        risk="READ_ONLY",
        operation="get_module_help", method="GET", route="/api/td/modules/help",
        description="Get Python help() for a module or class. "
            "Default `mode='summary'` returns ~1-3 KB overview (type + first "
            "docstring line + first 20 public attributes). Pass `mode='full'` "
            "for the pydoc text, cut at the answer limit; narrow the target "
            "(e.g. 'td.OP' rather than bare 'td' which measures ~35 MB).",
        args=(
            Arg("target", {
                "type": "string",
                "description": "Module or class to get help for (e.g., 'td', 'td.OP', 'td.tdu')"
            }, required=True, wire="moduleName", send="always"),
            Arg("mode", {
                "type": "string",
                "enum": ["summary", "full"],
                "default": "summary",
                "description": "Response detail. 'summary' (default) gives a short overview; 'full' returns the pydoc text, cut at the answer limit. For bare 'td', use summary (full would be ~35 MB)."
            }, send="always", default=None, to_wire=_help_mode),
        ),
        answer=_answer_get_td_module_help,
    ),
    LiveTool(
        name="save_td_project",
        risk="WRITE_CHECKPOINT",
        operation="saveProject", method="POST", route="/api/td/server/save",
        description="Save the running project, never through a dialog. Two modes.\n"
            "\n"
            "mode=\"checkpoint\" (default): a pure filesystem copy of the last-saved .toe "
            "to the project's Backup/ folder (falls back to ~/.td_builder/restore_points/). "
            "Never rebinds the project; safe to call unattended before a risky edit batch. "
            "CAPTURES LAST-MANUAL-SAVE STATE ONLY, not unsaved in-memory edits; the "
            "returned `source_mtime` tells you how stale the snapshot is, and the answer how "
            "many edits made with these tools since then are not in it.\n"
            "\n"
            "mode=\"increment\": saves the project WITH unsaved work to the next free "
            "numbered file beside it (<name>.<N>.toe, N above every number on disk), and "
            "the open project MOVES to that file. Refused for an untitled project, a folder "
            "that is missing or cannot be written, a target that exists, or a value in an "
            "operator's storage that cannot be saved (a lock, a thread, an open file): the answer "
            "names operator and key. TouchDesigner's Increment Filename "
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
            "that (source_mtime + seq delta) before recommending it.",
        args=(
            Arg("mode", {
                "type": "string",
                "enum": ["checkpoint", "increment"],
                "default": "checkpoint",
                "description": (
                    "checkpoint: copy the last-saved file (default). increment: save "
                    "unsaved work to the next numbered file; the project moves to it."
                ),
            }, send="always", default=None, to_wire=_save_mode),
        ),
        answer=_answer_save_td_project,
        # The copy (or save) blocks TouchDesigner's main thread, and a large project
        # takes a moment: a generous wait, so a big save does not look like a hang.
        read_timeout=60.0,
    ),
    LiveTool(
        name="get_mutation_status",
        risk="READ_ONLY",
        operation="getMutationStatus", method="GET", route="/api/td/server/mutation_status",
        description="Report what has committed since the server started — the post-timeout "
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
            "last script (last_script) and the kept ids.",
        args=(
            Arg("script_id", {
                "type": "string",
                "description": "Collect a kept script result: the id from a script timeout message, an id from kept_script_ids, or \"last\" for the newest script."
            }, send="always", default=None, to_wire=_status_script_id),
        ),
        answer=_answer_get_mutation_status,
        # Collecting a result means the script may still be running: this request
        # waits in line behind it, so it gets the script tool's own wait, not 20 s.
        read_timeout=lambda sent: 120.0 if sent.get("script_id") else 20.0,
    ),
)


# =============================================================================
# WHAT IS MADE FROM THE ROWS
# =============================================================================

_ROWS_BY_NAME: Dict[str, LiveTool] = {row.name: row for row in LIVE_TOOLS}
assert len(_ROWS_BY_NAME) == len(LIVE_TOOLS), "two live tools share a name"

# Said at the end of the description of every tool that has an error check.
_ERROR_CHECK_SENTENCE = (
    "\n\nAfter the edit the tool checks for new errors and warnings: in the edited "
    "component, or in the whole project for a rename or delete. It says what is new, "
    "what is still there from before the edit and what is gone, or that nothing is new; "
    "also when the timeline is paused or stands still. "
    "A node that nothing uses shows its errors only once it cooks."
)

# The tool list a session sees.
TD_LIVE_TOOLS: List[Tool] = [
    Tool(annotations=_ANNOTATIONS[row.risk], name=row.name,
         description=row.description + (_ERROR_CHECK_SENTENCE if row.error_check else ""),
         inputSchema=bridge_contract.input_schema(row))
    for row in LIVE_TOOLS
]
_TOOLS_BY_NAME = {t.name: t for t in TD_LIVE_TOOLS}



async def _run_tool(row: LiveTool, arguments: dict):
    """One tool's exchange with TouchDesigner, from its row: refuse what cannot be
    sent, send the one request, and give a reply that says success to the row's
    answer function. Every failure is explained by the same three helpers."""
    read_timeout = row.read_timeout if not callable(row.read_timeout) else 20.0
    script_id = None
    try:
        said = row.refuse(arguments) if row.refuse is not None else None
        if not said and row.ask_first is not None:
            said = await row.ask_first(arguments)
        if said:
            return _fail(said)
        request = bridge_contract.build_request(row, arguments)
        if isinstance(request, bridge_contract.Refusal):
            return _fail(str(request))
        route, sent = request
        if row.keeps_result:
            # The webserver keeps the script's result under this id, so a timeout
            # can name the id to collect it with instead of running it again.
            script_id = secrets.token_hex(4)
            sent["script_id"] = script_id
        read_timeout = bridge_contract.read_timeout(row, sent)
        async with TDClient(read_timeout=read_timeout) as client:
            send = getattr(client, row.method.lower())
            if bridge_contract.sends_body(row):
                response = await send(route, json=sent)
            else:
                response = await send(route, params=sent or None)
            if response.status_code != 200:
                return _fail(_status_message(response))
            data = response.json()
            if data.get("success") and (row.data_optional or data.get("data")):
                return row.answer(data, arguments, sent)
            said = row.refused(data, arguments) if row.refused is not None else None
            return _fail(said or f"{row.failed}: {_why(data)}")
    except Exception as e:
        return _fail(await _failure_message(e, read_timeout=read_timeout, script=row.script,
                                            script_id=script_id, edit=_edit_word(row)))


def _handler(row: LiveTool):
    """The function that runs a tool: its hand-written exchange, or the runner. Either
    one is handed the tool's row."""
    run = row.exchange if row.exchange is not None else _run_tool

    async def handler(arguments: dict):
        return await run(row, arguments)

    handler.__name__ = handler.__qualname__ = row.name
    handler.__doc__ = (row.exchange or row.answer).__doc__
    return handler


TD_LIVE_HANDLERS = {row.name: _handler(row) for row in LIVE_TOOLS}
# Each one also under its tool's name on this module: ``td_live_client.get_td_info({})``.
globals().update(TD_LIVE_HANDLERS)


# =============================================================================
# ARGUMENT NAMES (one check for every live tool, before anything is sent)
# =============================================================================

# Other spellings taken for an argument, per tool: {tool: {other: real}}. Only where
# a wrong spelling is really likely: the offline network design names a node "name".
ARGUMENT_ALIASES = {row.name: dict(row.aliases) for row in LIVE_TOOLS if row.aliases}

# What to say for a wrong name that no near spelling explains.
_ARGUMENT_HINTS = {row.name: dict(row.hints) for row in LIVE_TOOLS if row.hints}


# =============================================================================
# THE ERROR CHECK AFTER AN EDIT
# =============================================================================
# After an edit that reached TouchDesigner, the client reads the errors and warnings
# of the edited component and says which were not there just before the edit, which
# are still there and which are gone, or that nothing is new (ticket 222: silence said
# the same for a shader that is clean, still broken and repaired). Beside it: the
# timeline when it is paused or stands still, and, after a script that failed on None,
# the paths in it that do not exist.
# Two reads (one before, one after); results land a frame later,
# so the read after is its own request. When the read before gets no answer in time the
# edit is not sent (ticket 194): TouchDesigner would run it later, with nobody waiting
# for the answer. Any other fault of that read lets the edit go ahead, and the answer
# says that nothing was checked. Renames and deletes read the whole project,
# leaving out TouchDesigner's own /ui and /sys (about 32,000 operators of its own
# interface: reading them costs a frame each time). Measured on TouchDesigner
# 2025.33550: under 0.2 ms inside TouchDesigner for a 400-node component.

ERROR_CHECK_TOOLS = tuple(row.name for row in LIVE_TOOLS if row.error_check)
ERROR_CHECK_ENV = "TD_LIVE_ERROR_CHECK"     # "0" / "off" / "false" / "no" switches it off
ERROR_CHECK_TIMEOUT = 5.0                   # seconds for each read of the check
ERROR_CHECK_SHOWN = 10                      # new problems listed; the rest are counted
_ADDED_CHARS = 400                          # all that is said beside the new problems
_NAMED = 3                                  # old problems and missing paths named; the rest counted
_LOOKED_UP = 10                             # paths, or the components around them, asked for
_LISTED = 1_000                             # operators one component names when it is asked
_PAIRED = 20_000                            # pairs of an old and a new problem compared, at most
_TIMELINE_WAITS = (0.1, 0.23)               # seconds before the third and the fourth look
_ERROR_CHECK_MESSAGE_CHARS = 300
_INTERFACE_COMPS = ("ui", "sys")

_NOT_COVERED_NOTE = (
    "Not covered by this check: an expression elsewhere that still uses the old name "
    "shows as an error only once its node cooks. Search for the old name to be sure."
)


_MAY_BE_OLDER = " (not checked before the edit, so it may be older)"
_GLSL_LEFT = "left for the next call"       # the component's reason: its read limit was reached
_GLSL_LEFT_LINE = (
    "Error check: these GLSL COMPs were not checked after this edit, since compiling the shaders "
    "before them took the time one read has: {}. Each may be broken: call get_glsl_status on it, "
    "or get_td_node_errors again, which goes further."
)


class _CheckFailed(Exception):
    """The check could not read the errors; the text says why, in a few words."""


def _error_check_on() -> bool:
    return os.environ.get(ERROR_CHECK_ENV, "").strip().lower() not in ("0", "off", "false", "no")


def _error_check_plan(tool_name: str, args: dict):
    """``(scope, renames_or_deletes)`` for an edit tool; None for any other tool."""
    row = _ROWS_BY_NAME.get(tool_name)
    return row.error_check(args) if row is not None and row.error_check else None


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


def _text_of(entry: dict) -> str:
    return " ".join(str(entry.get("message") or "").split())


def _problem_key(entry: dict, severity: str):
    return (severity, str(entry.get("nodePath") or ""), _text_of(entry))


class _Scan(NamedTuple):
    """What one read of the errors in a scope found."""
    found: dict                         # {key: entry}: every error and warning
    missing: list                       # the paths that do not exist
    unread: dict                        # {path: why}: GLSL COMPs whose shader was not checked
    read: list                          # the paths asked, each with all that is below it
    listed: Optional[tuple] = None      # (named, there are): the top-level list was cut
    timeline: Optional[dict] = None     # as get_td_info has it; None where it is not sent


async def _read_timeline(client: TDClient) -> Optional[dict]:
    """The root timeline, or None: an older component does not send it, and a check that
    cannot read it goes on without."""
    try:
        info = (await client.get("/api/td/server/td")).json()["data"]
        return info["timeline"] if bridge_contract.has("timeline", info) else None
    except Exception:  # noqa: BLE001 - see above
        return None


async def _scan_errors(scope: str) -> _Scan:
    """Every error and warning in scope. Raises _CheckFailed (or a transport error) when
    it could not read them."""
    listed = None
    async with TDClient(read_timeout=ERROR_CHECK_TIMEOUT) as client:
        if scope == _PROJECT_SCOPE:
            listing = await client.get("/api/nodes", params={"parentPath": "/"})
            if listing.status_code != 200:
                raise _CheckFailed(f"the webserver answered HTTP {listing.status_code}")
            body = listing.json()
            if not body.get("success"):
                raise _CheckFailed("the webserver could not list the project")
            top = body.get("data") or {}
            nodes = top.get("nodes") or []
            if top.get("truncated"):            # the component names 200 at most
                listed = (len(nodes), top["totalCount"])
            paths = [n.get("path") for n in nodes
                     if n.get("path") and n.get("name") not in _INTERFACE_COMPS]
        else:
            paths = [scope]
        *answers, timeline = await asyncio.gather(*(
            client.get("/api/nodes/errors", params={"nodePath": where}) for where in paths
        ), _read_timeline(client))
    found, missing, unread = {}, [], {}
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
        unread.update((str(entry.get("path")), entry.get("why"))
                      for entry in data.get("glslNotChecked") or [] if isinstance(entry, dict))
        for severity, entries in (("error", data.get("errors")), ("warning", data.get("warnings"))):
            for entry in entries or []:
                if isinstance(entry, dict):
                    found[_problem_key(entry, severity)] = dict(entry, severity=severity)
    return _Scan(found, missing, unread, paths, listed, timeline)


def _not_looked_at(entry: dict, scan: _Scan) -> bool:
    """Whether that read did not look where this problem is."""
    path = str(entry.get("nodePath"))
    if entry.get("isGlslCompileFailure") and path in scan.unread:
        return True
    return scan.listed is not None and "/" + path.lstrip("/").split("/")[0] not in scan.read


def _of_a_callback(entry: dict) -> bool:
    """Whether a DAT's callback failed. The component sends an extension that was not built
    the same way, but on its COMP; that one is built again when its DAT is written."""
    return bool(entry.get("isCallbackError")) and not str(entry.get("opType")).endswith("COMP")


_A_PATH = re.compile(r"(?<![\w.])/\w[\w/]*")
_STEPS = re.compile(r"\.\.|/")            # what is left of a relative path without its names


def _begins(word: str):
    """The names a word can begin with, itself first. A docked DAT is called after its
    operator: glsl1_pixel goes with glsl1."""
    while word:
        yield word
        word = word.rpartition("_")[0]


class _Told:
    """A problem that is compared with many others: a name is taken out of its text once,
    not again for each of them."""

    def __init__(self, entry: dict):
        self.entry, self.text = entry, _text_of(entry)
        self.path = str(entry.get("nodePath")).split("/")
        self.around = self.path[:-1]
        self.names = {name for word in re.findall(r"\w+", self.text) for name in _begins(word)}
        self.bare: Dict[tuple, str] = {}

    def without(self, names: frozenset, elsewhere: bool) -> str:
        """The text once ``names`` are taken out of it, in a path or alone. ``elsewhere``: the
        other problem is in another component, from where a relative path has other steps."""
        key = names, elsewhere = names & self.names, elsewhere
        if key not in self.bare:
            text = re.sub(r"/?(\w+)", lambda word: next(
                (word[1][len(name):] for name in _begins(word[1]) if name in names), word[0]), self.text)
            self.bare[key] = _STEPS.sub("", text) if elsewhere else text
        return self.bare[key]


def _names_changed(was: list, now: list) -> Tuple[frozenset, int]:
    """The names in which two paths differ, and how many had to change to get from one to
    the other: /a/b/c and /a/x/c give ``({"b", "x"}, 1)``."""
    start, end, both = 0, 0, min(len(was), len(now))
    while start < both and was[start] == now[start]:
        start += 1
    while end < both - start and was[-1 - end] == now[-1 - end]:
        end += 1
    return (frozenset(was[start:len(was) - end] + now[start:len(now) - end]),
            max(len(was), len(now)) - start - end)


def _moved_along(old: list, new: list) -> Tuple[set, set, set]:
    """The ``id`` of each problem of ``old`` that one of ``new`` may be at another place: a
    renamed operator takes its problems along (ticket 289). They are the same when their
    texts are, but for the names in which the two operators' paths differ: a shader's text
    names the DATs beside it and a traceback its file, by the new path or still by the old
    one. Between two components the steps of a relative path may differ as well.
    A new one stands for the nearest old one, and for the first in ``old`` of those that are
    as near. The second set has the others: nobody can tell which one moved.
    The third has those that were not compared: _PAIRED pairs are, the rarest texts first."""
    alike: Dict[tuple, tuple] = {}
    names = {name.partition("_")[0] for entry in (*old, *new)
             for name in str(entry.get("nodePath")).split("/")}
    for n, entries in enumerate((old, new)):
        for one in map(_Told, entries):     # without any path or name; only these can be the same
            words = re.sub(r"\w+", lambda word: "" if word[0].partition("_")[0] in names else word[0],
                           _A_PATH.sub("", one.text))
            alike.setdefault((one.entry["severity"], _STEPS.sub("", words)), ([], []))[n].append(one)
    as_near, moved, uncompared, pairs = [], set(), set(), 0
    for were, are in sorted(alike.values(), key=lambda both: len(both[0]) * len(both[1])):
        pairs += len(were) * len(are)
        if pairs > _PAIRED:
            uncompared.update(id(one.entry) for one in were)
            continue
        for now in are:
            near: Dict[int, list] = {}
            for one in were:
                names, distance = _names_changed(one.path, now.path)
                near.setdefault(distance, []).append((one, (names, one.around != now.around)))
            for distance in sorted(near):
                same = [id(one.entry) for one, what in near[distance]
                        if one.without(*what) == now.without(*what)]
                if same:
                    as_near.append(same)
                    break
    for same in sorted(as_near, key=len):
        moved.update([one for one in same if one not in moved][:1])
    return moved, set().union(*as_near) - moved, uncompared


def _cut(text: str, room: int) -> str:
    return text if len(text) <= room else text[:max(room - 3, 0)] + "..."


def _cut_path(path: str, room: int) -> str:
    """The end of a path: that is where its name is."""
    if len(path) <= room:
        return path
    end = path[-max(room - 3, 1):]
    return "..." + (end[end.index("/"):] if "/" in end[:-1] else end)


def _message(entry: dict) -> str:
    message = " | ".join(line.strip() for line in str(entry.get("message") or "").splitlines()
                         if line.strip())
    path = str(entry.get("nodePath") or "")
    if path and message.startswith(path + ":"):      # TouchDesigner repeats the path
        message = message[len(path) + 1:].strip()
    return _cut(message, _ERROR_CHECK_MESSAGE_CHARS)


def _problem_line(entry: dict) -> str:
    return f"- {entry['severity']} in {entry.get('nodePath')}: {_message(entry)}"


def _worst_first(entry: dict):
    return entry["severity"] != "error", str(entry.get("nodePath")), str(entry.get("message"))


_LIST_CUT_LINE = (
    "Error check: TouchDesigner listed {0} of the {1} operators at the top level of the project, "
    "so {2} were not checked. get_td_nodes(parent_path=\"/\", limit={1}) names them all, and "
    "get_td_node_errors reads one with everything in it."
)


_GLSL_PREAMBLE = re.compile(r"GLSL COMPILE FAILURE: the Info DAT \S+ says: \| ")


def _briefly(entry: dict, room: int) -> str:
    """A problem in at most ``room`` characters: the end of the operator's path first,
    then as much of the message as there is room for."""
    whole = _problem_line(entry)[2:].rstrip(".")
    if len(whole) <= room:
        return whole
    kind, path = f"{entry['severity']} in ", str(entry.get("nodePath"))
    beside = path.rpartition("/")[0] + "/"            # a shader error names its DAT in full
    message = _GLSL_PREAMBLE.sub("", _message(entry))
    message = message.replace(beside, "") if len(beside) > 1 else message
    room -= len(kind)
    shown = _cut_path(path, max(room - 2 - len(message), room // 2))
    left = room - len(shown) - 2
    return kind + (f"{shown}: {_cut(message, left)}" if left >= 10 else _cut_path(path, room))


def _in_a_row(items: list, room: int, write, comma: str, last: str) -> str:
    """``items`` in at most ``room`` characters: three at most, fewer where that leaves
    more of each, and the rest counted. ``write(item, room)`` writes one."""
    def row(shown: int, each: int) -> str:
        texts = [write(item, each) for item in items[:shown]]
        if len(items) > shown:
            texts.append(f"{len(items) - shown} more")
        return comma.join(texts[:-1]) + last + texts[-1] if texts[1:] else texts[0]

    for shown in range(min(len(items), _NAMED), 0, -1):
        if len(row(shown, 10_000)) <= room:
            return row(shown, 10_000)
        each = (room - len(row(shown, 0)) + sum(len(write(i, 0)) for i in items[:shown])) // shown
        if shown == 1 or each >= 90:
            return row(shown, each)


_STILL = "Still there from before (as of the last cook): "
_GONE = "Gone since this edit: "
_CLEARED = "Not known to be repaired until the callback runs again: "
_WENT = "Moved or deleted with its operator: "


def _what_else(head: str, scan_unread: dict, past: dict, left_out: dict, timeline: str,
               nowhere: list) -> Tuple[str, str]:
    """``(the missing paths, the old problems)``: two texts that stay within _ADDED_CHARS
    together with ``head`` and ``timeline``. ``past`` has the old problems for each of the
    four sentences above, ``left_out`` how many nothing is known about, by the reason. Each list
    gets its share of the room; what one does not need goes to the next. The last two
    sentences need room for 50 characters in each list; without it their problems are only
    counted, with those that were left out."""
    room = _ADDED_CHARS - len(head) - len(timeline) - 4
    lists = []                          # [before it, the items, how it is written, after it]
    if nowhere:
        lists.append(["", nowhere, (lambda path, room: f"op('{_cut_path(path, room - 6)}')",
                                    ", ", " and "),
                      " does not exist." if len(nowhere) == 1 else " do not exist."])
    lists += [[words, past[words], (_briefly, "; ", "; and "), "."]
              for words in (_STILL, _GONE) if past.get(words)]
    room -= sum(len(before) + len(after) + 1 for before, _, _, after in lists)
    unread = ""
    if scan_unread:
        whys = list(dict.fromkeys(str(why) for why in scan_unread.values()))
        count = len(scan_unread)
        unread = f"{count} GLSL COMP{'s were' if count > 1 else ' was'} not checked"
        room -= len(unread) + 2
    counted = {what: n for what, n in left_out.items() if n}
    others = [words for words in (_CLEARED, _WENT) if past.get(words)]
    short = "{} old problem{} left out."
    if counted or others:
        room -= len(short) + 6
    for words in others:
        if room - len(words) - 2 >= 50 * (len(lists) + 1):
            lists.append([words, past[words], (_briefly, "; ", "; and "), "."])
            room -= len(words) + 2
        else:
            counted["named"] = counted.get("named", 0) + len(past[words])

    def fits(more: int) -> bool:
        """Whether that many characters more leave each list its 50; then they are taken."""
        nonlocal room
        more = more if room - more >= 50 * len(lists) else 0
        room -= more
        return more > 0

    if counted:
        count = sum(counted.values())
        rest = short.format(count, "s are" if count > 1 else " is")
        first = next(iter(counted.values()))
        whole = ", ".join(f"{n} not {what}" for what, n in counted.items())
        whole = f"Of the old problems, {whole.replace(' not', ' were not' if first > 1 else ' was not', 1)}."
        rest = whole if fits(len(whole) - len(rest)) else rest
    elif others:
        room += len(short) + 6
    if scan_unread:
        why = f" ({_cut(whys[0], 80)}{', and other reasons' if len(whys) > 1 else ''})"
        unread += (why if fits(len(why)) else "") + "."
    if not all(path.startswith("/") for path in nowhere):
        advice = " Write paths from /: a script stands in no network."
        lists[0][3] += advice if fits(len(advice)) else ""
    said = []
    for n, (before, items, how, after) in enumerate(lists):
        text = _in_a_row(items, room // (len(lists) - n), *how)
        room -= len(text)
        said.append(before + text + after)
    missing = said.pop(0) if nowhere else ""
    return missing, " ".join(said + ([rest] if counted else []) + ([unread] if unread else []))


async def _timeline_line(before: Optional[dict], after: Optional[dict]) -> str:
    """One sentence when the timeline is paused or stands still. The frame number runs in a
    loop, and two reads can fall into one frame: it stands still when four looks, the last
    two after a wait, give the same number."""
    def frame_of(timeline):
        frame = (timeline or {}).get("frame")
        return frame if isinstance(frame, (int, float)) else None

    frame, playing = frame_of(after), (after or {}).get("playing")
    if playing is False:
        at = f" at frame {frame:.10g}" if frame is not None else ""
        return f"The timeline is paused{at}, so nothing that follows time moves."
    if playing is not True or frame is None or frame_of(before) != frame:
        return ""
    async with TDClient(read_timeout=ERROR_CHECK_TIMEOUT) as client:
        for wait in _TIMELINE_WAITS:
            await asyncio.sleep(wait)
            if frame_of(await _read_timeline(client)) != frame:
                return ""
    return f"The timeline stands still at frame {frame:.10g} although it is set to play."


def _written_path(node) -> Optional[str]:
    """The path in ``op('/a/b')``, ``op('/a').op('b')`` or ``root.op('a')``; None for any
    other expression, also for an op() that is not given plain text."""
    if not isinstance(node, ast.Call) or len(node.args) != 1 or node.keywords:
        return None
    said = getattr(node.args[0], "value", None) if isinstance(node.args[0], ast.Constant) else None
    if not isinstance(said, str) or not said.strip():
        return None
    if isinstance(node.func, ast.Name):
        return said if node.func.id == "op" else None
    if not isinstance(node.func, ast.Attribute) or node.func.attr != "op":
        return None
    of = node.func.value
    if isinstance(of, ast.Name):
        return {"root": posixpath.join("/", said), "td": said}.get(of.id)
    base = _written_path(of)
    return None if base is None else posixpath.normpath(posixpath.join(base, said))


def _ready_for_none(tree) -> set:
    """The ids of the expressions whose None the script itself expects: it asks whether the
    operator is there, or destroys it (then it is gone and nothing is wrong)."""
    asked = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.IfExp, ast.While, ast.Assert)):
            asked.append(node.test)
        elif isinstance(node, ast.BoolOp):
            asked += node.values
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            asked.append(node.operand)
        elif isinstance(node, ast.Compare) and any(
                isinstance(side, ast.Constant) and side.value is None for side in node.comparators):
            asked.append(node.left)
        elif isinstance(node, ast.Attribute) and node.attr == "destroy":
            asked.append(node.value)
    asked = [node.value if isinstance(node, ast.NamedExpr) else node for node in asked]
    names = {node.id for node in asked if isinstance(node, ast.Name)}
    return {id(node) for node in asked} | {
        id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id in names for target in node.targets)}


# "(AttributeError at line 2 in read() of /project1/speeds, called at line 4: `...`)": sent since
# 1.20.0. The last group is there for a line of a module, which is no line of the script.
_PLACE = re.compile(r"(?:\(\w+|, called|, started) at line (\d+)(?: in \w+\(\))?( of )?")


def _on_line(tree, calls: list, line: int) -> list:
    """The calls in what stands on that line: a whole statement, or the head of a block."""
    spans = [(node.lineno, node.end_lineno) for node in ast.walk(tree) if isinstance(node, ast.stmt)
             and not hasattr(node, "body") and not hasattr(node, "cases")]
    return [(node, path) for node, path in calls if node.lineno <= line <= node.end_lineno
            or any(first <= node.lineno <= last and first <= line <= last for first, last in spans)]


def _paths_in(script: str, said: str) -> List[Tuple[str, bool]]:
    """``(path, the script expects None there)`` for the paths written in a script that
    failed with ``said``: those on the line that failed, then on the lines that called it,
    as the answer names them. A component before 1.20.0 names no line: the whole script."""
    try:
        tree = ast.parse(script)
        calls = [(node, path) for node in ast.walk(tree)
                 for path in [_written_path(node)] if path is not None]
        calls.sort(key=lambda call: (call[0].lineno, call[0].col_offset, call[0].end_col_offset))
        expected = _ready_for_none(tree)
        places = _PLACE.findall(said)
        if places:
            calls = [call for line, elsewhere in places if not elsewhere
                     for call in _on_line(tree, calls, int(line))]
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    paths: Dict[str, bool] = {}
    for node, path in sorted(calls, key=lambda call: id(call[0]) in expected):
        paths.setdefault(path, id(node) in expected)
    return list(paths.items())


async def _lists_of(components: list, limit: int) -> list:
    """What TouchDesigner answers when each component is asked for its operators: the body
    of the answer, or {} where there is none."""
    async with TDClient(read_timeout=ERROR_CHECK_TIMEOUT) as client:
        answers = await asyncio.gather(*(
            client.get("/api/nodes", params={"parentPath": path, "limit": limit})
            for path in components), return_exceptions=True)
    said = []
    for answer in answers:
        try:
            said.append(dict(answer.json()))
        except Exception:  # noqa: BLE001 - no answer, no word
            said.append({})
    return said


def _is_nowhere(body: dict) -> bool:
    # An operator that is no component has no children to list; it is there.
    return not body.get("success") and "not found at path" in str(body.get("error")).lower()


async def _still_there(paths) -> Dict[str, bool]:
    """Whether an operator is at each path, by one read of the component around it: ten at
    most, those around the most paths. A path that was not looked up is left out."""
    around: Dict[str, set] = {}
    for path in paths:
        around.setdefault(_parent_scope(path), set()).add(path)
    components = sorted(around, key=lambda component: -len(around[component]))[:_LOOKED_UP]
    there: Dict[str, bool] = {}
    for component, body in zip(components, await _lists_of(components, _LISTED)):
        data = (body.get("data") or {}) if body.get("success") else {}
        inside = {node.get("path") for node in data.get("nodes") or []}
        whole = _is_nowhere(body) or bool(body.get("success")) and not data.get("truncated")
        there.update((path, path in inside) for path in around[component] if whole or path in inside)
    return there


async def _paths_not_there(script, content) -> list:
    """The paths written in a script that failed on None that name no operator; only those
    where the script expects None when there are no others."""
    said = content[0].text.partition("\n")[0] if content else ""
    if not isinstance(script, str) or "'NoneType'" not in said:
        return []
    paths = _paths_in(script, said)[:_LOOKED_UP]
    if not paths:
        return []
    answers = await _lists_of([path for path, _ in paths], 1)
    gone = [item for item, body in zip(paths, answers) if _is_nowhere(body)]
    if not all(expected for _, expected in gone):
        gone = [(path, expected) for path, expected in gone if not expected]
    named = [path for path, _ in gone]
    # Below one that is not there nothing is: only the first is named.
    return [path for path in named
            if not any(path.startswith(other.rstrip("/") + "/") for other in named)]


def _deleted_by(tool_name: str, args: dict) -> Optional[str]:
    """The operator this call deletes; None for any other call. A script does not say."""
    if tool_name == "delete_td_node" or (
            tool_name == "exec_node_method" and args.get("method") == "destroy"):
        return str(args.get("node_path")).rstrip("/")
    return None


async def _error_check_after(scope: str, renames: bool, before, nowhere=(),
                             deleted: Optional[str] = None) -> List[str]:
    """What to add after an edit that reached TouchDesigner, a text per block: the paths of
    ``nowhere``, which a failed script names and which do not exist, then what the check
    found, or one line when it could not run.

    An old problem is called gone only when the read after the edit looked where it was
    and the operator has no new one: the next error of a shader is no repair. Nor is one
    gone that moved with its operator to a place that was read. It can also have moved to
    one that was not: out of the component that is checked, to where a cut top-level list
    does not reach, or, for a shader, to a GLSL COMP left unchecked. Then it is gone only
    when its operator is still at its path, and moved or deleted when it is not.
    The failure of a callback is not called gone either (ticket 297): TouchDesigner drops it
    as soon as the DAT's text is written, whatever was written, until the callback fails again.
    What was in ``deleted``, the operator that the edit itself deletes, is gone. An old problem
    that was not looked up, not compared with the new ones or cannot be told from one that
    moved is counted.
    A GLSL COMP that is not checked is no problem (ticket 165). Those the read after the
    edit left out because its limit was reached are named in a line of their own: the
    edit may have broken them. A project with more operators at the top level than the
    component lists gets a line too (ticket 201). A problem in a place the read before the
    edit left out is reported and said to be perhaps older."""
    notes = [_NOT_COVERED_NOTE] if renames else []
    nowhere = list(nowhere)

    def only(line: str) -> List[str]:
        first, _ = _what_else(line, {}, {}, {}, "", nowhere)
        return [text for text in (first, "\n".join([line] + notes)) if text]

    if isinstance(before, BaseException):
        return only(f"Error check not run: {_check_reason(before)} before the edit.")
    try:
        after = await _scan_errors(scope)
    except Exception as exc:  # noqa: BLE001 - never let the check break the edit's answer
        return only(f"Error check not run: {_check_reason(exc)} after the edit.")
    if scope != _PROJECT_SCOPE and scope in after.missing:
        return only(f"Error check: {scope} does not exist after this edit, so nothing "
                    "there was checked.")
    if after.listed:
        named, there_are = after.listed
        notes.insert(0, _LIST_CUT_LINE.format(named, there_are, there_are - named))
    left = [path for path, why in after.unread.items() if why == _GLSL_LEFT]
    if left:
        shown = ", ".join(left[:5]) + (f" and {len(left) - 5} more" if len(left) > 5 else "")
        notes.insert(0, _GLSL_LEFT_LINE.format(shown))
    new = sorted((entry for key, entry in after.found.items() if key not in before.found),
                 key=_worst_first)
    still = sorted((entry for key, entry in after.found.items() if key in before.found),
                   key=_worst_first)
    over = [entry for key, entry in before.found.items() if key not in after.found]
    changed = {entry.get("nodePath") for entry in new}
    to_say = {id(entry) for entry in over
              if entry.get("nodePath") not in changed and not _not_looked_at(entry, after)}
    moved, either, uncompared = _moved_along(sorted(over, key=lambda entry: id(entry) in to_say), new)
    to_say -= moved
    left_out = {"looked up": 0, "compared one by one": len(to_say & uncompared),
                "told from one that moved": len(to_say & either)}
    to_say -= uncompared | either
    gone = sorted((entry for entry in over if id(entry) in to_say), key=_worst_first)
    asked = dict.fromkeys(entry.get("nodePath") for entry in gone
                          if scope != _PROJECT_SCOPE or after.listed or _of_a_callback(entry)
                          or after.unread and entry.get("isGlslCompileFailure"))
    there = await _still_there(asked) if asked else {}
    past = {_STILL: still, _GONE: [], _CLEARED: [], _WENT: []}
    for entry in gone:
        path = entry.get("nodePath")
        if path in asked and path not in there:
            left_out["looked up"] += 1
        elif not there.get(path, True):
            by_the_edit = deleted and f"{path}/".startswith(f"{deleted}/")
            past[_GONE if by_the_edit else _WENT].append(entry)
        else:
            past[_CLEARED if _of_a_callback(entry) else _GONE].append(entry)
    lines, head = [], ""
    if new:
        where = ("the project (TouchDesigner's own /ui and /sys left out)"
                 if scope == _PROJECT_SCOPE else scope)
        count = f"{len(new)} new problem{'s' if len(new) != 1 else ''}"
        lines = [f"Error check: {count} in {where} since this edit:"]
        lines += [_problem_line(entry) + (_MAY_BE_OLDER if _not_looked_at(entry, before) else "")
                  for entry in new[:ERROR_CHECK_SHOWN]]
        if len(new) > ERROR_CHECK_SHOWN:
            ask = scope if scope != _PROJECT_SCOPE else "/project1"
            lines.append(f"... and {len(new) - ERROR_CHECK_SHOWN} more: "
                         f'get_td_node_errors(node_path="{ask}") lists them all.')
    else:
        where = ("the project (without /ui and /sys)" if scope == _PROJECT_SCOPE
                 else _cut_path(scope, 50))
        head = f"Error check: nothing new in {where}."
    timeline = await _timeline_line(before.timeline, after.timeline)
    first, old = _what_else(
        head, {path: why for path, why in after.unread.items() if why != _GLSL_LEFT},
        past, left_out, timeline, nowhere)
    lines += [text for text in (" ".join(filter(None, (head, old))), *notes, timeline) if text]
    return [text for text in (first, "\n".join(lines)) if text]


async def _not_sent_message(tool_name: str, exc: httpx.TimeoutException) -> str:
    """The answer for an edit held back because the read before it got no answer in time."""
    why = await _failure_message(exc, read_timeout=ERROR_CHECK_TIMEOUT)
    return (
        f"{tool_name} was not sent, so nothing was changed: TouchDesigner did not answer the "
        f"read of the errors before the edit in time.\n\n{why}\n\nSend it again once "
        "TouchDesigner answers (`get_td_info`). Where every answer takes longer than "
        f"{ERROR_CHECK_TIMEOUT:g} s, {ERROR_CHECK_ENV}=0 in this server's environment sends "
        "edits without that read."
    )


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
        # What the tool itself refuses is refused before the check reads anything.
        row = _ROWS_BY_NAME[tool_name]
        refusal = row.refuse(args) if row.refuse is not None else None
        if refusal:
            return _fail(refusal)
        try:
            before = await _scan_errors(plan[0])
        except httpx.TimeoutException as exc:
            return _fail(await _not_sent_message(tool_name, exc))
        except Exception as exc:  # noqa: BLE001 - the edit goes ahead; the answer says why
            before = exc
    token = _LAST_STATUS.set(None)
    try:
        content = await handler(args)
        reached = _LAST_STATUS.get() == 200
    finally:
        _LAST_STATUS.reset(token)
    if plan is not None and reached:
        try:
            nowhere = []
            if tool_name == "execute_python_script" and isinstance(content, LiveFailure):
                nowhere = await _paths_not_there(args.get("script"), content)
            report = await _error_check_after(plan[0], plan[1], before, nowhere,
                                              _deleted_by(tool_name, args))
        except Exception as exc:  # noqa: BLE001 - never let the check cost the edit's answer
            report = [f"Error check not run: {_check_reason(exc)} after the edit."]
        content = type(content)(list(content) + [TextContent(type="text", text=text)
                                                 for text in report])
    if note:
        content = type(content)(list(content) + [TextContent(type="text", text=note)])
    return content
