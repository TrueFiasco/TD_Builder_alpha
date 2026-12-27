"""Ticket 111: the offline command line builds with the builder td_build_project runs.

``Tools/offline Builder tools/td_build.py`` had a writer of its own. It read a design as
``nodes``, a shape no other part of TD Builder reads, and checked nothing: a design in the
tool's shape gave "0 operators ... Success!", and a node, a parameter or a wire it could
not take was left out without a word. The owner ruled on 23 December 2026 that it goes
through the tool's builder. So one design gives the same files, the same refusal and the
same answer on both roads, and that is what is tested here: the command line as a user
starts it (the launcher, in a process of its own) beside the tool as a client calls it.
The starts of the tests run side by side (``ahead`` in tests/conftest.py).

``toecollapse`` is TouchDesigner's own program. These tests point the documented setting
``TD_TOECOLLAPSE`` at a stand-in (``stand_in`` in tests/conftest.py, the programs of
``stand_in_tools.py``), so they run without TouchDesigner.
"""
import asyncio
import copy
import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (_REPO_ROOT, _REPO_ROOT / "scripts" / "design_corpus"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import bootstrap  # noqa: E402

bootstrap.setup()

import handwritten  # noqa: E402  (scripts/design_corpus: the designs written by hand)
import stand_in_tools  # noqa: E402  (beside this file)

LAUNCHER = _REPO_ROOT / "Tools" / "offline Builder tools" / "td_build.py"

# The first design of the ticket's table, in the shape td_build_project takes.
LFO_AND_COMPOSITE = {"operators": [
    {"name": "lfo1", "type": "lfo", "family": "CHOP", "params": {"frequency": 2}},
    {"name": "comp1", "type": "composite", "family": "TOP", "params": {"operand": "over"}}],
    "connections": []}


def _run(design, output, *options, collapse=None, env=None):
    """(exit code, stdout, stderr) of the launcher on a design file, as a user starts it.
    ``env`` is the whole environment to start it in, not an addition to this process's own;
    that one when none is given."""
    output.parent.mkdir(parents=True, exist_ok=True)
    source = output.parent.parent / f"{output.parent.name}.json"
    source.write_text(design if isinstance(design, str) else json.dumps(design),
                      encoding="utf-8")
    settings = {k: v for k, v in (env or os.environ).items()
                if k not in ("TD_BUILDER_ROOT", "TD_BIN_DIR", "TD_TOECOLLAPSE", "TD_TOEEXPAND")}
    if collapse:
        settings["TD_TOECOLLAPSE"] = str(collapse)
    done = subprocess.run([sys.executable, str(LAUNCHER), str(source), "--output", str(output),
                           *options], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=settings, timeout=600)
    return done.returncode, done.stdout, done.stderr


def _start(folder, env, design, output, *options, collapse=stand_in_tools.write_programs):
    """``_run`` as a job of ``ahead``: ``output`` is in the test's own ``folder``, and
    ``collapse`` puts a program in toecollapse's place there, in a folder with a space in its
    name, as TouchDesigner's own can have."""
    if collapse:
        programs = folder / "own stand in"          # beside the one of the fixture stand_in
        programs.mkdir(exist_ok=True)               # a job may start the launcher twice
        collapse = collapse(programs)
    return _run(design, folder / output, *options, collapse=collapse, env=env)


def _files(folder):
    """{path: sha256} of every file below ``folder``."""
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def _said(answer, folder):
    """An answer with its own output folder written as <OUT>, and without the pointer the
    tool's answer carries for a client that dropped the server's instructions."""
    text = json.dumps({k: v for k, v in answer.items() if k != "non_negotiables"})
    for form in {str(folder), str(Path(folder).resolve()), Path(folder).as_posix()}:
        text = text.replace(json.dumps(form)[1:-1], "<OUT>")
    return json.loads(text)


def _tool(server, design, folder, name, mode, monkeypatch, collapse):
    monkeypatch.setenv("TD_TOECOLLAPSE", str(collapse))
    return json.loads(asyncio.run(server.call_tool("td_build_project", {
        "design": copy.deepcopy(design), "project_name": name, "output_dir": str(folder),
        "mode": mode}))[0].text)


# ---------------------------------------------------------------------------
# The shape the tool takes, built
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
@pytest.mark.ahead(job=lambda *at: _start(*at, LFO_AND_COMPOSITE, "out/two.toe"))
def test_a_design_in_the_tools_shape_is_built(tmp_path, ahead):
    code, out, err = ahead
    assert code == 0, (out, err)
    answer = json.loads(out)
    assert (answer["status"], answer["operators"]) == ("SUCCESS", 2), answer
    project = tmp_path / "out" / "two.toe.dir" / "project1"
    assert (project / "lfo1.n").read_text(encoding="utf-8").startswith("CHOP:lfo")
    assert (project / "comp1.n").read_text(encoding="utf-8").startswith("TOP:comp\n")
    assert "frequency 0 2" in (project / "lfo1.parm").read_text(encoding="utf-8")
    assert Path(answer["output_file"]) == tmp_path / "out" / "two.toe"
    assert (tmp_path / "out" / "two.toe").is_file()


@pytest.mark.requires_kb
@pytest.mark.parametrize("output,options,built", [
    ("part.tox", (), "part.tox"),                        # the ending says which
    ("part", ("--mode", "tox"), "part.tox"),             # or --mode does
    ("part", (), "part.toe"),                            # neither: a project
    ("set.v2", ("--mode", "tox"), "set.v2.tox"),         # only .toe/.tox is an ending
])
@pytest.mark.ahead(job=lambda *at, output, options, built:
                   _start(*at, LFO_AND_COMPOSITE, f"out/{output}", *options))
def test_the_output_names_the_file(tmp_path, ahead, output, options, built):
    code, out, err = ahead
    assert code == 0, (out, err)
    assert Path(json.loads(out)["output_file"]).name == built
    assert sorted(p.name for p in (tmp_path / "out").iterdir() if p.suffix in (".toe", ".tox")) \
        == [built]


# ---------------------------------------------------------------------------
# The same files, the same refusals and the same answer as the tool
# ---------------------------------------------------------------------------
_TOP = {"type": "null", "family": "TOP"}
SAME = {
    "wires and a repaired value": {"operators": [
        {"name": "a", "type": "noise", "family": "TOP"},
        {"name": "b", "type": "composite", "family": "TOP", "params": {"operand": "Multiply"}}],
        "connections": [{"from": "a", "to": "b"}, {"from": "a", "to": "b", "to_input": 1}]},
    "a component and a table": {
        "containers": [{"name": "c", "operators": [
            {"name": "in1", "type": "in", "family": "TOP"},
            {"name": "t", "type": "table", "family": "DAT"}]}],
        "table_data": {"t": [["k", "v"], ["one", 1]]}},
    "a warning": {"operators": [{"name": "a", **_TOP, "colour": [1, 0, 0]}]},
    "a type that does not exist": {"operators": [
        {"name": "a", "type": "sparkle", "family": "TOP"}]},
    "a wire to nothing": {"operators": [{"name": "a", **_TOP}],
                          "connections": [{"from": "a", "to": "gone"}]},
    "a palette at the top": {"palette": "bloom", "operators": []},
    # The wire rules are the engine's (core/wires.py): which In op is not said, so refused.
    "a bare wire into a component with two In ops": {
        "operators": [{"name": "a", **_TOP}],
        "containers": [{"name": "c", "operators": [
            {"name": "in1", "type": "in", "family": "TOP"},
            {"name": "in2", "type": "in", "family": "TOP"}]}],
        "connections": [{"from": "a", "to": "c"}]},
    "not an object": [],
}


@pytest.mark.requires_kb
@pytest.mark.parametrize("label,mode", [(label, ("toe", "tox")[n % 2])
                                        for n, label in enumerate(SAME)])
@pytest.mark.ahead(job=lambda *at, label, mode: _start(*at, SAME[label], f"line/p.{mode}"))
def test_one_design_one_answer(server, tmp_path, stand_in, monkeypatch, ahead, label, mode):
    asked = _tool(server, SAME[label], tmp_path / "tool", "p", mode, monkeypatch, stand_in)
    code, out, err = ahead
    assert _said(json.loads(out), tmp_path / "line") == _said(asked, tmp_path / "tool"), err
    assert code == (0 if asked["status"] == "SUCCESS" else 1)
    assert _files(tmp_path / "line") == _files(tmp_path / "tool")
    assert "Traceback" not in err, err  # a refusal is an answer, not a crash


@pytest.mark.requires_kb
def test_every_handwritten_design_gives_the_same_files(server, tmp_path, monkeypatch, capsys):
    """The designs written by hand for the design corpus, the command line in this process
    and with one knowledge base (253 starts would take minutes); ``.toe`` and ``.tox`` by
    turns."""
    from cli import td_build
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def collapse(ext):
        def write(self, name):
            (Path(self.output_dir) / f"{name}.{ext}").write_bytes(b"packed " * 40)
            return Path(self.output_dir) / f"{name}.{ext}"
        return write

    stack = td_build.build_validation_stack()
    monkeypatch.setattr(td_build, "build_validation_stack", lambda: stack)
    monkeypatch.setattr(ToeBuilderBridge, "_collapse", collapse("toe"))
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", collapse("tox"))
    different, built = [], 0
    for n, (label, design) in enumerate(handwritten.designs().items()):
        design, mode = json.loads(json.dumps(design)), ("toe", "tox")[n % 2]
        tool, line = tmp_path / f"{n}t", tmp_path / f"{n}l"
        asked = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "design": copy.deepcopy(design), "project_name": "p", "output_dir": str(tool),
            "mode": mode}))[0].text)
        source = tmp_path / f"{n}.json"
        source.write_text(json.dumps(design), encoding="utf-8")
        capsys.readouterr()
        code = td_build.main([str(source), "-o", str(line / f"p.{mode}")])
        said = json.loads(capsys.readouterr().out)
        built += asked["status"] == "SUCCESS"
        if (_said(said, line), _files(line), code) != (
                _said(asked, tool), _files(tool), 0 if asked["status"] == "SUCCESS" else 1):
            different.append(f"{label} ({mode})")
    assert not different, different
    assert built > 100  # the comparison is of built files, not of refusals


