"""Ticket 228: expand_toe_file says when only a part of the file was read.

toeexpand stops at the first file it cannot write, for example one whose path is longer than
Windows allows. Measured with 2025.33550 and 2025.33070: it says "Unable to create file '...'",
writes its list only up to there, so the list and the files agree (15 of 27 in both), and
returns 0, where a good run returns 1. The answer looked like the whole project.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

pytestmark = pytest.mark.usefixtures("no_packing")
WHOLE = "p.tox expanded into directory p.tox.dir and\r\nlisted in file p.tox.toc\r\n"
STOPPED = "Unable to create file 'p/box/last.n'\r\n"
DESIGN = {"operators": [
    {"name": "first", "type": "null", "family": "TOP"},
    {"name": "box", "type": "base", "family": "COMP", "operators": [
        {"name": "inside", "type": "null", "family": "TOP"},
        {"name": "last", "type": "null", "family": "TOP"}]}]}


@pytest.fixture
def expanded(tmp_path):
    """The folder and the list of a component of three operators, as toeexpand writes them."""
    from meta_agentic.execution.tox_builder import ToxBuilder
    ToxBuilder(str(tmp_path / "built"), verbose=False).build_tox(json.loads(json.dumps(DESIGN)), "p")
    folder = tmp_path / "built" / "p.tox.dir"
    toc = tmp_path / "built" / "p.tox.toc"
    assert folder.is_dir() and toc.is_file()
    return SimpleNamespace(folder=folder, toc=toc,
                           entries=[ln for ln in toc.read_text().split("\n")[1:] if ln])


def _expander(monkeypatch, expanded, *, written, listed, said, code):
    """toeexpand, which writes only the entries ``written`` and lists ``listed``."""
    import paths
    monkeypatch.setattr(paths, "resolve_td_tool", lambda *_a, **_k: "C:/TD/bin/toeexpand.exe")

    def run(args, **_kw):
        packed = Path(args[1])
        for rel in written:
            target = packed.with_name(packed.name + ".dir") / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((expanded.folder / rel).read_bytes())
        packed.with_name(packed.name + ".toc").write_text("\n".join(["# 4 0 0 0 1", *listed]) + "\n")
        return SimpleNamespace(returncode=code, stdout=b"", stderr=said.encode())

    monkeypatch.setattr(subprocess, "run", run)


@pytest.fixture
def packed(tmp_path):
    file = tmp_path / "p.tox"
    file.write_bytes(b"packed")
    return file


def _ask(probe, path, **more):
    return probe.call("expand_toe_file", {"toe_path": str(path), **more}).json()


def _before(expanded, name):
    at = next(i for i, e in enumerate(expanded.entries) if e.endswith(name))
    return expanded.entries[:at]


@pytest.mark.parametrize("mode", ["summary", "full"])
def test_a_stop_is_said_though_the_list_agrees_with_the_files(
        probe, monkeypatch, expanded, packed, mode):
    part = _before(expanded, "last.n")
    _expander(monkeypatch, expanded, written=part, listed=part, said=STOPPED, code=0)
    answer = _ask(probe, packed, mode=mode)
    assert answer["ok"] is True and answer["data"], "what was read is still answered"
    said = answer["incomplete"]
    assert "'p/box/last.n'" in said and "p.tox" in said and str(len(part)) in said
    assert list(answer).index("incomplete") < list(answer).index("data"), "said first"


def test_a_path_that_is_too_long_is_the_reason_and_the_way_out_is_named(
        probe, monkeypatch, expanded, packed):
    long = "p/" + "/".join(["folder_" + "x" * 50] * 5) + "/last.n"
    part = _before(expanded, "last.n")
    _expander(monkeypatch, expanded, written=part, listed=part,
              said=f"Unable to create file '{long}'\r\n", code=0)
    said = _ask(probe, packed)["incomplete"]
    assert "characters long" in said and "259" in said
    assert "short path" in said and ".dir" in said and "toeexpand.exe" in said


def test_a_folder_that_is_too_long_is_the_reason_too(probe, monkeypatch, expanded, packed):
    """Windows takes 247 characters for a folder, 12 fewer than for a file (ticket 252)."""
    work = Path(tempfile.gettempdir()) / "tdb_12345678" / "p.tox.dir"
    room = 250 - len(str(work)) - 1
    long = "p/" + "x" * (room - 2) + "/a.n"
    assert len(str(work / long)) < 259, "the file itself would be short enough"
    part = _before(expanded, "last.n")
    _expander(monkeypatch, expanded, written=part, listed=part,
              said=f"Unable to create file '{long}'\r\n", code=0)
    said = _ask(probe, packed)["incomplete"]
    assert "no reason" not in said and "250 characters long" in said and "247" in said
    assert "short path" in said and "toeexpand.exe" in said


def test_a_listed_file_that_is_not_there_is_said(probe, monkeypatch, expanded, packed):
    lost = [e for e in expanded.entries if "/last." in e]
    _expander(monkeypatch, expanded, written=[e for e in expanded.entries if e not in lost],
              listed=expanded.entries, said=WHOLE, code=1)
    said = _ask(probe, packed)["incomplete"]
    assert lost[0] in said and f"{len(lost)} of the {len(expanded.entries)} files" in said


@pytest.mark.parametrize("code", [0, 1])
def test_a_whole_expansion_says_nothing(probe, monkeypatch, expanded, packed, code):
    """The return code is 1 after a good run and says nothing by itself."""
    _expander(monkeypatch, expanded, written=expanded.entries, listed=expanded.entries,
              said=WHOLE, code=code)
    answer = _ask(probe, packed)
    assert answer["ok"] is True and "incomplete" not in answer


def test_a_component_that_is_not_found_may_be_in_the_part_that_is_missing(
        probe, monkeypatch, expanded, packed):
    part = _before(expanded, "box.n")
    _expander(monkeypatch, expanded, written=part, listed=part,
              said="Unable to create file 'p/box.n'\r\n", code=0)
    answer = _ask(probe, packed, component="/p/box")
    assert answer["ok"] is False
    assert "'p/box.n'" in answer["error"]["incomplete"]


def test_an_expanded_folder_is_held_against_the_list_beside_it(probe, expanded):
    assert "incomplete" not in _ask(probe, expanded.folder)
    lost = next(e for e in expanded.entries if e.endswith("/last.n"))
    (expanded.folder / lost).unlink()
    assert lost in _ask(probe, expanded.folder)["incomplete"]
    expanded.toc.unlink()
    assert "incomplete" not in _ask(probe, expanded.folder), "no list, nothing to hold it against"


@pytest.mark.parametrize("mode", ["summary", "full"])
def test_a_damaged_list_does_not_make_the_answer_too_long(probe, expanded, mode):
    """The sentence repeats a name of the list; one of 40,000 letters came whole."""
    expanded.toc.write_text("\n".join([*expanded.entries, "p/" + "x" * 40_000]) + "\n")
    answer = _ask(probe, expanded.folder, mode=mode)
    said = answer["incomplete"]
    assert "the first is 'p/xxx" in said and len(said) < 700
    assert len(json.dumps(answer)) <= 24 * 1024


def test_words_the_console_cannot_spell_do_not_stop_the_answer(
        probe, monkeypatch, expanded, packed):
    """toeexpand answers in UTF-8; the console's code page lacks some of its bytes."""
    _expander(monkeypatch, expanded, written=expanded.entries, listed=expanded.entries,
              said="C:/Ärger/Ý/p.tox expanded into directory p.tox.dir\r\n", code=1)
    assert _ask(probe, packed)["ok"] is True


