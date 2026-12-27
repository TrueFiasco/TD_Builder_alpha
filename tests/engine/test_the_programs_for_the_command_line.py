"""Ticket 274: the programs for the command line read what a person's shell writes, say what
the tools say, and leave a person's files alone.

``td_fixture_pipeline.py``, run again into one folder, read the folder its first run had
unpacked and called the old project the new one. ``td_build.py --format lossless`` deleted a
folder of the name it writes, ``td_convert.py -o`` wrote over any file. A design file with a
byte order mark was "Invalid JSON", a letter the console has no sign for ended a program, and
a builder design given as canonical was valid whatever it held.

The programs run in this process, with TouchDesigner's own two stood in for
(stand_in_tools.py); what depends on the console itself is started as a user starts it. Every
"person's file" is made by its test in ``tmp_path``.
"""
import asyncio
import copy
import json
import os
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

import stand_in_tools  # noqa: E402  (beside this file)
from cli import td_build, td_convert, td_fixture_pipeline, td_validate  # noqa: E402
from core import unpacking  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402

LAUNCHERS = _REPO_ROOT / "Tools" / "offline Builder tools"
NOISE = {"name": "noise1", "type": "noise", "family": "TOP"}
NULL = {"name": "null1", "type": "null", "family": "TOP"}
DESIGN = {"operators": [NOISE, NULL], "connections": [{"from": "noise1", "to": "null1"}]}
MINE = b"written by hand\n"


@pytest.fixture(scope="module")
def stack():
    from api.validate import build_validation_stack
    return build_validation_stack()


@pytest.fixture
def run(monkeypatch, capsys):
    """run(program, *arguments) -> (exit code, output, error channel), in this process."""
    def start(program, *arguments):
        monkeypatch.setattr(sys, "argv", ["program", *map(str, arguments)])
        capsys.readouterr()
        code = program.main()
        return (code, *capsys.readouterr())
    return start


@pytest.fixture
def with_kb(monkeypatch, stack):
    """The programs with one knowledge base for all tests of this file."""
    for program in (td_build, td_validate):
        monkeypatch.setattr(program, "build_validation_stack", lambda: stack)
    monkeypatch.setattr(td_convert, "build_converter", lambda: stack[:2])


@pytest.fixture
def without_kb(monkeypatch):
    converter = FormatConverter(registry=object())
    monkeypatch.setattr(td_validate, "build_validation_stack", lambda: (None, converter, None))
    monkeypatch.setattr(td_convert, "build_converter", lambda: (None, converter))


@pytest.fixture
def packs(monkeypatch):
    """TouchDesigner's two programs, for a build and for the pipeline."""
    tools = stand_in_tools.install(monkeypatch)
    from meta_agentic.execution import packing
    monkeypatch.setattr(unpacking, "subprocess", packing.subprocess)
    monkeypatch.setattr(td_fixture_pipeline, "_find_td_tool", lambda name: name.partition(".")[0])
    # What the pipeline does with files does not hang on the knowledge base: these tests run
    # without one. test_the_pipeline_with_the_knowledge_base takes the converter as it is.
    monkeypatch.setattr(td_fixture_pipeline, "FormatConverter",
                        lambda: FormatConverter(registry=object()))
    return tools


def _json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in Path(folder).rglob("*") if p.is_file()}


def _kept(folder, content=MINE):
    """Where under Backup/ the content lies now."""
    return [name for name, held in _files(folder).items()
            if name.startswith("Backup/") and held == content]


def _project(folder, text, name="x.tox"):
    """A packed component with one text in it."""
    folder.mkdir(parents=True, exist_ok=True)
    inside, listed = folder / f"{name}.dir", folder / f"{name}.toc"
    for rel, held in {"x.n": "COMP:base\nend\n", "x/code.n": "DAT:text\nend\n",
                      "x/code.text": text}.items():
        (inside / rel).parent.mkdir(parents=True, exist_ok=True)
        (inside / rel).write_bytes(held.encode())
    listed.write_bytes(b"# 4 0 0 0 1\nx.n\nx/code.n\nx/code.text\n")
    stand_in_tools.collapse(listed)
    return folder / name