# ---------------------------------------------------------------------------
# The shape the command line alone read
# ---------------------------------------------------------------------------
OLD = {"nodes": [{"path": "/project1/noise1", "type": "noise", "family": "TOP"}]}


@pytest.mark.parametrize("beside", [{}, {"operators": LFO_AND_COMPOSITE["operators"]}])
@pytest.mark.ahead(job=lambda *at, beside:
                   _start(*at, {**OLD, **beside}, "out/old.toe", collapse=None))
def test_the_old_shape_is_refused_by_name(tmp_path, ahead, beside):
    """``nodes`` was read by this program alone; the tool leaves it unread. Beside
    ``operators`` it is refused too: one of the two lists would be left out."""
    code, out, err = ahead
    assert code == 1, (out, err)
    answer = json.loads(out)
    assert answer["status"] == "ERROR"
    for word in ('"nodes"', '"operators"', '"name"', "td_build_project"):
        assert word in answer["message"], answer["message"]
    assert _files(tmp_path / "out") == {}


@pytest.mark.parametrize("option", [("--format", "canonical"), ("--no-validate",)])
@pytest.mark.ahead(job=lambda *at, option:
                   _start(*at, LFO_AND_COMPOSITE, "out/x.toe", *option, collapse=None))
def test_options_that_did_nothing_are_gone(ahead, option):
    """``--format canonical`` read the file as ``nodes`` and built an empty project;
    ``--no-validate`` skipped a check that is now the tool's own, made on every build."""
    code, out, err = ahead
    assert code == 2, (out, err)
    assert option[-1] in err


