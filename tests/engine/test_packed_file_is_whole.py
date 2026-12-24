"""Ticket 209: a packed file is compared with its .toc before a build says SUCCESS.

toecollapse stops at the first entry of the .toc it cannot open, writes the file with what it
has and returns 0. The builders took any file over 50 (.tox) or 100 (.toe) bytes for a good
one, so a project named "My Show" came out empty, and a container "Audio Analysis" took
everything listed after it along, both with SUCCESS.

The programs are stood in for (stand_in_tools.py: they stop, answer and return as the real
ones were measured to), so this runs without TouchDesigner. The last test asks the real ones
where they are installed.
"""
import asyncio
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

import stand_in_tools  # noqa: E402
from paths import resolve_td_tool  # noqa: E402
import design_build  # noqa: E402
from meta_agentic.execution import packing  # noqa: E402

KINDS = pytest.mark.parametrize("kind", ["toe", "tox"])
WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="names that differ in case only "
                             "are one file on Windows")


def _project(folder, entries, kind="tox", absent=()):
    """A working folder with these entries, and its .toc."""
    work = folder / f"p.{kind}.dir"
    for rel in entries:
        if rel not in absent:
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            (work / rel).write_text("TOP:noise\ntile 0 0 100 100\nflags =  parlanguage 0\nend\n",
                                    encoding="utf-8")
    toc = folder / f"p.{kind}.toc"
    toc.write_text(("# 4 0 0 0 1\n" if kind == "tox" else "") + "\n".join(entries) + "\n",
                   encoding="utf-8", newline="\n")
    return toc


def _pack(toc, program="toecollapse"):
    log, warnings = [], []
    return packing.pack(program, toc, log.append, warnings.append), log, warnings


def _refused(toc, program="toecollapse"):
    with pytest.raises(packing.PackedFileIncomplete) as e:
        _pack(toc, program)
    assert not toc.with_suffix("").exists(), "an incomplete file must not stay"
    return str(e.value)


# ---------------------------------------------------------------------------
# The pack step
# ---------------------------------------------------------------------------
@KINDS
def test_a_whole_file_is_packed_without_a_word(tmp_path, monkeypatch, kind):
    tools = stand_in_tools.install(monkeypatch)
    packed, log, warnings = _pack(_project(tmp_path, [".build", "p.n", "p/#a.n", "p/b-1.n"], kind))
    assert packed == tmp_path / f"p.{kind}" and packed.is_file()
    assert warnings == [] and any("all 4 files are in" in line for line in log)
    assert [c[0] for c in tools.calls] == ["toecollapse", "toeexpand"]
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        f"p.{kind}", f"p.{kind}.dir", f"p.{kind}.toc"], "the check leaves nothing behind"


@KINDS
@pytest.mark.parametrize("name", ["Audio Analysis", "Bühne", "日本"])
def test_a_name_toecollapse_cannot_read_is_an_error(tmp_path, monkeypatch, kind, name):
    stand_in_tools.install(monkeypatch)
    said = _refused(_project(tmp_path, [".build", f"p/{name}.n", f"p/{name}/x.n", "p/viz.n"], kind))
    assert f"'p.{kind}' came out incomplete and was removed" in said
    assert f"Of the 4 files the project is made of, 3 are not in it; the first is 'p/{name}.n'" in said
    assert f"Rename '{name}'" in said and "outside ASCII" in said


def test_a_file_that_went_away_is_an_error(tmp_path, monkeypatch):
    stand_in_tools.install(monkeypatch)
    said = _refused(_project(tmp_path, ["p.n", "p/a.n", "p/b.n"], absent=["p/a.n"]))
    assert "the first is 'p/a.n'" in said and "no longer in the working folder" in said


@WINDOWS
def test_two_names_that_differ_in_case_only_are_an_error(tmp_path, monkeypatch):
    """toecollapse says nothing here: the second file took the first's place on the disk."""
    stand_in_tools.install(monkeypatch)
    said = _refused(_project(tmp_path, ["p.n", "p/a.n", "p/A.n", "p/c.n"]))
    assert "1 is not in it; the first is 'p/A.n'" in said
    assert "'p/a.n' differ only in upper and lower case" in said


def test_an_entry_lost_without_a_word_is_an_error(tmp_path, monkeypatch):
    tools = stand_in_tools.install(monkeypatch)
    tools.keep = 2
    toc = _project(tmp_path, ["p.n", "p/a.n", "p/b.n"])
    assert "the first is 'p/b.n'. TouchDesigner's toecollapse said: nothing." in _refused(toc)


def test_a_path_too_long_for_toecollapse_is_an_error(tmp_path, monkeypatch):
    tools = stand_in_tools.install(monkeypatch)
    toc = _project(tmp_path, ["p.n", "p/a.n"])

    def stops_at_the_second(toc):
        stand_in_tools.collapse(toc, keep=1)
        return 0, f"Warning. Unable to find file {toc.with_suffix('.dir').as_posix()}/p/a.n \r\n"

    tools.collapse = stops_at_the_second
    monkeypatch.setattr(packing, "_LONGEST_PATH", 20)
    said = _refused(toc)
    assert "stopped at 'p/a.n'" in said and "output_dir with a shorter path" in said


