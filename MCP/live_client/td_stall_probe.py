"""Why did TouchDesigner not answer? Ask Windows, from outside (ticket 09).

TouchDesigner's webserver runs on its single main thread, so when that thread is
stuck it cannot report why. This module looks from the live client's own process,
with the standard library only, and names the known reason:

    busy, blocked, dialog, minimized, cooking_off, unknown, closed, gone,
    dropped, not_running, not_listening, listening, other_program, cannot_look

Stages (which failure is explained): ``timeout`` (accepted, no answer in time),
``lost`` (the connection dropped during the call), ``connect`` (no connection
within the connect limit) and ``refused``.

Three parts:
  * ``_WinApi``: the Windows calls, behind one small seam (``_system()``).
  * ``classify(signals)``: pure; turns the signals into a verdict and a sentence.
  * ``diagnose(url, stage=...)``: joins the two. It never raises, and off Windows
    or for a remote ``TD_API_URL`` it answers ``cannot_look``.

It only looks: it never restores a window or sends TouchDesigner anything but a
no-op window message. It never reports the main window's title, process ids or
full paths.

``who_listens(url)`` answers another question with the same calls: which programs listen on the
port, and which of them do not run under this account (``port_check.py``).

By hand:  py -3.11 MCP/live_client/td_stall_probe.py [--url URL] [--stage STAGE]
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import socket
import struct
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

IDLE_CPU = 0.10   # cooking off measured 0.00-0.05; the lightest healthy TouchDesigner 0.16 (Perform mode)
BUSY_CPU = 0.90   # a busy script pins one core (1.00)
SAMPLE_S = 1.0    # the processor-use sample
NOOP_S = 1.0      # the no-op window message's limit
MAX_TITLES = 5
TITLE_CHARS = 80
DIALOG_CLASS = "#32770"
NOT_SAID = "Windows did not say which programs listen on the port"
STAGES = ("timeout", "refused", "lost", "connect")


@dataclass
class Diagnosis:
    verdict: str
    sentence: str
    signals: Dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# The Windows seam
# --------------------------------------------------------------------------- #
class _WinApi:
    """The Windows calls. Every one has restype/argtypes set; handles are closed."""

    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _GW_OWNER = 4
    _WM_NULL = 0x0000
    _SMTO_ABORTIFHUNG = 0x0002
    _ERROR_TIMEOUT = 1460
    _ERROR_INSUFFICIENT_BUFFER = 122
    _TCP_TABLE_OWNER_PID_LISTENER = 3
    _TOKEN_QUERY, _TOKEN_USER = 0x0008, 1
    _AF_INET, _AF_INET6 = 2, 23

    def __init__(self):
        import ctypes
        from ctypes import wintypes as W

        self._c, self._W = ctypes, W
        u = ctypes.WinDLL("user32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        p = ctypes.WinDLL("psapi", use_last_error=True)
        ip = ctypes.WinDLL("iphlpapi", use_last_error=True)
        a = ctypes.WinDLL("advapi32", use_last_error=True)
        self._WNDENUMPROC = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)

        def sig(fn, res, *args):
            fn.restype, fn.argtypes = res, list(args)
            return fn

        self._EnumWindows = sig(u.EnumWindows, W.BOOL, self._WNDENUMPROC, W.LPARAM)
        self._GetWindowThreadProcessId = sig(u.GetWindowThreadProcessId, W.DWORD,
                                             W.HWND, ctypes.POINTER(W.DWORD))
        self._IsWindowVisible = sig(u.IsWindowVisible, W.BOOL, W.HWND)
        self._IsIconic = sig(u.IsIconic, W.BOOL, W.HWND)
        self._IsHungAppWindow = sig(u.IsHungAppWindow, W.BOOL, W.HWND)
        self._GetWindow = sig(u.GetWindow, W.HWND, W.HWND, W.UINT)
        self._GetClassNameW = sig(u.GetClassNameW, ctypes.c_int, W.HWND, W.LPWSTR, ctypes.c_int)
        # InternalGetWindowText reads the stored title without sending the window
        # a message, so it cannot hang on a stuck TouchDesigner.
        self._InternalGetWindowText = sig(u.InternalGetWindowText, ctypes.c_int,
                                          W.HWND, W.LPWSTR, ctypes.c_int)
        self._SendMessageTimeoutW = sig(u.SendMessageTimeoutW, W.LPARAM, W.HWND, W.UINT,
                                        W.WPARAM, W.LPARAM, W.UINT, W.UINT,
                                        ctypes.POINTER(ctypes.c_size_t))
        self._OpenProcess = sig(k.OpenProcess, W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
        self._CloseHandle = sig(k.CloseHandle, W.BOOL, W.HANDLE)
        self._GetProcessTimes = sig(k.GetProcessTimes, W.BOOL, W.HANDLE,
                                    *[ctypes.POINTER(W.FILETIME)] * 4)
        self._QueryFullProcessImageNameW = sig(k.QueryFullProcessImageNameW, W.BOOL, W.HANDLE,
                                               W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD))
        self._EnumProcesses = sig(p.EnumProcesses, W.BOOL, ctypes.POINTER(W.DWORD), W.DWORD,
                                  ctypes.POINTER(W.DWORD))
        self._GetExtendedTcpTable = sig(ip.GetExtendedTcpTable, W.DWORD, ctypes.c_void_p,
                                        ctypes.POINTER(W.DWORD), W.BOOL, W.ULONG,
                                        ctypes.c_int, W.ULONG)

        self._GetCurrentProcess = sig(k.GetCurrentProcess, W.HANDLE)
        self._OpenProcessToken = sig(a.OpenProcessToken, W.BOOL, W.HANDLE, W.DWORD,
                                     ctypes.POINTER(W.HANDLE))
        self._GetTokenInformation = sig(a.GetTokenInformation, W.BOOL, W.HANDLE, ctypes.c_int,
                                        ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD))
        self._EqualSid = sig(a.EqualSid, W.BOOL, ctypes.c_void_p, ctypes.c_void_p)

    # -- processes --
    def _account(self, process):
        """The account a process runs under, as Windows' own record of it, or None. The record
        begins with a pointer into itself: keep it whole."""
        c, W = self._c, self._W
        token = W.HANDLE()
        if not self._OpenProcessToken(process, self._TOKEN_QUERY, c.byref(token)):
            return None
        try:
            size = W.DWORD()
            self._GetTokenInformation(token, self._TOKEN_USER, None, 0, c.byref(size))
            record = c.create_string_buffer(max(size.value, 1))
            ok = self._GetTokenInformation(token, self._TOKEN_USER, record, size, c.byref(size))
            return record if ok else None
        finally:
            self._CloseHandle(token)

    def own_account(self, pid: int) -> Optional[bool]:
        """Whether ``pid`` runs under the account of this process; None: cannot be read."""
        h = self._open(pid)
        if not h:
            return None
        try:
            theirs, ours = self._account(h), self._account(self._GetCurrentProcess())
        finally:
            self._CloseHandle(h)
        if theirs is None or ours is None:
            return None
        sid = [self._c.cast(r, self._c.POINTER(self._c.c_void_p))[0] for r in (theirs, ours)]
        return bool(self._EqualSid(*sid))

    def _open(self, pid: int):
        return self._OpenProcess(self._PROCESS_QUERY_LIMITED_INFORMATION, False, pid)

    def exe_name(self, pid: int) -> Optional[str]:
        """The program's file name only (never its folder), or None."""
        h = self._open(pid)
        if not h:
            return None
        try:
            size = self._W.DWORD(1024)
            buf = self._c.create_unicode_buffer(size.value)
            if not self._QueryFullProcessImageNameW(h, 0, buf, self._c.byref(size)):
                return None
            return buf.value.replace("/", "\\").rsplit("\\", 1)[-1] or None
        finally:
            self._CloseHandle(h)

    def _all_pids(self) -> List[int]:
        n = 4096
        while True:
            arr = (self._W.DWORD * n)()
            got = self._W.DWORD()
            if not self._EnumProcesses(arr, self._c.sizeof(arr), self._c.byref(got)):
                return []
            count = got.value // self._c.sizeof(self._W.DWORD)
            if count < n:
                return [int(x) for x in arr[:count] if x]
            n *= 2

    def touchdesigner_pids(self) -> List[int]:
        return [pid for pid in self._all_pids() if is_touchdesigner(self.exe_name(pid))]

    def cpu_seconds(self, pid: int) -> Optional[float]:
        h = self._open(pid)
        if not h:
            return None
        try:
            t = [self._W.FILETIME() for _ in range(4)]
            if not self._GetProcessTimes(h, *[self._c.byref(x) for x in t]):
                return None
            return sum((x.dwHighDateTime << 32 | x.dwLowDateTime) for x in t[2:]) / 1e7
        finally:
            self._CloseHandle(h)

    # -- the listening port --
    def _tcp_table(self, family: int) -> Optional[bytes]:
        size = self._W.DWORD(0)
        for _ in range(5):
            buf = self._c.create_string_buffer(max(size.value, 4))
            rc = self._GetExtendedTcpTable(buf, self._c.byref(size), False, family,
                                           self._TCP_TABLE_OWNER_PID_LISTENER, 0)
            if rc == 0:
                return buf.raw[:size.value] if size.value else buf.raw
            if rc != self._ERROR_INSUFFICIENT_BUFFER:
                return None
        return None

    def listening_pids(self, port: int) -> Optional[set]:
        """Owners of a listening socket on ``port`` (IPv4 and IPv6); None if unknown."""
        return self.listening(port)[0]

    def listening(self, port: int):
        """(``listening_pids``, whether Windows gave both of its lists: IPv4 and IPv6)."""
        found, given = set(), 0
        # MIB_TCPROW_OWNER_PID: state, laddr, lport, raddr, rport, pid (6 DWORDs).
        # MIB_TCP6ROW_OWNER_PID: laddr[16], scope, lport, raddr[16], scope, rport, state, pid.
        for family, row, port_at, pid_at in ((self._AF_INET, 24, 8, 20),
                                             (self._AF_INET6, 56, 20, 52)):
            raw = self._tcp_table(family)
            if raw is None or len(raw) < 4:
                continue
            given += 1
            (count,) = struct.unpack_from("<I", raw, 0)
            for i in range(count):
                off = 4 + i * row
                if off + row > len(raw):
                    break
                (lport,) = struct.unpack_from("<I", raw, off + port_at)
                (pid,) = struct.unpack_from("<I", raw, off + pid_at)
                if ((lport & 0xFF) << 8 | (lport >> 8) & 0xFF) == port:
                    found.add(int(pid))
        return found if given else None, given == 2

    # -- windows --
    def windows(self, pid: int) -> List[Dict[str, Any]]:
        """The visible top-level windows of ``pid``."""
        out: List[Dict[str, Any]] = []
        c, W = self._c, self._W

        def each(hwnd, _lparam):
            try:
                owner = W.DWORD()
                self._GetWindowThreadProcessId(hwnd, c.byref(owner))
                if owner.value == pid and self._IsWindowVisible(hwnd):
                    title = c.create_unicode_buffer(512)
                    cls = c.create_unicode_buffer(256)
                    self._InternalGetWindowText(hwnd, title, 512)
                    self._GetClassNameW(hwnd, cls, 256)
                    out.append(dict(hwnd=hwnd, cls=cls.value, title=title.value,
                                    minimized=bool(self._IsIconic(hwnd)),
                                    hung=bool(self._IsHungAppWindow(hwnd)),
                                    owned=bool(self._GetWindow(hwnd, self._GW_OWNER))))
            except Exception:
                pass
            return True

        self._EnumWindows(self._WNDENUMPROC(each), 0)
        return out

    def responds(self, hwnd, timeout_s: float) -> Optional[bool]:
        """Send the window a no-op message. True: it replied. False: no reply in
        time (or Windows already counts it hung). None: could not tell."""
        result = self._c.c_size_t(0)
        self._c.set_last_error(0)
        ok = self._SendMessageTimeoutW(hwnd, self._WM_NULL, 0, 0, self._SMTO_ABORTIFHUNG,
                                       int(timeout_s * 1000), self._c.byref(result))
        if ok:
            return True
        err = self._c.get_last_error()
        return False if err in (0, self._ERROR_TIMEOUT) else None

    monotonic = staticmethod(time.monotonic)
    sleep = staticmethod(time.sleep)


