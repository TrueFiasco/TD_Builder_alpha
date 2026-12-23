"""The wiki page parse keeps what a page says (ticket 73, fault 4).

HERMETIC: small made-up HTML only. No KB, no corpus, no ML deps.

WHY. The page text in `operators.json` -> `concepts` was written by a parser
that is not in this repository. It kept paragraphs and dropped list items, code
blocks and table cells (56 % of the article text survived). The seven HTML
authoring guides went through a second parser that lost every line after a
fourth-level heading, indexed the table of contents as a section and appended
the glossary tooltips to the last section.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import wiki_html as W  # noqa: E402

PAGE = """<html><head><title>COMP - TouchDesigner Documentation</title></head><body>
<h1 id="firstHeading" class="firstHeading"><span class="mw-page-title-main">Palette:thing</span></h1>
<div id="mw-content-text"><div class="mw-parser-output">
<p>The <b>thing</b> custom <span class="mw-lingo-term">Component</span> lists data.
It builds on <a href="./List_COMP.htm">List COMP</a>.</p>
<div id="toc" class="toc"><h2>Contents</h2><ul><li><a href="#Setup">1 Setup</a></li></ul></div>
<h2><span class="mw-headline" id="Setup">Setup</span><span class="mw-editsection"><span
 class="mw-editsection-bracket">[</span><a href="x">edit</a><span class="mw-editsection-bracket">]</span></span></h2>
<p>Do these in order:</p>
<ul><li>Drop it in.</li>
<li>Set <code>Rows</code> to 4.
<ul><li>Nested detail.</li></ul></li></ul>
<ol><li>First step.</li><li>Second step.</li></ol>
<h4><span class="mw-headline">Deep heading</span><span class="mw-editsection">[<a href="x">edit</a>]</span></h4>
<p>Text under the deep heading.</p>
<h3><span class="mw-headline" id="Code">Code</span></h3>
<div class="mw-highlight"><pre><span></span><span class="c1"># set column 3 red:</span>
<span class="n">args</span> <span class="o">=</span> <span class="n">lister</span><span class="o">.</span>SetColOverlay(3)
    indented()
