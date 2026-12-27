"""The gate check that a built KB holds nothing of the computer it was built on.

HERMETIC: a made-up KB in a temporary folder and made-up values. The addresses are the ones
kept for documentation (192.0.2.0/24, 2001:db8::/32, 00-00-5E-00-53-xx), the names are
invented: a test of this check must never carry a real computer's values. Only the last test
reads this computer, on Windows, and it says nothing of what it read.
"""
from __future__ import annotations

import json
import lzma
import os
import pickle
import sqlite3
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "kb_build") not in sys.path:
    sys.path.insert(0, str(REPO / "kb_build"))

import scan_this_computer as S  # noqa: E402

VALUES = {
    S.ADDRESS: "192.0.2.77",
    S.HARDWARE: "00-00-5E-00-53-AF",
    S.FONT: "Quillfeather Sans",
    S.DEVICE: "Wobblecam Pro (Zorbtronics)",
    S.PORT: "COM91",
    S.NAME: "zebulonq",
    S.FOLDER: "C:\\Users\\zebulonq",
    S.TOKEN: "made-up-token-0123456789-zyxw",
    S.MENU: "Hummerphone 7",
}
MADE_UP = {kind: {value} for kind, value in VALUES.items()}
CONTENTS = ["operators.json", "knowledge_graph_enhanced.gpickle", "vector_db/", "lexical_index/",
            "models/", "sources.lock.json", "docked_contents.json"]


def _database(path: Path, text: str) -> None:
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.execute("create table embedding_metadata (id integer, key text, string_value text)")
    con.execute("insert into embedding_metadata values (1, 'chroma:document', ?)", (text,))
    con.commit()
    con.close()


def _json(path: Path, text: str) -> None:
    path.write_text(json.dumps({"operators": [{"summary": text}]}), encoding="utf-8")


def _packed(path: Path, text: str) -> None:
    path.write_bytes(lzma.compress(json.dumps({"operators": [{"summary": text}]}).encode()))


# protocol 2 puts the letter "q" right behind each text; a length byte before it can be one too
def _pickled(protocol):
    return lambda path, text: path.write_bytes(pickle.dumps({"texts": [text, "end"]}, protocol))


FILES = {
    "operators.json": _json,
    "operators.base.json.xz": _packed,
    "sources.lock.json": _json,
    "docked_contents.json": _json,
    "param_lane/entries.json": _json,
    "knowledge_graph_enhanced.gpickle": _pickled(5),
    "lexical_index/bm25.pkl": _pickled(2),
    "vector_db/chroma.sqlite3": _database,
    "vector_db/0a1b/data_level0.bin": lambda p, t: p.write_bytes(b"\0\1\xfe\xff " + t.encode() + b" \xff\0"),
    "models/reranker/tokenizer.json": _json,
    "README.md": lambda p, t: p.write_text(t, encoding="utf-8"),
}


@pytest.fixture
def kb(tmp_path):
    root = tmp_path / "KB"
    for name, write in FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        write(root / name, "The Noise TOP makes noise.")
    return root


def _scan(kb, values=MADE_UP, help_text="", contents=CONTENTS):
    return S.scan(kb, values, help_text, contents)


def test_a_kb_without_such_values_is_clean(kb):
    r = _scan(kb)
    assert not r["found"] and not r["records"] and r["files"] == len(FILES)
    assert S.report(r, MADE_UP) == 0


@pytest.mark.parametrize("kind", S.KINDS)
@pytest.mark.parametrize("name", FILES)
def test_each_kind_is_found_in_each_file(kb, kind, name, capsys):
    value = VALUES[kind]
    FILES[name](kb / name, value)               # the whole text
    if name.endswith((".bin", "tokenizer.json")) and (value.isalnum() or len(value) < 8):
        pytest.skip("a short or single word says nothing in numbers and in a public model's word list")
    r = _scan(kb, {kind: {value}})
    assert set(r["found"]) == {(kind, name)}
    assert S.report(r, MADE_UP) == 1
    out = capsys.readouterr().out
    assert kind in out and name in out
    assert not [v for v in VALUES.values() if v.lower() in out.lower()]


