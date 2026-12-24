"""The KB's operator list is read once for a process (ticket 178).

`KB/operators.json` is 36 MB. Four modules of the engine take a table of their own out of
its list of operators: the operator registry, the grounding check of td_validate, the
index of build tokens and the index of input limits. Each parsed the whole file for it, and
every further registry and grounding check parsed it again: a second of processor time and
more, some 400 times in one run of the tests. `core/kb_operators.py` reads the list once,
keeps the few texts the four need and lets the parsed file go.

That the file is not read again is tested without looking at how it is read: the file is
exchanged for one of the same length and time, and a reader that still gives the first
file's operators has not read it. That nothing one reader does reaches another is tested by
wrecking all that the first one holds.

KB-free, but for one test: small lists written here.
"""
import copy
import json
import os
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "MCP" / "engine")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import paths  # noqa: E402
from core import input_limits, kb_operators, op_types  # noqa: E402
from core.operator_registry import OperatorRegistry  # noqa: E402
from validation.grounding_validator import GroundingValidator  # noqa: E402


def _entry(name, family, token, *codes):
    return {"type": "operator", "name": f"{name} {family}", "family": family,
            "summary": f"What {name} does.", "build_token": token,
            "python_class": f"{name.lower().replace(' ', '')}{family}_Class",
            "parameters": [{"code": c, "display_name": c.title(), "description": f"About {c}.",
                            "section": "Page", "former_names": [f"old{c}"]} for c in codes],
            "related_operators": ["not kept"]}


NOISE = _entry("Noise", "TOP", "TOP:noise", "seed", "size")
LEVEL = _entry("Level", "TOP", "TOP:level", "seed", "size")      # as long as NOISE, to the letter
SPECTRUM = _entry("Audio Spectrum", "CHOP", "CHOP:audiospect", "mode")
BOTH = {"TOP:noise", "CHOP:audiospectrum", "CHOP:audiospect"}


def _write(path, *entries):
    path.write_text(json.dumps({"operators": list(entries), "concepts": ["not kept"]}),
                    encoding="utf-8")
    return path


def _registry(path):
    return OperatorRegistry(path).operators


def _grounding(path):
    found = GroundingValidator(path)
    return found.known_keys, found.families_by_type, found.token_by_key


@pytest.fixture
def kb(tmp_path, monkeypatch):
    """A small KB that `paths` names, and the four readers as in a new process."""
    path = _write(tmp_path / "operators.json", NOISE, SPECTRUM)
    monkeypatch.setattr(paths, "KB_OPERATORS", path)
    monkeypatch.setattr(kb_operators, "_kept", None)
    monkeypatch.setattr(op_types, "_BUILD_TOKEN_INDEX", None)
    monkeypatch.setattr(input_limits, "_kb", None)
    return path


# What each reader makes of the list: has it found the Noise TOP?
READERS = {
    "registry": lambda path: "TOP:noise" in _registry(path),
    "grounding": lambda path: ("TOP", "noise") in _grounding(path)[0],
    "tokens": lambda path: ("TOP", "noise") in op_types.load_build_token_index(),
    "limits": lambda path: "TOP:noise" in input_limits._kb_index(),
}


def test_the_readers_find_what_the_file_says(kb):
    ops = _registry(kb)
    assert set(ops) == BOTH
    assert ops["CHOP:audiospectrum"] is ops["CHOP:audiospect"]      # shown name and token
    noise = ops["TOP:noise"]
    assert (noise.name, noise.summary, noise.is_comp) == ("Noise TOP", "What Noise does.", False)
    assert [(p.code, p.display_name, p.description, p.section, p.former_names)
            for p in noise.parameters] == [("seed", "Seed", "About seed.", "Page", ["oldseed"]),
                                           ("size", "Size", "About size.", "Page", ["oldsize"])]
    known, families, tokens = _grounding(kb)
    index = {("TOP", "noise"): "TOP:noise", ("CHOP", "audiospectrum"): "CHOP:audiospect",
             ("CHOP", "audiospect"): "CHOP:audiospect"}
    assert known == set(index) and tokens == index
    assert families == {"noise": {"TOP"}, "audiospectrum": {"CHOP"}}
    assert op_types.load_build_token_index() == index
    assert input_limits._kb_index() == {
        "TOP:noise": "noiseTOP", "CHOP:audiospect": "audiospectrumCHOP",
        "CHOP:audiospectrum": "audiospectrumCHOP"}


