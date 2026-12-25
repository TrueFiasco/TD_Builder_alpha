"""The local-only lock of the live bridge (``TD_BUILDER_LIVE_LOCAL_ONLY``): the
policy in ``MCP/td-webserver/modules/utils/net_policy.py``.

No TouchDesigner needed. The module is standard library only and is loaded by
file path. The lock through the real controller and the callbacks DAT is covered
in ``test_webserver_standalone_boot.py`` (child processes).

The shapes used here were measured on TouchDesigner 2025.33070 (2026-12-18):
``request['clientAddress']`` is ``ip:port``; a blank Local Address listens on
``0.0.0.0`` and ``127.0.0.1`` moves the socket there.
"""
from __future__ import annotations

import importlib.util
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
NET_POLICY = REPO / "MCP" / "td-webserver" / "modules" / "utils" / "net_policy.py"


def _load():
    spec = importlib.util.spec_from_file_location("td_net_policy_under_test", NET_POLICY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


policy = _load()

LOCAL = "127.0.0.1:53548"
NETWORK = "192.168.1.20:53549"


@pytest.fixture(autouse=True)
def lock_off(monkeypatch):
    """Every test starts with the variable unset, whatever the machine has."""
    monkeypatch.delenv(policy.LOCAL_ONLY_ENV, raising=False)


@pytest.fixture
def lock_on(monkeypatch):
    monkeypatch.setenv(policy.LOCAL_ONLY_ENV, "1")


# --------------------------------------------------------------------------
# The variable
# --------------------------------------------------------------------------

def test_the_variable_name_is_the_documented_one():
    assert policy.LOCAL_ONLY_ENV == "TD_BUILDER_LIVE_LOCAL_ONLY"


def test_unset_means_off():
    assert policy.local_only_enabled() is False


@pytest.mark.parametrize("value,expected", [
    ("1", True), ("true", True), (" YES ", True), ("On", True),
    ("0", False), ("", False), ("no", False), ("off", False), ("2", False),
])
def test_values_that_switch_the_lock_on(monkeypatch, value, expected):
    monkeypatch.setenv(policy.LOCAL_ONLY_ENV, value)
    assert policy.local_only_enabled() is expected


def test_the_variable_is_read_on_every_call(monkeypatch):
    assert policy.caller_denial(NETWORK) is None
    monkeypatch.setenv(policy.LOCAL_ONLY_ENV, "1")
    assert policy.caller_denial(NETWORK) is not None


# --------------------------------------------------------------------------
# Which addresses and names are this machine
# --------------------------------------------------------------------------

@pytest.mark.parametrize("address", [
    "127.0.0.1", "127.0.0.1:53548", " 127.0.0.1:53548 ", "127.8.9.10:1",
    "::1", "[::1]", "[::1]:9981", "::ffff:127.0.0.1", "[::ffff:127.0.0.1]:80",
])
def test_loopback_addresses(address):
    assert policy.is_loopback(address) is True


@pytest.mark.parametrize("address", [
    "192.168.1.20:53549", "10.0.0.5", "0.0.0.0", "0.0.0.0:9981", "::",
    "[fe80::1%eth0]:80", "::ffff:192.168.1.20",
    "localhost",                      # a name is not an address
    "127.0.0.1.evil.example", "127.0.0.1x", "evil.example:80", "[::1",
    "", "   ", None, 5, b"127.0.0.1",
])
def test_everything_else_is_not_loopback(address):
    assert policy.is_loopback(address) is False


@pytest.mark.parametrize("host", [
    "127.0.0.1:9981", "127.0.0.1", "localhost:9981", "LOCALHOST", "localhost.", "[::1]:9981",
])
def test_host_headers_that_name_this_machine(host):
    assert policy.names_this_machine(host) is True


@pytest.mark.parametrize("host", [
    "192.168.1.20:9981", "evil.example:9981", "localhost.evil.example", "td-machine", "", None,
])
def test_host_headers_that_do_not(host):
    assert policy.names_this_machine(host) is False


# --------------------------------------------------------------------------
# caller_denial
# --------------------------------------------------------------------------

@pytest.mark.parametrize("client,origin,host", [
    (NETWORK, None, None),
    (None, None, None),
    (LOCAL, "http://evil.example", None),
    (LOCAL, None, "evil.example:9981"),
])
def test_without_the_lock_nothing_is_refused(client, origin, host):
    assert policy.caller_denial(client, origin=origin, host=host) is None


@pytest.mark.parametrize("host", [None, "", "127.0.0.1:9981", "localhost:9981"])
def test_the_lock_lets_a_caller_on_this_machine_through(lock_on, host):
    assert policy.caller_denial(LOCAL, origin=None, host=host) is None
    assert policy.caller_denial(LOCAL, origin="", host=host) is None


def test_the_lock_refuses_a_caller_on_another_machine(lock_on):
    said = policy.caller_denial(NETWORK, host="192.168.1.20:9981")
    assert said.startswith("Forbidden")
    assert policy.LOCAL_ONLY_ENV in said and "192.168.1.20:53549" in said


@pytest.mark.parametrize("client", [None, "", "   ", 5, "garbage"])
def test_the_lock_refuses_a_caller_it_cannot_place(lock_on, client):
    said = policy.caller_denial(client)
    assert said and policy.LOCAL_ONLY_ENV in said
    if not isinstance(client, str) or not client.strip():
        assert "not known" in said


def test_the_lock_refuses_a_web_page(lock_on):
    said = policy.caller_denial(LOCAL, origin="http://evil.example", host="127.0.0.1:9981")
    assert said and "Origin" in said


def test_the_lock_refuses_a_request_addressed_to_another_name(lock_on):
    said = policy.caller_denial(LOCAL, host="rebind.evil.example:9981")
    assert said and "rebind.evil.example:9981" in said and "127.0.0.1" in said


# --------------------------------------------------------------------------
# bind_denial: with the lock on, only a server that listens on this computer's own
# address answers
# --------------------------------------------------------------------------

def _servers():
    """{what: a Web Server DAT that does not listen on this computer's own address}"""
    return {"every interface": _Dat(""), "another address": _Dat("192.168.1.20"),
            "an expression": _Dat("127.0.0.1", driven="192.168.1.20"),
            "no such parameter": _Dat(has_par=False), "a failing parameter": _Dat(broken=True),
            "no DAT": None}


@pytest.mark.parametrize("server", ["every interface", "another address", "an expression",
                                    "no such parameter", "a failing parameter", "no DAT"])
def test_with_the_lock_on_a_server_on_another_address_answers_nobody(monkeypatch, server):
    assert policy.bind_denial(_servers()[server]) is None               # the lock is off
    monkeypatch.setenv(policy.LOCAL_ONLY_ENV, "1")
    said, hint = policy.bind_denial(_servers()[server])
    assert said.startswith("Forbidden") and policy.LOCAL_ONLY_ENV in said
    assert "Local Address" in said and "remove the variable" in hint
    # What to set, only where there is something to set.
    assert ("to 127.0.0.1" in hint) is (server != "no such parameter")
    assert ("newer TouchDesigner" in hint) is (server == "no such parameter")


def test_with_the_lock_on_a_server_on_this_computers_own_address_answers(lock_on):
    for dat in (_Dat("127.0.0.1"), _Dat("::1"), _Dat("", driven="127.0.0.1")):
        assert policy.bind_denial(dat) is None


@pytest.mark.parametrize("address", [
    "127.0.0.1:9981", "127.0.0.1%x", "[127.0.0.1]junk", "[127.0.0.1]", "[::1]", "::1%1",
    "::ffff:127.0.0.1", " 127.0.0.1", "localhost"])
def test_with_the_lock_on_only_a_bare_address_counts_as_this_computers_own(lock_on, address):
    assert policy.bind_denial(_Dat("", driven=address)) is not None
    typed = _Dat(address)
    assert policy.apply_bind(typed)["changed"] is True
    assert typed.par.localaddress.val == "127.0.0.1" and policy.bind_denial(typed) is None


def test_while_the_server_moves_the_bridge_answers_nobody(monkeypatch):
    assert policy.bind_denial(_Dat("127.0.0.1"), moving=True) is None   # the lock is off
    monkeypatch.setenv(policy.LOCAL_ONLY_ENV, "1")
    said, hint = policy.bind_denial(_Dat("127.0.0.1"), moving=True)
    assert said.startswith("Forbidden") and "moving to 127.0.0.1" in said
    assert "again" in hint


def test_the_hint_names_the_variable_and_the_way_in():
    assert policy.LOCAL_ONLY_ENV in policy.DENIAL_HINT
    assert "127.0.0.1" in policy.DENIAL_HINT and "SSH tunnel" in policy.DENIAL_HINT


# --------------------------------------------------------------------------
# apply_bind: the Web Server DAT's Local Address parameter
# --------------------------------------------------------------------------

class _Par:
    def __init__(self, value="", driven=None, broken=False, mode=None):
        self._val, self._driven, self._broken = value, driven, broken
        self.mode = types.SimpleNamespace(
            name=mode or ("CONSTANT" if driven is None else "EXPRESSION"))
        self.writes = []

    @property
    def val(self):
        return self._val

    @val.setter
    def val(self, value):
        self.writes.append(value)
        self._val = value

    def eval(self):
        if self._broken:
            raise RuntimeError("cook error")
        # An expression drives the parameter: the constant value is ignored.
        return self._driven if self._driven is not None else self._val


class _Dat:
    """Stand-in for a Web Server DAT: the parameter and the operator's storage."""

    def __init__(self, address="", has_par=True, **par_kw):
        self.par = types.SimpleNamespace()
        if has_par:
            self.par.localaddress = _Par(address, **par_kw)
        self.storage = {}

    def store(self, key, value):
        self.storage[key] = value

    def fetch(self, key, default=None, search=True, storeDefault=False):
        return self.storage.get(key, default)

    def unstore(self, *keys):
        for key in keys:
            self.storage.pop(key, None)


def test_lock_on_binds_a_blank_address_to_this_machine(lock_on):
    dat = _Dat("")
    status = policy.apply_bind(dat)
    assert dat.par.localaddress.val == "127.0.0.1"
    assert status == {"lock": True, "listen": "loopback", "address": "127.0.0.1",
                      "changed": True, "why": None}
    assert dat.storage == {policy.BIND_MARK: ""}


def test_lock_on_remembers_an_address_the_user_chose(lock_on):
    dat = _Dat("192.168.1.20")
    assert policy.apply_bind(dat)["changed"] is True
    assert dat.par.localaddress.val == "127.0.0.1"
    assert dat.storage == {policy.BIND_MARK: "192.168.1.20"}


def test_lock_on_leaves_an_address_that_is_already_this_machine(lock_on):
    dat = _Dat("127.0.0.1")
    status = policy.apply_bind(dat)
    assert status["listen"] == "loopback" and status["changed"] is False
    assert dat.par.localaddress.writes == [] and dat.storage == {}


def test_lock_on_twice_changes_nothing_the_second_time(lock_on):
    dat = _Dat("")
    policy.apply_bind(dat)
    again = policy.apply_bind(dat)
    assert again["changed"] is False and again["listen"] == "loopback"
    assert dat.par.localaddress.writes == ["127.0.0.1"]
    assert dat.storage == {policy.BIND_MARK: ""}


def test_lock_on_skips_a_build_without_the_parameter(lock_on):
    dat = _Dat(has_par=False)
    status = policy.apply_bind(dat)
    assert status["why"] == "no_parameter" and status["changed"] is False
    assert status["listen"] == "unknown" and dat.storage == {}
    said = policy.describe(status)
    assert "no Local Address parameter" in said and "403" in said


def test_lock_on_without_a_dat_does_not_raise(lock_on):
    status = policy.apply_bind(None)
    assert status["why"] == "no_dat" and status["changed"] is False


@pytest.mark.parametrize("mode", ["EXPRESSION", "BIND", "EXPORT"])
def test_lock_on_leaves_an_address_that_something_drives_and_says_so(lock_on, mode):
    """The component's own Local Address drives the DAT's: the lock writes nothing over it."""
    dat = _Dat("", driven="192.168.1.20", mode=mode)
    status = policy.apply_bind(dat)
    assert status["why"] == "not_settable" and status["changed"] is False
    assert status["listen"] == "other" and dat.storage == {}
    assert dat.par.localaddress.writes == []
    said = policy.describe(status)
    assert "every request is refused with 403" in said and "other machines" not in said


def test_a_failing_parameter_never_raises(lock_on):
    status = policy.apply_bind(_Dat("", broken=True))
    assert status["changed"] is False and "RuntimeError" in status["why"]
    assert policy.describe(status)


def test_lock_off_never_writes_an_unmarked_parameter():
    for address, listen in (("", "all"), ("127.0.0.1", "loopback"), ("192.168.1.20", "other")):
        dat = _Dat(address)
        status = policy.apply_bind(dat)
        assert status == {"lock": False, "listen": listen, "address": address,
                          "changed": False, "why": None}
        assert dat.par.localaddress.writes == [] and dat.storage == {}


@pytest.mark.parametrize("previous", ["", "192.168.1.20"])
def test_lock_off_puts_back_what_the_lock_replaced(monkeypatch, previous):
    dat = _Dat(previous)
    monkeypatch.setenv(policy.LOCAL_ONLY_ENV, "1")
    policy.apply_bind(dat)
    monkeypatch.delenv(policy.LOCAL_ONLY_ENV)
    status = policy.apply_bind(dat)
    assert dat.par.localaddress.val == previous
    assert status["changed"] is True and status["address"] == previous
    assert dat.storage == {}


def test_lock_off_leaves_an_address_changed_since_the_lock(monkeypatch):
    dat = _Dat("")
    monkeypatch.setenv(policy.LOCAL_ONLY_ENV, "1")
    policy.apply_bind(dat)
    dat.par.localaddress.val = "10.0.0.5"          # the user picked another one since
    monkeypatch.delenv(policy.LOCAL_ONLY_ENV)
    status = policy.apply_bind(dat)
    assert dat.par.localaddress.val == "10.0.0.5"
    assert status["changed"] is False and status["listen"] == "other"
    assert dat.storage == {}                        # the stale mark is gone


def test_lock_off_on_a_build_without_the_parameter_is_quiet():
    status = policy.apply_bind(_Dat(has_par=False))
    assert status["changed"] is False and status["why"] == "no_parameter"
    assert "open to the network" in policy.describe(status)


# --------------------------------------------------------------------------
# describe: what the textport says
# --------------------------------------------------------------------------

def test_the_textport_line_for_each_state(monkeypatch):
    open_line = policy.describe(policy.apply_bind(_Dat("")))
    assert "open to the network" in open_line and f"{policy.LOCAL_ONLY_ENV}=1" in open_line
    typed = policy.describe(policy.apply_bind(_Dat("127.0.0.1")))
    assert "127.0.0.1 only" in typed and "Local Address" in typed
    other = policy.describe(policy.apply_bind(_Dat("192.168.1.20")))
    assert "192.168.1.20" in other and f"{policy.LOCAL_ONLY_ENV}=1" in other
    monkeypatch.setenv(policy.LOCAL_ONLY_ENV, "1")
    locked = policy.describe(policy.apply_bind(_Dat("")))
    assert locked.startswith("local only") and "127.0.0.1" in locked
    assert "other machines cannot connect" in locked