@pytest.mark.parametrize("kind", S.KINDS)
def test_each_kind_is_found_inside_a_sentence(kb, kind):
    _json(kb / "operators.json", f"Set it to '{VALUES[kind]}', then cook.")
    assert (kind, "operators.json") in _scan(kb)["found"]


@pytest.mark.parametrize("length", range(3, 130))
def test_the_length_byte_beside_a_text_in_a_pickle_hides_nothing(kb, length):
    font = "Q" * length
    _pickled(5)(kb / "knowledge_graph_enhanced.gpickle", font)
    assert _scan(kb, {S.FONT: {font}})["found"]


def test_a_font_inside_a_longer_word_is_no_hit(kb):
    _json(kb / "operators.json", "Unquillable quills, not the font")
    assert not _scan(kb, {S.FONT: {"nquillable", "quill"}})["found"]


def test_a_font_in_other_letters_is_found_and_counted_by_itself(kb):
    _json(kb / "operators.json", "quillfeather sans, QUILLFEATHER SANS and Quillfeather Sans")
    fonts = {S.FONT: {VALUES[S.FONT]}}
    assert _scan(kb, fonts)["found"] == {(S.FONT, "operators.json"): 1, (S.FONT_CASE, "operators.json"): 2}
    # the help's other spelling excuses other spellings, not the font's own
    r = _scan(kb, fonts, help_text="A quillfeather sans is a pen.")
    assert r["found"] == {(S.FONT, "operators.json"): 1} and r["help"] == {(S.FONT_CASE, "operators.json"): 2}


@pytest.mark.parametrize("written", ["00005E0053AF", "00005e0053af", "00:00:5e:00:53:af"])
def test_a_hardware_address_is_found_in_each_way_it_is_written(kb, written, monkeypatch):
    monkeypatch.setattr(S, "WINDOWS", True)
    monkeypatch.setattr(S, "live_tokens", set)
    monkeypatch.setattr(S, "_run", lambda command: json.dumps(
        {"addresses": ["192.0.2.77"], "hardware": [VALUES[S.HARDWARE]], "fonts": ["x"], "devices": ["x"], "ports": []})
        if command[0] == "powershell" else "")
    _json(kb / "operators.json", f"at {written}.")
    assert _scan(kb, {S.HARDWARE: S.this_computer()[S.HARDWARE]})["found"] == {(S.HARDWARE, "operators.json"): 1}


@pytest.mark.parametrize("name", [n for n in FILES if not n.endswith((".bin", "tokenizer.json"))])
def test_the_users_name_inside_a_longer_word_is_found(kb, name, capsys):
    FILES[name](kb / name, "made on MYZEBULONQPC, not by zebulonq.")
    names = {S.NAME: {VALUES[S.NAME]}}
    r = _scan(kb, names, help_text="Zebulonqs are birds.")
    assert r["found"] == {(S.NAME, name): 1, (S.NAME_INSIDE, name): 1}
    assert S.report(r, names) == 1 and "zebulonq" not in capsys.readouterr().out.lower()
    FILES[name](kb / name, "Some zebulonqs here.")       # a word of TouchDesigner's help
    r = _scan(kb, names, help_text="Zebulonqs are birds.")
    assert not r["found"] and r["help"] == {(S.NAME_INSIDE, name): 1}


@pytest.mark.parametrize("token", ["ghp_" + "a1B2" * 9, "sk-ant-" + "x9-_" * 10, "AKIA" + "Q7" * 8,
                                   "hf_" + "aB3" * 11, "-----BEGIN RSA PRIVATE KEY-----"])
