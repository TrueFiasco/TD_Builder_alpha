"""Ticket 278: an operator TouchDesigner retired is named by both tools, with its successor.

The KB marks 19 operators with ``lifecycle`` (``renamed``, ``replaced`` or ``deprecated``)
and, for 14 of them, a ``successor``. The lookup tools said so; the type check of
td_validate and of td_build_project did not: every KB entry counted as an operator that
exists. ``{"name": "f1", "type": "force", "family": "POP"}`` was valid and SUCCESS, and the
file held ``POP:force``.

What that costs (measured in TouchDesigner 2025.33550, ticket 175):
  renamed, replaced  (7)  no Python class is left for them. A built .tox with a Force POP,
                          loaded by script, made TouchDesigner open a window "POPs
                          Renamed:" (force1 -> forceradial1) and answer nothing for four
                          hours until somebody clicked OK. Both tools REFUSE them.
  deprecated        (12)  the Python class is still there (loading one was not tried);
                          an old file may hold one (a palette component that ships with
                          TouchDesigner holds two Web DATs). Both tools WARN, and the build
                          goes ahead.

The rule is ``core/op_types.retired``, beside ``in_family`` and ``type_judged``: it reads the
``lifecycle`` field, never the missing build token (Annotate, Button and Slider COMP have
no token either and are sound). The lookup tools' sentence is the same function's.

The KB tests run both tools as the server does; the others need no KB.
"""
import asyncio
import copy
import json
import sys
import types
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import kb_operators, op_types  # noqa: E402

kb = pytest.mark.requires_kb

# (KB name, family, the design's word, lifecycle, successor, the successor's word)
RETIRED = [
    ("Band EQ CHOP", "CHOP", "bandeq", "deprecated", "Audio Band EQ CHOP", "audioband"),
    ("CUDA TOP", "TOP", "cuda", "replaced", "CPlusPlus TOP", "cplusplus"),
    ("EtherDream CHOP", "CHOP", "etherdream", "deprecated", "Laser Device CHOP", "laserdevice"),
    ("Font SOP", "SOP", "font", "deprecated", "Text SOP", "text"),
    ("Force POP", "POP", "force", "renamed", "Force Radial POP", "forceradial"),
    ("FreeD CHOP", "CHOP", "freed", "renamed", "FreeD In CHOP", "freedin"),
    ("GLSL Create POP", "POP", "glslcreate", "replaced", "GLSL Advanced POP", "glsladv"),
    ("Helios DAC CHOP", "CHOP", "heliosdac", "deprecated", "Laser Device CHOP", "laserdevice"),
    ("Indices DAT", "DAT", "indices", "deprecated", None, None),
    ("Layer TOP", "TOP", "layer", "replaced", "Layer Mix TOP", "layermix"),
    ("Parametric EQ CHOP", "CHOP", "parametriceq", "deprecated", "Audio Para EQ CHOP",
     "audiopara"),
    ("RealSense CHOP", "CHOP", "realsense", "deprecated", None, None),
    ("Scan CHOP", "CHOP", "scan", "deprecated", "Laser CHOP", "laser"),
    ("Simple Render TOP", "TOP", "simplerender", "renamed", "Render Simple TOP", "rendersimple"),
    ("Stype CHOP", "CHOP", "stype", "renamed", "Stype In CHOP", "stypein"),
    ("SVG TOP", "TOP", "svg", "deprecated", None, None),
    ("UDT In DAT", "DAT", "udtin", "deprecated", None, None),
    ("UDT Out DAT", "DAT", "udtout", "deprecated", None, None),
    ("Web DAT", "DAT", "web", "deprecated", "Web Client DAT", "webclient"),
]
REFUSED = [r for r in RETIRED if r[3] in ("renamed", "replaced")]
WARNED = [r for r in RETIRED if r[3] == "deprecated"]
IDS = [r[0] for r in RETIRED]


def _spellings(word, family):
    """The type as a word with its family, and as TouchDesigner's own type name."""
    return {"word and family": {"type": word, "family": family},
            "type name": {"type": f"{word}{family}"}}


def _design(node, level):
    """``node`` as the operator ``x``, at the top level or one level down."""
    op = {"name": "x", **node}
    if level == 0:
        return {"operators": [op]}
    return {"operators": [{"name": "box", "type": "base", "family": "COMP", "operators": [op]}]}


def _validate(server, design):
    return json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(design)}))[0].text)