# ---------------------------------------------------------------------------
# The pipeline: what it reads is the project it was given
# ---------------------------------------------------------------------------
def _pipeline(run, project, out, *options):
    return run(td_fixture_pipeline, project, "--out", out, *options)


def _texts(out, name="x"):
    """The project's text in the three places the pipeline leaves it."""
    parsed = json.loads((out / f"{name}.lossless.json").read_text(encoding="utf-8"))
    return (parsed["lossless_data"]["raw_files"]["x/code.text"]["content"],
            (out / f"{name}.tox.dir/x/code.text").read_text(),
            (out / f"{name}.rebuilt.tox.dir/x/code.text").read_text())


def test_a_second_run_reads_the_project_as_it_is_now(packs, run, tmp_path):
    out = tmp_path / "out"
    assert _pipeline(run, _project(tmp_path / "a", "old"), out)[0] == 0
    assert _texts(out) == ("old",) * 3
    new = _project(tmp_path / "b", "new")
    code, _said, err = _pipeline(run, new, out)
    assert code == 0, err
    assert _texts(out) == ("new",) * 3
    assert (out / "x.tox").read_bytes() == new.read_bytes()
    # what it replaced was its own: no copies, no word of a person's file, nothing left over
    assert "Backup" not in err and not (out / "Backup").exists()
    assert not [p.name for p in out.iterdir() if ".new" in p.name]


@pytest.mark.requires_kb
def test_the_pipeline_with_the_knowledge_base(packs, run, tmp_path, monkeypatch):
    monkeypatch.setattr(td_fixture_pipeline, "FormatConverter", FormatConverter)
    code, _out, error = _pipeline(run, _project(tmp_path / "mine", "a"), tmp_path / "out")
    assert code == 0, error
    assert _texts(tmp_path / "out") == ("a", "a", "a")


def test_the_folder_of_a_pipeline_that_kept_no_record_is_not_read(packs, run, tmp_path):
    """The folder an earlier version of the program unpacked, or toeexpand by hand."""
    out = tmp_path / "out"
    _project(out, "by hand")
    (out / "x.tox").unlink()
    code, _said, err = _pipeline(run, _project(tmp_path / "a", "new"), out)
    assert code == 0 and _texts(out) == ("new",) * 3, err
    assert "Backup/x.before-rebuild-1.tox" in err
    assert _files(out)["Backup/x.before-rebuild-1.tox.dir/x/code.text"] == b"by hand"


@pytest.mark.parametrize("name", ["x.tox", "x.lossless.json", "x.builder.json", "x.rebuilt.tox",
                                  "x.tox.dir/mine.txt", "x.rebuilt.tox.dir/mine.txt",
                                  "lossless_roundtrip.tox.dir/mine.txt"])
def test_the_pipeline_keeps_a_persons_file(packs, run, tmp_path, name):
    out = tmp_path / "out"
    (out / name).parent.mkdir(parents=True)
    (out / name).write_bytes(MINE)
    code, _said, err = _pipeline(run, _project(tmp_path / "a", "new"), out)
    assert code == 0, err
    assert len(_kept(out)) == 1 and _kept(out)[0].split("/")[1] in err, err
    assert _texts(out) == ("new",) * 3


@pytest.mark.parametrize("given", ["out", ".", "deep/er"])
def test_the_pipeline_takes_a_folder_as_it_is_written(packs, run, tmp_path, monkeypatch, given):
    project = _project(tmp_path / "a", "new")
    before = project.read_bytes()
    monkeypatch.chdir(tmp_path / "a")
    code, _said, err = _pipeline(run, "x.tox", given)
    assert code == 0, err
    out = tmp_path / "a" / given
    assert _texts(out) == ("new",) * 3
    assert project.read_bytes() == before


