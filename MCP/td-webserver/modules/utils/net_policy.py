"""Local-only lock for the TouchDesigner MCP WebServer DAT. Pure policy: standard
library only, no ``td`` and no ``mcp``, so a test loads it by file path.

By default the bridge is open to the network: the Web Server DAT listens on every
interface and the shared token (utils/auth.py) is the control. Setting
``TD_BUILDER_LIVE_LOCAL_ONLY`` in TouchDesigner's own environment locks it to this
machine, in three layers:

1. The socket. The Web Server DAT's Local Address parameter (``localaddress``) is
   ``127.0.0.1``. Since MCP API 1.27.0 an expression in the ``.tox`` gives it that value
   (``build_standalone_tox.py``, ``_LISTEN_ON``); in an older component ``apply_bind``
   sets it. Measured on TouchDesigner 2025.33070: a blank value listens on
   ``0.0.0.0``, ``127.0.0.1`` moves the socket there at once (the server stops and
   starts by itself, no Restart pulse), also when the value is set from inside a request.
2. The server. ``bind_denial`` refuses every request while the server listens on
   another address, while it moves, or where the address cannot be read.
3. The request. ``caller_denial`` refuses a request whose caller is not on this
   machine, and what a web page in a local browser can send: a request with an
   ``Origin`` header, or one addressed to a name that is not this machine (DNS
   rebinding, a port forward).

The variable is read on every call. The socket follows it when TouchDesigner next starts.

TouchDesigner hands the callback ``request['clientAddress']`` as ``ip:port``
(``127.0.0.1:53548``), and each HTTP header as a top-level key (``Host``).
"""

import ipaddress
import os
from typing import Any, Optional, Tuple

LOCAL_ONLY_ENV = "TD_BUILDER_LIVE_LOCAL_ONLY"
_TRUTHY = {"1", "true", "yes", "on"}

# The Web Server DAT parameter that names the address to listen on, and the value
# that means "this machine only".
BIND_PAR = "localaddress"
LOOPBACK_BIND = "127.0.0.1"
# Key in the Web Server DAT's storage. Present only while the address in the
# parameter was put there by apply_bind; its value is what the parameter held
# before, so switching the lock off puts that back. An address the user typed has
# no mark and is never changed.
BIND_MARK = "td_builder_local_only_previous_address"

_LOCAL_NAMES = {"localhost"}
_NO_MARK = object()

DENIAL_HINT = (
    f"This TouchDesigner is locked to callers on its own machine ({LOCAL_ONLY_ENV} "
    f"is set in its environment). Call it from the same machine through "
    f"http://127.0.0.1:<port>, or from another machine through an SSH tunnel to "
    f"that address. To open it to the network again, remove the variable and "
    f"restart TouchDesigner."
)
_BIND_HINT = (
    f"Restart TouchDesigner. If that changes nothing, set Local Address of the Web Server DAT "
    f"inside the webserver component to {LOOPBACK_BIND}, as a constant and not an expression. "
)
_MOVING_HINT = "Nothing was done. Send the request again. "
_NO_BIND_HINT = (
    "The lock needs a newer TouchDesigner: 2025.33070 has the parameter, 2025.32820 has not. "
)
_OPEN_AGAIN = "To open the bridge to the network, remove the variable and restart TouchDesigner."


def local_only_enabled() -> bool:
    """True when the lock is switched on (read on every call)."""
    return os.environ.get(LOCAL_ONLY_ENV, "").strip().lower() in _TRUTHY


