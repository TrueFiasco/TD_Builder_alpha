"""The KB says which parameters take a file or a folder (ticket 139): what a KB build writes
on the parameter records, and what the two short lookup answers say.

HERMETIC but for one test: a made-up registry, and the tracked list. The last test compares
the KB in use with the list, where that KB has the field.

WHY. The KB gives the parameter `file` of a Movie File In TOP the type "string", like any
text. An agent that reads "takes a file" can copy the file into the project and name it by a
relative path without guessing from the parameter's name. The builder reads the same list
(ticket 128), so what the KB says and what a build answer says cannot differ.
"""
from __future__ import annotations

import asyncio
import contextlib
import copy
import io
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build"), str(REPO / "MCP" / "server_core")):
    if p not in sys.path:
        sys.path.insert(0, p)

import corrections as K  # noqa: E402
import mcp_server as srv  # noqa: E402
import unified_graph_query as ugq  # noqa: E402

LIST = REPO / "MCP" / "engine" / "core" / "file_parameters.json"
LISTED = json.loads(LIST.read_text(encoding="utf-8"))
TRACKED = json.loads((REPO / "eval" / "ground_truth" / "td_census.json")
                     .read_text(encoding="utf-8"))["td_build"]


def _listed() -> list:
    return [(t, c, s) for t, codes in LISTED["operators"].items() for c, s in codes.items()]


# --- the one list -------------------------------------------------------------------
def test_the_build_reads_the_engines_list():
    assert K.load(TRACKED)[0][K.FILE_STYLE] == LISTED["operators"]
    assert LIST in K.input_paths(TRACKED), "the lock names it"


def test_the_list_holds_the_files_an_operator_writes_with_their_own_style_word():
    assert [t for t, c, s in _listed() if s == "FileSave"] == [
        "CHOP:audiofileout", "CHOP:fileout", "CHOP:midiout", "COMP:gltfout", "DAT:fileout",
        "POP:alembicout", "POP:fileout", "SOP:capture", "TOP:moviefileout"]
    assert {s for *_, s in _listed()} == {"File", "Folder", "FileSave"}
    assert len(_listed()) == 113


@pytest.mark.parametrize("text, match", [
    (None, r"file_parameters\.json is missing.*gen_file_parameters\.py"),
    (json.dumps({"td_build": "099.2025.1", "operators": {}}), "is for TouchDesigner 099.2025.1"),
])
def test_a_missing_list_or_one_of_another_build_is_refused(tmp_path, monkeypatch, text, match):
    path = tmp_path / LIST.name
    if text:
        path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(K, "FILE_PARAMETERS", path)
    with pytest.raises(K.CorrectionError, match=match):
        K.load(TRACKED)


# --- what the build writes ----------------------------------------------------------
def _registry() -> list[dict]:
    return [
        {"name": "Movie File In TOP", "family": "TOP", "build_token": "TOP:moviefilein",
         "parameters": [{"code": "file", "type": "string", "default": "a.mov"},
                        {"code": "play", "type": "toggle", "default": True}]},
        # No token of its own: the family and the name without its spaces.
        {"name": "Movie File Out TOP", "family": "TOP",
         "parameters": [{"code": "file", "type": "string"}]},
        {"name": "Folder DAT", "family": "DAT", "build_token": "DAT:folder",
         "parameters": [{"code": "rootfolder", "type": "string"}]}]


FILES = {"TOP:moviefilein": {"file": "File"}, "TOP:moviefileout": {"file": "FileSave"},
         "DAT:folder": {"rootfolder": "Folder"}}


def _apply(ops, files):
    data = {"td_build": TRACKED, "operators": {}, "file_style": files}
    return K.apply(ops, data, {}, param_description=lambda t, c: None, summary=lambda p: None,
                   page_of=lambda f, n: None, in_census=lambda f, n: True)[0]


def test_the_build_writes_the_style_and_leaves_every_other_field():
    ops, before = _registry(), _registry()
    counts = _apply(ops, FILES)
    got = {(o["name"], p["code"]): p.pop("file_style", None)
           for o in ops for p in o["parameters"]}
    assert got == {("Movie File In TOP", "file"): "File", ("Movie File In TOP", "play"): None,
                   ("Movie File Out TOP", "file"): "FileSave",
                   ("Folder DAT", "rootfolder"): "Folder"}
    assert ops == before, "the type is what it was: every reader of it reads on"
    assert "take a file: 1, a folder: 1, name a file the operator writes: 1" \
        in K.summary_line(counts)


def test_a_second_run_changes_nothing():
    ops = _registry()
    _apply(ops, FILES)
    once = copy.deepcopy(ops)
    counts = _apply(ops, FILES)
    assert ops == once and "take a file: 0, a folder: 0" in K.summary_line(counts)


@pytest.mark.parametrize("files, match", [
    ({"TOP:gone": {"file": "File"}}, r"TOP:gone file is not in the registry"),
    ({"TOP:moviefilein": {"gone": "File"}}, r"TOP:moviefilein gone is not in the registry"),
])
def test_a_listed_parameter_the_registry_lacks_stops_the_build(files, match):
    with pytest.raises(K.CorrectionError, match=match):
        _apply(_registry(), files)


# --- the KB of a build and the list ---------------------------------------------------
def _disagree(operators: list[dict], files: dict) -> list[tuple]:
    """(token, code, the KB's style, the list's) of every parameter the two differ on."""
    said = {(K.token_of(o), p["code"]): p[K.FILE_STYLE] for o in operators
            for p in o.get("parameters") or [] if K.FILE_STYLE in p}
    want = {(t, c): s for t, codes in files.items() for c, s in codes.items()}
    return sorted((*k, said.get(k), want.get(k)) for k in said.keys() | want.keys()
                  if said.get(k) != want.get(k))