def test_the_project_itself_is_not_taken_for_the_pipelines_own_file(packs, run, tmp_path):
    """With --out beside the project the copy and the project are one file. A build of that
    name must still find a person's file there."""
    from meta_agentic.execution.output_guard import OutputGuard
    project = _project(tmp_path / "a", "new")
    before = project.read_bytes()
    assert _pipeline(run, project, tmp_path / "a")[0] == 0
    assert _pipeline(run, project, tmp_path / "a")[0] == 0
    said = []
    OutputGuard(tmp_path / "a", "x.tox", said.append).write("x.tox", b"another")
    assert said and _kept(tmp_path / "a", before)


def test_the_pipeline_says_what_it_read_and_when_that_was_saved(packs, run, tmp_path):
    project = _project(tmp_path / "a", "new")
    os.utime(project, (1_700_000_000,) * 2)
    from datetime import datetime
    code, said, _err = _pipeline(run, project, tmp_path / "out")
    assert code == 0 and str(project) in said
    assert datetime.fromtimestamp(1_700_000_000).strftime("%Y-%m-%d %H:%M:%S") in said


@pytest.mark.parametrize("fails", ["expand", "collapse"])
def test_a_run_that_fails_changes_no_file_of_the_run_before_unsaid(packs, run, tmp_path, fails):
    out = tmp_path / "out"
    assert _pipeline(run, _project(tmp_path / "a", "old"), out)[0] == 0
    before = _files(out)
    setattr(packs, fails, lambda _path: (3, "no such luck"))
    code, said, err = _pipeline(run, _project(tmp_path / "b", "new"), out)
    assert code == 2 and "Traceback" not in err and "no such luck" in err, err
    assert _files(out)["x.rebuilt.tox"] == before["x.rebuilt.tox"]
    if fails == "expand":
        assert _files(out) == before
    else:
        assert "x.rebuilt.tox in that folder is from before this run" in err, err


# ---------------------------------------------------------------------------
# --format lossless
# ---------------------------------------------------------------------------
def _parsed(tmp_path, text="new"):
    from core.lossless_json import to_lossless_json_dict
    from parsers.lossless_parser import parse_toe_lossless
    _project(tmp_path / "parsed", text)
    return _json(tmp_path / f"{text}.lossless.json", to_lossless_json_dict(
        parse_toe_lossless(tmp_path / "parsed" / "x.tox.dir", verbose=False)))


def _lossless(run, source, output, *options):
    return run(td_build, source, "-o", output, "--format", "lossless", *options)


def test_lossless_keeps_a_folder_it_did_not_write(run, tmp_path):
    out = tmp_path / "out"
    mine = {"x.tox.dir/mine.txt": MINE, "x.tox.toc": b"my own list\n"}
    for name, held in mine.items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(held)
    code, _said, err = _lossless(run, _parsed(tmp_path), out / "x.tox")
    assert code == 0, err
    files = _files(out)
    assert files["x.tox.dir/x/code.text"] == b"new" and "x.tox.dir/mine.txt" not in files
    assert files["Backup/x.before-rebuild-1.tox.dir/mine.txt"] == MINE
    assert files["Backup/x.before-rebuild-1.tox.toc"] == mine["x.tox.toc"]
    assert "Backup/x.before-rebuild-1.tox.dir" in err

    # its own folder is replaced without a copy, and without a word
    code, _said, err = _lossless(run, _parsed(tmp_path, "newer"), out / "x.tox")
    assert (code, err) == (0, "")
    assert _files(out)["x.tox.dir/x/code.text"] == b"newer"
    assert len([p for p in (out / "Backup").iterdir()]) == 2


@pytest.mark.parametrize("output,options,built", [
    ("set.v2", (), "set.v2.toe"), ("set.v2", ("--mode", "tox"), "set.v2.tox"),
    ("part.TOX", (), "part.tox"), ("plain", (), "plain.toe")])