@pytest.mark.parametrize("first", READERS)
def test_whoever_reads_first_reads_for_all_four(kb, first):
    assert READERS[first](kb)
    before = kb.stat()
    _write(kb, LEVEL, SPECTRUM)
    os.utime(kb, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = kb.stat()
    assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)
    assert [name for name in READERS if not READERS[name](kb)] == [], "these read the file again"


def test_a_file_that_changed_is_read_again(kb):
    _registry(kb), _grounding(kb)
    _write(kb, NOISE, SPECTRUM, LEVEL)
    assert "TOP:level" in _registry(kb) and ("TOP", "level") in _grounding(kb)[0]


def test_another_file_is_another_list(kb, tmp_path):
    other = _write(tmp_path / "other.json", LEVEL)
    assert set(_registry(kb)) == BOTH
    assert set(_registry(other)) == {"TOP:level"}
    assert set(_registry(kb)) == BOTH


def test_no_reader_can_change_what_another_one_gets(kb):
    """All that a registry and a grounding check hold is their own: wrecked in the first
    ones, it is whole in the next. And the list they share cannot be changed at all."""
    want = copy.deepcopy((_registry(kb), _grounding(kb)))
    ops, (known, families, tokens) = _registry(kb), _grounding(kb)
    for op in ops.values():
        for p in op.parameters:
            p.former_names.append("wrecked")
            p.code = p.description = "wrecked"
        op.parameters.clear()
        op.name = op.summary = "wrecked"
    ops.clear()
    known.clear()
    for held in families.values():
        held.add("wrecked")
    tokens[("TOP", "noise")] = "wrecked"
    assert (_registry(kb), _grounding(kb)) == want

    def only_texts_and_tuples(value):
        if isinstance(value, tuple):
            return all(only_texts_and_tuples(v) for v in value)
        return value is None or isinstance(value, str)
    assert only_texts_and_tuples(kb_operators.entries())


def test_a_file_that_is_missing_or_damaged_answers_as_before(kb, tmp_path):
    missing = tmp_path / "nothing.json"
    with pytest.raises(FileNotFoundError, match="fetch_vector_db"):
        OperatorRegistry(missing)
    assert _grounding(missing) == (set(), {}, {})
    good = kb.read_text(encoding="utf-8")
    kb.write_text(good[:-9], encoding="utf-8")
    for _ in range(2):                                              # and it stays that way
        with pytest.raises(ValueError):
            OperatorRegistry(kb)
        assert _grounding(kb) == (set(), {}, {})
    kb.write_text(good, encoding="utf-8")
    assert set(_registry(kb)) == BOTH and ("TOP", "noise") in _grounding(kb)[0]


@pytest.mark.requires_kb
def test_every_operator_of_the_real_kb_is_given_as_the_file_has_it():
    """Read here apart from the reader. Other tests take the KB's own data from the reader
    and compare the engine with it."""
    data = json.loads(paths.KB_OPERATORS.read_text(encoding="utf-8"))["operators"]
    given = kb_operators.entries()
    assert len(given) == len(data) >= 640

    def texts(record, *keys):
        return tuple(record.get(k, "") for k in keys)           # one the file lacks is empty
    for got, op in zip(given, data):
        assert tuple(got[:6]) == (op["type"], *texts(op, "name", "family", "summary"),
                                  op.get("build_token"), op.get("python_class"))
        assert [tuple(p) for p in got.parameters] == [
            texts(p, "code", "display_name", "description", "section")
            + (tuple(p.get("former_names") or ()),) for p in op["parameters"]], op["name"]


def test_without_a_file_the_two_indexes_are_empty(kb):
    kb.unlink()
    assert op_types.load_build_token_index() == {} and input_limits._kb_index() == {}