_REAL: Optional[_WinApi] = None


def _system():
    """The Windows seam, or None off Windows. Tests replace this."""
    global _REAL
    if sys.platform != "win32":
        return None
    if _REAL is None:
        _REAL = _WinApi()
    return _REAL


def is_touchdesigner(exe: Optional[str]) -> bool:
    name = (exe or "").lower()
    return name.endswith(".exe") and name.startswith(("touchdesigner", "touchplayer"))


# --------------------------------------------------------------------------- #
# Gathering the signals
# --------------------------------------------------------------------------- #
def _target(url: str):
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if not host or parts.scheme not in ("http", "https"):
        raise ValueError("not a URL")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return host, port


def on_this_computer(host: str) -> bool:
    """Whether ``host`` names this computer by itself: "localhost", a loopback address in any
    form, the address of all its interfaces, or its own name. No name server is asked."""
    name = host.rstrip(".").lower()
    if name in ("localhost", socket.gethostname().rstrip(".").lower()):
        return True
    try:
        address = ipaddress.ip_address(name.split("%", 1)[0])
    except ValueError:
        try:
            address = ipaddress.ip_address(socket.inet_aton(name))      # "127.1"
        except (OSError, ValueError):
            return False
    address = getattr(address, "ipv4_mapped", None) or address
    return address.is_loopback or address.is_unspecified


