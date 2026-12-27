"""Who is on the port? Asked before a call goes out with the token (ticket 321).

``check`` is called for every connection of the live client that carries the token
(``TDClient.__aenter__``). It returns when the call may go out, and raises when it may not:

  * On Windows, when TouchDesigner is on this computer, every program that listens on the port
    has to run under the account of this client (``td_stall_probe.who_listens``, about 1 ms).
    ``TD_BUILDER_LIVE_ANY_ACCOUNT=1`` in this client's environment leaves that out, for a
    TouchDesigner under another account or a port that Windows itself forwards.
  * What answers on the port has to be the webserver component: the open route is asked once,
    without the token, and its answer has to be in the component's form. The answer counts until
    a connection fails or another process listens on the port.

Where Windows does not answer, or answers in part, and where the address is not known as this
computer's, the call goes out, and ``get_td_info`` says what was not done (``not_done``).

The same look tells ``get_td_info`` that TouchDesigner is not alone on its port (``shared``,
ticket 318): one look, so that the two cannot disagree.
Standard library and httpx only; ``td_live_client`` loads it by path.
"""
from __future__ import annotations

import os
import sys
from typing import Callable, Dict, Optional

import httpx

td_stall_probe = sys.modules["td_stall_probe"]      # loaded by td_live_client before this one

ANY_ACCOUNT_ENV = "TD_BUILDER_LIVE_ANY_ACCOUNT"
OPEN_ROUTE = "/api/td/server/td"        # the one route that needs no token
MOST_SECONDS = 20.0                     # the longest wait for its answer

# {address: the processes that listened there when the component answered; None: not known}
_ANSWERED: Dict[str, Optional[frozenset]] = {}
# {address: what the last look saw; None: no look is possible (not Windows)}
_LOOKED: Dict[str, Optional[td_stall_probe.Listeners]] = {}


class NotSent(Exception):
    """The call was not sent. The text says why and what to do."""


def forget(url: str) -> None:
    """A connection failed: the next call asks the open route again."""
    _ANSWERED.pop(url, None)


def not_done(url: str) -> str:
    """What the look before the last call could not tell; empty when nothing is missing."""
    seen = _LOOKED.get(url)
    return seen.not_done if seen is not None else ""


def shared(url: str, project: Optional[str]) -> str:
    """What ``get_td_info`` says when TouchDesigner answered and is not alone on its port;
    empty when it is, or when that is not known. ``project``: the file of the project that
    answered, where it is known.

    Two projects with the component start on one port without an error. Only one of them gets
    the calls, and the other one when that one closes (read in TouchDesigner 2025.33550,
    Windows)."""
    seen = _LOOKED.get(url)
    names = list(seen.names) if seen is not None else []
    others = [name for name in names if not td_stall_probe.is_touchdesigner(name)]
    projects = len(names) - len(others)
    if len(names) < 2 or not projects:
        return ""
    rest = " Windows did not name every program on the port." if seen.not_done else ""
    if projects == 1:
        who = _named(others)
        return (f"⚠️ {who} listen{'' if ' and ' in who else 's'} on port {seen.port} too. "
                "TouchDesigner gave this answer; if a later call is not answered as expected, "
                "give the webserver component another Port and set TD_API_URL of this client to it."
                + rest)
    which = f"the one with `{project}` open" if project else "the one that gave this answer"
    return (f"⚠️ **{projects} TouchDesigners listen on port {seen.port}, and only one gets the "
            f"calls: {which}.** Every tool here works in that project, whichever window is in "
            "front; when it closes, the calls go to another one. If the user means another project, "
            "edit nothing yet: that project's webserver component needs another Port, and a second "
            "live server entry with its TD_API_URL (docs/SETUP, \"Two projects at once\"). Or the "
            "user closes the project that is not meant." + rest)


async def check(url: str, wait: float, *, verify, explain: Callable[[httpx.Response], str]) -> None:
    """Return when a call with the token may go to ``url``. ``wait``: the call's own limit in
    seconds. ``explain(response)``: the sentence for an answer the component itself gives.
    Raises ``NotSent``, or httpx's error of the question with ``waited`` set to its limit."""
    try:
        seen = _LOOKED[url] = td_stall_probe.who_listens(url)
    except Exception:  # noqa: BLE001 - a look that fails is no look
        seen, _LOOKED[url] = None, td_stall_probe.Listeners(0, td_stall_probe.NOT_SAID)
    if seen is not None and seen.strangers and not _any_account():
        raise NotSent(_strangers_text(seen))
    pids = seen.pids if seen is not None else None
    if url in _ANSWERED and _ANSWERED[url] == pids:
        return
    forget(url)
    limit = min(wait, MOST_SECONDS)
    try:
        # trust_env=False: as every request of this client, never through a proxy.
        async with httpx.AsyncClient(base_url=url, timeout=httpx.Timeout(limit, connect=5.0),
                                     verify=verify, trust_env=False) as client:
            response = await client.get(OPEN_ROUTE)
    except httpx.TransportError as exc:
        exc.waited = limit
        raise
    ours = _in_the_components_form(response)
    if ours and response.status_code == 200:
        _ANSWERED[url] = pids
        return
    raise NotSent(explain(response) if ours else _other_text(url, seen, response, explain))


def _any_account() -> bool:
    return os.environ.get(ANY_ACCOUNT_ENV, "").strip().lower() in ("1", "true", "yes", "on")


def _in_the_components_form(response: httpx.Response) -> bool:
    try:
        body = response.json()
    except ValueError:
        return False
    return isinstance(body, dict) and isinstance(body.get("success"), bool)


def _named(programs) -> str:
    known = sorted({name for name in programs if name})
    others = "" if all(programs) else "a program that Windows does not name"
    return " and ".join(known + ([others] if others else []))


def _strangers_text(seen) -> str:
    many = len(seen.strangers) > 1
    return (
        f"{_named(seen.strangers)} listen{'' if many else 's'} on port {seen.port}, and Windows does "
        f"not count {'them' if many else 'it'} as run by this client's account. The call was not "
        f"sent. Close {'them' if many else 'it'}, or give the webserver component another Port "
        f"and set TD_API_URL of this client to it. If {'they are' if many else 'it is'} meant to be "
        f"there (TouchDesigner under another account or started as administrator, a port that "
        f"Windows forwards), set {ANY_ACCOUNT_ENV}=1 in this client's environment and restart it."
    )


def _other_text(url: str, seen, response: httpx.Response, explain) -> str:
    code, port = response.status_code, td_stall_probe.port_of(url)
    names = list(seen.names) if seen is not None else []
    touchdesigner = any(td_stall_probe.is_touchdesigner(name) for name in names)
    if names and not touchdesigner:
        return (f"{_named(names)} listens on port {port}, not TouchDesigner. The call was not sent. "
                "Close it, or give the webserver component another Port and set TD_API_URL of this "
                "client to it.")
    if code == 401:
        return (f"TD Error (401): port {port} refuses even the question for the version, which needs "
                "no token. The call was not sent. TouchDesigner 2025.32820 was seen to answer so "
                "while cooking was switched off: look at the power button. If cooking is on, another "
                "program or another Web Server DAT has the port: close it, or give the webserver "
                "component another Port and set TD_API_URL of this client to it.")
    if code == 404 and touchdesigner:
        return f"{explain(response)} The call was not sent."
    return (f"What answers on port {port} is not TD Builder's webserver component (HTTP {code} to the "
            "question for its version). The call was not sent. Open TouchDesigner with "
            "mcp_webserver_base.tox in the project; if it is open, another program holds the port: "
            "close it, or give the component another Port and set TD_API_URL of this client to it.")
