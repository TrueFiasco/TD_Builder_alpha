"""Shared-secret token auth for the TouchDesigner MCP WebServer DAT.

By default the WebServer DAT listens on every network interface (measured on
TouchDesigner 2025.33070: ``0.0.0.0``), so on a venue/studio LAN any peer can
reach the port. This module is the control that is always on: a shared secret the
MCP client sends as `Authorization: Bearer <token>` and the controller verifies
BEFORE routing.

The DAT CAN be bound to this machine alone, through its Local Address parameter
(present on 2025.33070; the 2025.32820 parameter capture does not have it). That
is the opt-in lock, ``TD_BUILDER_LIVE_LOCAL_ONLY``, in utils/net_policy.py.

Token lifecycle
---------------
- Storage: ``~/.td_builder/api_token`` — the only path BOTH processes (this TD
  side and the separate ``MCP/live_client`` process) can compute without knowing
  the repo root. It lives under the per-user home dir (ACL'd on Windows via
  ``%USERPROFILE%``; chmod 600 on POSIX).
- Resolve order: ``TD_API_TOKEN`` env → token file → generate + persist.
- The token is materialized EAGERLY at server boot (see
  ``APIControllerOpenAPI.__init__``) so it exists before the first request — a
  lazy first-request generation would 401 that first call (the client only reads
  the file on its next call).
- The token VALUE is never printed (screenshare-leak safe); only the file PATH
  is printed, when a token is first generated and when the file cannot be used.
- A file that holds something is never replaced: not when it cannot be read, not when
  its bytes are no token. The textport says why, and a later request reads it again.
- A new file is written beside its place and moved there only if there is none yet, and an
  empty one is filled by one TouchDesigner at a time, which looks again first: so two that
  start together use one token.

This module is DISK-DELIVERED (loaded from ``<tox_dir>/modules`` on sys.path),
so it reaches users without a ``.tox`` rebuild.
"""

import codecs
import contextlib
import errno
import hmac
import os
import secrets
import time
from pathlib import Path
from typing import Any, Optional

try:
    import msvcrt
except ImportError:  # Mac and Linux
    msvcrt = None
    import fcntl

# Env var names — pair with the existing TD_API_URL (no new prefix).
# Kept as module constants so a rename (pending S2 config-consolidation) is a
# one-line change here + the mirror in live_client/td_live_client.py.
TOKEN_ENV = "TD_API_TOKEN"
TOKEN_FILE_ENV = "TD_API_TOKEN_FILE"

# There is no such file: "Not a directory" is what Linux and Mac say when the path leads
# through a file, where Windows says "not found".
NO_FILE = (FileNotFoundError, NotADirectoryError)

# Header carrying the shared secret, e.g. "Authorization: Bearer <token>".
AUTH_HEADER = "Authorization"
BEARER_PREFIX = "bearer "  # compared case-insensitively

# A file that gives no token at start is read this often, so far apart (seconds): a virus
# scanner or a sync tool lets go of it, another TouchDesigner finishes writing it.
READ_TRIES = 4
READ_WAIT = 0.1
# After that a request reads it once more, without waiting, at most this often (seconds):
# requests are answered on TouchDesigner's main thread.
TRY_AGAIN_AFTER = 2.0
SHORT_TOKEN = 16  # characters; a shorter one gets a warning
# Windows keeps everybody from reading a locked byte, so this one is far behind the token.
LOCKED_BYTE = 1 << 20

_cached_token: Optional[str] = None
_resolved = False
_try_again_at: Optional[float] = None  # set by the first failure
_last_fault = ""


class TokenFault(Exception):
    """There is no token to compare with; the text says why and what to do."""


def default_token_path() -> Path:
    """The token file location both processes agree on.

    ``TD_API_TOKEN_FILE`` overrides it (e.g. for tests or a shared network path);
    otherwise ``~/.td_builder/api_token``.
    """
    override = os.environ.get(TOKEN_FILE_ENV)
    if override and override.strip():
        return Path(override.strip())
    return Path.home() / ".td_builder" / "api_token"


def token_place() -> str:
    """Where the token is, for a caller without it: no name of a user or a folder."""
    if (os.environ.get(TOKEN_FILE_ENV) or "").strip():
        return f"the file {TOKEN_FILE_ENV} names"
    return "~/.td_builder/api_token"


def token_in(raw: bytes) -> str:
    """The token in the bytes of a token file, "" when it is empty. ValueError for
    anything else than one line of printable ASCII, saved as UTF-8 (with a byte order mark
    or without) or as UTF-16 (Windows PowerShell's ``>``). The same rule as ``_token_in``
    of the client (live_client/td_live_client.py)."""
    wide = raw[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)
    token = raw.decode("utf-16" if wide else "utf-8-sig").strip()
    if not (token.isascii() and token.isprintable()):
        raise ValueError("not a token")
    return token