# ---------------------------------------------------------------------------
# What the command could not start on, and what it could not finish
# ---------------------------------------------------------------------------
@pytest.mark.ahead(job=lambda *at: _start(*at, "{not json", "out/x.toe", collapse=None))
def test_a_file_that_cannot_be_read_ends_with_code_2(tmp_path, ahead):
    """The launcher passes the exit code on (it ended with 0 whatever happened)."""
    code, out, err = ahead
    assert code == 2 and "Invalid JSON" in err, (code, out, err)
    done = subprocess.run([sys.executable, str(LAUNCHER), str(tmp_path / "none.json"), "-o",
                           str(tmp_path / "x.toe")], capture_output=True, text=True, timeout=600)
    assert done.returncode == 2 and "File not found" in done.stderr


def _packs_nothing(folder):
    """A program that fails. (An installed TouchDesigner is found in its default folder, so
    a missing program is stood in for by this one.)"""
    broken = folder / ("broken.cmd" if os.name == "nt" else "broken")
    broken.write_text("@exit /b 3\n" if os.name == "nt" else "#!/bin/sh\nexit 3\n",
                      encoding="utf-8")
    broken.chmod(broken.stat().st_mode | stat.S_IXUSR)
    return broken


LINKED = {"standalone": False, "operators": [
    {"name": "t1", "type": "text", "family": "DAT", "text": "x", "file": "scripts/t1.py"}]}