def test_lossless_takes_off_the_ending_of_a_built_file_only(run, tmp_path, output, options, built):
    out = tmp_path / "out"
    (out / "set.toe.dir").mkdir(parents=True)
    (out / "set.toe.dir" / "mine.txt").write_bytes(MINE)
    code, _said, err = _lossless(run, _parsed(tmp_path), out / output, *options)
    assert code == 0, err
    assert (out / f"{built}.dir/x/code.text").read_text() == "new"
    assert (out / f"{built}.toc").is_file()
    assert (out / "set.toe.dir" / "mine.txt").read_bytes() == MINE


def test_lossless_that_fails_leaves_everything_as_it_was(run, tmp_path):
    out = tmp_path / "out"
    assert _lossless(run, _parsed(tmp_path), out / "x.tox")[0] == 0
    before = _files(out)
    broken = json.loads(_parsed(tmp_path).read_text(encoding="utf-8"))
    broken["lossless_data"]["raw_files"]["x/code.text"] = {"content": "a", "is_binary": True}
    assert _lossless(run, _json(tmp_path / "broken.json", broken), out / "x.tox")[0] == 2
    assert _files(out) == before and sorted(os.listdir(out)) == sorted(
        {name.split("/")[0] for name in before})


@pytest.mark.parametrize("entry", ["../../mine.txt", "{absolute}"])
def test_lossless_writes_into_its_folder_only(run, tmp_path, entry):
    mine = tmp_path / "mine.txt"
    mine.write_bytes(MINE)
    entry = entry.replace("{absolute}", mine.as_posix())
    parsed = json.loads(_parsed(tmp_path).read_text(encoding="utf-8"))
    data = parsed["lossless_data"]
    data["raw_files"][entry] = {"content": "gone", "is_binary": False}
    data["toc_order"].append(entry)
    code, _said, err = _lossless(run, _json(tmp_path / "p.json", parsed), tmp_path / "out/x.tox")
    assert code == 2 and "mine.txt" in err, err
    assert mine.read_bytes() == MINE


def test_lossless_says_what_it_read_and_what_lies_there_from_before(run, tmp_path):
    source = _parsed(tmp_path)
    parsed = json.loads(source.read_text(encoding="utf-8"))
    parsed["metadata"].update(build_number="2025.33550", build_date="Thu Dec 18 10:00:00 2025")
    _json(source, parsed)
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "x.tox").write_bytes(MINE)
    code, said, err = _lossless(run, source, tmp_path / "out" / "x.tox")
    assert code == 0 and str(source) in said
    assert "2025.33550" in said and "Thu Dec 18 10:00:00 2025" in said
    assert "x.tox in that folder is from before this run" in err
    assert (tmp_path / "out" / "x.tox").read_bytes() == MINE


# ---------------------------------------------------------------------------
# The other files a program writes
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
def test_a_conversion_keeps_the_file_it_replaces(with_kb, run, tmp_path):
    out = tmp_path / "out.json"
    out.write_bytes(MINE)
    source = _json(tmp_path / "d.json", DESIGN)
    ask = (td_convert, source, "--from", "builder", "--to", "canonical", "-o", out)
    code, _said, err = run(*ask)
    assert code == 0 and "Backup/out.before-rebuild-1.json" in err, err
    assert _kept(tmp_path) == ["Backup/out.before-rebuild-1.json"]
    assert json.loads(out.read_text(encoding="utf-8"))["format_layer"] == "canonical"
    code, _said, err = run(*ask, "--pretty")        # its own file: replaced, no copy
    assert code == 0 and "Backup" not in err, err
    assert len(list((tmp_path / "Backup").iterdir())) == 1


@pytest.mark.requires_kb
def test_a_conversion_onto_its_own_source_keeps_the_design(with_kb, run, tmp_path):
    source = _json(tmp_path / "d.json", DESIGN)
    before = source.read_bytes()
    assert run(td_convert, source, "-f", "builder", "-t", "canonical", "-o", source)[0] == 0
    assert _kept(tmp_path, before) == ["Backup/d.before-rebuild-1.json"]