def test_a_token_of_a_known_form_is_found_without_a_list(kb, token, as_run, tmp_path, capsys):
    _json(kb / "docked_contents.json", f"key={token}")
    assert _scan(kb, {}, help_text=token)["found"] == {(S.TOKEN, "docked_contents.json"): 1}
    assert as_run(kb, "--list", tmp_path / "found.txt") == 1
    assert token not in capsys.readouterr().out + (tmp_path / "found.txt").read_text(encoding="utf-8")


def test_the_live_connections_token_is_read_and_never_written(kb, as_run, tmp_path, monkeypatch):
    (tmp_path / "token").write_text(VALUES[S.TOKEN] + "\n", encoding="utf-8")
    monkeypatch.setenv("TD_API_TOKEN_FILE", str(tmp_path / "token"))
    monkeypatch.delenv("TD_API_TOKEN", raising=False)
    assert S.live_tokens() == {VALUES[S.TOKEN]}
    _json(kb / "operators.json", VALUES[S.TOKEN])
    assert as_run(kb, "--list", tmp_path / "found.txt") == 1
    assert VALUES[S.TOKEN] not in (tmp_path / "found.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("text", [
    "C:/Users/ZEBULONQ/project", '{"path": "C:\\\\Users\\\\zebulonq\\\\x"}', "c:\\users\\zebulonq"])
def test_a_folder_is_found_in_each_way_it_is_written(kb, text):
    _json(kb / "sources.lock.json", text)
    assert (S.FOLDER, "sources.lock.json") in _scan(kb)["found"]


def test_a_folder_inside_another_needs_no_look_of_its_own(kb):
    outer, inner = Path("/work/zebulonq"), Path("/work/zebulonq/trees/one")
    assert S.outermost([inner, outer, Path("/work/zebulonq2")]) == {str(outer), str(Path("/work/zebulonq2"))}
    _json(kb / "sources.lock.json", str(inner))
    assert _scan(kb, {S.FOLDER: S.outermost([inner, outer])})["found"]


def test_letters_outside_ascii_are_found_escaped_or_not(kb):
    font = "Žluťoučký Grotesk"
    for text in (font, json.dumps({"font": font})):
        _database(kb / "vector_db/chroma.sqlite3", text)
        assert _scan(kb, {S.FONT: {font}})["found"]


def test_a_text_deleted_from_the_database_is_still_found(kb):
    path = kb / "vector_db/chroma.sqlite3"
    _database(path, "Font: " + VALUES[S.FONT] + " .")
    con = sqlite3.connect(path)
    con.execute("pragma secure_delete = off")
    con.execute("delete from embedding_metadata")
    con.commit()
    con.close()
    assert (S.FONT, "vector_db/chroma.sqlite3") in _scan(kb)["found"]


def test_a_database_in_write_ahead_mode_is_read_and_not_touched(kb):
    path = kb / "vector_db/chroma.sqlite3"
    con = sqlite3.connect(path)
    con.execute("pragma journal_mode = wal")
    con.execute("insert into embedding_metadata values (2, 'k', ?)", (VALUES[S.NAME],))
    con.commit()
    con.close()
    before = path.read_bytes()
    assert (S.NAME, "vector_db/chroma.sqlite3") in _scan(kb)["found"]
    assert path.read_bytes() == before


def test_the_release_zip_is_read_like_the_folder(kb, tmp_path):
    _json(kb / "docked_contents.json", VALUES[S.DEVICE])
    out = tmp_path / "kb.zip"
    with zipfile.ZipFile(out, "w") as z:
        for path in kb.rglob("*"):
            z.write(path, path.relative_to(kb).as_posix())
    assert set(_scan(out)["found"]) == {(S.DEVICE, "docked_contents.json")}
    assert _scan(out)["files"] == len(FILES)


def test_a_file_named_after_a_value_is_found_and_its_name_not_printed(kb, capsys):
    (kb / "models" / "zebulonq.txt").write_text("text", encoding="utf-8")
    r = _scan(kb)
    assert S.report(r, MADE_UP) == 1 and "zebulonq" not in capsys.readouterr().out


