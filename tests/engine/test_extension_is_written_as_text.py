"""Ticket 246: a component's extension is written as the text it is.

``"ext0object": "op('./MyExt').module.MyExt(me)"`` holds Python as its *text*: TouchDesigner
runs that text itself. The builder saw ``op(`` in it, took it for an expression and wrote mode
49, and in that mode the component comes up without its extension while ``errors()`` and
``warnings()`` stay empty (``td-builder-howto/python.md``). In TouchDesigner's own files every
filled line of this kind is plain text.

Read in TouchDesigner 2025.33550 (24 December 2026, a built .tox): from the plain text the
extension is there and answers, at the top and in a component, for ``ext0object``,
``ext1object`` and the older ``extension1``; from the expression it is not, and only the
component's ``scriptErrors()`` holds a ``SyntaxError``.

The rule is one place, ``core/param_values.py`` (``is_extension``), by the pattern of the name:
``ext<n>object`` and the older ``extension<n>``. ``is_expression`` asks it, so the walk
td_validate and both builders share never turns such a text into an expression.

A design that asks for an expression by name (``{"expr": ...}``) gets one. When it makes the
object itself both tools say in one sentence what that does and what to write instead
(``menu_values.extension_findings``); one that gives the text works, and nothing is said.
"""
import asyncio
import copy
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

from api.validate import build_validation_stack  # noqa: E402
from core import design_parts, menu_values, param_values  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])
kb = pytest.mark.requires_kb        # a build that writes a parameter asks it for the name
CALL = "op('./MyExt').module.MyExt(me)"
MOD = "me.mod.MyExt.MyExt(me)"
CLASS = {"name": "MyExt", "type": "text", "family": "DAT",
         "text": "class MyExt:\n    def __init__(self, ownerComp):\n        self.ownerComp = ownerComp\n"}


def _comp(name="c1", under="parameters", **params):
    return {"name": name, "type": "base", "family": "COMP", under: params,
            "operators": [dict(CLASS)]}


def _top(comp):
    return {"operators": [comp]}


def _nested(comp):
    return {"operators": [{"name": "outer", "type": "base", "family": "COMP",
                           "operators": [comp]}]}


def _container(comp):
    return {"containers": [{k: v for k, v in comp.items() if k not in ("type", "family")}]}


def _container_in_a_container(comp):
    return {"containers": [{"name": "outer", "operators": [], **_container(comp)}]}


def _parent_form(comp):
    inside = [dict(op, parent=comp["name"]) for op in comp["operators"]]
    return {"operators": [{k: v for k, v in comp.items() if k != "operators"}, *inside]}


def _childless(comp):
    return {"operators": [{k: v for k, v in comp.items() if k != "operators"}]}


PLACES = {"at the top": _top, "in a component": _nested, "a containers entry": _container,
          "a container in a container": _container_in_a_container,
          "the parent form": _parent_form, "without children": _childless}


def _build(design, mode, folder):
    """({name of an operator: its .parm lines}, the warnings, the adjusted lines)"""
    given = copy.deepcopy(design)
    if mode == "tox":
        builder = ToxBuilder(str(folder), verbose=False)
        builder._collapse_tox = lambda name: None
        builder.build_tox(given, "p")
    else:
        builder = ToeBuilderBridge(folder, verbose=False)
        builder._collapse = lambda name: None
        builder.build_from_design(given, "p")
    lines = {p.stem: p.read_text(encoding="utf-8").splitlines()
             for p in Path(folder).rglob("*.parm")}
    return lines, builder.build_warnings, builder.adjusted()


def _said(warnings):
    return [w for w in warnings if "extension" in w]


@pytest.fixture(scope="module")
def stack():
    _registry, converter, pipeline = build_validation_stack()
    return converter, pipeline


def _validate(stack, design):
    converter, pipeline = stack
    report = pipeline.validate(converter.from_builder(copy.deepcopy(design)), "p")
    return report.valid, [w.message for w in report.get_warnings()]


# ---------------------------------------------------------------------------------------
# The rule
# ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, is_one", [
    ("ext0object", True), ("ext1object", True), ("ext12object", True), ("EXT0OBJECT", True),
    ("extension1", True), ("extension4", True), ("Extension1", True),
    # the other parameters of the page, and others that only look like one
    ("ext0name", False), ("ext0promote", False), ("promoteextension1", False), ("ext", False),
    ("extobject", False), ("extension", False), ("extensions", False), ("ext0objects", False),
    ("myext0object", False), ("object", False), ("externaltox", False), ("", False),
])
def test_the_names_that_hold_an_extension(name, is_one):
    assert param_values.is_extension(name) is is_one