@pytest.mark.requires_kb
@pytest.mark.parametrize("name", ["p.toe", "p.tox"])
def test_a_refused_build_says_that_the_file_there_is_an_earlier_one(with_kb, run, tmp_path, name):
    out = tmp_path / "out"
    out.mkdir()
    (out / name).write_bytes(MINE)
    refused = _json(tmp_path / "d.json", {"operators": [dict(NOISE, type="sparkle")]})
    code, _said, err = run(td_build, refused, "-o", out / name)
    assert code == 1 and f"{name} in that folder is from before this run" in err, err
    assert (out / name).read_bytes() == MINE


# ---------------------------------------------------------------------------
# A design file as the shells write it
# ---------------------------------------------------------------------------
PROGRAMS = {"validate": (td_validate, ("--json",)),
            "convert": (td_convert, ("--from", "builder", "--to", "canonical")),
            "build": (td_build, ("-o", "{out}/p.toe"))}
ENCODINGS = ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"]


def _start(run, name, source, out):
    program, options = PROGRAMS[name]
    return run(program, source, *(o.replace("{out}", str(out)) for o in options))


@pytest.mark.requires_kb
@pytest.mark.parametrize("encoding", ENCODINGS)
@pytest.mark.parametrize("name", list(PROGRAMS))
def test_a_design_file_is_read_in_every_form_a_shell_writes(
        with_kb, packs, run, tmp_path, name, encoding):
    design = {**DESIGN, "note": "größe"}
    answers = []
    for form in ("utf-8", encoding):
        source = tmp_path / "d.json"
        source.write_bytes(json.dumps(design, ensure_ascii=False).encode(form))
        code, out, err = _start(run, name, source, tmp_path / "out")
        answers.append((code, out))
        assert code == 0, err
    assert answers[0] == answers[1]


@pytest.mark.requires_kb
@pytest.mark.parametrize("name", list(PROGRAMS))
def test_a_file_in_a_code_page_is_refused_with_what_works(with_kb, packs, run, tmp_path, name):
    source = tmp_path / "d.json"
    text = json.dumps({**DESIGN, "note": "größe"}, ensure_ascii=False)
    source.write_bytes(text.encode("cp1252"))
    code, out, err = _start(run, name, source, tmp_path / "out")
    assert (code, out) == (2, "") and "Save it as UTF-8" in err, err
    source.write_text(text, encoding="utf-8")
    assert _start(run, name, source, tmp_path / "out")[0] == 0


# ---------------------------------------------------------------------------
# A letter the console cannot show
# ---------------------------------------------------------------------------
def _in_a_code_page(folder, environment, launcher, design, *options):
    source = folder / "d.json"
    source.write_text(json.dumps(design), encoding="utf-8")
    done = subprocess.run([sys.executable, str(LAUNCHERS / launcher), str(source), *options],
                          capture_output=True, timeout=600,
                          env={**environment, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})
    return done.returncode, done.stdout.decode("cp1252"), done.stderr.decode("cp1252", "replace")


FOREIGN = {"operators": [NOISE, {"name": "fx", "type": "base", "family": "COMP",
                                 "external_tox": "C:/shows/舞台/fx.tox"}],
           "connections": [{"from": "noise1", "to": "fx/in1"}]}


@pytest.mark.requires_kb
@pytest.mark.ahead(job=lambda *at: _in_a_code_page(*at, "td_validate.py", FOREIGN))
def test_a_letter_the_console_cannot_show_ends_no_program(ahead):
    code, out, err = ahead
    assert "Traceback" not in err, err
    assert code == 0 and "[VALID]" in out and "Warnings:" in out
    assert "\\u821e\\u53f0" in out, out


def _unlisted(folder, environment):
    (folder / "p.tox.dir").mkdir()
    (folder / "p.tox.dir" / "舞台.n").write_text("x", encoding="utf-8")
    (folder / "p.tox.toc").write_text("", encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(LAUNCHERS / "td_validate_expanded.py"), str(folder / "p.tox.dir")],
        capture_output=True, timeout=600,
        env={**environment, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})