def _build(server, tmp_path, design, mode):
    """td_build_project's answer, with a placeholder in place of the packing step."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def placeholder(ext):
        def collapse(self, name):
            path = Path(self.output_dir) / f"{name}.{ext}"
            path.write_bytes(b"placeholder for a collapsed file " * 4)
            return path
        return collapse

    keep = ToxBuilder._collapse_tox, ToeBuilderBridge._collapse
    ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = placeholder("tox"), placeholder("toe")
    try:
        return json.loads(asyncio.run(server.call_tool("td_build_project", {
            "network_design": copy.deepcopy(design), "project_name": "p",
            "output_dir": str(tmp_path / mode), "mode": mode}))[0].text)
    finally:
        ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = keep


def _said(messages, name):
    return [m for m in messages if name in m]


# ---- with the KB: both tools ------------------------------------------------------------

@kb
@pytest.mark.parametrize("level", [0, 1])
@pytest.mark.parametrize("spelling", ["word and family", "type name"])
@pytest.mark.parametrize("name,family,word,lifecycle,successor,next_word", REFUSED,
                         ids=[r[0] for r in REFUSED])
def test_a_renamed_or_replaced_type_is_refused_by_both_tools(
        server, tmp_path, name, family, word, lifecycle, successor, next_word, spelling, level):
    design = _design(_spellings(word, family)[spelling], level)
    verdict = _validate(server, design)
    assert verdict["valid"] is False
    said = _said([e["message"] for e in verdict["errors"]], name)
    assert len(said) == 1, verdict["errors"]
    assert successor in said[0] and f'"type": "{next_word}"' in said[0], said
    for mode in ("toe", "tox"):
        built = _build(server, tmp_path, design, mode)
        assert built["status"] == "ERROR", built
        assert said[0] in built["message"], (said, built["message"])


@kb
@pytest.mark.parametrize("level", [0, 1])
@pytest.mark.parametrize("spelling", ["word and family", "type name"])
@pytest.mark.parametrize("name,family,word,lifecycle,successor,next_word", WARNED,
                         ids=[r[0] for r in WARNED])
def test_a_deprecated_type_is_built_with_one_warning_from_both_tools(
        server, tmp_path, name, family, word, lifecycle, successor, next_word, spelling, level):
    design = _design(_spellings(word, family)[spelling], level)
    verdict = _validate(server, design)
    assert _said([e["message"] for e in verdict["errors"]], name) == [], verdict["errors"]
    said = _said([w["message"] for w in verdict["warnings"]], name)
    assert len(said) == 1, verdict["warnings"]
    if successor:
        assert successor in said[0] and f'"type": "{next_word}"' in said[0], said
    else:
        assert "names no operator that replaces it" in said[0], said
    # what is known: the class is there; that a file with one loads was not tried
    assert "still has its Python class, but loading one was not tried" in said[0], said
    assert ("palette component webSvg" in said[0]) == (name == "SVG TOP"), said
    for mode in ("toe", "tox"):
        built = _build(server, tmp_path, design, mode)
        assert built["status"] == "SUCCESS", built
        assert _said(built.get("warnings", []), name) == said, built.get("warnings")


@kb
@pytest.mark.parametrize("form", ["nested", "containers", "parent"])
def test_the_error_and_the_warning_name_the_operator_alike(server, form):
    """One form in both: the path below the root (``rig/f1``)."""
    inside = [{"name": "f1", "type": "force", "family": "POP"},
              {"name": "w1", "type": "web", "family": "DAT"}]
    design = {
        "nested": {"operators": [{"name": "rig", "type": "base", "family": "COMP",
                                  "operators": inside}]},
        "containers": {"containers": [{"name": "rig", "operators": inside}]},
        "parent": {"operators": [{"name": "rig", "type": "base", "family": "COMP"}]
                   + [dict(op, parent="rig") for op in inside]},
    }[form]
    verdict = _validate(server, design)
    refused = _said([e["message"] for e in verdict["errors"]], "Force POP")
    warned = _said([w["message"] for w in verdict["warnings"]], "Web DAT")
    assert len(refused) == 1 and len(warned) == 1, (verdict["errors"], verdict["warnings"])
    if form == "parent":
        # the semantic stage reads the "parent" form as the top level until the design
        # reader folds it for td_validate (PR 258): the operator's own name, as its path
        assert refused[0].startswith("'f1': ") or refused[0].startswith("'rig/f1': "), refused
    else:
        assert refused[0].startswith("'rig/f1': "), refused
    assert warned[0].startswith("'rig/w1': "), warned


@kb
@pytest.mark.parametrize("token", ["COMP:annotate", "COMP:button", "COMP:slider"])
def test_a_type_with_no_build_token_is_not_retired(token):
    """Annotate, Button and Slider COMP have no build token in the KB and are sound."""
    assert op_types.retired(token) is None


@kb
def test_the_kb_has_these_nineteen_and_no_others():
    found = {(t.name, t.lifecycle, t.successor) for t in kb_operators.entries() if t.lifecycle}
    assert found == {(r[0], r[3], r[4]) for r in RETIRED}


@kb
@pytest.mark.parametrize("name,family,word,lifecycle,successor,next_word", RETIRED, ids=IDS)
def test_the_successor_word_is_one_the_tools_take(
        server, name, family, word, lifecycle, successor, next_word):
    """What the sentence says to write is valid, and is no retired type itself."""
    if not successor:
        return
    verdict = _validate(server, {"operators": [{"name": "x", "type": next_word,
                                                "family": family}]})
    assert verdict["valid"] is True, verdict["errors"]
    assert op_types.retired(f"{family}:{next_word}") is None
    assert not _said([w["message"] for w in verdict["warnings"]], successor), verdict["warnings"]


@kb
def test_the_lookup_tools_say_the_same_words(server):
    """get_operator_info's sentence is the core of both tools' sentence."""
    core = op_types.lifecycle_sentence("Force POP", "renamed", "Force Radial POP")
    assert core == ("Force POP was renamed to Force Radial POP; TouchDesigner cannot create "
                    "it. Use Force Radial POP.")
    assert server._lifecycle_warning("Force POP", {"lifecycle": "renamed",
                                                   "successor": "Force Radial POP"}) == core
    verdict = _validate(server, {"operators": [{"name": "x", "type": "force", "family": "POP"}]})
    assert any(core[:-1] in e["message"] for e in verdict["errors"]), verdict["errors"]


# ---- without the KB: the rule itself ----------------------------------------------------

def _entry(name, family, lifecycle=None, successor=None, token=None, summary=""):
    return kb_operators.KbOperator("operator", name, family, summary, token, None, (),
                                   lifecycle, successor)


def _small_kb():
    return (
        _entry("Force POP", "POP", "renamed", "Force Radial POP"),
        _entry("Force Radial POP", "POP", token="POP:forceradial"),
        _entry("Web DAT", "DAT", "deprecated", "Web Client DAT"),
        _entry("Web Client DAT", "DAT", token="DAT:webclient"),
        _entry("SVG TOP", "TOP", "deprecated",
               summary="The SVG TOP has been deprecated. Try palette:webSvg as an alternative."),
        _entry("Button COMP", "COMP"),
    )


@pytest.fixture
def small_kb(monkeypatch):
    entries = _small_kb()
    monkeypatch.setattr(kb_operators, "entries", lambda path=None: entries)
    op_types.retired_table.cache_clear()
    yield
    op_types.retired_table.cache_clear()


def test_retired_reads_the_lifecycle_field(small_kb):
    force = op_types.retired("POP:force")
    assert force.name == "Force POP" and force.refused is True
    assert force.successor == "Force Radial POP" and force.successor_type == "forceradial"
    web = op_types.retired("DAT:web")
    assert web.refused is False and web.successor_type == "webclient"
    assert op_types.retired("TOP:svg").successor is None
    assert op_types.retired("COMP:button") is None        # no build token, not retired
    assert op_types.retired("POP:forceradial") is None
    assert op_types.retired("DAT:Web") is not None        # as the type check spells it


def test_the_sentences(small_kb):
    refused = op_types.retired_sentence("f1", "POP:force")
    assert refused.startswith("'f1': Force POP was renamed to Force Radial POP; "
                              "TouchDesigner cannot create it. Use Force Radial POP")
    assert '"type": "forceradial", "family": "POP"' in refused
    assert "2025.33550" in refused
    warned = op_types.retired_sentence("w1", "DAT:web")
    assert "Web Client DAT" in warned and '"type": "webclient", "family": "DAT"' in warned
    assert "builds it" in warned and "loading one was not tried" in warned
    assert "still has the operator" not in warned
    svg = op_types.retired_sentence("s", "TOP:svg")
    assert ("names no operator that replaces it; its page suggests the palette component "
            "webSvg.") in svg
    assert op_types.retired("TOP:svg").palette == "webSvg"
    assert op_types.retired("DAT:web").palette is None


def test_without_a_kb_nothing_is_retired(monkeypatch):
    def no_kb(path=None):
        raise FileNotFoundError("no KB here")
    monkeypatch.setattr(kb_operators, "entries", no_kb)
    op_types.retired_table.cache_clear()
    try:
        assert op_types.retired("POP:force") is None
    finally:
        op_types.retired_table.cache_clear()


class _Registry:
    """Every operator of the small KB exists, as the KB's entries make them exist."""
    KNOWN = {("POP", "force"), ("POP", "forceradial"), ("DAT", "web"), ("DAT", "webclient"),
             ("TOP", "svg"), ("COMP", "button")}

    def validate_operator_type(self, family, type_name):
        return (family.value, type_name) in self.KNOWN

    def get_parameters(self, family, type_name):
        return []

    def has_parameter(self, family, type_name, name):
        return True

    def get_operator(self, family, type_name):
        return types.SimpleNamespace(current_name=lambda name: None)

    def get_operators_by_family(self, family):
        return []


