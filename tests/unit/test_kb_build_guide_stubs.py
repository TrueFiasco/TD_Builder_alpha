"""The KB build writes ticket 56's page stubs into the concept entries (ticket 56, hook).

HERMETIC: made-up page records, a made-up stub file in a temporary folder and a
made-up token count. No KB, no corpus, no ML deps, no model. One check at the
end reads the real KB and the build's help copy when they are on this machine.

WHY.
  * The search entry of a page held a one-line definition a model wrote once,
    or the first sentences of the page, while the tracked KB/guide_stubs.json
    holds a stub in own words for 714 pages. The build now takes that stub first.
  * The entry ended in `[hydrate: operators.json#concepts]`, a pointer no tool
    followed. It now ends in the call that reads the page.
  * A help copy numbers its `index_NN.htm` files afresh and a file can come to
    hold another page (`Palette-webSvg.htm` holds the Palette:SVG page in the
    build's copy). A stub is only ever written into the entry of the page whose
    title it names: the build and the server share one rule for that.
"""
from __future__ import annotations

import copy
import json
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import build_kb  # noqa: E402
import chunking  # noqa: E402
import common as C  # noqa: E402
import ingest_concepts as IC  # noqa: E402

G = IC._guide_pages()


def words(text: str) -> int:
    return len(text.split())


def _rec(name, file, text="Some text of the page."):
    return {"name": name, "type": "concept", "file": file,
            "sections": [{"title": "Main Content", "content": text}],
            "full_content": text, "related_operators": [], "related_concepts": []}


def _entry(page, stub, source=None):
    e = {"page": page, "use": "useful", "when": "w", "stub": stub}
    if source:
        e["source"] = source
    return e


def _read(page):
    return f" [read: get_operator_info(operator_name='guide:{page}')]"


def _index(concepts, pages):
    return IC.GuideIndex(concepts, {"pages": pages})


# A stub for a page none of these tests' records is: a stub file with no stub stops the
# build (ticket 125), and this one changes no entry.
ELSEWHERE = {"Elsewhere.htm": _entry("Elsewhere", "A page no record of these tests has.")}


def _built(tmp_path, monkeypatch, concepts, pages, yaml_text=""):
    haiku = tmp_path / "haiku_output"
    haiku.mkdir()
    (haiku / "concept_semantic_descriptions.yaml").write_text(yaml_text, encoding="utf-8")
    stubs = tmp_path / "guide_stubs.json"
    stubs.write_text(json.dumps({"pages": {**ELSEWHERE, **pages}}), encoding="utf-8")
    monkeypatch.setattr(C, "HAIKU", haiku)
    monkeypatch.setattr(IC, "GUIDE_STUBS", stubs)
    monkeypatch.setattr(IC, "CONCEPT_NOTES", {}, raising=False)
    idn = types.SimpleNamespace(operators=[], concepts=concepts)
    return {r["id"]: r for r in IC.build(idn, count=words)}


# --- the source: the written stub first ------------------------------------------
def test_a_page_with_a_written_stub_takes_it_before_any_other_source():
    rec = _rec("Extensions", "Extensions.htm", "Extensions are Python classes. More text.")
    guide = _index([rec], {"Extensions.htm": _entry("Extensions", "Python classes on a COMP.")})
    assert IC.page_stub(rec, "A model's line.", guide) == ("Python classes on a COMP.", IC.STUB_GUIDE)
    assert IC.STUB_GUIDE not in (IC.STUB_WRITTEN, IC.STUB_FROM_PAGE)
    # no stub for the page: the two sources it had
    other = _index([rec], {})
    assert IC.page_stub(rec, "A model's line.", other) == ("A model's line.", IC.STUB_WRITTEN)
    assert IC.page_stub(rec, None, other)[1] == IC.STUB_FROM_PAGE