def get_expected_token() -> Optional[str]:
    """Return the shared secret this server expects, resolving/generating once.

    Resolve order: ``TD_API_TOKEN`` env → token file → generate + persist.
    A token is cached process-wide. ``None`` when there is none to use (the file cannot be
    read, holds no token or cannot be created); callers MUST treat it as "deny everything"
    (fail closed). The textport then says why, and a later call tries again.
    """
    global _cached_token, _resolved, _try_again_at, _last_fault
    if _resolved:
        return _cached_token
    if _try_again_at is not None and time.monotonic() < _try_again_at:
        return None
    try:
        _cached_token = _resolve_or_create(READ_TRIES if _try_again_at is None else 1)
        _resolved = True
    except TokenFault as fault:
        _try_again_at = time.monotonic() + TRY_AGAIN_AFTER
        if str(fault) != _last_fault:
            _last_fault = str(fault)
            print(f"[MCP][auth][ERROR] {fault} Until then every call that needs the token "
                  "is answered with 401.")
    return _cached_token


def _resolve_or_create(tries: int) -> str:
    env = (os.environ.get(TOKEN_ENV) or "").strip()
    if env:
        if not (env.isascii() and env.isprintable()):
            raise TokenFault(
                f"The environment variable {TOKEN_ENV} holds no token: it must be one line of "
                "plain ASCII text. Correct or remove it and restart TouchDesigner."
            )
        return _checked_length(env, f"in the environment variable {TOKEN_ENV}")

    path = default_token_path()
    try:
        token = _read_patiently(path, tries)
    except NO_FILE:
        token = ""
    return _checked_length(token, f"in {path}") if token else _create(path)


def _read_patiently(path: Path, tries: int) -> str:
    """``_read``, up to ``tries`` times while the file gives no token."""
    for left in range(tries - 1, -1, -1):
        try:
            token = _read(path)
            if token or not left:
                return token
        except TokenFault:
            if not left:
                raise
        time.sleep(READ_WAIT)


def _read(path: Path) -> str:
    """The token in the file, "" when it is empty. One of NO_FILE when there is none.

    Another start may fill a file with only a mark or an empty line in it (``_fill_empty``)
    in the middle of a read: what was read then begins with the old bytes and ends with the
    new ones, a token without its first letters. So bytes that do not begin with the token
    count when they are read the same twice."""
    raw = None
    try:
        for left in range(READ_TRIES - 1, -1, -1):
            before, raw = raw, path.read_bytes()
            last = raw == before or not left
            try:
                token = token_in(raw)
            except ValueError:
                if last:
                    raise
            else:
                if last or raw.startswith(token.encode("ascii")):  # "" is the start of all
                    return token
    except NO_FILE:
        raise
    except OSError as exc:
        raise TokenFault(
            f"The token file {path} is there but could not be read "
            f"({exc.strerror or type(exc).__name__}). It was left as it is; the next call reads "
            "it again. Check whether another program holds it and whether this account may "
            "read it."
        ) from exc
    except ValueError:
        # Not "from exc": its text holds bytes of the file.
        raise TokenFault(
            f"The token file {path} holds no token: it must be one line of plain ASCII text, "
            "saved as UTF-8 or UTF-16. It was left as it is. Write the token into it again, or "
            "delete it and restart TouchDesigner, which writes a new one."
        ) from None


def _checked_length(token: str, where: str) -> str:
    if len(token) < SHORT_TOKEN:
        print(
            f"[MCP][auth][WARNING] The token {where} is shorter than {SHORT_TOKEN} characters. "
            "It works, but a short one can be guessed."
        )
    return token


def _create(path: Path) -> str:
    """Make a token and its file. The token that counts is the one in the file: another
    TouchDesigner that starts at the same time may have been quicker."""
    token = secrets.token_urlsafe(32)
    beside = path.with_name(f"{path.name}.{secrets.token_hex(4)}.new")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_new(beside, token)
        try:
            _put_if_none(beside, path, token)
        except FileExistsError:
            # The other one may still be writing. Or the file is there and stays empty.
            there = _read_patiently(path, READ_TRIES) or _fill_empty(path, token)
            if there != token:
                return there
    except OSError as exc:
        raise TokenFault(
            f"The token file {path} could not be created ({exc.strerror or type(exc).__name__}). "
            f"Set the {TOKEN_ENV} environment variable for TouchDesigner and the client instead."
        ) from exc
    finally:
        try:
            beside.unlink()
        except OSError:
            pass  # moved into place, or never written
    # Print only the PATH, never the value - the textport may be shared.
    print(
        f"[MCP][auth] API token created at {path} - the local MCP client "
        f"reads it automatically. For a remote client set {TOKEN_ENV}; see "
        f"MCP/COMM_LAYER.md."
    )
    return token