def port_of(url: str) -> int:
    return _target(url)[1]


@dataclass
class Listeners:
    """Who listens on a port of this computer. ``pids`` is None when Windows does not say;
    ``not_done`` says what is missing."""
    port: int
    not_done: str = ""
    pids: Optional[frozenset] = None
    names: List[Optional[str]] = field(default_factory=list)        # None: Windows gives no name
    strangers: List[Optional[str]] = field(default_factory=list)    # not under this account


def who_listens(url: str, system=None) -> Optional[Listeners]:
    """The programs that listen on the port of ``url``, or None off Windows. An account that
    cannot be read counts as another one."""
    host, port = _target(url)
    system = system if system is not None else _system()
    if system is None:
        return None
    if not on_this_computer(host):
        return Listeners(port, f"{host} is not known as this computer, and Windows names only "
                               "the programs of this one")
    pids, whole = system.listening(port)
    not_done = "" if whole else NOT_SAID
    if pids is None:
        return Listeners(port, not_done)
    named = {pid: system.exe_name(pid) for pid in sorted(pids)}
    return Listeners(port, not_done, frozenset(pids), list(named.values()),
                     [name for pid, name in named.items() if system.own_account(pid) is not True])


def gather_signals(url: str, stage: str = "timeout", system=None,
                   sample_s: float = SAMPLE_S) -> Dict[str, Any]:
    """Look at TouchDesigner from outside. Plain data, no ids, no main-window title."""
    host, port = _target(url)
    s: Dict[str, Any] = {"stage": stage, "port": port}
    if not on_this_computer(host):
        return dict(s, looked=False, why_not="TouchDesigner is on another machine")
    if system is None:
        return dict(s, looked=False, why_not="not Windows")

    tds = list(system.touchdesigner_pids())
    owners = system.listening_pids(port)
    s.update(looked=True, td_processes=len(tds), listener_known=owners is not None,
             listener=None, cpu=None, windows=[], responds=None)
    pid = None
    if owners:
        td_owners = [p for p in owners if p in tds]
        if td_owners:
            pid = td_owners[0]
            s["listener"] = system.exe_name(pid) or "TouchDesigner.exe"
        else:
            s["listener"] = system.exe_name(sorted(owners)[0]) or "another program"
            return s
    elif owners is None:
        if len(tds) > 1:
            return dict(s, looked=False,
                        why_not=f"could not tell which TouchDesigner owns port {port}")
        pid = tds[0] if tds else None

    if stage == "refused" or pid is None:
        return s

    t0 = system.monotonic()
    c0 = system.cpu_seconds(pid)
    wins = system.windows(pid)
    mains = [w for w in wins if not w.get("owned") and w.get("cls") != DIALOG_CLASS]
    if mains:
        s["responds"] = system.responds(mains[0]["hwnd"], NOOP_S)
    left = sample_s - (system.monotonic() - t0)
    if left > 0:
        system.sleep(left)
    c1 = system.cpu_seconds(pid)
    took = system.monotonic() - t0
    if c0 is not None and c1 is not None and took > 0:
        s["cpu"] = round((c1 - c0) / took, 2)
    s["windows"] = [dict(cls=w.get("cls", ""),
                         title=None if any(w is m for m in mains) else w.get("title", ""),
                         minimized=bool(w.get("minimized")), hung=bool(w.get("hung")),
                         owned=bool(w.get("owned")))
                    for w in wins]
    return s


