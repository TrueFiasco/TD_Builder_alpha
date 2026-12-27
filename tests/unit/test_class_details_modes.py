"""``get_td_class_details`` answers with a class's own members by default.

One call for ``containerCOMP`` used to return about 80,000 characters, about 95 %
of them members inherited from ``PanelCOMP``/``COMP``/``OP`` with no word of where
they come from. It now takes a ``mode``, following ``get_td_classes``:

* ``own`` (default): the members the class defines itself, the chain of classes it
  inherits from (the real Python MRO, so an operator class that inherits another
  operator's class shows both) and a line saying how to get the rest;
* ``chain``: every member, names only, grouped under the class that defines it;
* ``full``: the old answer, cut at the answer limit.

An older webserver ignores ``mode`` and sends everything: the client still keeps the
answer under the limit and says so.

Seams: ``TouchDesignerApiService.get_td_python_class_details`` with a faked ``td``
holding plain Python classes; the HTTP handler with a stubbed service; the client
handler with a faked HTTP client.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sys
import types
from unittest import mock

import httpx
import pytest
from live_fakes import neighbours_of_the_handlers

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_API_SERVICE_PY = os.path.join(_MODULES_DIR, "mcp", "services", "api_service.py")
_HANDLERS_PY = os.path.join(_MODULES_DIR, "mcp", "controllers", "generated_handlers.py")
_LIVE_PY = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py")


def _load_api_service():
    if str(_MODULES_DIR) not in sys.path:
        sys.path.append(str(_MODULES_DIR))
    sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    spec = importlib.util.spec_from_file_location(
        "td_webserver_api_service_class_details", _API_SERVICE_PY
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


api = _load_api_service()


# ---- a small class tree shaped like TouchDesigner's --------------------------

class OP:
    """Base operator."""

    def cook(self):
        """Cook the operator."""

    def destroy(self):
        """Destroy the operator."""

    @property
    def name(self):
        """The operator's name."""
        return ""


class COMP(OP):
    """A component."""

    def create(self):
        """Create a child."""

    @property
    def children(self):
        """Child operators."""
        return []


class PanelCOMP(COMP):
    """A panel component."""

    @property
    def panel(self):
        """Panel values."""
        return None


class containerCOMP(PanelCOMP):
    """The Container COMP."""

    # Plain class values, as TouchDesigner's operator classes carry them.
    OPType = "containerCOMP"
    minInputs = 0
    isFilter = False
    aspect = 1.5
    icon = None
    supported = ("win", "mac")
    label = "L" * 500

    def click(self):
        """Simulate a click."""

    def clickChild(self):
        """Click a child panel."""


class TOP(OP):
    """A texture operator."""

    @property
    def width(self):
        """Width in pixels."""
        return 0

    def cook(self):
        """Cook the TOP (overrides OP.cook)."""


class moviefileinTOP(TOP):
    """Movie File In TOP."""

    def preload(self):
        """Preload frames."""


class pointfileinTOP(moviefileinTOP):
    """Point File In TOP."""


_FAKE_TD = types.SimpleNamespace(
    OP=OP, COMP=COMP, PanelCOMP=PanelCOMP, containerCOMP=containerCOMP,
    TOP=TOP, moviefileinTOP=moviefileinTOP, pointfileinTOP=pointfileinTOP,
    tdu=types.SimpleNamespace(clamp=lambda v: v, version="1"),
)


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(api, "td", _FAKE_TD)
    return api.TouchDesignerApiService()


def _names(members):
    return sorted(m["name"] if isinstance(m, dict) else m for m in members)


# ---- service -----------------------------------------------------------------

def test_default_is_own_members_and_the_chain(service):
    r = service.get_td_python_class_details("containerCOMP")
    assert r["success"] is True, r.get("error")
    d = r["data"]
    assert d["mode"] == "own"
    assert _names(d["methods"]) == ["click", "clickChild"]
    assert _names(d["properties"]) == ["OPType", "aspect", "icon", "isFilter", "label",
                                       "minInputs", "supported"]
    assert d["inherits"] == ["PanelCOMP", "COMP", "OP"]
    assert d["methods"][0]["description"]
    # How to get the rest, with the count of what is not shown.
    assert d["inherited_count"] == 6
    assert "mode='chain'" in d["more"] and "mode='full'" in d["more"]


def test_operator_class_inheriting_another_operators_class(service):
    d = service.get_td_python_class_details("pointfileinTOP")["data"]
    assert d["inherits"] == ["moviefileinTOP", "TOP", "OP"]
    assert d["methods"] == [] and d["properties"] == []