def test_a_written_stub_is_never_shortened_to_fit(monkeypatch):
    monkeypatch.setattr(chunking, "EMBED_TEXT_TOKENS", 12)
    stub = "one two three four five six seven eight nine ten eleven twelve."
    rec = _rec("Page", "Page.htm")
    rows, _ = IC.page_rows([rec], {}, {}, words, _index([rec], {"Page.htm": _entry("Page", stub)}))
    assert rows[0]["text"] == f"CONCEPT: Page — {stub}{_read('Page')}"
    assert rows[0]["meta"]["entry_source"] == IC.STUB_GUIDE


def test_a_stub_term_that_is_a_page_takes_the_written_stub(tmp_path, monkeypatch):
    recs = [_rec("Instance", "Instance.htm", "An instance is a copy.")]
    by_id = _built(tmp_path, monkeypatch, recs,
                   {"Instance.htm": _entry("Instance", "Instancing: one geometry drawn many times.")},
                   "Instance: A model's line.\n.tog: A geometry file.\n")
    assert by_id["concept:instance"]["text"] == (
        f"CONCEPT: Instance — Instancing: one geometry drawn many times.{_read('Instance')}")
    # a term that is no page keeps its own text and points nowhere
    assert by_id["concept:tog"]["text"] == "CONCEPT: .tog — A geometry file."


# --- never the stub of another page -----------------------------------------------
def test_a_numbered_file_holding_another_page_gets_only_the_stub_that_names_it():
    # the stub file knows index_27 as alpha; this help copy's index_27 holds beta
    rec = _rec("COMP", "index_27.htm", "The beta COMP does beta things.")
    pages = {"index_27.htm": _entry("Palette:alpha", "alpha stub."),
             "index_26.htm": _entry("Palette:beta", "beta stub.", source="index_31.htm")}
    assert IC.page_stub(rec, None, _index([rec], pages)) == ("beta stub.", IC.STUB_GUIDE)
    alone = {"index_27.htm": pages["index_27.htm"]}
    assert IC.page_stub(rec, None, _index([rec], alone))[1] == IC.STUB_FROM_PAGE


def test_a_file_that_now_holds_another_page_drops_the_stub_of_its_old_page():
    """The build's help copy: Palette-webSvg.htm holds the Palette:SVG page."""
    recs = [_rec("Palette:SVG", "Palette-SVG.htm", "The SVG COMP draws vector files."),
            _rec("Palette:SVG", "Palette-webSvg.htm", "The SVG COMP draws vector files.")]
    pages = {"Palette-SVG.htm": _entry("Palette:SVG", "SVG stub."),
             "Palette-webSvg.htm": _entry("Palette:webSvg", "webSvg stub.")}
    guide = _index(recs, pages)
    assert [IC.page_stub(r, None, guide)[0] for r in recs] == ["SVG stub.", "SVG stub."]


def test_a_palette_page_finds_its_stub_under_COMP_and_under_its_own_name():
    """Today's records name every palette page COMP; the rebuild names it Palette:<name>."""
    pages = {"Palette-lister.htm": _entry("Palette:lister", "lister stub.")}
    for name in ("COMP", "Palette:lister"):
        rec = _rec(name, "Palette-lister.htm", "The lister COMP shows rows.")
        guide = _index([rec], pages)
        assert IC.page_stub(rec, None, guide) == ("lister stub.", IC.STUB_GUIDE), name
        assert guide.pointer(rec) == _read("Palette:lister"), name


def test_a_second_copy_of_a_page_keeps_the_stub_written_for_it():
    recs = [_rec("OpenEXR", "EXR.htm", "OpenEXR is a file format."),
            _rec("OpenEXR", "OpenEXR.htm", "OpenEXR is a file format.")]
    pages = {"EXR.htm": _entry("OpenEXR", "EXR stub."),
             "OpenEXR.htm": _entry("OpenEXR (OpenEXR)", "OpenEXR stub.")}
    guide = _index(recs, pages)
    assert [IC.page_stub(r, None, guide)[0] for r in recs] == ["EXR stub.", "OpenEXR stub."]
    assert guide.pointer(recs[1]) == _read("OpenEXR (OpenEXR)")