@pytest.mark.requires_kb
@pytest.mark.ahead(job=lambda *at: (
    _start(*at, LFO_AND_COMPOSITE, "out/two.toe", collapse=_packs_nothing),
    _start(*at, LINKED, "out/three.toe", collapse=_packs_nothing)))
def test_a_project_that_is_not_packed_is_not_a_success(tmp_path, ahead):
    """The project is written, but toecollapse does not pack it (or is not there). The
    command says why, and names the step to do by hand."""
    (code, out, err), linked = ahead
    assert code == 1, (out, err)
    assert json.loads(out)["status"] == "ERROR"
    assert "toecollapse failed with return code 3" in err
    assert "two.toe.toc" in err and "toecollapse" in err
    assert (tmp_path / "out" / "two.toe.dir" / "project1" / "lfo1.n").is_file()

    # The files it links are not written either (ticket 208). Their text is inside, so packing
    # it by hand gives a project that opens; the command names them (ticket 336).
    code, out, err = linked
    assert (code, json.loads(out)["files_not_written"]) == (1, ["scripts/t1.py"]), (out, err)
    assert "To pack it by hand" in err and "scripts/t1.py" in err
    assert "their text is inside" in err
    assert not (tmp_path / "out" / "scripts").exists()


@pytest.mark.requires_kb
@pytest.mark.ahead(job=lambda *at: (_start(*at, LFO_AND_COMPOSITE, "out/two.toe", "--verbose"),
                                    _start(*at, LFO_AND_COMPOSITE, "quiet/two.toe")))
def test_verbose_shows_the_builders_log_beside_the_answer(ahead):
    (code, out, err), quiet = ahead
    assert code == 0
    assert json.loads(out)["operators"] == 2          # stdout holds the answer alone
    assert "Writing 2 flat operators" in err
    assert "Writing" not in quiet[2]


def _without_the_server(folder, env):
    blocked = folder / "blocked"
    blocked.mkdir()
    for name in ("mcp", "mcp_server", "chromadb", "sentence_transformers"):
        (blocked / f"{name}.py").write_text(
            f"raise SystemExit('the command line imported {name}')\n", encoding="utf-8")
    return _start(folder, {**env, "PYTHONPATH": str(blocked)}, LFO_AND_COMPOSITE, "out/two.toe")


@pytest.mark.requires_kb
@pytest.mark.ahead(job=_without_the_server)
def test_it_runs_without_the_server(ahead):
    """The build needs no server: not the ``mcp`` package, and not the search modules the
    server loads."""
    code, out, err = ahead
    assert code == 0, (out, err)


# ---------------------------------------------------------------------------
# A parsed file goes back byte for byte, as before
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
@pytest.mark.ahead(job=lambda *at: _start(*at, LFO_AND_COMPOSITE, "out/two.toe"))
def test_a_lossless_file_is_still_rebuilt_byte_for_byte(tmp_path, ahead):
    from core.lossless_json import to_lossless_json_dict
    from parsers.lossless_parser import parse_toe_lossless

    assert ahead[0] == 0
    parsed = parse_toe_lossless(tmp_path / "out" / "two.toe.dir", verbose=False)
    code, out, err = _run(to_lossless_json_dict(parsed), tmp_path / "back" / "two.toe",
                          "--format", "lossless")
    assert code == 0, (out, err)
    assert _files(tmp_path / "back" / "two.toe.dir") == _files(tmp_path / "out" / "two.toe.dir")
    assert (tmp_path / "back" / "two.toe.toc").is_file()


def test_the_byte_for_byte_writer_does_not_invent_a_project(tmp_path):
    """It wrote a project of its own from a network that was never parsed from a file."""
    from builders.toe_builder import TOEBuilder
    from core.models import FormatLayer, Metadata, TDNetwork

    network = TDNetwork(format_version="2.0", format_layer=FormatLayer.EXTENDED, operators=[],
                        metadata=Metadata(project_name="p", mode="toe", root_comp="project1"))
    with pytest.raises(ValueError, match="td_build_project"):
        TOEBuilder(network, verbose=False).build(tmp_path / "p.toe")
    assert list(tmp_path.iterdir()) == []