def test_the_type_check_refuses_a_renamed_type_only(small_kb):
    """The semantic stage, which both tools ask (ticket 84): an error for a renamed type,
    which td_build_project's type check refuses too. A deprecated type is no error there."""
    from validation.semantic_validator import SemanticValidator
    check = SemanticValidator(registry=_Registry())
    ops = [{"name": "f1", "family": "POP", "type": "force", "path": "/f1"},
           {"name": "w1", "family": "DAT", "type": "web", "path": "/w1"},
           {"name": "b1", "family": "COMP", "type": "button", "path": "/b1"},
           {"name": "f2", "family": "POP", "type": "force", "path": "/project1/rig/f2"}]
    refused = check.type_errors(ops)
    assert [(e.code, e.severity) for e in refused] == [("RETIRED_OPERATOR_TYPE", "error")] * 2
    assert refused[0].message == op_types.retired_sentence("f1", "POP:force")
    assert refused[1].message == op_types.retired_sentence("rig/f2", "POP:force")
    assert refused[0].suggestion == 'Use "type": "forceradial" with "family": "POP"'
    found = [e for i, op in enumerate(ops) for e in check._validate_operator(op, i)]
    assert [e.message for e in found] == [refused[0].message, refused[1].message]


def test_the_design_reader_warns_of_a_deprecated_type(small_kb):
    """core/design_parts.py: the warning td_validate and both builds give, by the path of
    the operator below the root; none for a renamed type (refused) or a sound one."""
    from core import design, design_parts
    tree = design.read({"operators": [
        {"name": "w1", "type": "webDAT"},
        {"name": "f1", "type": "force", "family": "POP"},
        {"name": "box", "type": "base", "family": "COMP", "operators": [
            {"name": "s1", "type": "svg", "family": "TOP"},
            {"name": "b1", "type": "button", "family": "COMP"}]}]})
    assert design_parts.retired_findings(tree) == [
        op_types.retired_sentence("w1", "DAT:web"), op_types.retired_sentence("box/s1", "TOP:svg")]


def test_the_family_list_marks_retired_names_by_their_lifecycle():
    """query_graph(command="family"): the names TouchDesigner retired are listed apart, with
    their successors; a sound one without a build token (Button COMP) is not among them."""
    from unified_graph_query import UnifiedGraphQuery
    fake = types.SimpleNamespace(enriched_wiki={
        "force pop": {"family": "POP", "operator_name": "Force POP", "lifecycle": "renamed",
                      "successor": "Force Radial POP"},
        "force radial pop": {"family": "POP", "operator_name": "Force Radial POP",
                             "build_token": "POP:forceradial"},
        "button comp": {"family": "COMP", "operator_name": "Button COMP"},
    })
    pops = UnifiedGraphQuery.operator_names_by_family(fake, "POP")
    assert pops["operators"] == ["Force Radial POP"]
    assert pops["retired"] == [{"name": "Force POP", "lifecycle": "renamed",
                                "successor": "Force Radial POP"}]
    comps = UnifiedGraphQuery.operator_names_by_family(fake, "COMP")
    assert comps["operators"] == ["Button COMP"] and comps["retired"] == []
