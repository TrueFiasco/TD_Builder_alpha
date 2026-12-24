"""The design corpus scripts (``scripts/design_corpus``) still do their job.

They are run by hand before and after a change to how a design is read or built, so
nothing else would notice them rot. Collecting is checked without a build; one snapshot is
taken in a process of its own (it changes the working directory) and compared.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts" / "design_corpus"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import collect  # noqa: E402
import compare  # noqa: E402
import corpus_recorder  # noqa: E402
import handwritten  # noqa: E402
import there_and_back  # noqa: E402


def test_the_handwritten_designs_are_json_and_distinct():
    designs = handwritten.designs()
    ids = {corpus_recorder.row(d, label)["id"] for label, d in designs.items()}
    assert len(designs) >= 100 and len(ids) == len(designs)


def test_a_design_is_added_once(tmp_path):
    corpus = tmp_path / "corpus.jsonl"
    design = {"operators": [{"name": "a", "type": "TOP:null"}]}
    assert collect.add(corpus, [("one", None, design), ("two", "p", dict(design))]) == 1
    assert collect.add(corpus, [("three", None, design)]) == 0
    row = json.loads(corpus.read_text(encoding="utf-8"))
    assert row["source"] == "one" and row["design"] == design
    assert corpus_recorder.read_ids(corpus) == {row["id"]}


def test_a_design_that_is_not_json_is_left_out(tmp_path):
    assert collect.add(tmp_path / "c.jsonl", [("x", None, {"operators": [{1, 2}]})]) == 0


def test_the_traces_give_designs():
    rows = list(collect.rows_from_traces(REPO))
    assert rows and all(isinstance(design, dict) for _source, _name, design in rows)
    assert {source.rsplit(":", 1)[1] for source, _n, _d in rows} <= {"validate", "build"}


def test_compare_names_what_changed():
    built = {"files": {"p/a.n": "1"}, "wires_written": 0}
    before = {"k": {"validate": {"valid": True}, "toe": built, "tox": built}}
    after = {"k": {"validate": {"valid": False, "design_error": ["no"]}, "tox": built,
                   "toe": {"files": {"p/a.n": "1", "p/a/x.n": "2"}, "wires_written": 0}}}
    assert compare.compare(before, before) == {}
    differing = compare.compare(before, after)
    assert set(differing["k"]) == {"validate", "toe"}
    assert any("/files/p/a/x.n: added" in line for line in differing["k"]["toe"])
    assert compare.verdict_changes(before, after) == {("validate", "valid", "refused"): ["k"]}
    refused = {"k": dict(after["k"], toe={"exception": "ValueError: no", "files": {}})}
    assert ("toe", "built", "refused") in compare.verdict_changes(before, refused)
    # the type check td_build_project makes before it builds is a part of its own
    typed = {"k": dict(before["k"], types={"refused": [], "unknown_types": []})}
    stopped = {"k": dict(before["k"], types={"refused": ["Operator type 'TOP:x' does not exist"],
                                             "unknown_types": ["TOP:x"]})}
    assert set(compare.compare(typed, stopped)["k"]) == {"types"}
    assert compare.verdict_changes(typed, stopped) == {("types", "accepted", "refused"): ["k"]}
    assert compare.types_verdict({"missing": "before ticket 84"}) == "missing"


@pytest.mark.requires_kb
def test_a_snapshot_is_the_same_twice_and_shows_a_build(tmp_path):
    corpus = tmp_path / "corpus.jsonl"
    kid = {"name": "x", "type": "TOP:null"}
    collect.add(corpus, [
        ("plain", None, {"operators": [{"name": "a", "type": "TOP:null"}, kid],
                         "connections": [{"from": "a", "to": "x"}]}),
        ("component", None, {"operators": [{"name": "c", "type": "baseCOMP",
                                            "operators": [kid]}]}),
        ("refused", None, {"operators": [{"name": "a"}]})])
    snaps = []
    for name in ("one", "two"):
        out = tmp_path / f"{name}.json"
        done = subprocess.run(
            [sys.executable, str(SCRIPTS / "snapshot.py"), str(corpus), str(out),
             "--work", str(tmp_path / f"work_{name}")],
            capture_output=True, text=True, timeout=600)
        assert done.returncode == 0, done.stderr[-2000:]
        snaps.append(json.loads(out.read_text(encoding="utf-8")))
    assert compare.compare(snaps[0], snaps[1]) == {}
    by_source = {json.loads(line)["source"]: json.loads(line)["id"]
                 for line in corpus.read_text(encoding="utf-8").splitlines()}
    plain, comp = snaps[0][by_source["plain"]], snaps[0][by_source["component"]]
    assert plain["validate"]["valid"] is True and plain["toe"]["wires_written"] == 1
    assert any(path.endswith("project1/c/x.n") for path in comp["toe"]["files"])
    assert any(path.endswith("/x.n") and "/c/" in path for path in comp["tox"]["files"])
    assert not any("work_one" in json.dumps(entry) for entry in snaps[0].values())
    assert compare.validate_verdict(snaps[0][by_source["refused"]]["validate"]) == "refused"
    # the tool's type check: nothing to say of the first two, td_validate's sentence for
    # the operator that has no type and no family
    assert plain["types"] == comp["types"] == {"refused": [], "unknown_types": [],
                                              "design_changed": False}
    stopped = snaps[0][by_source["refused"]]["types"]
    assert compare.types_verdict(stopped) == "refused"
    assert "operators[0] ('a') has no operator family" in stopped["refused"][0]


@pytest.mark.requires_kb
def test_every_handwritten_design_that_converts_comes_back_the_same(tmp_path):
    """Ticket 239: there and back through td_convert, both built, the files compared."""
    corpus = tmp_path / "corpus.jsonl"
    collect.add(corpus, ((label, None, d) for label, d in handwritten.designs().items()))
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "there_and_back.py"), str(corpus),
         "--work", str(tmp_path / "work")], capture_output=True, text=True, timeout=900)
    said = done.stdout.strip().splitlines()
    assert done.returncode == 0, "\n".join(said) + done.stderr[-2000:]
    converts = int(said[-1].split(" designs, ")[1].split()[0])
    assert converts >= 100 and said[-1].endswith("convert, 0 do not come back the same")


def test_a_relative_folder_stays_where_it_was_given(tmp_path, monkeypatch):
    """A snapshot changes the working directory and empties ``<work>/out``: a relative folder
    would be another one from the second snapshot on, inside the checkout. And nothing that
    is in the folder already is touched."""
    given = []

    def run(repo, rows, work):
        given.extend((repo, work))
        return 0, {}

    monkeypatch.setattr(there_and_back, "there_and_back", run)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "corpus.jsonl").write_text("", encoding="utf-8")
    (tmp_path / "work" / "out").mkdir(parents=True)
    assert there_and_back.main(["corpus.jsonl", "--work", "work", "--repo", "repo"]) == 0
    repo, work = given
    assert repo == (tmp_path / "repo").resolve()
    assert work.is_absolute() and work.parent == (tmp_path / "work").resolve()
    assert not (work / "out").exists()