# --------------------------------------------------------------------------- #
# The rule
# --------------------------------------------------------------------------- #
_WAIT = "Wait, then call `get_td_info` once."


def _num(x: float) -> str:
    return f"{x:.2f}"


def _clean_title(title: Optional[str]) -> str:
    text = " ".join(str(title or "").split()).replace('"', "'")
    if len(text) > TITLE_CHARS:
        text = text[:TITLE_CHARS - 3] + "..."
    return f'"{text}"' if text else "(no title)"


def _titles(extras: List[Dict[str, Any]]) -> str:
    names = [_clean_title(w.get("title")) + (" (dialog)" if w.get("cls") == DIALOG_CLASS else "")
             for w in extras[:MAX_TITLES]]
    more = len(extras) - MAX_TITLES
    text = ", ".join(names)
    return text + (f", and {more} more" if more > 0 else "")


def classify(signals: Dict[str, Any]) -> Diagnosis:
    """Pure: signals in, a verdict and one plain sentence out."""
    s = signals
    port = s.get("port", 9981)

    def out(verdict, sentence):
        return Diagnosis(verdict, sentence, dict(s))

    if not s.get("looked"):
        return out("cannot_look", f"(Could not look at TouchDesigner from here: "
                                  f"{s.get('why_not') or 'unknown reason'}.)")
    if s.get("answered"):
        return out("answers", "TouchDesigner answers.")

    stage = s.get("stage", "timeout")
    listener = s.get("listener")
    other = bool(listener) and not is_touchdesigner(listener)
    tds = s.get("td_processes")
    # timeout and lost: something DID listen when the call began.
    if tds and stage in ("timeout", "lost") and s.get("listener_known") and (
            not listener or other):
        return out("gone",
                   f"Nothing listens on port {port} any more. Either the TouchDesigner that "
                   "held this connection closed or crashed, so unsaved work may be lost (a "
                   "TouchDesigner that is still open can be another one), or its webserver "
                   "component was removed or had its cooking switched off. Ask the user to "
                   "look.")
    if other:
        return out("other_program", f"Port {port} belongs to {listener}, not TouchDesigner.")
    if not tds:
        if stage in ("refused", "connect"):
            return out("not_running", "No TouchDesigner process is running.")
        return out("closed", "TouchDesigner closed or crashed during the call, so unsaved "
                             "work may be lost. Ask the user to reopen the project.")
    if s.get("listener_known") and not listener:
        return out("not_listening",
                   f"TouchDesigner is running, but nothing listens on port {port}. It may "
                   "still be starting; otherwise the open project has no working webserver "
                   "component, or cooking is switched off on it.")
    if stage == "refused":
        if not s.get("listener_known"):
            return out("cannot_look", f"(Could not look at TouchDesigner from here: could "
                                      f"not read which program owns port {port}.)")
        return out("listening", f"TouchDesigner listens on port {port} now; it may have "
                                "just started. Call `get_td_info` once.")

    found = _by_windows(s, out)
    if stage == "lost" and found.verdict not in ("busy", "blocked", "minimized"):
        return out("dropped", "TouchDesigner is still running and listening, but it dropped "
                              "this connection. Call `get_td_info` once to see whether it "
                              "answers.")
    return found