@pytest.mark.parametrize("text", [CALL, MOD, "op.Lib.mod.MyExt.MyExt(me)", "parent().mod.X.X(me)"])
@pytest.mark.parametrize("names", [("ext0object",), ("Object", "ext0object"), ("extension1",)])
def test_its_text_is_never_taken_for_an_expression(text, names):
    """By the name as given or as written."""
    assert param_values.is_expression(text, *names) is False


@pytest.mark.parametrize("name", ["ext0name", "extension", "ext", "period"])
def test_the_same_text_elsewhere_is_an_expression_as_before(name):
    assert param_values.is_expression(CALL, name) is True


# ---------------------------------------------------------------------------------------
# What a build writes
# ---------------------------------------------------------------------------------------

@kb
@BOTH_MODES
def test_the_text_reaches_the_file_as_it_is(stack, tmp_path, mode):
    """Every name, both texts, at every place, in one design."""
    design = {"operators": [], "containers": []}
    for i, place in enumerate(PLACES.values()):
        comp = _comp(f"c{i}", ext0object=CALL, ext1object=MOD, extension1=CALL, extension2=MOD)
        for key, nodes in place(comp).items():
            for node in nodes:      # "outer" and the parent form's DAT once for each place
                design[key].append({**node, "name": f"outer{i}"} if node["name"] == "outer"
                                   else node)
    lines, warnings, adjusted = _build(design, mode, tmp_path)
    for i, place in enumerate(PLACES):
        assert [line for line in lines[f"c{i}"] if line.startswith("ext")] == [
            f"ext0object 0 {CALL}", f"ext1object 0 {MOD}",
            f"extension1 0 {CALL}", f"extension2 0 {MOD}"], place
    assert not _said(warnings) and not adjusted
    valid, told = _validate(stack, design)
    assert valid and not _said(told)


@kb
@BOTH_MODES
def test_every_way_to_give_the_text(tmp_path, mode):
    ways = {"ext0object": CALL, "ext1object": {"value": CALL},
            "ext2object": {"value": CALL, "mode": "constant"}, "ext3object": {"raw": CALL}}
    lines, _warnings, _adjusted = _build(
        {"operators": [_comp("c1", **ways), _comp("c2", under="params", **ways)]}, mode, tmp_path)
    for name in ("c1", "c2"):
        assert [line for line in lines[name] if line.startswith("ext")] == [
            f"{way} 0 {CALL}" for way in ways]


@kb
@BOTH_MODES
def test_the_rest_of_the_component_is_written_as_before(tmp_path, mode):
    """The name, the promote switch, a second extension; an expression beside them."""
    lines, warnings, _adjusted = _build(_top(_comp(
        ext0object=CALL, ext0name="MyExt", ext0promote=True, ext1object=MOD,
        externaltox={"expr": "me.name + '.tox'"}, opshortcut="me.digits")), mode, tmp_path)
    for line in (f"ext0object 0 {CALL}", "ext0name 0 MyExt", "ext0promote 0 on",
                 f"ext1object 0 {MOD}", "opshortcut 49 0 me.digits"):
        assert line in lines["c1"]
    assert any(line.startswith("externaltox 49 0 ") for line in lines["c1"])
    assert not [w for w in warnings if "extension" in w]


@kb
@BOTH_MODES
def test_given_by_its_label_or_in_capitals(tmp_path, mode):
    """The pattern is asked for the name as it is written too."""
    lines, _warnings, adjusted = _build(
        {"operators": [_comp("c1", Object=CALL), _comp("c2", EXT0OBJECT=CALL)]}, mode, tmp_path)
    assert f"ext0object 0 {CALL}" in lines["c1"] and f"ext0object 0 {CALL}" in lines["c2"]
    assert adjusted == ["c1: Object written as ext0object",
                        "c2: EXT0OBJECT written as ext0object"]


@kb
@BOTH_MODES
def test_a_design_td_convert_gives_back_keeps_it(stack, tmp_path, mode):
    """builder -> canonical -> builder: the line stays the plain text. (The canonical form
    holds no component with children, and reads values under ``params``.)"""
    converter, _pipeline = stack
    canonical = converter.convert(
        _childless(_comp(under="params", ext0object=CALL, ext0name="MyExt")),
        "builder", "canonical")
    back = converter.convert(json.loads(json.dumps(canonical)), "canonical", "builder")
    lines, _warnings, _adjusted = _build(back, mode, tmp_path)
    assert f"ext0object 0 {CALL}" in lines["c1"]


# ---------------------------------------------------------------------------------------
# An expression asked for by name
# ---------------------------------------------------------------------------------------