def test_a_path_too_long_for_the_check_alone_is_no_error(tmp_path, monkeypatch):
    """toeexpand has the same limit, and the folder it reads back in can be the deeper one:
    with the real programs a path of 258 characters was packed and not read back."""
    tools = stand_in_tools.install(monkeypatch)
    toc = _project(tmp_path, ["p.n", "p/a.n", "p/b.n"])

    def stops_at_the_second(packed):
        code, said = stand_in_tools.expand(packed)
        listed = packed.with_name(packed.name + ".toc")
        listed.write_text("# 4 0 0 0 1\np.n\n", encoding="utf-8")
        monkeypatch.setattr(packing, "_LONGEST_PATH", len(str(packed.parent)))
        return code, said

    tools.expand = stops_at_the_second
    packed, _log, warnings = _pack(toc)
    assert packed.is_file()
    assert len(warnings) == 1 and "packed but not checked" in warnings[0], warnings
    # A loss toecollapse names itself is an error all the same.
    toc = _project(tmp_path, ["p.n", "p/a.n", "p/b c.n"])
    assert "stopped at 'p/b c.n'" in _refused(toc)


def test_a_file_toeexpand_cannot_read_is_an_error(tmp_path, monkeypatch):
    tools = stand_in_tools.install(monkeypatch)

    def garbage(toc):
        toc.with_suffix("").write_bytes(b"packed " * 40)
        return 0, ""

    tools.collapse = garbage
    assert "cannot be read back and was removed" in _refused(_project(tmp_path, ["p.n"]))


def test_without_toeexpand_the_answer_says_the_file_is_unchecked(tmp_path, monkeypatch):
    stand_in_tools.install(monkeypatch, expander=False)
    packed, _log, warnings = _pack(_project(tmp_path, ["p.n", "p/a.n"]))
    assert packed.is_file()
    assert len(warnings) == 1 and "packed but not checked" in warnings[0]
    assert "toeexpand was not found" in warnings[0]
    # What toecollapse itself says is enough for an error.
    said = _refused(_project(tmp_path, ["p.n", "p/a b.n", "p/c.n"]))
    assert "stopped at 'p/a b.n'" in said and "Rename 'a b'" in said


def test_a_toeexpand_that_hangs_is_a_warning(tmp_path, monkeypatch):
    tools = stand_in_tools.install(monkeypatch)

    def hang(_file):
        raise subprocess.TimeoutExpired(cmd="toeexpand", timeout=1)

    tools.expand = hang
    packed, _log, warnings = _pack(_project(tmp_path, ["p.n"]))
    assert packed.is_file() and "did not finish" in warnings[0]


def test_the_toeexpand_beside_toecollapse_is_used(tmp_path):
    """Two TouchDesigner versions on one computer: the file is read back by the one that
    packed it, not by the first one found."""
    folder = tmp_path / "one version"
    folder.mkdir()
    program = stand_in_tools.write_programs(folder)
    assert packing._toeexpand_for(program).parent == folder
    packed, _log, warnings = _pack(_project(tmp_path, ["p.n", "p/a.n"]), program)
    assert packed.is_file() and warnings == []


# ---------------------------------------------------------------------------
# The tool's answer
# ---------------------------------------------------------------------------
@KINDS
def test_the_tool_says_error_and_the_build_before_is_put_back(tmp_path, monkeypatch, kind):
    tools = stand_in_tools.install(monkeypatch)

    def build():
        return asyncio.run(design_build.run_build(
            {"operators": []}, None, None, "show", str(tmp_path), kind))

    assert build()["status"] == "SUCCESS"
    before = (tmp_path / f"show.{kind}").read_bytes()
    tools.keep = 1
    answer = build()
    assert answer["status"] == "ERROR" and "output_file" not in answer
    assert f"'show.{kind}' came out incomplete" in answer["message"]
    assert (tmp_path / f"show.{kind}").read_bytes() == before
    assert not list(tmp_path.glob(".*previous")), "nothing set aside may linger"


@KINDS
def test_a_first_build_that_fails_leaves_no_file(tmp_path, monkeypatch, kind):
    stand_in_tools.install(monkeypatch).keep = 1
    answer = asyncio.run(design_build.run_build(
        {"operators": []}, None, None, "show", str(tmp_path), kind))
    assert answer["status"] == "ERROR"
    assert not (tmp_path / f"show.{kind}").exists()


# ---------------------------------------------------------------------------
# The real programs
# ---------------------------------------------------------------------------
@pytest.mark.skipif(resolve_td_tool("toecollapse") is None or resolve_td_tool("toeexpand") is None,
                    reason="TouchDesigner's toecollapse and toeexpand are not installed")
def test_the_real_programs_answer_as_the_stand_ins(tmp_path):
    program = resolve_td_tool("toecollapse")
    whole, _log, warnings = _pack(
        _project(tmp_path, [".build", "p.n", "p/#a.n", "p/b-1.n", "p/zz.n"]), program)
    assert whole.is_file() and warnings == []
    said = _refused(_project(tmp_path, ["p.n", "p/a b.n", "p/zz.n"]), program)
    assert "2 are not in it; the first is 'p/a b.n'" in said