def _by_windows(s: Dict[str, Any], out) -> Diagnosis:
    """The window and processor part of the rule, for a TouchDesigner that listens."""
    wins = s.get("windows") or []
    mains = [w for w in wins if not w.get("owned") and w.get("cls") != DIALOG_CLASS]
    extras = [w for w in wins if w.get("owned") or w.get("cls") == DIALOG_CLASS]
    if not mains:
        return out("cannot_look", "(Could not look at TouchDesigner from here: no "
                                  "TouchDesigner window is visible from this session.)")

    cpu = s.get("cpu")
    responds = s.get("responds")
    not_handling = any(w.get("hung") for w in mains) or responds is False
    all_min = all(w.get("minimized") for w in mains)
    some_min = any(w.get("minimized") for w in mains)
    idle = cpu is not None and cpu < IDLE_CPU
    full = cpu is not None and cpu >= BUSY_CPU

    # 1. The main thread is not handling its window messages.
    if not_handling:
        if idle:
            return out("blocked",
                       "TouchDesigner is not handling its window messages and is using almost "
                       f"no processor time ({_num(cpu)} of a core), so it is frozen or waiting "
                       "for something (a file, a device, the network). It may recover by "
                       "itself. Ask the user to look at it.")
        if full:
            load = f"and is using a full processor core ({_num(cpu)} of a core)"
        elif cpu is not None:
            load = f"and is using {_num(cpu)} of a processor core"
        else:
            load = ""
        sep = " " if load else ""
        return out("busy", f"TouchDesigner is not handling its window messages{sep}{load}, "
                           f"so its main thread is busy with a long script or cook. {_WAIT}")

    # 2. Minimized.
    if all_min or (some_min and idle):
        if len(mains) == 1:
            text = ("The TouchDesigner window is minimized, and a minimized TouchDesigner "
                    "stops cooking. Ask the user to restore the window.")
        elif all_min:
            text = (f"All {len(mains)} TouchDesigner windows are minimized, and a minimized "
                    "TouchDesigner stops cooking. Ask the user to restore them.")
        else:
            text = ("One of the TouchDesigner windows is minimized and TouchDesigner is using "
                    f"almost no processor time ({_num(cpu)} of a core), so it has most likely "
                    "stopped cooking. Ask the user to restore the window.")
        return out("minimized", text)

    # 3. A full core while the window still replies.
    if full and (responds is None or not extras):
        return out("busy", f"TouchDesigner is using a full processor core ({_num(cpu)} of a "
                           f"core), so its main thread is most likely busy with a long script "
                           f"or cook. {_WAIT}")
    if full:
        return out("dialog",
                   "TouchDesigner is handling its window messages but is using a full "
                   f"processor core ({_num(cpu)} of a core), and it has these extra windows "
                   f"open: {_titles(extras)}. One of them may be a dialog a script opened; "
                   "TouchDesigner will not answer until that dialog is closed. Or it is busy "
                   "with a long cook. Floating viewers and panes also show up here and do no "
                   "harm. Ask the user to look for a dialog and close it.")

    # 4. Cooking off.
    if idle:
        return out("cooking_off",
                   "TouchDesigner is running, is not minimized and is not busy, but it is "
                   f"using almost no processor time ({_num(cpu)} of a core). Cooking is most "
                   "likely switched off (the power button). Ask the user to switch it back on.")

    # 5. Extra windows.
    if extras:
        if some_min:
            lead = ("TouchDesigner is not busy or switched off, one of its windows is "
                    "minimized but not all, and it has")
        else:
            lead = "TouchDesigner is not busy, minimized or switched off, and it has"
        return out("dialog",
                   f"{lead} these extra windows open: {_titles(extras)}. One of them may be a "
                   "dialog a script opened. TouchDesigner will not answer until that dialog "
                   "is closed. Floating viewers and panes also show up here and do no harm. "
                   "Ask the user to close the dialog.")

    # 6. Nothing explains it.
    parts = [f"{_num(cpu)} of a core" if cpu is not None else "processor use unknown"]
    if some_min:
        parts.append("one of its windows minimized")
    parts.append("no extra windows")
    return out("unknown", f"TouchDesigner is running normally as far as Windows can tell "
                          f"({', '.join(parts)}), yet it does not answer. This is not one of "
                          "the known causes; tell the user.")


def diagnose(url: str, stage: str = "timeout", system=None,
             sample_s: float = SAMPLE_S) -> Diagnosis:
    """Look and classify. Never raises: a failed look is ``cannot_look``."""
    try:
        if system is None:
            system = _system()
        return classify(gather_signals(url, stage=stage, system=system, sample_s=sample_s))
    except Exception as exc:  # the check must never make a failure worse
        return classify({"stage": stage, "looked": False,
                         "why_not": f"the check failed ({type(exc).__name__})"})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Why does TouchDesigner not answer? Looks only.")
    ap.add_argument("--url", default=os.environ.get("TD_API_URL", "http://127.0.0.1:9981"))
    ap.add_argument("--stage", choices=STAGES, default="timeout",
                    help="timeout (default), refused, or lost: which failure to explain")
    args = ap.parse_args(argv)
    t0 = time.monotonic()
    d = diagnose(args.url, stage=args.stage)
    print(json.dumps({"verdict": d.verdict, "sentence": d.sentence, "signals": d.signals,
                      "took_s": round(time.monotonic() - t0, 2)}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