</pre></div>
<table class="wikitable"><tbody><tr><th>textTOP parameter</th>
<th>listCOMP attrib
</th></tr><tr><td>font</td>
<td>fontFace
</td></tr><tr><td>bold</td><td>fontBold</td></tr></tbody></table>
<dl><dt>Term</dt><dd>Its meaning.</dd></dl>
<p>x<sup class="reference">[1]</sup> ends here.</p>
<div class="mw-lingo-tooltip" id="abc"><div class="mw-lingo-definition navigation-not-searchable">
<div class="mw-lingo-definition-text"><p>A glossary definition that is not part of the article.</p></div></div></div>
<!--
NewPP limit report
-->
</div></div>
<div class="printfooter">Retrieved from somewhere</div>
<div id="catlinks">Categories: Palette</div>
</body></html>"""


def _texts(blocks):
    return [W.block_text(b) for b in blocks]


def test_title_and_first_heading_are_read_apart():
    assert W.title_name(PAGE) == "COMP"
    assert W.first_heading(PAGE) == "Palette:thing"
    assert W.title_name("<title>TouchDesigner Documentation</title>") == "TouchDesigner Documentation"
    assert W.title_name("<title>Palette:lister - Derivative</title>") == "Palette:lister"


def test_sections_split_on_the_first_three_heading_levels():
    art = W.parse(PAGE)
    intro, secs = W.sections(art.blocks)
    assert _texts(intro) == [
        "The thing custom Component lists data. It builds on List COMP."]
    assert [h for h, _ in secs] == ["Setup", "Code"]


def test_list_items_survive_one_per_line_with_nesting():
    _, secs = W.sections(W.parse(PAGE).blocks)
    setup = _texts(secs[0][1])
    assert setup[:6] == ["Do these in order:", "- Drop it in.", "- Set Rows to 4.",
                         "  - Nested detail.", "1. First step.", "2. Second step."]


def test_text_after_a_deep_heading_is_kept():
    _, secs = W.sections(W.parse(PAGE).blocks)
    setup = secs[0][1]
    assert ("h", "Deep heading") in [(b.kind, b.text) for b in setup]
    assert "Text under the deep heading." in _texts(setup)


def test_code_block_keeps_its_lines_and_indent():
    _, secs = W.sections(W.parse(PAGE).blocks)
    code = [b for b in secs[1][1] if b.kind == "code"]
    assert len(code) == 1
    assert code[0].text == ("# set column 3 red:\n"
                            "args = lister.SetColOverlay(3)\n"
                            "    indented()")


def test_table_rows_survive_cell_by_cell():
    _, secs = W.sections(W.parse(PAGE).blocks)
    rows = [b.text for b in secs[1][1] if b.kind == "row"]
    assert rows == ["textTOP parameter | listCOMP attrib", "font | fontFace", "bold | fontBold"]


def test_definition_list_survives():
    _, secs = W.sections(W.parse(PAGE).blocks)
    texts = _texts(secs[1][1])
    assert "Term" in texts and "Its meaning." in texts


def test_contents_box_edit_links_tooltips_and_footer_are_not_text():
    art = W.parse(PAGE)
    assert art.has_toc is True
    everything = W.render(art.blocks)
    for junk in ("Contents", "edit", "[", "glossary definition", "Retrieved from",
                 "Categories", "NewPP"):
        assert junk not in everything, junk
    assert "x ends here." in everything          # the citation mark is dropped, the text kept


def test_render_puts_list_items_and_rows_on_their_own_lines():
    _, secs = W.sections(W.parse(PAGE).blocks)
    text = W.render(secs[0][1])
    assert "Do these in order:\n\n- Drop it in.\n- Set Rows to 4.\n  - Nested detail." in text
    assert "font | fontFace\nbold | fontBold" in W.render(secs[1][1])


def test_redirect_page_is_recognised():
    raw = ('<title>Old - Derivative</title><div class="mw-parser-output"><div class="redirectMsg">'
           '<p>Redirect to:</p><ul class="redirectText"><li><a href="./New.htm">New</a></li></ul>'
           '</div></div>')
    assert W.parse(raw).redirect is True
    assert W.parse(PAGE).redirect is False


def test_a_cell_keeps_the_list_inside_it():
    raw = ('<div class="mw-parser-output"><table><tr><td>mode</td><td><ul><li>one</li>'
           '<li>two</li></ul></td></tr></table></div>')
    rows = [b.text for b in W.parse(raw).blocks if b.kind == "row"]
    assert rows == ["mode | one two"]


# The end of a palette page as the wiki writes it: the build picker, then the
# box that links every page of the category. Neither is text of the article.
NAV_PAGE = """<div class="mw-parser-output">
<h2><span class="mw-headline" id="Operator_Outputs">Operator Outputs</span></h2>
<ul><li>Output 0 - A CHOP with one channel per note.</li></ul><p><br>
TouchDesigner Build: <select onchange="location=this.value;"><option value="a">Latest\\n<option
 value="b">2023.11280<option value="c">2022.24140</select><span class="error">Error while
 fetching data from URL http://example.invalid/api.php : no answer.</span></p>
<table><tbody><tr><th class="navBox"><span class="mw-lingo-term">Palette</span>
</th></tr><tr><td><span class="catList navigation-not-searchable"><a href="x">Palette </a></span>&bull;
<span class="catList navigation-not-searchable"><a href="y">Palette:arcBallCamera </a></span>&bull;
<span class="catList navigation-not-searchable"><a href="z">Palette:bloom </a></span></td></tr></tbody></table>
<p>A last line of the article.</p>
<table><tbody><tr><th>Par</th><th>Meaning</th></tr><tr><td>Note</td><td>pitch</td></tr></tbody></table>
</div>"""


def test_the_box_that_links_every_page_of_a_category_is_not_text():
    """133 palette pages ended in the same 3,000 characters of page names."""
    text = W.render(W.parse(NAV_PAGE).blocks)
    assert "arcBallCamera" not in text and "\u2022" not in text
    assert "Palette" not in text
    # the page's own text around the box, and a real table after it, are kept
    assert text == ("Operator Outputs\n\n- Output 0 - A CHOP with one channel per note.\n\n"
                    "A last line of the article.\n\nPar | Meaning\nNote | pitch")


def test_the_build_picker_and_a_wiki_error_message_are_not_text():
    text = W.render(W.parse(NAV_PAGE).blocks)
    for junk in ("TouchDesigner Build", "Latest", "2023.11280", "Error while", "example.invalid"):
        assert junk not in text, junk


def test_a_wiki_error_message_alone_is_not_text():
    page = ('<div class="mw-parser-output"><p>Real text. <span class="error">Error while fetching '
            'data from URL http://example.invalid/x</span> More text.</p></div>')
    assert W.render(W.parse(page).blocks) == "Real text. More text."