def test_no_entry_holds_a_stub_written_about_another_page(tmp_path, monkeypatch):
    """Every entry that took a written stub took one whose page is the record's title."""
    recs = [_rec("Palette:beta", "index_27.htm", "The beta COMP does beta things."),
            _rec("Palette:SVG", "Palette-webSvg.htm", "The SVG COMP draws vector files."),
            _rec("Parameter Binding", "Binding.htm", "Binding ties two parameters."),
            _rec("Palette:lister", "Palette-lister.htm", "The lister COMP shows rows.")]
    pages = {"index_27.htm": _entry("Palette:alpha", "alpha stub."),
             "Palette-webSvg.htm": _entry("Palette:webSvg", "webSvg stub."),
             "Binding.htm": _entry("Binding", "binding stub."),
             "Palette-lister.htm": _entry("Palette:lister", "lister stub.")}
    guide = _index(recs, pages)
    rows, _ = IC.page_rows(recs, {}, {}, words, guide)
    took = {r["meta"]["term"]: r["text"] for r in rows if r["meta"]["entry_source"] == IC.STUB_GUIDE}
    assert list(took) == ["Palette:lister"]
    for r in rows:
        assert not any(f"{s} stub." in r["text"] for s in ("alpha", "webSvg", "binding")), r["text"]


# --- the pointer: the call that reads the page -------------------------------------
def test_every_page_entry_ends_with_the_call_the_server_answers(tmp_path, monkeypatch):
    recs = [_rec("COMP", "Palette-lister.htm", "The lister COMP shows rows."),
            _rec("Instance", "Instance.htm", "An instance is a copy."),
            _rec("Keyboard UI", "Keyboard_UI.htm", "All characters are accepted."),
            _rec("Old Name", "Old_Name.htm", "Redirect to:")]
    by_id = _built(tmp_path, monkeypatch, recs, {}, "Instance: A copy of geometry.\nOld Name: Was renamed.\n")
    server = G.GuidePages(recs, {}, None)
    for rid, row in by_id.items():
        assert "hydrate" not in row["text"], row["text"]
    pointed = {rid: row["text"] for rid, row in by_id.items() if "[read: " in row["text"]}
    assert set(pointed) == {"concept:instance", "concept:keyboard_ui", "concept:comp"}
    for text in pointed.values():
        name = text.rsplit("operator_name='guide:", 1)[1].split("'")[0]
        assert server.resolve(name) is not None and server.resolve(name).kind not in G.NO_TEXT
    # a redirect is never pointed to
    assert by_id["concept:old_name"]["text"] == "CONCEPT: Old Name — Was renamed."


def test_ids_and_order_do_not_depend_on_the_stub_file(tmp_path, monkeypatch):
    recs = [_rec("Instance", "Instance.htm", "An instance is a copy."),
            _rec("Keyboard UI", "Keyboard_UI.htm", "All characters are accepted.")]
    yaml_text = "Instance: A copy of geometry.\n.tog: A geometry file.\n"
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    plain = _built(tmp_path / "a", monkeypatch, copy.deepcopy(recs), {}, yaml_text)
    stubbed = _built(tmp_path / "b", monkeypatch, copy.deepcopy(recs),
                     {"Instance.htm": _entry("Instance", "i stub."),
                      "Keyboard_UI.htm": _entry("Keyboard UI", "k stub.")}, yaml_text)
    assert list(plain) == list(stubbed) == ["concept:instance", "concept:tog", "concept:keyboard_ui"]


# --- the lock names the stub file -------------------------------------------------------
def test_the_stub_file_is_an_input_and_the_lock_names_it(tmp_path):
    stubs = C.REPO / "KB" / "guide_stubs.json"
    assert IC.GUIDE_STUBS == stubs
    assert stubs in IC.INPUTS
    assert build_kb._lock_path(stubs) == "KB/guide_stubs.json"
    build_kb.write_sources_lock(list(IC.INPUTS), tmp_path, "099.2025.33550")
    lock = json.loads((tmp_path / "sources.lock.json").read_text(encoding="utf-8"))
    rec = [r for r in lock["inputs"] if r["path"] == "KB/guide_stubs.json"]
    assert len(rec) == 1 and rec[0].get("sha256") and not rec[0].get("missing")


