"""Ticket 209, second half: names TouchDesigner does not take.

TouchDesigner's ``create()`` refuses every name with a character other than A to Z, 0 to 9
and the underscore, and its ``toecollapse`` leaves out everything from such a file on when
the character is a space or not ASCII. td_validate judged the names of the top level only,
and only for spaces; a build judged none.

A name inside a design is refused by both tools at every depth, in one sentence that gives
a name that works. The name of the project is a file name and may hold anything: a .tox
keeps it, and the component inside gets a name TouchDesigner takes.

What needs no knowledge base runs without one: the rule, the refusal by the builders, the
project's name. The three tools side by side need it.
"""
import asyncio
import copy
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap  # noqa: E402

bootstrap.setup()

import design_build  # noqa: E402
import stand_in_tools  # noqa: E402
from cli import td_build, td_validate  # noqa: E402
from core import op_names  # noqa: E402
from paths import resolve_td_tool  # noqa: E402
from validation.td_rules_validator import TDRulesValidator  # noqa: E402

BOTH = pytest.mark.parametrize("mode", ["toe", "tox"])


def _op(name, kind="noise", family="TOP", **more):
    return {"name": name, "type": kind, "family": family, **more}


def _comp(name, *ops, **more):
    return {"name": name, "type": "base", "family": "COMP", "operators": list(ops), **more}


def _in(name, *ops, **more):
    return {"name": name, "operators": list(ops), **more}


# what holds the name: (the design, the name, where the design lists it, a name that works)
REFUSED = {
    "an operator at the top": (
        {"operators": [_op("my noise")]}, "my noise", "operators[0]", "my_noise"),
    "a component with children": (
        {"operators": [_comp("Audio Analysis", _op("n1")), _comp("viz", _op("n2"))]},
        "Audio Analysis", "operators[0]", "Audio_Analysis"),
    "a container": (
        {"containers": [_in("Audio Analysis", _op("n1")), _in("viz", _op("n2"))]},
        "Audio Analysis", "containers[0]", "Audio_Analysis"),
    "an operator in a container": (
        {"containers": [_in("viz", _op("n1"), _op("Bühne"))]},
        "Bühne", "containers[0].operators[1]", "B_hne"),
    "an operator two levels down": (
        {"operators": [_comp("a", _comp("b", _op("n1"), _op("n-2")))]},
        "n-2", "operators[0].operators[0].operators[1]", "n_2"),
    "a container in a container": (
        {"containers": [_in("a", _op("n1"), containers=[_in("日本", _op("n2"))])]},
        "日本", "containers[0].containers[0]", "__"),
    "a palette component at the top": (
        {"operators": [{"name": "my glow", "palette": "bloom"}]},
        "my glow", "operators[0]", "my_glow"),
    "a palette component in a container": (
        {"containers": [_in("viz", {"name": "glow.1", "palette": "bloom"})]},
        "glow.1", "containers[0].operators[0]", "glow_1"),
    # (at the top level a name such as "viz/noise1" is a path: ticket 266)
    "a path in place of a name": (
        {"operators": [_comp("a", _op("viz/noise1"))]}, "viz/noise1",
        "operators[0].operators[0]", "viz_noise1"),
}


def _build(design, folder, mode, name="p"):
    return asyncio.run(design_build.run_build(
        copy.deepcopy(design), None, None, name, str(folder), mode))


# --------------------------------------------------------------------------------------
# The rule
# --------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, legal", [
    # measured with create() and tdu.legalName, TouchDesigner 2025.33550
    ("noise1", "noise1"), ("Noise1", "Noise1"), ("1noise", "1noise"), ("_n", "_n"),
    ("noise 1", "noise_1"), ("noise-1", "noise_1"), ("noise.1", "noise_1"),
    ("noise#1", "noise_1"), (" noise1", "_noise1"), ("noise1 ", "noise1_"),
    ("bühne", "b_hne"),
    # create() refuses it; TouchDesigner's help gives the underscore
    ("noise/1", "noise_1"),
    # the documented example of its function
    ("a#bc def", "a_bc_def"),
    ("noise1\n", "noise1_"), ("日本", "__"), ("n²", "n_"), ("n٣", "n_"),
])
def test_the_rule_is_touchdesigners(name, legal):
    assert op_names.legal_name(name) == legal
    assert op_names.is_legal(name) is (name == legal)
    assert op_names.is_legal(legal)
    assert op_names.problem(legal) is None and op_names.problem("") is None


