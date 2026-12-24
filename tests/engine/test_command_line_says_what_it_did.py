"""Ticket 185: the offline commands say what they really did (findings 67 and 68 of the
review of 23 December 2026).

``td_build.py`` met a file it could not build from with a fault that was not the one: a
parsed .toe/.tox without ``--format lossless`` was an internal error, or an operator without
a family; a list with a .toe asked for was an internal error too, and a number a Python
traceback. And its step for packing by hand asked whether a table of contents lies in the
folder, not whether this run wrote it: after a refused design it named the project of the
run before, and beside an older packed file it named nothing.

One sentence for one fault: the rule for a file that is no design stands in
``core/design.py``, so ``td_validate.py``, ``td_convert.py`` and the tools give it too.
"""
import json
import os
import stat
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

from cli import td_build, td_convert, td_validate  # noqa: E402
from core import design as reader  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402

NOISE = {"name": "noise1", "type": "noise", "family": "TOP"}
SOUND = {"operators": [NOISE], "connections": []}

# What td_fixture_pipeline.py writes and expand_toe_file answers, cut to one operator.
PARSED = {
    "format_version": "2.0.0", "format_layer": "lossless",
    "metadata": {"project_name": "old", "mode": "toe", "root_comp": "project1"},
    "lossless_data": {"raw_files": {"project1/noise1.n": "TOP:noise\nend\n"},
                      "toc_order": ["project1/noise1.n"]},
    "operators": [{"path": "/project1/noise1", "name": "noise1", "type": "noise",
                   "family": "TOP", "parameters": {"period": {"value": "2"}}}]}

NO_OBJECT = {"a list": [NOISE], "text": "noise", "a number": 7, "true or false": True}


@pytest.fixture
def without_kb(monkeypatch):
    """The commands with a converter that knows no operator: what is refused here is
    refused before an operator is looked up."""
    converter = FormatConverter(registry=object())
    for command in (td_build, td_validate):
        monkeypatch.setattr(command, "build_validation_stack", lambda: (None, converter, None))
    monkeypatch.setattr(td_convert, "build_converter", lambda: (None, converter))


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """run(command, design, *arguments) -> (exit code, stdout, stderr), in this process."""
    def start(command, design, *arguments):
        source = tmp_path / "design.json"
        source.write_text(json.dumps(design), encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["command", str(source), *map(str, arguments)])
        capsys.readouterr()
        code = command.main()
        return (code, *capsys.readouterr())
    return start


def _nothing_built(answer, folder):
    code, out, err = answer
    assert code == 1, (out, err)
    said = json.loads(out)
    assert said["status"] == "ERROR", said
    assert "internal error" not in said["message"], said
    assert "Traceback" not in err, err
    assert "pack it by hand" not in err, err
    assert not folder.exists() or list(folder.iterdir()) == []
    return said["message"]


# ---------------------------------------------------------------------------
# A parsed file given as a design
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("wrap", [lambda d: d, lambda d: {"network_design": d}],
                         ids=["itself", "in network_design"])
def test_a_parsed_file_is_no_design_and_the_sentence_names_the_option(wrap):
    problems = reader.wrapper_problems(wrap(PARSED))
    assert len(problems) == 1, problems
    for word in ('"format_layer": "lossless"', "td_build.py", "--format lossless"):
        assert word in problems[0], problems[0]


@pytest.mark.parametrize("output", ["p.toe", "p.tox"])
def test_the_build_command_names_the_option_for_a_parsed_file(without_kb, run, tmp_path, output):
    said = _nothing_built(run(td_build, PARSED, "-o", tmp_path / "out" / output),
                          tmp_path / "out")
    assert said == reader.wrapper_problems(PARSED)[0]


def test_the_check_and_the_conversion_say_the_same_of_a_parsed_file(without_kb, run):
    sentence = reader.wrapper_problems(PARSED)[0]
    for command, options in ((td_validate, ()),
                             (td_convert, ("--from", "builder", "--to", "canonical"))):
        code, out, err = run(command, PARSED, *options)
        assert (code, out) == (2, ""), (out, err)
        assert sentence in err and "Traceback" not in err, err
    code, out, _ = run(td_validate, PARSED, "--json")
    assert code == 1 and [e["message"] for e in json.loads(out)["errors"]] == [sentence]


@pytest.mark.requires_kb
def test_the_build_tool_says_the_same_of_a_parsed_file(server, tmp_path):
    import asyncio
    answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
        "design": PARSED, "project_name": "p", "output_dir": str(tmp_path / "out"),
        "mode": "toe"}))[0].text)
    assert answer["status"] == "ERROR"
    assert answer["message"] == reader.wrapper_problems(PARSED)[0]


@pytest.mark.parametrize("label", ["a design", *NO_OBJECT])
def test_the_option_on_a_file_that_was_never_parsed_is_answered(run, tmp_path, label):
    """The other way round: ``--format lossless`` and a design."""
    code, out, err = run(td_build, {"a design": SOUND, **NO_OBJECT}[label],
                         "-o", tmp_path / "out" / "p.toe", "--format", "lossless")
    assert (code, out) == (2, ""), (out, err)
    assert "--format lossless" in err and "Traceback" not in err, err
    assert not (tmp_path / "out").exists()