def test_a_kb_parked_inside_is_not_part_of_it(kb):
    (kb / "previous-20260101-000000").mkdir()
    (kb / "previous-20260101-000000" / "x.md").write_text(VALUES[S.FONT], encoding="utf-8")
    assert not _scan(kb)["found"]


# --- words TouchDesigner's own help holds --------------------------------------------
def test_a_word_of_touchdesigners_help_is_counted_apart(kb, capsys):
    _json(kb / "operators.json", "Any Plainword font, or Quillfeather Sans")
    values = {S.FONT: {"Plainword", VALUES[S.FONT]}}
    r = _scan(kb, values, help_text="The Plainword sets it. Plainwords")
    assert r["found"] == {(S.FONT, "operators.json"): 1} and r["help"] == {(S.FONT, "operators.json"): 1}
    assert r["values"] == {(S.FONT, VALUES[S.FONT])}
    r = _scan(kb, {S.FONT: {"Plainword"}}, help_text="The Plainword sets it.")
    assert S.report(r, values) == 0 and "own help too, no finding: font: 1" in capsys.readouterr().out
    assert _scan(kb, {S.FONT: {"Plainword"}}, help_text="Plainwords")["found"]


@pytest.mark.parametrize("kind", [k for k in S.KINDS if k not in S.CAN_BE_A_WORD])
def test_an_address_a_name_and_a_folder_are_findings_even_so(kb, kind):
    _json(kb / "operators.json", VALUES[kind])
    assert _scan(kb, help_text=" ".join(VALUES.values()).lower() + " ".join(VALUES.values()))["found"]


# --- menu records ------------------------------------------------------------------
def test_another_computers_menu_is_found_without_its_values(kb, capsys):
    record = {"code": "font", "menuNames": ["Never Heard Of It"], "menuLabels": ["Never Heard Of It"]}
    doc = {"operators": [{"parameters": [record]}]}
    (kb / "operators.json").write_text(json.dumps(doc), encoding="utf-8")
    (kb / "operators.base.json.xz").write_bytes(lzma.compress(json.dumps(doc).encode()))
    r = _scan(kb, help_text="Never Heard Of It")
    assert not r["found"] and r["records"] == {"operators.json": 1, "operators.base.json.xz": 1}
    assert S.report(r, MADE_UP) == 1 and "Never Heard" not in capsys.readouterr().out


# --- the measurement ---------------------------------------------------------------
def test_measured_menus_give_their_values(tmp_path):
    path = tmp_path / "measured.json"
    path.write_text(json.dumps({"operators": {"Text TOP": {"pars": {
        "font": {"menuNames": ["Quillfeather Sans"], "menuLabels": ["Quillfeather Label"], "default": "Quill Default"},
        "localaddress": {"menuNames": ["127.0.0.1", "192.0.2.77"], "menuLabels": ["localhost", "192.0.2.77"]},
        "format": {"menuNames": ["rgba8fixed"], "menuLabels": ["8-bit"]},
        "text": {"default": "derivative"}}}}}), encoding="utf-8")
    assert S.measured_values([path]) == {
        "Quillfeather Sans", "Quillfeather Label", "Quill Default", "192.0.2.77"}


# --- no clean result without a look --------------------------------------------------
@pytest.fixture
def as_run(monkeypatch):
    monkeypatch.setattr(S, "this_computer", lambda: {k: set(v) for k, v in MADE_UP.items()})
    monkeypatch.setattr(S, "listed", lambda: CONTENTS)
    monkeypatch.setattr(S, "touchdesigners_help", lambda: "The Noise TOP makes noise.")
    return lambda *words: S.main([str(w) for w in words])


def test_the_exit_code(kb, as_run):
    assert as_run(kb) == 0
    _json(kb / "operators.json", VALUES[S.FONT])
    assert as_run(kb) == 1


