"""Wiki pages keep their names, their text and a search entry (ticket 73, faults 2-4).

HERMETIC: made-up pages in a temporary folder, a made-up stub file and a made-up
token count. No KB, no corpus, no ML deps, no model.

WHY.
  * 131 palette pages were all named `COMP` and 14 family pages `TouchDesigner
    Documentation`: the name was read from the page <title>, which the wiki
    styles, not from the page's own first heading.
  * The page text kept 56 % of the article: lists, code and tables were dropped.
  * 159 page names had no search entry: the entries are one-line stubs a model
    wrote once, from an older page list, and the build read nothing else.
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

import chunking  # noqa: E402
import common as C  # noqa: E402
import ingest_concepts  # noqa: E402
import wiki_pages  # noqa: E402


def words(text: str) -> int:
    return len(text.split())


def _html(title: str, heading: str, body: str) -> str:
    return (f"<html><head><title>{title}</title></head><body>"
            f'<h1 id="firstHeading"><span class="mw-page-title-main">{heading}</span></h1>'
            f'<div class="mw-parser-output">{body}</div>'
            f'<div class="printfooter">x</div></body></html>')


def _rec(name: str, file: str, text: str = "old text", sections=None) -> dict:
    return {"name": name, "type": "concept", "file": file,
            "file_path": f"Learn\\OfflineHelp\\https.docs.derivative.ca\\{file}",
            "sections": sections or [{"title": "Main Content", "content": text}],
            "full_content": text, "related_operators": ["Geometry COMP"], "related_concepts": []}


@pytest.fixture
def wiki(tmp_path):
    d = tmp_path / "docs"
    d.mkdir()
    pages = {
        "Palette-bitwigNote.htm": _html(
            "COMP - TouchDesigner Documentation", "Palette:bitwigNote",
            "<h1>Summary</h1><p>The bitwigNote COMP reads notes.</p>"
            "<ul><li>Channel sets the channel.</li><li>Note sets the note.</li></ul>"
            "<h2>Example</h2><pre>op('bitwigNote1').par.Channel = 2\n  # indented</pre>"
            "<table><tr><th>Par</th><th>Meaning</th></tr><tr><td>Note</td><td>pitch</td></tr></table>"),
        "Palette-moviePlayer.htm": _html(
            "COMP - TouchDesigner Documentation", "Palette:moviePlayer",
            "<p>The moviePlayer COMP plays movies.</p>"),
        "CHOP.htm": _html("TouchDesigner Documentation", "CHOP",
                          "<p>Channel Operators process motion and audio.</p>"),
        "TOP.htm": _html("TouchDesigner Documentation", "TOP",
                         "<p>Texture Operators process images.</p>"),
        "Instance.htm": _html("Instance - Derivative", "Instance",
                              "<p>An instance is a copy.</p><ul><li>fast</li></ul>"),
        "Palette-camSchnappr.htm": _html("camSchnappr COMP - TouchDesigner Documentation",
                                         "Palette:camSchnappr", "<p>Calibrates a projector.</p>"),
        # the numbered file on disk is ANOTHER page than the record of that file name
        "index_46.htm": _html("Nvidia Flow TOP - Derivative", "Nvidia Flow TOP",
                              "<p>Something else entirely.</p>"),
        "Old_Name.htm": _html("Old Name - Derivative", "Old Name",
                              '<div class="redirectMsg"><p>Redirect to:</p>'
                              '<ul class="redirectText"><li><a>New Name</a></li></ul></div>'),
    }
    for name, raw in pages.items():
        (d / name).write_text(raw, encoding="utf-8")
    return d


@pytest.fixture
def concepts():
    return [
        _rec("COMP", "Palette-bitwigNote.htm", "The bitwigNote COMP reads notes."),
        _rec("COMP", "Palette-moviePlayer.htm", "The moviePlayer COMP plays movies."),
        _rec("COMP", "index_59.htm", "The bitwigNote COMP reads notes."),     # no file: a copy
        _rec("TouchDesigner Documentation", "CHOP.htm", "Channel Operators process motion and audio."),
        _rec("TouchDesigner Documentation", "TOP.htm", "Texture Operators process images."),
        _rec("Instance", "Instance.htm", "An instance is a copy."),
        _rec("camSchnappr COMP", "Palette-camSchnappr.htm", "Calibrates a projector."),
        _rec("Category:Python Reference", "index_46.htm",
             "The following 156 pages are in this category, out of 549 total."),
        _rec("Old Name", "Old_Name.htm", "Redirect to:"),
        _rec("Keyboard UI", "Keyboard_UI.htm", "All characters are accepted."),   # no file
    ]


# ---------------------------------------------------------------------------
# fault 3: names
# ---------------------------------------------------------------------------
def test_pages_that_shared_a_name_take_their_own_first_heading(wiki, concepts):
    stats = wiki_pages.refresh(concepts, wiki)
    names = [c["name"] for c in concepts]
    assert names[:2] == ["Palette:bitwigNote", "Palette:moviePlayer"]
    assert names[3:5] == ["CHOP", "TOP"]
    assert "COMP" not in names and "TouchDesigner Documentation" not in names
    assert stats["renamed"] == 5            # four from their page, one copy from its twin


def test_a_page_with_a_name_of_its_own_keeps_it(wiki, concepts):
    wiki_pages.refresh(concepts, wiki)
    assert concepts[5]["name"] == "Instance"
    assert concepts[6]["name"] == "camSchnappr COMP"     # its stub is keyed by this name


def test_a_copy_without_a_file_follows_the_page_it_copies(wiki, concepts):
    wiki_pages.refresh(concepts, wiki)
    copy = concepts[2]
    assert copy["name"] == "Palette:bitwigNote"
    assert copy["copy_of"] == "Palette-bitwigNote.htm"
    assert copy["full_content"] == concepts[0]["full_content"]


# ---------------------------------------------------------------------------
# fault 4: text
# ---------------------------------------------------------------------------
def test_lists_code_and_tables_reach_the_stored_text(wiki, concepts):
    wiki_pages.refresh(concepts, wiki)
    page = concepts[0]
    assert [s["title"] for s in page["sections"]] == ["Summary", "Example"]
    assert page["sections"][0]["content"] == (
        "The bitwigNote COMP reads notes.\n\n- Channel sets the channel.\n- Note sets the note.")
    assert page["sections"][1]["content"] == (
        "op('bitwigNote1').par.Channel = 2\n  # indented\n\nPar | Meaning\nNote | pitch")
    assert page["full_content"] == "\n\n".join(s["content"] for s in page["sections"])
    assert page["text_source"] == wiki_pages.PARSER
    assert page["related_operators"] == ["Geometry COMP"]      # untouched


def test_a_page_without_headings_is_one_section(wiki, concepts):
    wiki_pages.refresh(concepts, wiki)
    assert concepts[5]["sections"] == [
        {"title": "Main Content", "content": "An instance is a copy.\n\n- fast"}]


def test_a_file_that_is_another_page_is_not_used(wiki, concepts):
    stats = wiki_pages.refresh(concepts, wiki)
    cat = concepts[7]
    assert cat["name"] == "Category:Python Reference"
    assert cat["full_content"].startswith("The following 156 pages")
    assert "text_source" not in cat
    assert stats["other_page"] == 1


def test_a_page_with_no_file_keeps_its_old_text_and_is_counted(wiki, concepts):
    stats = wiki_pages.refresh(concepts, wiki)
    assert concepts[9]["full_content"] == "All characters are accepted."
    assert stats["no_source"] == 1          # the copy found its twin; this one has none
    assert stats["copied"] == 1
    assert stats["reparsed"] == 7


def test_refresh_names_the_files_it_read(wiki, concepts):
    stats = wiki_pages.refresh(concepts, wiki)
    assert sorted(p.name for p in stats["inputs"]) == sorted([
        "Palette-bitwigNote.htm", "Palette-moviePlayer.htm", "CHOP.htm", "TOP.htm",
        "Instance.htm", "Palette-camSchnappr.htm", "Old_Name.htm"])


def test_redirect_is_marked(wiki, concepts):
    wiki_pages.refresh(concepts, wiki)
    assert concepts[8].get("redirect") is True
    assert not concepts[5].get("redirect")


def test_no_wiki_folder_changes_nothing(tmp_path, concepts):
    before = [dict(c) for c in concepts]
    stats = wiki_pages.refresh(concepts, tmp_path / "absent")
    assert concepts == before
    assert stats["reparsed"] == 0 and stats["no_source"] == len(concepts)


def test_summary_line_says_what_was_done(wiki, concepts):
    line = wiki_pages.summary_line(wiki_pages.refresh(concepts, wiki))
    for part in ("7 read again", "5 renamed", "1 copy", "1 with no page file",
                 "1 whose file is another page"):
        assert part in line, line


# ---------------------------------------------------------------------------
# ticket 89: a record follows another page only when it is that page
#
# A record that could not be read again took the text (and a shared name) of the
# first record whose OLD text was the same. The old parse gave different pages
# the same text (four category pages share one listing line), so with one page
# file missing a record came out as a copy of another page.
# ---------------------------------------------------------------------------
LISTING = "The following 5 pages are in this category, out of 5 total."
OLD_ARTICLE = "The word image in this article means the full contents of a window."
OLD_RUN = "The following examples are meant to be pasted into a Text DAT."
OLD_NOTE = "The bitwigNote COMP reads a live stream of note events."
OLD_SELECT = "The bitwigSelect COMP reads channels of a Bitwig component."
ARTICLE = "<p>The word image means the full contents of a window.</p><ul><li>tearing</li></ul>"


def _docs(tmp_path, pages: dict) -> Path:
    d = tmp_path / "docs89"
    d.mkdir()
    for name, raw in pages.items():
        (d / name).write_text(raw, encoding="utf-8")
    return d


def test_two_pages_with_the_same_old_text_are_not_each_others_copy(tmp_path):
    docs = _docs(tmp_path, {"Category-GLSL.htm": _html(
        "Category:GLSL - Derivative", "Category:GLSL",
        "<p>GLSL is the shading language TouchDesigner uses for its shaders.</p>")})
    concepts = [_rec("Category:GLSL", "Category-GLSL.htm", LISTING),
                _rec("Category:Troubleshooting", "Category-Troubleshooting.htm", LISTING)]  # no file
    before = copy.deepcopy(concepts[1])
    stats = wiki_pages.refresh(concepts, docs)
    assert concepts[1] == before                    # its old text, its name, no copy_of
    assert (stats["reparsed"], stats["copied"], stats["no_source"]) == (1, 0, 1)


def test_a_title_the_wiki_styles_is_no_proof_of_the_same_page(tmp_path):
    """Both are `COMP` to the old parse and share their old text, but the file name
    of the record that was not read says it is a page of its own."""
    shared_text = "The ParCollection class can be used to access parameters."
    docs = _docs(tmp_path, {"Palette-movieEngine_Ext.htm": _html(
        "COMP - TouchDesigner Documentation", "Palette:movieEngine Ext",
        "<p>The ParCollection class can be used to access parameters.</p><pre>op('x').par</pre>")})
    concepts = [_rec("COMP", "Palette-movieEngine_Ext.htm", shared_text),
                _rec("COMP", "Palette-moviePlayer_Ext.htm", shared_text)]                   # no file
    before = copy.deepcopy(concepts[1])
    stats = wiki_pages.refresh(concepts, docs)
    assert concepts[1] == before
    assert (stats["copied"], stats["no_source"]) == (0, 1)


def test_a_numbered_record_whose_text_two_pages_hold_follows_neither(tmp_path):
    same = "This component has no parameters of its own."
    docs = _docs(tmp_path, {
        "Palette-a.htm": _html("COMP - TouchDesigner Documentation", "Palette:a", f"<p>{same}</p><p>A.</p>"),
        "Palette-b.htm": _html("COMP - TouchDesigner Documentation", "Palette:b", f"<p>{same}</p><p>B.</p>")})
    concepts = [_rec("COMP", "Palette-a.htm", same), _rec("COMP", "Palette-b.htm", same),
                _rec("COMP", "index_70.htm", same)]                                         # no file
    before = copy.deepcopy(concepts[2])
    stats = wiki_pages.refresh(concepts, docs)
    assert concepts[2] == before
    assert (stats["copied"], stats["no_source"]) == (0, 1)


@pytest.fixture
def true_copies(tmp_path):
    """The three kinds of copy the real corpus holds (7 records there)."""
    docs = _docs(tmp_path, {
        # a redirect: the article under the file name of the old title
        "Stuttered_Playback.htm": _html("Perfect Playback - Derivative", "Perfect Playback", ARTICLE),
        "Run_Command_Examples.htm": _html(
            "Run Command Examples - Derivative", "Run Command Examples",
            "<p>The following examples are meant to be pasted into a Text DAT.</p><pre>run('x')</pre>"),
        "Palette-bitwigNote.htm": _html("COMP - TouchDesigner Documentation", "Palette:bitwigNote",
                                        "<p>The bitwigNote COMP reads notes.</p><ul><li>Note</li></ul>"),
        "Palette-bitwigSelect.htm": _html("COMP - TouchDesigner Documentation", "Palette:bitwigSelect",
                                          "<p>The bitwigSelect COMP reads channels.</p>"),
        "index_60.htm": _html("FreeD CHOP - Derivative", "FreeD CHOP", "<p>Another page.</p>"),
    })
    concepts = [
        _rec("Perfect Playback", "Stuttered_Playback.htm", OLD_ARTICLE),
        _rec("Perfect Playback", "Vertical_Sync_and_Horizontal_Tearing.htm", OLD_ARTICLE),   # no file
        _rec("Run Command Examples", "Run_Command_Examples.htm", OLD_RUN),
        _rec("Experimental:Run Command Examples", "Experimental-Run_Command_Examples.htm", OLD_RUN),  # no file
        _rec("COMP", "Palette-bitwigNote.htm", OLD_NOTE),
        _rec("COMP", "Palette-bitwigSelect.htm", OLD_SELECT),
        _rec("COMP", "index_59.htm", OLD_NOTE),          # no file
        _rec("COMP", "index_60.htm", OLD_SELECT),        # its file is another page
    ]
    return docs, concepts


def test_a_record_that_is_the_page_still_follows_it(true_copies):
    docs, concepts = true_copies
    stats = wiki_pages.refresh(concepts, docs)
    assert [c.get("copy_of") for c in concepts] == [
        None, "Stuttered_Playback.htm",                 # the same title, which is the page's own heading
        None, "Run_Command_Examples.htm",               # the Experimental: copy of the article
        None, None, "Palette-bitwigNote.htm", "Palette-bitwigSelect.htm"]    # numbered files
    assert [c["name"] for c in concepts] == [
        "Perfect Playback", "Perfect Playback", "Run Command Examples",
        "Experimental:Run Command Examples", "Palette:bitwigNote", "Palette:bitwigSelect",
        "Palette:bitwigNote", "Palette:bitwigSelect"]
    for copied, page in ((1, 0), (3, 2), (6, 4), (7, 5)):
        assert concepts[copied]["full_content"] == concepts[page]["full_content"]
        assert concepts[copied]["text_source"] == wiki_pages.PARSER
    assert (stats["copied"], stats["no_source"], stats["other_page"]) == (4, 0, 0)


def test_the_build_names_each_copy_and_the_file_it_follows(true_copies):
    docs, concepts = true_copies
    said = wiki_pages.summary_line(wiki_pages.refresh(concepts, docs))
    assert "4 copies of another page" in said.splitlines()[0]
    for part in ("Vertical_Sync_and_Horizontal_Tearing.htm (Perfect Playback) follows Stuttered_Playback.htm",
                 "Experimental-Run_Command_Examples.htm (Experimental:Run Command Examples) follows "
                 "Run_Command_Examples.htm",
                 "index_59.htm (Palette:bitwigNote) follows Palette-bitwigNote.htm",
                 "index_60.htm (Palette:bitwigSelect) follows Palette-bitwigSelect.htm"):
        assert part in said, said
    assert len(said.splitlines()) == 5              # the counts, then one line a copy


def test_the_copies_are_not_in_the_counts_kept_in_the_registry(true_copies):
    docs, concepts = true_copies
    kept = wiki_pages.summary(wiki_pages.refresh(concepts, docs))
    assert sorted(kept) == ["copied", "no_source", "other_page", "parser", "records",
                            "renamed", "reparsed"]


def test_a_second_pass_changes_nothing(tmp_path):
    """Three records of one article. The first in the list had another old text,
    so the copy followed the second; read a second time all three hold the same
    text, and the copy flipped to the first."""
    docs = _docs(tmp_path, {
        "Perfect_Playback.htm": _html("Perfect Playback - Derivative", "Perfect Playback", ARTICLE),
        "Stuttered_Playback.htm": _html("Perfect Playback - Derivative", "Perfect Playback", ARTICLE)})
    concepts = [
        _rec("Perfect Playback", "Perfect_Playback.htm", "An older text of the same article, cut short."),
        _rec("Perfect Playback", "Stuttered_Playback.htm", OLD_ARTICLE),
        _rec("Perfect Playback", "Vertical_Sync_and_Horizontal_Tearing.htm", OLD_ARTICLE)]   # no file
    wiki_pages.refresh(concepts, docs)
    assert concepts[2]["copy_of"] == "Stuttered_Playback.htm"
    once = copy.deepcopy(concepts)
    again = wiki_pages.refresh(concepts, docs)
    assert concepts == once
    assert again["copied"] == 1


def test_a_record_read_from_its_own_page_follows_no_other(tmp_path):
    """A copy of an earlier pass whose own page file is there again."""
    docs = _docs(tmp_path, {"Instance.htm": _html("Instance - Derivative", "Instance",
                                                  "<p>An instance is a copy.</p>")})
    concepts = [dict(_rec("Instance", "Instance.htm", "An older text."), copy_of="Instancing.htm")]
    wiki_pages.refresh(concepts, docs)
    assert concepts[0]["full_content"] == "An instance is a copy."
    assert "copy_of" not in concepts[0]


def test_a_second_pass_changes_nothing_in_the_other_records(wiki, concepts, true_copies):
    for docs, recs in ((wiki, concepts), true_copies):
        wiki_pages.refresh(recs, docs)
        once = copy.deepcopy(recs)
        wiki_pages.refresh(recs, docs)
        assert recs == once


# ---------------------------------------------------------------------------
# fault 2: a search entry for every page with real text
# ---------------------------------------------------------------------------
STUBS = {"Instance": "A copy of geometry drawn many times.",
         "camSchnappr COMP": "Projector calibration tool.",
         ".tog": "A geometry file."}


def _page_rows(concepts):
    return ingest_concepts.page_rows(concepts, STUBS, {}, words)


def test_every_page_with_text_and_no_stub_gets_an_entry(wiki, concepts):
    wiki_pages.refresh(concepts, wiki)
    rows, stats = _page_rows(concepts)
    by_id = {r["id"]: r for r in rows}
    assert sorted(by_id) == ["concept:chop", "concept:keyboard_ui", "concept:palette_bitwignote",
                             "concept:palette_movieplayer", "concept:top"]
    row = by_id["concept:palette_bitwignote"]
    # a page shorter than the lead is in the entry whole, list items and all
    assert row["text"] == ("CONCEPT: Palette:bitwigNote — The bitwigNote COMP reads notes. "
                           "- Channel sets the channel. - Note sets the note. "
                           "op('bitwigNote1').par.Channel = 2 # indented Par | Meaning Note | pitch")
    assert row["meta"]["term"] == "Palette:bitwigNote"
    assert row["meta"]["type"] == "concept" and row["meta"]["__source_store"] == C.STORE_CONCEPT
    assert row["meta"]["entry_source"] == "wiki_page"
    assert stats["added"] == 5


def test_the_build_says_what_it_skipped_and_why(wiki, concepts):
    concepts.append(_rec("Resources", "Resources.htm", ""))
    concepts.append(_rec("Talk:Extensions", "Talk-Extensions.htm", "A discussion of the page."))
    wiki_pages.refresh(concepts, wiki)
    _, stats = _page_rows(concepts)
    assert stats == {"pages": 12, "with_stub": 2, "added": 5, "redirect": 1, "empty": 1,
                     "category_listing": 1, "system_page": 1, "same_name": 1}
    line = ingest_concepts.page_summary_line(stats)
    for part in ("12 page records", "2 already have an entry", "5 new entries",
                 "1 redirect", "1 empty", "1 category listing", "1 wiki system page",
                 "1 second copy"):
        assert part in line, line


def test_a_redirect_written_as_wiki_text_is_a_redirect_too():
    """`#REDIRECT [[X]]` left unresolved renders as a one-item numbered list."""
    for text in ("Redirect to:", "Redirect to:\n\n- New Name",
                 "1. REDIRECT Experimental:Palette:cornerPinPOP Ext"):
        assert ingest_concepts.page_skip_reason(_rec("X", "X.htm", text)) == "redirect", text
    assert ingest_concepts.page_skip_reason(
        _rec("X", "X.htm", "Redirecting a signal is done with a Switch.")) is None


def test_an_entry_is_a_short_lead_cut_at_a_sentence(concepts):
    long = ("First sentence of the page. " + "Second sentence is here. " * 20).strip()
    rows, _ = ingest_concepts.page_rows([_rec("Long Page", "Long_Page.htm", long)], {}, {}, words)
    lead = rows[0]["text"][len("CONCEPT: Long Page — "):]           # no stub file: no pointer
    assert lead.startswith("First sentence of the page. Second sentence is here.")
    assert lead.endswith("here.") and len(lead) <= ingest_concepts.LEAD_CHARS


def test_a_lead_with_no_sentence_end_is_cut_at_a_word(concepts):
    rows, _ = ingest_concepts.page_rows(
        [_rec("Wordy", "Wordy.htm", " ".join(["word"] * 200))], {}, {}, words)
    lead = rows[0]["text"][len("CONCEPT: Wordy — "):]
    assert lead.endswith("word…") and len(lead) <= ingest_concepts.LEAD_CHARS + 1


def test_entry_fits_the_embedding_model(monkeypatch):
    monkeypatch.setattr(chunking, "EMBED_TEXT_TOKENS", 12)
    rows, _ = ingest_concepts.page_rows(
        [_rec("Page", "Page.htm", "one two three four five six seven eight nine ten eleven.")],
        {}, {}, words)
    assert words(rows[0]["text"]) <= 12


def test_related_operators_are_named_like_on_a_stub_entry():
    rows, _ = ingest_concepts.page_rows(
        [_rec("Instancing", "Instancing.htm", "Drawing many copies.")], {},
        {C._norm("Instancing"): ["Geometry COMP", "Copy SOP"]}, words)
    assert rows[0]["text"] == ("CONCEPT: Instancing — Drawing many copies. Related operators: "
                               "Geometry COMP, Copy SOP.")


def test_build_adds_page_entries_after_the_stub_entries(tmp_path, monkeypatch, wiki, concepts):
    haiku = tmp_path / "haiku_output"
    haiku.mkdir()
    (haiku / "concept_semantic_descriptions.yaml").write_text(
        "Instance: A copy of geometry drawn many times.\n"
        "camSchnappr COMP: Projector calibration tool.\n", encoding="utf-8")
    monkeypatch.setattr(C, "HAIKU", haiku)
    _no_written_stubs(tmp_path, monkeypatch)
    # the checked notes of ticket 05 need their terms in the stub file: not this test's subject
    monkeypatch.setattr(ingest_concepts, "CONCEPT_NOTES", {}, raising=False)
    wiki_pages.refresh(concepts, wiki)
    idn = types.SimpleNamespace(operators=[], concepts=concepts)
    rows = ingest_concepts.build(idn, count=words)
    ids = [r["id"] for r in rows]
    assert ids[:2] == ["concept:instance", "concept:camschnappr_comp"]
    assert rows[0]["text"] == ("CONCEPT: Instance — A copy of geometry drawn many times."
                               + _read("Instance"))
    assert "entry_source" not in rows[0]["meta"]              # stub entries are unchanged
    assert set(ids[2:]) == {"concept:chop", "concept:keyboard_ui", "concept:palette_bitwignote",
                            "concept:palette_movieplayer", "concept:top"}
    assert len(ids) == len(set(ids))


# ---------------------------------------------------------------------------
# the ONE function a page's stub text comes from (page in, stub out)
# ---------------------------------------------------------------------------
def _read(page: str) -> str:
    """The end of the entry of a page: the call that reads it (ticket 56)."""
    return f" [read: get_operator_info(operator_name='guide:{page}')]"


def _no_written_stubs(tmp_path, monkeypatch):
    """A KB/guide_stubs.json with no stub for any page here: the written stubs are
    tests/unit/test_kb_build_guide_stubs.py's. It holds one, for a page none of these
    records is: a stub file with no stub stops the build (ticket 125)."""
    stubs = tmp_path / "guide_stubs.json"
    stubs.write_text(json.dumps({"pages": {"Elsewhere.htm": {
        "page": "Elsewhere", "use": "useful", "when": "w",
        "stub": "A page no record of these tests has."}}}), encoding="utf-8")
    monkeypatch.setattr(ingest_concepts, "GUIDE_STUBS", stubs)


STUBS_YAML = ("Instance: A copy of geometry drawn many times.\n"
              "camSchnappr COMP: Projector calibration tool.\n"
              ".tog: A geometry file.\n")


def _built(tmp_path, monkeypatch, concepts, stubs_yaml=STUBS_YAML):
    haiku = tmp_path / "haiku_output"
    haiku.mkdir()
    (haiku / "concept_semantic_descriptions.yaml").write_text(stubs_yaml, encoding="utf-8")
    monkeypatch.setattr(C, "HAIKU", haiku)
    _no_written_stubs(tmp_path, monkeypatch)
    monkeypatch.setattr(ingest_concepts, "CONCEPT_NOTES", {}, raising=False)
    idn = types.SimpleNamespace(operators=[], concepts=concepts)
    return {r["id"]: r for r in ingest_concepts.build(idn, count=words)}


def test_the_stub_of_a_page_is_the_one_it_has_or_else_its_own_first_sentences():
    page = _rec("Instance", "Instance.htm", "An instance is a copy.\n\n- It is cheap to draw.")
    assert ingest_concepts.page_stub(page, "A copy of geometry drawn many times.") == (
        "A copy of geometry drawn many times.", ingest_concepts.STUB_WRITTEN)
    mechanical = ("An instance is a copy. - It is cheap to draw.", ingest_concepts.STUB_FROM_PAGE)
    assert ingest_concepts.page_stub(page) == mechanical
    assert ingest_concepts.page_stub(page, "") == mechanical        # an empty stub is no stub
    assert ingest_concepts.STUB_FROM_PAGE == "wiki_page"            # the value entries already carry


def test_every_page_entry_takes_its_stub_from_that_one_function(tmp_path, monkeypatch, wiki, concepts):
    """The seam for a later source of stubs keyed by the record's `file`
    (ticket 56): one change inside page_stub reaches the entry of a page that
    has a stub and the entry of a page that has none. A term that is no page
    keeps its own text."""
    asked = []

    def plugged(rec, existing=None, guide=None):
        asked.append((rec["file"], existing))
        return f"Stub for {rec['file']}.", "plugged"

    monkeypatch.setattr(ingest_concepts, "page_stub", plugged)
    wiki_pages.refresh(concepts, wiki)
    by_id = _built(tmp_path, monkeypatch, concepts)

    # a page with a stub: same id, same spelling of its name, the text from the one function
    assert by_id["concept:instance"]["text"] == (
        f"CONCEPT: Instance — Stub for Instance.htm.{_read('Instance')}")
    assert by_id["concept:camschnappr_comp"]["text"] == (
        f"CONCEPT: camSchnappr COMP — Stub for Palette-camSchnappr.htm.{_read('camSchnappr COMP')}")
    # a page with none
    assert by_id["concept:chop"]["text"] == f"CONCEPT: CHOP — Stub for CHOP.htm.{_read('CHOP')}"
    assert by_id["concept:chop"]["meta"]["entry_source"] == "plugged"
    # a term that is no page is not a page's stub
    assert by_id["concept:tog"]["text"] == "CONCEPT: .tog — A geometry file."    # and no pointer

    assert ("Instance.htm", "A copy of geometry drawn many times.") in asked
    assert ("CHOP.htm", None) in asked
    files = [f for f, _ in asked]
    assert sorted(files) == ["CHOP.htm", "Instance.htm", "Keyboard_UI.htm", "Palette-bitwigNote.htm",
                             "Palette-camSchnappr.htm", "Palette-moviePlayer.htm", "TOP.htm"]


def test_a_stub_two_records_share_goes_to_the_one_with_text(tmp_path, monkeypatch):
    asked = []

    def plugged(rec, existing=None, guide=None):
        asked.append((rec["file"], existing))
        return existing or "none", "plugged"

    monkeypatch.setattr(ingest_concepts, "page_stub", plugged)
    concepts = [_rec("Instance", "index_7.htm", "Redirect to:"),
                _rec("Instance", "Instance.htm", "An instance is a copy.")]
    _built(tmp_path, monkeypatch, concepts, "Instance: A copy of geometry drawn many times.\n")
    assert asked == [("Instance.htm", "A copy of geometry drawn many times.")]


def test_only_the_lead_made_from_the_page_is_shortened_to_fit(monkeypatch):
    """A lead is the start of a page whose whole text is in the record, so it
    may be shortened. A stub from anywhere else is a written text: never cut here."""
    monkeypatch.setattr(chunking, "EMBED_TEXT_TOKENS", 12)
    written = "one two three four five six seven eight nine ten eleven twelve."
    monkeypatch.setattr(ingest_concepts, "page_stub", lambda rec, existing=None, guide=None: (written, "plugged"))
    rows, _ = ingest_concepts.page_rows([_rec("Page", "Page.htm", "Some text of the page.")],
                                        {}, {}, words)
    assert written in rows[0]["text"]


def test_reading_the_pages_again_leaves_every_file_value_as_it_was(wiki, concepts):
    """`file` is what other data is filed under (ticket 56's stubs): no rename
    and no copy may touch it, and no two records share one."""
    before = [c["file"] for c in concepts]
    assert len(set(before)) == len(before)
    wiki_pages.refresh(concepts, wiki)
    assert [c["file"] for c in concepts] == before