def test_a_parsed_file_is_written_back_from_its_files_only(run, tmp_path):
    """And said so: a value changed under "operators" reached no file (ticket 252)."""
    from core.lossless_json import to_lossless_json_dict
    from parsers.lossless_parser import parse_toe_lossless
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "user_components" / "quotefont.tox.dir"
    parsed = to_lossless_json_dict(parse_toe_lossless(fixture, verbose=False))
    code, out, err = run(td_build, parsed, "-o", tmp_path / "out" / "p.tox", "--format", "lossless")
    assert code == 0, err
    assert '"lossless_data"' in out and '"operators"' in out and "a change made there is not" in out


# ---------------------------------------------------------------------------
# What is no object, and the wrappers
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("output", ["p.toe", "p.tox"])
@pytest.mark.parametrize("label", list(NO_OBJECT))
def test_what_is_no_object_is_refused_in_one_sentence(without_kb, run, tmp_path, label, output):
    said = _nothing_built(run(td_build, NO_OBJECT[label], "-o", tmp_path / "out" / output),
                          tmp_path / "out")
    assert said.startswith("The design must be an object") and f"it is {label}." in said, said
    for command, options in ((td_validate, ()),
                             (td_convert, ("--from", "builder", "--to", "canonical"))):
        code, out, err = run(command, NO_OBJECT[label], *options)
        assert (code, out) == (2, ""), (out, err)
        assert said in err and "Traceback" not in err, err


@pytest.mark.parametrize("output", ["p.toe", "p.tox"])
@pytest.mark.parametrize("design", [{}, [], "", 0, None], ids=repr)
def test_a_file_with_nothing_in_it_is_no_success(without_kb, run, tmp_path, design, output):
    said = _nothing_built(run(td_build, design, "-o", tmp_path / "out" / output),
                          tmp_path / "out")
    assert "nothing would be built" in said, said
    assert run(td_validate, design)[0] == 2


@pytest.mark.parametrize("output", ["p.toe", "p.tox"])
def test_the_arguments_of_the_tool_saved_as_a_file_are_refused_by_name(
        without_kb, run, tmp_path, output):
    """Settled by ticket 151 (pull request 225); on the command line it was not tried."""
    said = _nothing_built(run(td_build, {"design": SOUND}, "-o", tmp_path / "out" / output),
                          tmp_path / "out")
    assert '"design"' in said and said in run(td_validate, {"design": SOUND})[2]


# ---------------------------------------------------------------------------
# The step for packing by hand
# ---------------------------------------------------------------------------
REFUSED = {
    "an operator without a family": {"operators": [{"name": "n1", "type": "noise"}]},
    # refused by the builder itself, after it has written the table of contents
    "a wire to nothing": {**SOUND, "connections": [{"from": "noise1", "to": "gone"}]},
    "a parsed file": PARSED,
    "a list": [NOISE],
}


@pytest.fixture(scope="module")
def _stack():
    return td_build.build_validation_stack()


@pytest.fixture
def broken(tmp_path, monkeypatch, _stack):
    """The build command where toecollapse fails, with one knowledge base for all runs."""
    program = tmp_path / ("broken.cmd" if os.name == "nt" else "broken")
    program.write_text("@exit /b 3\n" if os.name == "nt" else "#!/bin/sh\nexit 3\n",
                       encoding="utf-8")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("TD_TOECOLLAPSE", str(program))
    monkeypatch.setattr(td_build, "build_validation_stack", lambda: _stack)


def _step(err, folder, name):
    """The step for packing by hand is named, and with this run's table of contents."""
    return "To pack it by hand" in err and str(folder / f"{name}.toc") in err


@pytest.mark.requires_kb
@pytest.mark.parametrize("name", ["p.toe", "p.tox"])
def test_the_step_is_named_when_this_run_wrote_the_project_and_only_then(
        broken, run, tmp_path, name):
    folder = tmp_path / "out"

    def refused():
        for label, design in REFUSED.items():
            code, out, err = run(td_build, design, "-o", folder / name)
            assert code == 1 and json.loads(out)["status"] == "ERROR", (label, out, err)
            assert "pack" not in err, (label, err)

    refused()
    for _ in range(2):  # the same project once more is written once more
        code, out, err = run(td_build, SOUND, "-o", folder / name)
        assert code == 1 and _step(err, folder, name), (out, err)
        assert "before this run" not in err, err
    refused()


@pytest.mark.requires_kb
@pytest.mark.parametrize("name", ["p.toe", "p.tox"])
def test_the_step_is_named_beside_an_older_packed_file(broken, run, tmp_path, name):
    """The packed file of an earlier run stays where it is. It is not this project."""
    folder = tmp_path / "out"
    folder.mkdir()
    (folder / name).write_bytes(b"packed before " * 40)
    code, out, err = run(td_build, SOUND, "-o", folder / name)
    assert code == 1 and _step(err, folder, name), (out, err)
    assert f"{name} in that folder is from before this run" in err, err
    assert (folder / name).read_bytes() == b"packed before " * 40