def test_chain_groups_every_member_under_its_defining_class_names_only(service):
    d = service.get_td_python_class_details("pointfileinTOP", mode="chain")["data"]
    assert d["mode"] == "chain"
    groups = {g["class"]: g for g in d["members_by_class"]}
    assert [g["class"] for g in d["members_by_class"]] == [
        "pointfileinTOP", "moviefileinTOP", "TOP", "OP"]
    assert groups["moviefileinTOP"]["methods"] == ["preload"]
    # An override is listed once, under the most derived class that defines it.
    assert groups["TOP"]["methods"] == ["cook"]
    assert "cook" not in groups["OP"]["methods"]
    assert groups["TOP"]["properties"] == ["width"]
    assert groups["OP"]["methods"] == ["destroy"] and groups["OP"]["properties"] == ["name"]
    assert "description" not in json.dumps(d["members_by_class"])


def test_full_is_the_old_answer(service):
    d = service.get_td_python_class_details("containerCOMP", mode="full")["data"]
    assert d["mode"] == "full"
    assert _names(d["methods"]) == ["click", "clickChild", "cook", "create", "destroy"]
    assert "children" in _names(d["properties"]) and "panel" in _names(d["properties"])
    assert all("description" in m for m in d["methods"])


def test_a_module_has_no_chain_and_all_its_members_are_its_own(service):
    d = service.get_td_python_class_details("tdu")["data"]
    assert d["inherits"] == []
    assert _names(d["methods"]) + _names(d["properties"]) == ["clamp", "version"]


def test_unknown_mode_is_refused_in_words(service):
    r = service.get_td_python_class_details("OP", mode="everything")
    assert r["success"] is False
    assert "own" in r["error"] and "chain" in r["error"] and "full" in r["error"]


# ---- HTTP handler --------------------------------------------------------------