def _write_new(path: Path, token: str) -> None:
    """A new file for its owner only from the start (Mac and Linux; on Windows the rights
    of the user's folder protect it). FileExistsError when there is one."""
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "wb") as out:
        out.write(token.encode("ascii"))
        out.flush()
        os.fsync(out.fileno())


def _put_if_none(beside: Path, path: Path, token: str) -> None:
    """Give the finished file its name in one step. FileExistsError when the name is
    taken: a rename refuses that on Windows only, a hard link everywhere else."""
    try:
        (os.rename if os.name == "nt" else os.link)(beside, path)
    except FileExistsError:
        raise
    except OSError:  # a drive without hard links, or the new file is held for a moment
        _write_new(path, "")
        if _fill_empty(path, token) != token:
            raise FileExistsError(errno.EEXIST, "another one was quicker", str(path)) from None


def _fill_empty(path: Path, token: str) -> str:
    """Write the token into the file that is there and empty, and return the one it holds
    then: another TouchDesigner, or its owner, may have been quicker. One at a time gets to
    write, and looks again before it does."""
    for left in range(READ_TRIES - 1, -1, -1):
        with path.open("r+b", buffering=0) as file:
            try:
                with _held(file):
                    there = _read(path)
                    if not there:
                        os.chmod(path, 0o600)  # as a new one has it
                        file.seek(0)
                        file.truncate()  # it may hold a byte order mark
                        file.write(token.encode("ascii"))
                        os.fsync(file.fileno())
                    return there or token
            except BlockingIOError:
                if not left:
                    raise TokenFault(
                        f"Another TouchDesigner is writing the token file {path}. The next call "
                        "reads it again."
                    ) from None
        time.sleep(READ_WAIT)
        there = _read(path)
        if there:
            return there


@contextlib.contextmanager
def _held(file):
    """The open file is ours alone among those that ask here; BlockingIOError when another
    one has it. The system lets go of it too when the process ends. On a drive that knows no
    locks nobody waits, and looking again just before writing has to do."""
    try:
        _lock(file, True)
        held = True
    except (BlockingIOError, PermissionError) as exc:  # Windows says "Permission denied"
        raise BlockingIOError(errno.EAGAIN, "another TouchDesigner is writing it") from exc
    except OSError:
        held = False
    try:
        yield
    finally:
        if held:
            _lock(file, False)


def _lock(file, take: bool) -> None:
    if msvcrt:
        file.seek(LOCKED_BYTE)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK if take else msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB if take else fcntl.LOCK_UN)


def token_matches(provided: Optional[str]) -> bool:
    """Constant-time comparison of a provided token against the expected one.

    Fails closed: ``False`` if either side is missing/empty (including when there is
    no token to compare with and ``get_expected_token()`` is None). A request without a
    token is refused before the file is looked at.
    """
    if not provided:
        return False
    expected = get_expected_token()
    if not expected:
        return False
    # As bytes: compare_digest raises for text that is not ASCII.
    return hmac.compare_digest(
        str(provided).encode("utf-8", "surrogatepass"), str(expected).encode("utf-8")
    )


def token_from_request(request: Any) -> Optional[str]:
    """Extract the bearer token from a TD WebServer DAT request dict.

    TD exposes HTTP headers as top-level keys of ``request`` (not nested), but we
    also check a nested ``request['headers']`` dict defensively in case that
    convention differs across builds. Header lookup is case-insensitive.
    """
    raw = header_value(request, AUTH_HEADER)
    if not raw:
        return None
    raw = raw.strip()
    if raw.lower().startswith(BEARER_PREFIX):
        return raw[len(BEARER_PREFIX):].strip() or None
    # Tolerate a bare token with no scheme.
    return raw or None


def header_value(request: Any, name: str) -> Optional[str]:
    """One HTTP header of a TD WebServer DAT request dict (case-blind), or None."""
    if not isinstance(request, dict):
        return None
    target = name.lower()
    nested = request.get("headers")
    if isinstance(nested, dict):
        for key, value in nested.items():
            if isinstance(key, str) and key.lower() == target:
                return value if isinstance(value, str) else str(value)
    for key, value in request.items():
        if isinstance(key, str) and key.lower() == target:
            return value if isinstance(value, str) else str(value)
    return None