def test_with_touchdesigners_own_program(probe, tmp_path, monkeypatch):
    """The measurement itself, where TouchDesigner is installed."""
    from meta_agentic.execution import packing, tox_builder
    from paths import resolve_td_tool
    toeexpand, toecollapse = resolve_td_tool("toeexpand"), resolve_td_tool("toecollapse")
    if not toeexpand or not toecollapse or sys.platform != "win32":
        pytest.skip("needs TouchDesigner's own programs on Windows")
    node = {"name": "last", "type": "null", "family": "TOP"}
    for i in range(3):
        node = {"name": f"level{i}_" + "x" * 12, "type": "base", "family": "COMP",
                "operators": [{"name": f"n{i}", "type": "null", "family": "TOP"}, node]}
    with tempfile.TemporaryDirectory(prefix="h_", ignore_cleanup_errors=True) as short:
        builder = tox_builder.ToxBuilder(short, verbose=False)
        builder.build_tox({"operators": [node]}, "p")
        tox = packing.pack(toecollapse, Path(short) / "p.tox.toc", print, print)
        assert "incomplete" not in _ask(probe, tox)
        deep = Path(short) / ("d" * (190 - len(short)))
        deep.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(deep))
        said = _ask(probe, tox)["incomplete"]
        monkeypatch.setattr(tempfile, "tempdir", None)
    assert "characters long" in said, said