@pytest.mark.parametrize("spoil", [
    lambda kb: (kb / "operators.json").unlink(),
    lambda kb: (kb / "operators.json").write_text("{", encoding="utf-8"),
    lambda kb: (kb / "vector_db/chroma.sqlite3").write_bytes(b"SQLite format 3\x00" + b"zebulonq" * 40),
    lambda kb: (kb / "lexical_index/bm25.pkl").write_bytes(b"zebulonq"),
    lambda kb: (kb / "README.md").write_bytes(b"\xff\xfezebulonq"),
])
def test_what_is_missing_or_unreadable_is_no_clean_result(kb, as_run, spoil, capsys):
    spoil(kb)
    assert as_run(kb) == 2
    out = capsys.readouterr().out
    assert "no clean result" in out and "zebulonq" not in out


def _locked(kb, monkeypatch):
    real = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda p: real(p) if p.name != "bm25.pkl" else _raise(
        PermissionError(13, "Permission denied", str(p))))
    return kb


def _damaged_zip(kb, monkeypatch):
    out = kb.parent / "kb.zip"
    with zipfile.ZipFile(out, "w") as z:
        for path in kb.rglob("*"):
            z.write(path, path.relative_to(kb).as_posix())
    data = out.read_bytes()
    at = data.index(b"The Noise TOP makes noise.")
    out.write_bytes(data[:at] + b"X" + data[at + 1:])
    return out


def _no_census(kb, monkeypatch):
    import opsnippets
    monkeypatch.setattr(S, "touchdesigners_help", REAL_HELP)
    monkeypatch.setattr(opsnippets.C, "GT_CENSUS", kb.parent / "zebulonq" / "census.json")
    return kb


def _raise(error):
    raise error


REAL_HELP = S.touchdesigners_help


@pytest.mark.parametrize("spoil", [_locked, _damaged_zip, _no_census])
def test_an_error_nobody_foresaw_is_no_result_and_prints_its_type_only(tmp_path, as_run, spoil, capsys, monkeypatch):
    root = tmp_path / "zebulonq" / "KB"                 # a path that names the user
    for name, write in FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        write(root / name, "The Noise TOP makes noise.")
    assert as_run(spoil(root, monkeypatch)) == 2
    said = "".join(capsys.readouterr())
    assert "COULD NOT LOOK: " in said and ("Error" in said or "BadZipFile" in said)
    assert "zebulonq" not in said and "bm25" not in said and "Traceback" not in said


def test_a_measurement_that_cannot_be_read_is_no_clean_result(kb, as_run, tmp_path):
    (tmp_path / "m.json").write_text("{}", encoding="utf-8")
    assert as_run(kb, "--measured", tmp_path / "m.json") == 2
    assert as_run(kb, "--measured", tmp_path / "none.json") == 2


def test_the_list_goes_to_a_new_file_outside_the_checkout_only(kb, as_run, tmp_path):
    _json(kb / "operators.json", VALUES[S.FONT])
    out = tmp_path / "found.txt"
    assert as_run(kb, "--list", out) == 1
    assert out.read_text(encoding="utf-8") == f"{S.FONT}\t{VALUES[S.FONT]}\n"
    assert as_run(kb, "--list", out) == 2                       # it exists
    assert as_run(kb, "--list", REPO / "found.txt") == 2 and not (REPO / "found.txt").exists()


def test_a_computer_that_lists_nothing_is_no_clean_result(kb, monkeypatch):
    monkeypatch.setattr(S, "WINDOWS", True)
    monkeypatch.setattr(S, "_run", lambda command: json.dumps(
        {"addresses": ["127.0.0.1"], "hardware": [], "fonts": [], "devices": [], "ports": []}))
    with pytest.raises(S.CannotLook):
        S.this_computer()


@pytest.mark.skipif(os.name != "nt", reason="a KB is built on Windows")
def test_this_computer_can_be_read():
    values = S.this_computer()
    empty = [k for k in (S.ADDRESS, S.FONT, S.DEVICE, S.NAME, S.FOLDER) if not values[k]]
    assert not empty                        # the kinds only: a failure must not print a value