@pytest.mark.parametrize("spoil, found", [
    (lambda ops: None, []),
    (lambda ops: ops[0]["parameters"][0].pop("file_style"),
     [("TOP:moviefilein", "file", None, "File")]),
    (lambda ops: ops[0]["parameters"][1].update(file_style="File"),
     [("TOP:moviefilein", "play", "File", None)]),
    (lambda ops: ops[2]["parameters"][0].update(file_style="File"),
     [("DAT:folder", "rootfolder", "File", "Folder")]),
])
def test_the_comparison_sees_a_missing_an_extra_and_another_style(spoil, found):
    ops = _registry()
    _apply(ops, FILES)
    spoil(ops)
    assert _disagree(ops, FILES) == found


@pytest.mark.requires_kb
def test_the_kb_in_use_says_what_the_list_says():
    """A KB of another TouchDesigner build is not compared: a list for a new build is merged
    before the KB of that build can be made."""
    from paths import KB_OPERATORS
    kb = json.loads(Path(KB_OPERATORS).read_text(encoding="utf-8"))
    if kb["metadata"].get("td_build") != LISTED["td_build"]:
        pytest.skip("a KB of another TouchDesigner build than the list")
    if not any(K.FILE_STYLE in p for o in kb["operators"] for p in o.get("parameters") or []):
        pytest.skip("a KB from before the field")
    assert _disagree(kb["operators"], LISTED["operators"]) == []


# --- the lookup answers ---------------------------------------------------------------
def _p(code, type_, **more):
    return {"code": code, "display_name": code, "type": type_, "default": "", **more}


REGISTRY = {"operators": [
    {"name": "Reel COMP", "family": "COMP", "summary": "A reel.", "parameters": [
        _p("file", "string", file_style="File", former_names=["movie"]),
        _p("texdir", "string", file_style="Folder"),
        _p("record", "string", file_style="FileSave"),
        _p("odd", "string", file_style="a word of a later KB"),
        _p("label", "string")]},
    {"name": "Plain TOP", "family": "TOP", "summary": "Plain.", "parameters": [
        _p("label", "string")]}]}
WORDS = {"file": "takes a file", "texdir": "takes a folder",
         "record": "names a file the operator writes"}


def _without_the_field():
    old = copy.deepcopy(REGISTRY)
    for op in old["operators"]:
        for p in op["parameters"]:
            p.pop("file_style", None)
    return old


@pytest.fixture
def ask(tmp_path, monkeypatch):
    def _ask(tool, registry=REGISTRY, **args):
        (tmp_path / "operators.json").write_text(json.dumps(registry), encoding="utf-8")
        (tmp_path / "graph.gpickle").write_bytes(b"")       # refused: an empty example graph
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            graph = ugq.UnifiedGraphQuery(
                graphrag_json_path=str(tmp_path / "graphrag.json"),
                enhanced_graph_path=str(tmp_path / "graph.gpickle"),
                enriched_wiki_path=str(tmp_path / "operators.json"))
        monkeypatch.setattr(srv, "knowledge_graph", graph)
        return json.loads(asyncio.run(srv._dispatch_tool(tool, args))[0].text)
    return _ask


@pytest.mark.parametrize("code, says", [*WORDS.items(), ("movie", "takes a file")])
def test_one_parameter_says_what_it_takes(ask, code, says):
    d = ask("get_parameter_detail", operator_name="Reel COMP", parameter_name=code)
    assert d["file_note"] == says and d["type"] == "string"


@pytest.mark.parametrize("name", ["MIDI Out CHOP", "glTF Out COMP", "Alembic Out POP",
                                  "File Out POP", "Movie File Out TOP"])
def test_an_operator_that_writes_its_file_is_not_said_to_take_one(ask, name):
    """From the tracked list, through the build's step, to both answers (ticket 180)."""
    op = {"name": name, "family": name.split()[-1], "summary": "Writes.",
          "parameters": [_p("file", "string")]}
    _apply([op], {K.token_of(op): {"file": LISTED["operators"][K.token_of(op)]["file"]}})
    registry = {"operators": [op]}
    d = ask("get_parameter_detail", registry=registry, operator_name=name, parameter_name="file")
    assert d["file_note"] == WORDS["record"]
    d = ask("get_operator_info", registry=registry, operator_name=name)
    assert d["file_parameters"] == {"file": WORDS["record"]}


@pytest.mark.parametrize("code", ["label", "odd"])
def test_any_other_parameter_says_nothing(ask, code):
    assert "file_note" not in ask("get_parameter_detail", operator_name="Reel COMP",
                                  parameter_name=code)


def test_the_short_operator_answer_lists_them(ask):
    d = ask("get_operator_info", operator_name="Reel COMP")
    assert d["file_parameters"] == WORDS
    assert set(d["parameters"].values()) == {"string"}
    assert "file_parameters" not in ask("get_operator_info", operator_name="Plain TOP")


@pytest.mark.parametrize("tool, args, key", [
    ("get_operator_info", {"operator_name": "Reel COMP"}, "file_parameters"),
    ("get_parameter_detail", {"operator_name": "Reel COMP", "parameter_name": "file"},
     "file_note"),
])
def test_an_older_kb_answers_as_before(ask, tool, args, key):
    new, old = ask(tool, **args), ask(tool, registry=_without_the_field(), **args)
    assert key in new and key not in old
    del new[key]
    assert list(new.items()) == list(old.items())