@pytest.mark.ahead(job=_unlisted)
def test_the_check_of_an_unpacked_folder_names_such_a_file(ahead):
    assert ahead.returncode == 0, ahead.stderr
    assert b"\\u821e\\u53f0.n" in ahead.stdout


# ---------------------------------------------------------------------------
# The report to read: the design's own count, and the place of each finding
# ---------------------------------------------------------------------------
STAGE = {"operators": [
    NOISE, NULL,
    {"name": "stage", "type": "base", "family": "COMP", "operators": [
        {"name": "in1", "type": "in", "family": "TOP"}, dict(NULL, name="a"),
        dict(NULL, name="b")],
     "connections": [{"from": "in1", "to": "a"}, {"from": "a", "to": "b"}]}],
    "connections": [{"from": "noise1", "to": "null1"}, {"from": "null1", "to": "stage/in1"}]}


def _count(text):
    lines = dict(line.split(": ", 1) for line in text.splitlines() if ": " in line)
    return int(lines["Operators"]), int(lines["Connections"])


@pytest.mark.requires_kb
def test_the_printed_count_is_the_designs(with_kb, packs, run, tmp_path):
    source = _json(tmp_path / "d.json", STAGE)
    code, out, err = run(td_validate, source)
    assert code == 0 and _count(out) == (6, 4), out + err
    built = json.loads(run(td_build, source, "-o", tmp_path / "out" / "p.toe")[1])
    assert (built["operators"], built["connections"]) == (6, 4)


@pytest.mark.requires_kb
def test_the_printed_count_of_a_canonical_file_is_its_own(with_kb, run, tmp_path):
    source = _json(tmp_path / "d.json", DESIGN)
    canonical = tmp_path / "c.json"
    assert run(td_convert, source, "-f", "builder", "-t", "canonical", "-o", canonical)[0] == 0
    code, out, _err = run(td_validate, canonical, "--format", "canonical")
    assert code == 0 and _count(out) == (2, 1)


@pytest.mark.requires_kb
def test_the_place_stands_behind_each_message(with_kb, run, tmp_path):
    design = copy.deepcopy(STAGE)
    design["operators"][2]["operators"][1]["type"] = "nosuchoperator"
    design["operators"][0]["params"] = {"nosuchpar": 1}
    source = _json(tmp_path / "d.json", design)
    said = json.loads(run(td_validate, source, "--json")[1])
    findings = said["errors"] + said["warnings"]
    lines = [line.strip() for line in run(td_validate, source)[1].splitlines()]
    assert "/project1/stage/a.type" in [f.get("location") for f in findings]
    for f in findings:
        place = f" ({f['location']})" if f.get("location") else ""
        assert f"- [{f['stage']}] {f['message']}{place}" in lines, f


# ---------------------------------------------------------------------------
# A builder design given as canonical
# ---------------------------------------------------------------------------
UNKNOWN = {"operators": [dict(NOISE, type="nosuchoperator")]}
NOT_CANONICAL = {"with wires": DESIGN, "without wires": UNKNOWN,
                 "in its wrapper": {"network_design": DESIGN},
                 "containers only": {"containers": [{"name": "c", "operators": [NOISE]}]}}


def _refused(given):
    with pytest.raises(DesignError) as refused:
        FormatConverter(registry=object()).from_canonical(given)
    (sentence,) = refused.value.problems
    return sentence