# --- ticket 85: a stub file of the wrong shape stops the build ---------------------------
# The server goes on without stubs when the file is of the wrong shape; the build must
# not, or it writes every page's lead in place of its stub and the lock names the file.
@pytest.mark.parametrize("content", ['["x"]', '"pages"', "7", '{"pages": "none"}',
                                     '{"pages": 7}', '{"pages": {"Extensions.htm": "a text"}}'])
def test_a_stub_file_of_the_wrong_shape_stops_the_build(content, tmp_path, monkeypatch):
    stubs = tmp_path / "guide_stubs.json"
    stubs.write_text(content, encoding="utf-8")
    monkeypatch.setattr(IC, "GUIDE_STUBS", stubs)
    with pytest.raises(ValueError, match="guide_stubs.json"):
        IC.GuideIndex.load([_rec("Extensions", "Extensions.htm")])


# --- ticket 125: a stub file with no stub stops the build too ------------------------------
# The server reads these files without a fault and goes on without stubs, saying so in one
# line. A build that did the same wrote every page's first sentences in place of its stub
# and printed nothing (review finding 44: twelve of 41 shapes). The last three are the
# likely hand edits: every entry under a wrong key, the entries with no key around them,
# the stub field renamed.
_TWO = {"Extensions.htm": _entry("Extensions", "Python classes on a COMP."),
        "Instance.htm": _entry("Instance", "One geometry drawn many times.")}
NO_STUBS = {
    "a list": "[]", "a text": '""', "0": "0", "false": "false", "null": "null", "{}": "{}",
    '"pages" 0': '{"pages": 0}', '"pages" a text': '{"pages": ""}',
    '"pages" a list': '{"pages": []}', '"pages" empty': '{"pages": {}}',
    'the entries under "page"': json.dumps({"page": _TWO}),
    "the entries with no key around them": json.dumps(_TWO),
    "no entry with a stub text": json.dumps(
        {"pages": {k: {f: v for f, v in e.items() if f != "stub"} for k, e in _TWO.items()}}),
}


@pytest.mark.parametrize("content", NO_STUBS.values(), ids=NO_STUBS.keys())
def test_a_stub_file_with_no_stubs_stops_the_build(content, tmp_path, monkeypatch):
    stubs = tmp_path / "guide_stubs.json"
    stubs.write_text(content, encoding="utf-8")
    monkeypatch.setattr(IC, "GUIDE_STUBS", stubs)
    recs = [_rec("Extensions", "Extensions.htm"), _rec("Instance", "Instance.htm")]
    with pytest.raises(ValueError) as err:
        IC.GuideIndex.load(recs)
    said = str(err.value)
    assert str(stubs) in said and "holds no stubs" in said, said      # the file, and what
    doc = json.loads(content)
    if isinstance(doc, dict) and doc and "pages" not in doc:
        assert 'no "pages" key' in said, said                        # ... is wrong with it
    # the server's side does not change: it reads the same file and goes on
    assert G.GuidePages(recs, doc, None).stub_problem is None


def test_the_tracked_stub_file_builds_with_every_stub_it_holds():
    doc = json.loads(IC.GUIDE_STUBS.read_text(encoding="utf-8"))
    guide = IC.GuideIndex.load([])
    assert len(guide.pages.stubs) == len(doc["pages"]) > 700


def test_the_build_says_how_many_written_stubs_it_read_and_used(tmp_path, monkeypatch, capsys):
    recs = [_rec("Extensions", "Extensions.htm"), _rec("Instance", "Instance.htm"),
            _rec("Keyboard UI", "Keyboard_UI.htm")]
    by_id = _built(tmp_path, monkeypatch, recs, _TWO, "Extensions: A model's line.\n")
    assert sorted(by_id) == ["concept:extensions", "concept:instance", "concept:keyboard_ui"]
    out = capsys.readouterr().out
    # three in the file (ELSEWHERE too); the term entry Extensions and the page entry
    # Instance carry theirs, Keyboard UI has none
    assert "[concepts] 3 written stubs in guide_stubs.json; 2 search entries carry one" in out, out