def _host_part(value: Any) -> Optional[str]:
    """The address or name without its port: ``127.0.0.1:53548`` -> ``127.0.0.1``,
    ``[::1]:9981`` -> ``::1``, ``localhost:9981`` -> ``localhost``. A bare IPv6
    address (two or more colons, no brackets) is returned whole."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.startswith("["):
        end = text.find("]")
        return text[1:end] if end > 0 else None
    if text.count(":") == 1:
        return text.split(":", 1)[0] or None
    return text


def is_loopback(address: Any) -> bool:
    """True for an address on this machine's loopback interface: ``127.0.0.0/8``,
    ``::1`` and the IPv4-mapped form ``::ffff:127.x``, with or without a port.
    Anything missing or unreadable is not loopback."""
    host = _host_part(address)
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    return bool(mapped.is_loopback if mapped is not None else ip.is_loopback)


def is_own_address(value: Any) -> bool:
    """True when a Local Address is one of this computer's loopback addresses and nothing else:
    no port, no brackets, no zone. What TouchDesigner makes of another text is not known."""
    if not isinstance(value, str) or "%" in value:
        return False
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return ip.is_loopback and getattr(ip, "ipv4_mapped", None) is None


def names_this_machine(host_header: Any) -> bool:
    """True when a ``Host`` header names this machine: ``localhost`` or a loopback
    address, with or without a port."""
    host = _host_part(host_header)
    if not host:
        return False
    return host.rstrip(".").lower() in _LOCAL_NAMES or is_loopback(host)


def caller_denial(client_address: Any, origin: Any = None, host: Any = None) -> Optional[str]:
    """Why this request is refused, or None when it may go on.

    Lock off: always None. Lock on: refuses a caller that is not on this machine
    (a missing or unreadable address counts as not local), a request with an
    ``Origin`` header, and a request whose ``Host`` header does not name this
    machine. A request with no ``Host`` header is allowed.
    """
    if not local_only_enabled():
        return None
    locked = (
        f"Forbidden: this TouchDesigner answers callers on its own machine only "
        f"({LOCAL_ONLY_ENV} is set)"
    )
    if not is_loopback(client_address):
        shown = client_address.strip() if isinstance(client_address, str) else ""
        return f"{locked}; the caller's address is {shown or 'not known'}."
    if isinstance(origin, str) and origin.strip():
        return f"{locked}; a request sent by a web page (it has an Origin header) is refused."
    if isinstance(host, str) and host.strip() and not names_this_machine(host):
        return (
            f"{locked}; the request was addressed to {host.strip()!r}, which does not "
            f"name this machine. Use 127.0.0.1."
        )
    return None


def bind_denial(dat: Any, moving: bool = False) -> Optional[Tuple[str, str]]:
    """(why the server answers nobody now, what to do), or None when it may answer.

    Lock off: always None. Lock on: the bridge answers only while its Web Server DAT listens
    on this computer's own address. ``moving``: the address was set just now, and the server
    has not started again. Never raises: what cannot be read is refused.
    """
    if not local_only_enabled():
        return None
    locked = f"Forbidden: this TouchDesigner is locked to its own machine ({LOCAL_ONLY_ENV} is set)"
    if dat is not None and getattr(getattr(dat, "par", None), BIND_PAR, None) is None:
        return (f"{locked}, and the Web Server DAT of this build has no Local Address, so it "
                "answers nobody.", _NO_BIND_HINT + _OPEN_AGAIN)
    if moving:
        return (f"{locked}, and its server is only now moving to {LOOPBACK_BIND}.",
                _MOVING_HINT + _OPEN_AGAIN)
    try:
        if is_own_address(getattr(dat.par, BIND_PAR).eval()):
            return None
    except Exception:  # noqa: BLE001 - no DAT, or an expression that fails
        pass
    return (f"{locked}, and the Local Address of its Web Server DAT is not {LOOPBACK_BIND}, so it "
            "answers nobody.", _BIND_HINT + _OPEN_AGAIN)


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _is_driven(par: Any) -> bool:
    """Whether an expression, a bind or an export gives the parameter its value."""
    return getattr(getattr(par, "mode", None), "name", "CONSTANT") != "CONSTANT"


def apply_bind(dat: Any) -> dict:
    """Make the Web Server DAT's listen address follow the lock. Never raises.

    Lock on: set ``localaddress`` to ``127.0.0.1`` (unless it already is this computer's
    own address) and remember what it held. Lock off: put back what it held, only if
    this function set it and it is still ``127.0.0.1``. A DAT with no such
    parameter is left alone, and so is a parameter that something else drives.

    Returns ``{lock, listen, address, changed, why}``. ``listen`` is ``loopback``,
    ``all`` (blank: every interface), ``other`` (an address the user chose) or
    ``unknown``. ``why`` says what stopped it: ``no_dat``, ``no_parameter``,
    ``not_settable``, or the error.
    """
    lock = local_only_enabled()
    status = {"lock": lock, "listen": "unknown", "address": None, "changed": False, "why": None}
    try:
        par = getattr(getattr(dat, "par", None), BIND_PAR, None)
        if par is None:
            status["why"] = "no_dat" if dat is None else "no_parameter"
            return status
        current = _text(par.eval())
        if lock:
            if not is_own_address(par.eval()):
                if not _is_driven(par):
                    par.val = LOOPBACK_BIND
                if is_own_address(par.eval()):
                    dat.store(BIND_MARK, current)
                    status["changed"] = True
                else:
                    status["why"] = "not_settable"
                current = _text(par.eval())
        else:
            previous = dat.fetch(BIND_MARK, _NO_MARK, search=False)
            if previous is not _NO_MARK:
                if current == LOOPBACK_BIND:
                    par.val = _text(previous)
                    current = _text(par.eval())
                    status["changed"] = True
                dat.unstore(BIND_MARK)
        status["address"] = current
        status["listen"] = ("loopback" if is_own_address(par.eval())
                            else "other" if current else "all")
    except Exception as exc:  # noqa: BLE001 - the server must start whatever happens here
        status["why"] = f"{exc.__class__.__name__}: {exc}"
    return status


def describe(status: dict) -> str:
    """One or two sentences for the textport: who can reach the server now."""
    lock, listen = status.get("lock"), status.get("listen")
    address, why = status.get("address"), status.get("why")
    if lock:
        if listen == "loopback":
            return (
                f"local only. Listening on {address} ({LOCAL_ONLY_ENV} is set); other "
                f"machines cannot connect."
            )
        reason = {
            "no_parameter": (
                "this TouchDesigner build has no Local Address parameter on the Web "
                "Server DAT (2025.33070 has it)"
            ),
            "not_settable": (
                "the Web Server DAT's Local Address parameter did not take the value "
                "(is an expression driving it?)"
            ),
            "no_dat": "the Web Server DAT was not handed over",
        }.get(why, why or "the listen address could not be set")
        return (
            f"local only ({LOCAL_ONLY_ENV} is set), but the server does not listen on "
            f"{LOOPBACK_BIND}: {reason}. Until it does, every request is refused with 403."
        )
    if listen == "loopback":
        return (
            f"listening on {address} only (the Web Server DAT's Local Address "
            f"parameter). Token required."
        )
    if listen == "other":
        return (
            f"listening on {address} (the Web Server DAT's Local Address parameter). "
            f"Token required. Set {LOCAL_ONLY_ENV}=1 to answer this machine only."
        )
    return (
        f"open to the network (token required). Set {LOCAL_ONLY_ENV}=1 in "
        f"TouchDesigner's environment to answer this machine only."
    )