@pytest.mark.requires_kb
@pytest.mark.parametrize("label", list(NOT_CANONICAL))
def test_a_builder_design_given_as_canonical_is_refused_in_one_sentence(
        server, without_kb, run, tmp_path, label):
    design = NOT_CANONICAL[label]
    sentence = _refused(design)
    assert "builder design" in sentence and 'give it as "builder"' in sentence

    def tool(name, **arguments):
        return json.loads(asyncio.run(server.call_tool(
            name, {"network": copy.deepcopy(design), **arguments}))[0].text)
    asked = tool("td_validate", format_layer="canonical")
    assert asked["valid"] is False and [e["message"] for e in asked["errors"]] == [sentence]
    converted = tool("td_convert", source_layer="canonical", target_layer="builder")
    assert sentence in converted["error"] and "internal error" not in converted["error"]

    source = _json(tmp_path / "d.json", design)
    code, out, err = run(td_validate, source, "--format", "canonical")
    assert (code, out) == (2, "") and sentence in err, err
    code, out, _err = run(td_validate, source, "--format", "canonical", "--json")
    assert code == 1 and [e["message"] for e in json.loads(out)["errors"]] == [sentence]
    code, out, err = run(td_convert, source, "--from", "canonical", "--to", "builder")
    assert (code, out) == (2, "") and sentence in err and "Traceback" not in err, err


@pytest.mark.requires_kb
def test_the_advice_of_that_sentence_works(with_kb, run, tmp_path):
    assert run(td_validate, _json(tmp_path / "d.json", DESIGN), "--format", "builder")[0] == 0
    assert run(td_validate, _json(tmp_path / "u.json", UNKNOWN), "--format", "builder")[0] == 1


@pytest.mark.parametrize("given,words", [
    ([NOISE], ["a list"]), ({}, ['"string_table"', '"compressed_nodes"']),
    ({"string_table": []}, ['"compressed_nodes"']),
    ({"string_table": None, "compressed_nodes": []}, ['"string_table"']),
    ({"format_layer": "lossless", "lossless_data": {}, "operators": []}, ["--format lossless"])])
def test_what_is_no_canonical_file_is_said_to_be_none(given, words):
    sentence = _refused(given)
    assert all(word in sentence for word in words), sentence


@pytest.mark.requires_kb
def test_a_canonical_file_is_read_as_before(stack):
    _registry, converter, _validator = stack
    for design in (DESIGN, {"operators": []}):
        canonical = converter.builder_to_canonical(design)
        assert [o.name for o in converter.from_canonical(canonical).operators] == [
            o["name"] for o in design["operators"]]


# ---------------------------------------------------------------------------
# One design, one answer: the program and its tool
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
def test_a_design_gets_the_answer_of_the_tool(server, with_kb, run, tmp_path,
                                                        monkeypatch):
    """``td_validate.py --json`` and ``td_convert.py`` beside their tools, over every tenth
    design written by hand for the design corpus; all of them were compared once, for ticket
    274. (The build: test_command_line_builds_like_the_tool.) The tool's answer stops at its
    budget (ticket 169), which is lifted here."""
    import handwritten
    monkeypatch.setattr(server, "ANSWER_MAX_BYTES", 10 ** 9)

    def tool(name, **arguments):
        return json.loads(asyncio.run(server.call_tool(name, arguments))[0].text)
    different, valid, converted = [], 0, 0
    source = tmp_path / "d.json"
    for label, design in list(handwritten.designs().items())[::10]:
        design = json.loads(json.dumps(design))
        if not design:
            continue            # the tool answers a call without a design
        _json(source, design)
        asked = tool("td_validate", network=copy.deepcopy(design), verbose=True)
        code, out, err = run(td_validate, source, "--json", "--verbose")
        asked.pop("non_negotiables", None)
        valid += asked["valid"]
        if json.loads(out or "null") != asked or code != (0 if asked["valid"] else 1):
            different.append(f"{label}: td_validate")
        asked = tool("td_convert", network=copy.deepcopy(design), source_layer="builder",
                     target_layer="canonical")
        asked.pop("non_negotiables", None)
        code, out, err = run(td_convert, source, "--from", "builder", "--to", "canonical")
        converted += code == 0
        if code == 0 and json.loads(out) != asked or code and (
                "error" not in asked or err.partition("failed: ")[2].strip()[:200]
                not in asked["error"].replace("\\n", "\n")):
            different.append(f"{label}: td_convert")
    assert not different, different
    assert valid > 20 and converted > 5