# --- the real records, read again from the build's help copy ------------------------------
@pytest.mark.requires_kb
def test_no_real_page_gets_a_stub_written_about_another_page():
    reg = Path(C.SHIPPED_KB) / "operators.json"
    if not reg.is_file() or not Path(C.WIKI_DOCS).is_dir():
        pytest.skip("needs the main tree's KB and the build's help copy")
    import wiki_pages
    concepts = json.loads(reg.read_text(encoding="utf-8"))["concepts"]
    wiki_pages.refresh(concepts, C.WIKI_DOCS)
    guide = IC.GuideIndex.load(concepts)
    took = 0
    for rec in concepts:
        stub, source = IC.page_stub(rec, None, guide)
        if source != IC.STUB_GUIDE:
            continue
        took += 1
        page = guide.page(rec)
        written_for = G.stub_title(str(guide.entry(rec).get("page") or ""), guide.match(rec)[0])
        assert G._bare(written_for) == G._bare(page.title), (rec["file"], rec["name"], written_for)
        # the record's own name after the re-read is the file's first heading
        if rec.get("text_source"):
            assert G._bare(written_for) == G._bare(rec["name"]), (rec["file"], rec["name"], written_for)
    assert took > 600


# --- review finding 36: one rule for the page of an entry, in the build and at answer time ---
# The build looked a term's page up by the record's name, and called a page of fewer than
# twenty characters empty; the server looked it up by every name the page answers to, and
# called only a page with no text at all empty. In build two the server rewrote 13 of the
# 138 entries the build had left without a call: 11 palette components the term file names
# without "Palette:", and COMP and Category:Attributes (10 and 9 characters of text).
def _hit(row):
    return {"content": row["text"], "metadata": dict(row["meta"])}


def test_a_term_the_server_reads_as_a_page_gets_that_pages_stub_and_call(tmp_path, monkeypatch):
    recs = [_rec("Palette:rgbContrast", "Palette-rgbContrast.htm",
                 "The rgbContrast COMP sets the contrast of each colour channel.")]
    by_id = _built(tmp_path, monkeypatch, recs,
                   {"Palette-rgbContrast.htm": _entry("Palette:rgbContrast", "Contrast per channel.")},
                   "rgbContrast: A model's line.\n")
    assert by_id["concept:rgbcontrast"]["text"] == (
        f"CONCEPT: rgbContrast — Contrast per channel.{_read('Palette:rgbContrast')}")


def test_a_page_of_almost_no_text_gets_no_call_and_the_server_leaves_its_entry(tmp_path, monkeypatch):
    recs = [_rec("COMP", "COMP.htm", "COMP stub.")]           # 10 characters, as in the help copy
    pages = {"COMP.htm": _entry("COMP", "Components hold networks.")}
    by_id = _built(tmp_path, monkeypatch, recs, pages, "COMP: A model's line.\n")
    row = by_id["concept:comp"]
    assert row["text"] == "CONCEPT: COMP — A model's line."
    hit = _hit(row)
    G.rewrite_hit(hit, G.GuidePages(recs, {"pages": pages}, None))
    assert hit == _hit(row)
    # one rule: a page has text to read with twenty characters or more, not a redirect
    p = G.GuidePages(recs, {"pages": pages}, None).resolve("COMP")
    assert p is not None and p.kind not in G.NO_TEXT and not G.has_text(p)
    assert IC.page_skip_reason(recs[0]) == "empty"