def _load_handlers(monkeypatch, seen):
    if str(_MODULES_DIR) not in sys.path:
        sys.path.append(str(_MODULES_DIR))

    class _Svc:
        def get_td_python_class_details(self, class_name, mode="own"):
            seen.append((class_name, mode))
            return {"success": True}

    for name, attrs in (("mcp.services", {}),
                        ("mcp.services.api_service", {"api_service": _Svc()})):
        m = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(m, k, v)
        monkeypatch.setitem(sys.modules, name, m)
    neighbours_of_the_handlers()
    spec = importlib.util.spec_from_file_location("td_generated_handlers_class_modes", _HANDLERS_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_handler_passes_the_mode_and_defaults_to_own(monkeypatch):
    seen = []
    h = _load_handlers(monkeypatch, seen)
    h.get_td_python_class_details(className="OP")
    h.get_td_python_class_details(className="OP", mode="Chain ")
    h.get_td_python_class_details(className="OP", mode="full")
    assert seen == [("OP", "own"), ("OP", "chain"), ("OP", "full")]
    r = h.get_td_python_class_details(className="OP", mode="all")
    assert r["success"] is False and "own" in r["error"]


def test_openapi_lists_the_mode():
    schema = json.loads(open(os.path.join(
        _MODULES_DIR, "td_server", "openapi_server", "openapi", "openapi.yaml"),
        encoding="utf-8").read())
    params = schema["paths"]["/api/td/classes/{className}"]["get"]["parameters"]
    mode = next(p for p in params if p["name"] == "mode")
    assert mode["in"] == "query"
    assert mode["schema"]["enum"] == ["own", "chain", "full"]
    assert mode["schema"]["default"] == "own"


# ---- client --------------------------------------------------------------------

def _load_live():
    spec = importlib.util.spec_from_file_location("td_live_client_class_modes", _LIVE_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


live = _load_live()


class _Client:
    def __init__(self, data, sent):
        self.data, self.sent = data, sent

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def get(self, endpoint, params=None):
        self.sent.append((endpoint, params))
        return httpx.Response(200, json={"success": True, "data": self.data})


def _call(monkeypatch, args, data):
    sent = []
    monkeypatch.setattr(live, "TDClient", lambda **kw: _Client(data, sent))
    text = asyncio.run(live.get_td_class_details({"class_name": "containerCOMP", **args}))[0].text
    return text, sent


def _old_answer(n_members=220, desc_len=360):
    """The flattened answer an older webserver sends: about 80 KB for 220 members."""
    members = [{"name": f"member{i}", "description": "x" * desc_len, "type": "method_descriptor"}
               for i in range(n_members)]
    return {"name": "containerCOMP", "type": "class", "description": "The Container COMP.",
            "methods": members[: n_members // 2], "properties": members[n_members // 2:]}


def test_client_asks_for_own_by_default(monkeypatch):
    own = {"name": "containerCOMP", "mode": "own", "inherits": ["PanelCOMP", "COMP", "OP"],
           "methods": [{"name": "click", "description": "Simulate a click.", "type": "f"}],
           "properties": [], "inherited_count": 218, "more": "218 inherited members not shown"}
    text, sent = _call(monkeypatch, {}, own)
    assert sent[0][1] == {"mode": "own"}
    assert "PanelCOMP" in text and "click" in text and "218 inherited" in text


def test_client_passes_chain_and_full(monkeypatch):
    for mode in ("chain", "full"):
        _, sent = _call(monkeypatch, {"mode": mode}, {"mode": mode, "methods": [], "properties": []})
        assert sent[0][1] == {"mode": mode}


def test_full_is_cut_at_the_answer_limit_and_says_how_to_ask_for_less(monkeypatch):
    data = {**_old_answer(), "mode": "full"}
    assert len(json.dumps(data, indent=2)) > 70_000
    text, _ = _call(monkeypatch, {"mode": "full"}, data)
    assert len(text.encode("utf-8")) <= live.ANSWER_MAX_BYTES
    assert "bytes were cut" in text
    assert "mode='own'" in text or "mode='chain'" in text
    assert "script" not in text.split("bytes were cut")[-1]


@pytest.mark.parametrize("mode", [None, "own", "chain"])
def test_an_older_webserver_still_answers_under_the_limit_and_says_so(monkeypatch, mode):
    args = {} if mode is None else {"mode": mode}
    text, _ = _call(monkeypatch, args, _old_answer())  # no "mode": ignored by the server
    assert len(text.encode("utf-8")) <= live.ANSWER_MAX_BYTES
    assert "older webserver" in text.lower()
    # The names survive even when the descriptions do not fit.
    assert "member0" in text and "member219" in text


def test_tool_schema_offers_the_three_modes_with_own_default():
    tool = next(t for t in live.TD_LIVE_TOOLS if t.name == "get_td_class_details")
    mode = tool.inputSchema["properties"]["mode"]
    assert mode["enum"] == ["own", "chain", "full"] and mode["default"] == "own"
    assert tool.inputSchema["required"] == ["class_name"]


# ---- plain values, not the help text of their type (live check, 16 Dec) ------

@pytest.mark.parametrize("mode", ["own", "full"])
def test_plain_class_values_give_the_value_not_the_type_help(service, mode):
    d = service.get_td_python_class_details("containerCOMP", mode=mode)["data"]
    props = {p["name"]: p for p in d["properties"]}
    assert props["OPType"]["value"] == "containerCOMP"
    assert props["minInputs"]["value"] == 0
    assert props["isFilter"]["value"] is False
    assert props["aspect"]["value"] == 1.5
    assert props["icon"]["value"] is None
    assert props["supported"]["value"] == ["win", "mac"] or props["supported"]["value"] == ("win", "mac")
    for name in ("OPType", "minInputs", "isFilter", "aspect", "icon", "supported", "label"):
        assert "description" not in props[name], name
    # A long string is cut at about 200 characters.
    assert len(props["label"]["value"]) <= 210 and props["label"]["value"].startswith("LLL")
    # The whole answer stays small: no str/int/bool help text anywhere.
    text = json.dumps(d)
    assert str.__doc__[:40] not in text and int.__doc__[:40] not in text


def test_a_description_that_is_only_the_types_docstring_is_dropped(service, monkeypatch):
    class Thing:
        """Help text of the Thing type."""

    class withObject(OP):
        """Has an object attribute."""
        widget = Thing()

    monkeypatch.setattr(api, "td", types.SimpleNamespace(**vars(_FAKE_TD), withObject=withObject))
    d = service.get_td_python_class_details("withObject")["data"]
    widget = next(p for p in d["properties"] if p["name"] == "widget")
    assert widget.get("description", "") == ""
    assert "Help text of the Thing type" not in json.dumps(d)


def test_properties_and_methods_keep_their_own_description(service):
    d = service.get_td_python_class_details("PanelCOMP", mode="full")["data"]
    props = {p["name"]: p for p in d["properties"]}
    assert props["panel"]["description"] == "Panel values."
    assert "value" not in props["panel"]
    methods = {m["name"]: m for m in d["methods"]}
    assert methods["create"]["description"] == "Create a child."


# ---- a live object is listed, never read (ticket 197) -------------------------

class UI:
    """The user interface."""

    __slots__ = ()          # TouchDesigner's own objects have no __dict__ (read live)
    read = []

    @property
    def clipboard(self):
        """Get or set the text of the operating system clipboard."""
        self.read.append("clipboard")
        return "a private text"

    @property
    def panes(self):
        self.read.append("panes")
        raise RuntimeError("no window is open")

    def openMIDIDeviceMapper(self):
        """Open the MIDI device mapper."""


@pytest.fixture
def live_ui(service, monkeypatch):
    monkeypatch.setattr(api, "td", types.SimpleNamespace(**vars(_FAKE_TD), UI=UI, ui=UI()))
    monkeypatch.setattr(UI, "read", [])
    return service


@pytest.mark.parametrize("mode", ["own", "chain", "full"])
def test_a_live_object_is_listed_without_being_read(live_ui, mode):
    """``get_td_class_details("ui")`` put the text of the clipboard into the answer."""
    d = live_ui.get_td_python_class_details("ui", mode=mode)["data"]
    assert UI.read == [] and "a private text" not in json.dumps(d)
    assert d["type"] == "UI" and d["description"] == "The user interface."
    assert "not read" in d["more"] and "execute_python_script" in d["more"]
    if mode == "chain":
        assert d["members_by_class"] == [{"class": "ui", "methods": ["openMIDIDeviceMapper"],
                                          "properties": ["clipboard", "panes", "read"]}]
        return
    props = {p["name"]: p for p in d["properties"]}
    assert props["clipboard"] == {
        "name": "clipboard", "type": "property",
        "description": "Get or set the text of the operating system clipboard."}
    assert props["read"] == {"name": "read", "type": "list", "description": ""}
    assert _names(d["methods"]) == ["openMIDIDeviceMapper"]
    assert d["methods"][0]["description"] == "Open the MIDI device mapper."


def test_a_text_or_number_a_live_object_holds_is_not_shown(service, monkeypatch):
    held = types.SimpleNamespace(token="abc", count=3)
    monkeypatch.setattr(api, "td", types.SimpleNamespace(**vars(_FAKE_TD), held=held))
    d = service.get_td_python_class_details("held")["data"]
    assert [(p["name"], p["type"]) for p in d["properties"]] == [("count", "int"), ("token", "str")]
    assert "abc" not in json.dumps(d) and all("value" not in p for p in d["properties"])


def test_a_member_that_only_the_object_knows_is_named(service, monkeypatch):
    """A component's own names can be made up on demand: ``dir()`` lists them, and no class
    holds them."""
    class Rig:
        def __dir__(self):
            return ["Speed"]

        def __getattr__(self, name):
            raise AssertionError(f"{name} was read")

    monkeypatch.setattr(api, "td", types.SimpleNamespace(**vars(_FAKE_TD), rig=Rig()))
    d = service.get_td_python_class_details("rig")["data"]
    assert d["properties"] == [{"name": "Speed", "type": "unknown", "description": ""}]


def test_a_function_is_not_called_a_live_object(service, monkeypatch):
    monkeypatch.setattr(api, "td", types.SimpleNamespace(**vars(_FAKE_TD), run=len))
    d = service.get_td_python_class_details("run")["data"]
    assert d["type"] == "builtin_function_or_method" and "more" not in d


@pytest.mark.parametrize("mode", ["summary", "full"])
def test_the_help_about_a_text_is_the_help_of_its_type(live_ui, mode):
    """``get_td_module_help("td.ui.clipboard", mode="full")`` answered "No Python
    documentation found for" and the text of the clipboard: ``pydoc`` takes a text for a
    name, and looks for a module of that name."""
    r = live_ui.get_module_help("td.ui.clipboard", mode=mode)
    assert "a private text" not in json.dumps(r)
    assert r["success"] is True and "str" in r["data"]["helpText"]


def test_a_module_of_constants_still_shows_its_values(service, monkeypatch):
    module = types.ModuleType("tdu")
    module.version, module.clamp = "1.0", (lambda v: v)
    monkeypatch.setattr(api, "td", types.SimpleNamespace(**{**vars(_FAKE_TD), "tdu": module}))
    d = service.get_td_python_class_details("tdu")["data"]
    assert d["properties"] == [{"name": "version", "type": "str", "value": "1.0"}]
    assert "more" not in d


# ---- names scripts have from tdutils.TDDefinitions (ParMode) ------------------

import enum


class ParMode(enum.Enum):
    """Parameter modes."""
    CONSTANT = 0
    EXPRESSION = 1
    EXPORT = 2
    BIND = 3


def test_tdutils_definition_names_are_found_and_an_enum_lists_its_members(service, monkeypatch):
    monkeypatch.setattr(api, "_tdutils_definition_names", lambda: {"ParMode": ParMode})
    r = service.get_td_python_class_details("ParMode")
    assert r["success"] is True, r.get("error")
    d = r["data"]
    assert d["enum_members"] == ["CONSTANT", "EXPRESSION", "EXPORT", "BIND"]
    assert "Parameter modes." in d["description"]


def test_a_name_in_neither_place_is_still_not_found(service, monkeypatch):
    monkeypatch.setattr(api, "_tdutils_definition_names", lambda: {"ParMode": ParMode})
    r = service.get_td_python_class_details("NoSuchThing")
    assert r["success"] is False and "not found" in r["error"]
