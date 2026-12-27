"""Half a letter stands in no file: both tools refuse a design that has one written, in one
sentence and before any file (ticket 260).

JSON writes an emoji as two halves, ``\\ud83d\\ude42``. A text cut between them keeps one, and
Python reads it without a word. td_validate called such a design valid, and the build stopped
with part of its files written: "'utf-8' codec can't encode character '\\ud83d' in position 11".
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

from core import design_parts  # noqa: E402

pytestmark = pytest.mark.usefixtures("can_pack")

HALF, WHOLE = "\ud83d", "\U0001f642"
CUT = f"Hello {HALF}"
SHADER = f"// {CUT}\nout vec4 c;\nvoid main() {{ c = vec4(1.0); }}\n"


def _op(name="t", kind="text", family="TOP", params=None, **keys):
    return {"name": name, "type": kind, "family": family, "parameters": params or {}, **keys}


def _comp(**keys):
    return _op("c", "base", "COMP", **keys)


def _custom(params=None, **keys):
    return _comp(params=params, customPars=[{"name": "Title", "type": "str", "page": "Main",
                                             **keys}])


def _menu(**keys):
    return _comp(customPars=[{"name": "Title", "type": "menu", "menuNames": ["a", "b"], **keys}])


def _glsl(**keys):
    return _op("g", "glsl", "TOP", **keys)


def _table(**keys):
    return _op("d", "table", "DAT", **keys)


# {what the sentence names: the operators of a design with half a letter there}
WRITTEN = {
    "'t': parameter 'text'": [
        [_op(params={"text": CUT})],
        [_op(params={"text": {"value": CUT}})],
        [_op(params={"text": {"raw": CUT}})],
        [_op(params={"text": {"expr": f"'{CUT}'"}})],
        [_op(params={"text": {"expr": "me.name", "value": CUT}})],
        [_op(expressions={"text": f"'{CUT}'"})]],
    "'c/t': parameter 'text'": [[_comp(operators=[_op(params={"text": CUT})])]],
    "'t': the name of a parameter": [[_op(params={f"text{HALF}": "a"})]],
    "'k': parameter 'name0'": [[_op("k", "constant", "CHOP", {"name0": CUT, "value0": 1})]],
    "'c': parameter 'Title'": [
        [_custom({"Title": CUT})],
        [_custom({"Title": {"expr": f"'{CUT}'"}})]],
    "'c': custom parameter 'Title'": [
        [_custom(label=CUT)], [_custom(page=CUT)], [_custom(default=CUT)], [_custom(help=CUT)],
        [_menu(menuNames=["a", CUT])], [_menu(menuLabels=["A", CUT])]],
    "'c': a page of custom parameters": [
        [_comp(customPages=[{"name": CUT, "parameters": []}])]],
    "'g': uniform 'uText'": [
        [_glsl(uniforms=[{"name": "uText", "expr": f"len('{CUT}')"}])]],
    "'g': \"pixel_shader\"": [[_glsl(pixel_shader=SHADER)]],
    "'s': \"callbacks\"": [[_op("s", "script", "CHOP", callbacks=f"# {CUT}\n")]],
    "'d': \"content\"": [
        [_op("d", "text", "DAT", content=CUT)], [_table(content=f"a\t{CUT}")]],
    "'d': \"rows\"": [[_table(rows=[["a", 1], ["b", CUT]])]],
    "'c': \"external_tox\"": [[_comp(external_tox=f"{CUT}.tox")]],
}


def _ask(server, tool, **arguments):
    answer = asyncio.run(server.call_tool(tool, copy.deepcopy(arguments)))
    return json.loads(answer[0].text)


def _refused(server, folder, design, mode="tox"):
    """The one sentence both tools refuse ``design`` with, and no file is written."""
    checked = _ask(server, "td_validate", network=design)
    built = _ask(server, "td_build_project", design=design, project_name="p",
                 output_dir=str(folder), mode=mode)
    assert checked["valid"] is False and built["status"] == "ERROR", built
    said, = [e["message"] for e in checked["errors"]]
    assert built["message"] == said
    assert not [p for p in folder.rglob("*") if p.is_file()]
    return said


@pytest.mark.requires_kb
@pytest.mark.parametrize("place, operators", [
    (place, operators) for place, designs in WRITTEN.items() for operators in designs])
def test_both_tools_refuse_it_in_one_sentence_before_any_file(server, tmp_path, place, operators):
    said = _refused(server, tmp_path, {"operators": operators})
    assert said.startswith(f"Half a letter (a lone surrogate) stands in {place} \"")
    assert "\\ud83d" in said.split(" No file can hold one: ")[0]
    said.encode("utf-8")                # it can be printed: the half is named, not repeated


@pytest.mark.requires_kb
@pytest.mark.parametrize("more, place", [
    ({"table_data": {"d": [["a", CUT]]}}, "'d': \"table_data\""),
    ({"expressions": [{"operator": "t", "parameter": "text", "expression": f"'{CUT}'"}]},
     "'t': parameter 'text'"),
    ({"containers": [{"name": "box", "parameters": {"Title": CUT}, "customPars": [
        {"name": "Title", "type": "str"}]}]}, "'box': parameter 'Title'"),
    ({"containers": [{"name": "box", "external_tox": f"{CUT}.tox"}]}, "'box': \"external_tox\""),
])
def test_what_the_design_gives_beside_its_operators_is_read_too(server, tmp_path, more, place):
    said = _refused(server, tmp_path, {"operators": [_op(), _table()], **more}, mode="toe")
    assert said.startswith(f"Half a letter (a lone surrogate) stands in {place} \"")


@pytest.mark.requires_kb
def test_a_linked_file_is_written_by_its_name(server, tmp_path):
    """In a build of one file the name is only read: there is no such file, and the build says
    so."""
    design = {"operators": [_op("d", "text", "DAT", file=f"notes{HALF}.txt")]}
    for given in ({}, {"standalone": False}):
        said = _refused(server, tmp_path, {**design, **given})
        assert said.startswith("Half a letter (a lone surrogate) stands in 'd': \"file\" \"notes")
    assert _ask(server, "td_validate", network={**design, "standalone": True})["valid"] is True


@pytest.mark.requires_kb
@pytest.mark.parametrize("advice", [WHOLE, ""], ids=["the whole letter", "no half"])
def test_the_advice_works_when_followed(server, tmp_path, advice):
    design = {"operators": [_op(params={"text": CUT}), _op("d", "text", "DAT", content=CUT),
                            _custom({"Title": CUT}, label=CUT)]}
    assert "Give the whole letter, or take the half out." in _refused(server, tmp_path, design)
    # as a caller writes it: the escape of the half in the design's JSON
    whole = json.dumps(advice).strip('"')
    design = json.loads(json.dumps(design).replace("\\ud83d", whole))
    assert _ask(server, "td_validate", network=design)["valid"] is True
    built = _ask(server, "td_build_project", design=design, project_name="p",
                 output_dir=str(tmp_path), mode="tox")
    assert built["status"] == "SUCCESS", built
    files = {p.name: p.read_bytes().decode("utf-8", "replace") for p in tmp_path.rglob("*.*")
             if p.is_file()}
    for name in ("t.parm", "d.text", "c.parm", "c.cparm"):
        assert f"Hello {advice}" in files[name], name


@pytest.mark.requires_kb
def test_what_no_build_writes_may_hold_one(server, tmp_path):
    """A remark, a key nobody reads, the parameters of a palette component: as before."""
    design = {
        "meta": {"about": CUT}, "mine": CUT,
        "operators": [_op(comment=CUT, notes=[CUT], mine={CUT: 1}), _op("l", "level"),
                      {"name": "fx", "palette": "bloom", "parameters": {"Title": CUT}}],
        "connections": [{"from": "t", "to": "l", "reason": CUT}]}
    assert _ask(server, "td_validate", network=design)["valid"] is True
    built = _ask(server, "td_build_project", design=design, project_name="p",
                 output_dir=str(tmp_path), mode="tox")
    assert built["status"] == "SUCCESS", built


@pytest.mark.parametrize("design", [
    {"operators": [_op(customPars=[{"name": "Title", "type": "str", "default": CUT}])]},
    {"operators": [_op(customPages=[{"name": CUT, "parameters": []}])]},
    {"operators": [_comp(external_tox="a.tox", params={"externaltox": CUT})]},
], ids=["custom parameters off a COMP", "their page", "a parameter the file's name replaces"])
@pytest.mark.requires_kb
def test_a_known_key_that_is_not_written_there_may_hold_one(server, tmp_path, design):
    assert _ask(server, "td_validate", network=design)["valid"] is True
    built = _ask(server, "td_build_project", design=design, project_name="p",
                 output_dir=str(tmp_path), mode="tox")
    assert built["status"] == "SUCCESS", built


@pytest.mark.requires_kb
def test_a_list_loses_the_half_in_a_file_too(server, tmp_path):
    """A list in a parameter came out as Python writes one, the half as the six signs
    \\ud83d: not the text the design gave. Refused like the text by itself."""
    design = {"operators": [_op(params={"text": [CUT, "b"]})]}
    said = _ask(server, "td_validate", network=design)["errors"]
    assert len(said) == 1 and "'t': parameter 'text' \"Hello \\ud83d\"" in said[0]["message"]


def test_one_sentence_names_every_place_and_counts_the_rest():
    ops = [_op(f"t{i}", params={"text": f"{'a' * 50}{HALF}\n{'b' * 50}"}) for i in range(11)]
    said, = design_parts.settle({"operators": ops}).problems
    assert ("stands in 't0': parameter 'text' ..."
            f"\"{'a' * 20}\\ud83d\\n{'b' * 19}\"...; 't1': ") in said
    assert "'t7'" in said and "'t8'" not in said and " and 3 more. No file can hold one" in said


def test_a_letter_in_two_halves_that_nobody_joined_is_no_letter_either():
    """Python code can hold the two side by side; UTF-8 has no form for them as they are."""
    said, = design_parts.settle({"operators": [_op(params={"text": "\ud83d\ude42"})]}).problems
    assert "\"\\ud83d\\ude42\"" in said
    assert design_parts.settle({"operators": [_op(params={"text": WHOLE})]}).problems == []


@pytest.mark.requires_kb
def test_no_key_the_builder_reads_ends_in_pythons_own_error(tmp_path):
    """Every key of an operator the builder knows, also one it learns later: the half is
    written nowhere, or the build stops before its first file. (``type`` and ``family``:
    td_build_project has its own check of them before it calls a builder.)"""
    from core import design, node_keys
    from meta_agentic.execution.tox_builder import ToxBuilder
    # The keys are in core/node_keys.py now (ticket 250); the last five are those the
    # builder's old list also had.
    known = (node_keys._READ | node_keys._WRITTEN_BY_TOOLS | set(design.REMARK_KEYS)
             | {"sync", "tile", "viewport", "embed_tox", "palette_runtime", "shader_dat"})
    wrong = []
    for key in sorted(known - {"type", "family"}):
        for node in (_op(), _comp(), _op("d", "text", "DAT")):
            for given in (CUT, [[CUT]], {"a": CUT}):
                folder = tmp_path / str(len(wrong))
                try:
                    ToxBuilder(str(folder), verbose=False).build_tox(
                        {"operators": [{**node, key: given}]}, "p")
                except UnicodeEncodeError:
                    wrong.append((key, node["type"], given))
                except (ValueError, TypeError, AttributeError):     # refused another way
                    pass
    assert not wrong