@pytest.mark.parametrize("name, said", [
    ("Audio Analysis", "cannot contain spaces"),
    ("Bühne", "cannot contain 'ü'"),
    ("a b-c", "cannot contain spaces or '-'"),
    ("a.b-c.d#", "cannot contain '.', '-' or '#'"),
])
def test_the_sentence_names_what_is_wrong(name, said):
    assert f"Operator name '{name}' {said}" in op_names.problem(name, "operators[0]")


# --------------------------------------------------------------------------------------
# A name inside the design
# --------------------------------------------------------------------------------------

@BOTH
@pytest.mark.parametrize("case", REFUSED)
def test_a_build_refuses_the_name_and_writes_nothing(tmp_path, case, mode):
    design, name, where, better = REFUSED[case]
    answer = _build(design, tmp_path / "out", mode)
    assert answer["status"] == "ERROR", answer
    assert op_names.problem(name, where, better) in answer["message"], answer["message"]
    assert f"'{better}'" in answer["message"]
    assert list((tmp_path / "out").iterdir()) == []


@pytest.mark.parametrize("described", [False, True])
def test_a_parent_of_the_parent_form_is_judged_too(tmp_path, described):
    """`"parent"` makes a component of that name, described in the design or not."""
    ops = [_op("n1", parent="Audio Analysis")]
    if described:
        ops.append({"name": "Audio Analysis", "type": "base", "family": "COMP"})
    answer = _build({"operators": ops}, tmp_path / "out", "tox")
    assert answer["status"] == "ERROR" and "'Audio_Analysis'" in answer["message"], answer
    assert answer["message"].count("Operator name") == 1


def test_the_name_given_is_free():
    """Not the name of a node beside it, not one given to another node, and not one that
    differs only in upper and lower case (one file on Windows)."""
    from core import design_parts
    design = {"operators": [_op("a_b"), _op("a b"), _op("a-b"), _op("X_Y"), _op("x y")]}
    said = design_parts.settle(design).problems
    assert len(said) == 3
    for sentence, better in zip(said, ("a_b1", "a_b2", "x_y1")):
        assert f"'{better}'" in sentence, sentence


def test_every_name_is_said_once_and_a_sound_design_says_nothing():
    from core import design_parts
    bad = {"containers": [_in("a b", _op("c d"), _op("ok"))], "operators": [_op("e f")]}
    said = design_parts.settle(bad).problems
    assert len(said) == 3 and len(set(said)) == 3, said
    assert design_parts.settle({"operators": [_op("1noise"), _op("Noise1")]}).problems == []


def test_a_parsed_network_is_judged_by_the_same_rule():
    """The other shape td_validate takes: a flat list of operators with their paths."""
    def report(name):
        return TDRulesValidator(registry=object()).validate({
            "metadata": {"project_name": "p", "mode": "toe"},
            "operators": [{"name": name, "family": "TOP", "type": "noise",
                           "path": f"/project1/viz/{name}"}]})
    for name in ("my noise", "Bühne", "n-1"):
        errors = report(name).errors
        assert [e.message for e in errors] == [op_names.problem(name, "operators[0]")]
    for name in ("noise1", "1noise"):       # TouchDesigner takes a leading digit
        found = report(name)
        assert found.errors == [] and found.warnings == [], name


@pytest.fixture(scope="module")
def _stack():
    return td_build.build_validation_stack()


@pytest.fixture
def commands(tmp_path, monkeypatch, capsys, _stack):
    """commands(command, design, *arguments) -> (exit code, stdout, stderr), in this
    process, with one knowledge base for all runs and the stand-ins for packing."""
    stand_in_tools.install(monkeypatch)
    for command in (td_build, td_validate):
        monkeypatch.setattr(command, "build_validation_stack", lambda: _stack)

    def start(command, design, *arguments):
        source = tmp_path / "design.json"
        source.write_text(json.dumps(design), encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["command", str(source), *map(str, arguments)])
        capsys.readouterr()
        code = command.main()
        return (code, *capsys.readouterr())
    return start


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", REFUSED)
def test_every_tool_gives_the_same_sentence(commands, tmp_path, case):
    design, name, where, better = REFUSED[case]
    sentence = op_names.problem(name, where, better)
    code, out, err = commands(td_validate, design, "--json")
    said = json.loads(out)
    assert code == 1 and said["valid"] is False, (out, err)
    assert sum(sentence in str(e) for e in said["errors"]) == 1, said
    for file in ("p.toe", "p.tox"):
        code, out, err = commands(td_build, design, "-o", tmp_path / "out" / file)
        said = json.loads(out)
        assert code == 1 and said["status"] == "ERROR", (out, err)
        assert sentence in said["message"], said