def test_the_server_rewrites_no_entry_the_build_wrote(tmp_path, monkeypatch):
    """Every entry a build writes, of every kind of page: one that ends in a call keeps its
    text and the call becomes its read field; one without a call is left as it is."""
    recs = [_rec("Palette:rgbaDelay", "Palette-rgbaDelay.htm", "The rgbaDelay COMP delays each channel."),
            _rec("Extensions", "Extensions.htm", "Extensions are Python classes on a COMP."),
            _rec("COMP", "COMP.htm", "COMP stub."),
            _rec("Category:Attributes", "Category-Attributes.htm", "Attributes"),
            _rec("Old Name", "Old_Name.htm", "Redirect to:"),
            _rec("OpenEXR", "EXR.htm", "OpenEXR is a file format."),
            _rec("OpenEXR", "OpenEXR.htm", "OpenEXR is a file format."),
            _rec("Keyboard UI", "Keyboard_UI.htm", "All characters are accepted."),
            _rec("Palette:lister", "Palette-lister.htm", "The lister COMP shows rows.")]
    pages = {"Palette-rgbaDelay.htm": _entry("Palette:rgbaDelay", "Delays per channel."),
             "Extensions.htm": _entry("Extensions", "Python classes on a COMP."),
             "COMP.htm": _entry("COMP", "Components hold networks."),
             "EXR.htm": _entry("OpenEXR", "EXR stub.")}
    yaml_text = ("rgbaDelay: A model's line.\nExtensions: Classes.\nCOMP: A component.\n"
                 "Category:Attributes: A list.\nOld Name: Was renamed.\n.tog: A geometry file.\n"
                 "lister: A list component.\n")
    by_id = _built(tmp_path, monkeypatch, recs, pages, yaml_text)
    server = G.GuidePages(recs, {"pages": pages}, None)
    called = set()
    for rid, row in by_id.items():
        hit = _hit(row)
        G.rewrite_hit(hit, server)
        m = G._READ.search(row["text"])
        if m:
            called.add(rid)
            assert hit["content"] == row["text"][:m.start()] and hit["read"] == m.group(1), rid
            page = server.entry_page(m.group(1).split("guide:", 1)[1].rsplit("'", 1)[0])
            assert page is not None, rid
            if server.entry(page).get("stub"):        # a written stub: the one the server serves
                assert server.stub(page)[0] in row["text"], rid
        else:
            assert hit == _hit(row), rid
    assert called >= {"concept:rgbadelay", "concept:extensions", "concept:lister",
                      "concept:palette_rgbadelay", "concept:keyboard_ui"}
    assert not called & {"concept:comp", "concept:category_attributes", "concept:old_name",
                         "concept:tog"}


@pytest.mark.requires_kb
def test_the_server_rewrites_no_entry_a_build_writes_from_the_real_records(monkeypatch):
    """The concept step alone, in memory, over the real records and term file: every entry
    without a call is one the server leaves as it is, every call reads a page with text."""
    reg = Path(C.SHIPPED_KB) / "operators.json"
    terms = C.HAIKU / "concept_semantic_descriptions.yaml"
    if not reg.is_file() or not Path(C.WIKI_DOCS).is_dir() or not terms.is_file():
        pytest.skip("needs the main tree's KB, the build's help copy and the term file")
    import wiki_pages
    concepts = json.loads(reg.read_text(encoding="utf-8"))["concepts"]
    wiki_pages.refresh(concepts, C.WIKI_DOCS)
    rows = IC.build(types.SimpleNamespace(operators=[], concepts=concepts), count=words)
    server = G.GuidePages(concepts, json.loads(IC.GUIDE_STUBS.read_text(encoding="utf-8")), G.SUPPL_DIR)
    rewritten, dead, called = [], [], 0
    for row in rows:
        hit = _hit(row)
        G.rewrite_hit(hit, server)
        m = G._READ.search(row["text"])
        if m:
            called += 1
            if server.entry_page(m.group(1).split("guide:", 1)[1].rsplit("'", 1)[0]) is None:
                dead.append(row["id"])
        elif hit != _hit(row):
            rewritten.append(row["id"])
    assert rewritten == [] and dead == []
    assert called > 600