def _asked():
    """One component for each way to ask for an expression, at three places."""
    return {
        "operators": [
            _comp("a1", ext0object={"expr": CALL}),
            _comp("a2", ext0object={"value": CALL, "mode": "expression"}),
            {"name": "outer", "type": "base", "family": "COMP", "operators": [
                _comp("a3", ext0object={"expression": CALL, "value": ""})]}],
        "containers": [{"name": "a4", "expressions": {"ext0object": CALL},
                        "operators": [dict(CLASS)]}]}


@kb
@BOTH_MODES
def test_an_expression_is_written_and_both_tools_say_what_it_does(stack, tmp_path, mode):
    lines, warnings, _adjusted = _build(_asked(), mode, tmp_path)
    said = _said(warnings)
    assert len(said) == 4
    for name in ("a1", "a2", "a3", "a4"):
        line, = [line for line in lines[name] if line.startswith("ext0object")]
        assert line.startswith("ext0object 49 ") and line.endswith(CALL)
        sentence, = [w for w in said if f"'{name}'" in w]
        assert "'ext0object'" in sentence and "expression" in sentence
        assert f'"ext0object": "{CALL}"' in sentence      # what to write instead
    valid, told = _validate(stack, _asked())
    assert valid and sorted(_said(told)) == sorted(said)  # a warning, in the same words


@kb
def test_the_advice_works(stack):
    """The design with the text the sentence gives has nothing more to say."""
    said, = _said(_validate(stack, _top(_comp(ext0object={"expr": CALL})))[1])
    advice = said[said.index('"ext0object": '):]
    params = json.loads("{" + advice[:advice.rindex('"') + 1] + "}")
    assert params == {"ext0object": CALL}
    assert not _said(_validate(stack, _top(_comp(**params)))[1])


@kb
def test_an_expression_that_gives_the_text_is_left_alone(stack):
    """TouchDesigner builds the extension from such a one (read on 2025.33550), and the
    advice, to give the expression as the text, would break it."""
    comp = _comp(ext0object={"expr": "op('./code').text"},
                 ext1object={"expr": f'"{CALL}"'},
                 ext2object={"expr": "'op(\"./{}\").module.X(me)'.format(me.name)"},
                 ext3object={"expr": "me.par.Code.eval()"})
    assert not _said(_validate(stack, _top(comp))[1])


@kb
def test_every_extension_is_named_and_nothing_else(stack):
    comp = _comp(ext0object={"expr": CALL}, extension2={"expr": MOD}, ext1object=CALL,
                 externaltox={"expr": "me.name"}, ext0name={"expr": "me.name"})
    # that the file it loads replaces these values is said as well (ticket 264)
    lost, said = [], []
    for sentence in _said(_validate(stack, _top(comp))[1]):
        (lost if "have no effect" in sentence else said).append(sentence)
    assert len(lost) == 1 and len(said) == 2
    assert "'ext0object'" in said[0] and "'extension2'" in said[1]


def test_without_a_knowledge_base_nothing_is_said():
    """No name can be read then; the check must not stop on it."""
    def no_kb(*_asked):
        raise FileNotFoundError("KB/operators.json")

    parts = design_parts.settle(_top(_comp(ext0object={"expr": CALL})), specs={})
    assert menu_values.extension_findings(parts, resolve=no_kb) == []


@kb
def test_a_custom_parameter_of_that_name_is_the_users_own(stack):
    """A component may declare ``Extension1`` itself: it is no extension."""
    comp = {**_comp(Extension1={"expr": "me.name"}),
            "customPars": [{"name": "Extension1", "style": "Str"}]}
    assert not _said(_validate(stack, _top(comp))[1])


@kb
@BOTH_MODES
def test_through_the_tools(server, monkeypatch, tmp_path, mode):
    """The ticket's design, as a client sends it: nothing to say, and the right line."""
    def packed(ending):
        def write(self, name):
            path = Path(self.output_dir) / f"{name}.{ending}"
            path.write_bytes(b"packed " * 60)
            return path
        return write

    monkeypatch.setattr(ToeBuilderBridge, "_collapse", packed("toe"))
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", packed("tox"))
    ask = lambda tool, **arguments: json.loads(asyncio.run(  # noqa: E731
        server.call_tool(tool, copy.deepcopy(arguments)))[0].text)
    design = {**_top(_comp(ext0object=CALL, ext0name="MyExt", ext0promote=True)),
              "connections": []}
    checked = ask("td_validate", network=design)
    built = ask("td_build_project", design=design, project_name="p", output_dir=str(tmp_path),
                mode=mode)
    assert checked["valid"] and not checked["warnings"]
    assert built["status"] == "SUCCESS" and "warnings" not in built
    parm, = [p for p in tmp_path.rglob("c1.parm")]
    assert f"ext0object 0 {CALL}" in parm.read_text(encoding="utf-8").splitlines()