# --------------------------------------------------------------------------------------
# The name of the project
# --------------------------------------------------------------------------------------

SOUND = {"operators": [_op("noise1"), _op("null1", "null")],
         "containers": [_in("viz", _op("noise2"))],
         "connections": [{"from": "noise1", "to": "null1"}]}

PROJECTS = {"My Show": "My_Show", "Bühne": "B_hne", "日本": "__", "1-show": "1_show",
            "Jo's": "Jo_s", "2024": "2024", "My_Show": "My_Show"}


def _inside(packed):
    """The files in a packed file of the stand-ins."""
    return [rel for rel, _content in
            json.loads(packed.read_bytes()[len(stand_in_tools.MAGIC):].splitlines()[0])["files"]]


@pytest.mark.parametrize("project", PROJECTS)
def test_a_tox_keeps_its_file_name_and_holds_a_component_of_a_legal_name(
        tmp_path, monkeypatch, project):
    stand_in_tools.install(monkeypatch)
    answer = _build(SOUND, tmp_path, "tox", project)
    assert answer["status"] == "SUCCESS", answer
    packed = Path(answer["output_file"])
    assert packed == tmp_path / f"{project}.tox" and packed.is_file()
    root, inside = PROJECTS[project], _inside(packed)
    for rel in ("noise1.n", "null1.n", "viz.n", "viz/noise2.n"):
        assert f"{root}/{rel}" in inside, inside
    assert f"{root}.n" in inside
    assert all(rel.startswith(root) or "/" not in rel and rel.startswith(".") for rel in inside)
    lines = [line for line in answer.get("adjusted") or [] if "project" in line]
    if root == project:
        assert lines == []
    else:
        assert len(lines) == 1 and f"'{project}'" in lines[0] and f"'{root}'" in lines[0], answer


@pytest.mark.skipif(not (resolve_td_tool("toecollapse") and resolve_td_tool("toeexpand")),
                    reason="needs TouchDesigner's toecollapse and toeexpand")
@pytest.mark.parametrize("project", ["My Show", "Bühne", "日本", "1-show"])
def test_the_real_programs_pack_such_a_file_whole(tmp_path, project):
    """The build reads the file back itself: SUCCESS without a warning is all of it."""
    answer = _build(SOUND, tmp_path, "tox", project)
    assert answer["status"] == "SUCCESS" and not answer.get("warnings"), answer
    assert (tmp_path / f"{project}.tox").is_file()


@pytest.mark.parametrize("project", ["My Show", "Bühne", "日本"])
def test_a_toe_needs_no_other_name(tmp_path, monkeypatch, project):
    """A .toe holds /project1; the project's name is the file's only."""
    stand_in_tools.install(monkeypatch)
    answer = _build(SOUND, tmp_path, "toe", project)
    assert answer["status"] == "SUCCESS" and "adjusted" not in answer, answer
    assert Path(answer["output_file"]) == tmp_path / f"{project}.toe"
    assert "project1/viz/noise2.n" in _inside(tmp_path / f"{project}.toe")


@pytest.mark.requires_kb                # it writes a parameter
@pytest.mark.parametrize("root", ["My Show", "My_Show", "project1"])
def test_an_expression_may_name_the_project_either_way(tmp_path, monkeypatch, root):
    """A list of expressions names an operator by its path from the project."""
    stand_in_tools.install(monkeypatch)
    design = {**SOUND, "expressions": [
        {"operator": f"{root}/noise1", "param": "period", "expression": "me.time.seconds"}]}
    answer = _build(design, tmp_path, "tox", "My Show")
    assert answer["status"] == "SUCCESS", answer
    parm = tmp_path / "My Show.tox.dir" / "My_Show" / "noise1.parm"
    assert "me.time.seconds" in parm.read_text(encoding="utf-8"), answer
    assert not answer.get("warnings"), answer


@pytest.mark.requires_kb
def test_the_command_line_says_what_the_component_is_named(commands, tmp_path):
    code, out, err = commands(td_build, SOUND, "-o", tmp_path / "out" / "My Show.tox")
    said = json.loads(out)
    assert code == 0 and said["status"] == "SUCCESS", (out, err)
    assert any("'My_Show'" in line for line in said["adjusted"]), said
    assert "My_Show/noise1.n" in _inside(tmp_path / "out" / "My Show.tox")
