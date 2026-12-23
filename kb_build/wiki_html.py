"""
MediaWiki article HTML -> plain-text blocks (stdlib only; bs4 is not available).

One parse for every wiki page the build reads: the seven HTML authoring guides
(ingest_guides) and the concept pages (wiki_pages). A page comes back as a flat
list of blocks in reading order:

  h     a heading, with its level (1-6)
  p     a paragraph (also a definition-list term or text)
  li    a list item, with its nesting depth and marker ("- " or "3. ")
  row   a table row, cells joined with " | "
  code  a code block, line breaks and indentation kept

Not text of the article, and skipped: the table of contents, the "[edit]"
links, citation marks, scripts and styles, and the glossary tooltips the wiki
appends to a page (their definitions used to be copied into the page text).
So are three things the wiki's templates put at the end of a page: the box that
links every page of the page's category (the same 3,000 characters on each of
133 palette pages), the "TouchDesigner Build:" picker with its paragraph, and
an error message of the wiki itself.

Ticket 73: the earlier parsers kept paragraphs only. List items, code blocks
and table cells were dropped, and the guide parser lost every line after a
fourth-level heading.
"""
from __future__ import annotations

import html as _html
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
         "param", "source", "track", "wbr"}
# Elements whose whole content is not article text.
_SKIP_TAGS = {"script", "style"}
# "error" is how MediaWiki marks a message of its own (a template that failed).
_SKIP_CLASSES = {"mw-editsection", "mw-lingo-tooltip", "mw-lingo-definition", "toc", "reference",
                 "error"}
_NAV_CELL = "navBox"         # the heading cell of the box that links a category's pages
# Block-level containers: their start and end close the paragraph being read.
_BLOCK_TAGS = {"p", "div", "blockquote", "center", "section", "figure", "figcaption",
               "dl", "dt", "dd", "hr", "caption"}
_HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}

_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S | re.I)
_H1_RE = re.compile(r'<h1[^>]*id="firstHeading"[^>]*>(.*?)</h1>', re.S | re.I)
_TITLE_SUFFIXES = (" - TouchDesigner Documentation", " - Derivative")


def squash(s: str) -> str:
    return " ".join((s or "").split())


@dataclass
class Block:
    kind: str                 # h | p | li | row | code
    text: str
    level: int = 0            # h: heading level; li: nesting depth (0 = top)
    marker: str = ""          # li: "- " or "3. "


@dataclass
class Article:
    blocks: list = field(default_factory=list)
    has_toc: bool = False
    redirect: bool = False


def title_name(raw: str) -> str:
    """The page's <title> without the site suffix. The wiki styles some titles
    (every palette page reads "COMP", every family page "TouchDesigner
    Documentation"), so this is NOT the page's own name: first_heading is."""
    m = _TITLE_RE.search(raw or "")
    if not m:
        return ""
    t = squash(_html.unescape(m.group(1)))
    for suf in _TITLE_SUFFIXES:
        if t.endswith(suf):
            return t[: -len(suf)].strip()
    return t


def first_heading(raw: str) -> str:
    """The page's own name: the text of its first heading (`Palette:bitwigNote`)."""
    m = _H1_RE.search(raw or "")
    return squash(_html.unescape(re.sub(r"<[^>]+>", "", m.group(1)))) if m else ""


def article_html(raw: str) -> str:
    """Bound the page to the MediaWiki content region (drop nav/footer chrome)."""
    i = raw.find("mw-parser-output")
    if i == -1:
        i = raw.find('id="mw-content-text"')
    if i != -1:                          # start AFTER the opening tag's '>' (not mid-tag)
        gt = raw.find(">", i)
        i = gt + 1 if gt != -1 else i
    body = raw[i:] if i != -1 else raw
    for marker in ('<div class="printfooter"', 'id="catlinks"', "<!-- \nNewPP",
                   "<!-- NewPP", 'class="mw-data-after-content"', 'id="footer"'):
        j = body.find(marker)
        if j != -1:
            body = body[:j]
    return body


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self.has_toc = False
        self.redirect = False
        # [tag, depth, the end of it also ends a table] while inside skipped content
        self._skip: list | None = None
        self._buf: list[str] = []           # text of the paragraph / list item being read
        self._li: tuple[int, str] | None = None   # (depth, marker) when _buf is a list item
        self._lists: list[list] = []        # open lists: [tag, items so far]
        self._head: int | None = None       # heading level being read
        self._headbuf: list[str] = []
        self._pre = 0
        self._prebuf: list[str] = []
        self._table = 0                     # table nesting
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    # -- helpers ---------------------------------------------------------
    def _flush(self):
        text = squash("".join(self._buf))
        self._buf = []
        if text:
            if self._li is not None:
                self.blocks.append(Block("li", text, level=self._li[0], marker=self._li[1]))
            else:
                self.blocks.append(Block("p", text))
        self._li = None

    def _skipped(self, tag: str, attrs) -> bool:
        if tag in _SKIP_TAGS:
            return True
        a = dict(attrs)
        classes = set((a.get("class") or "").split())
        if a.get("id") == "toc" or "toc" in classes:
            self.has_toc = True
            return True
        return bool(classes & _SKIP_CLASSES)

    # -- tags ------------------------------------------------------------
    def handle_starttag(self, tag, attrs):
        if self._skip is not None:
            if tag == self._skip[0]:
                self._skip[1] += 1
            return
        if tag not in _VOID and self._skipped(tag, attrs):
            self._skip = [tag, 1, False]
            return
        if tag == "select":                  # the build picker: its paragraph is its label
            if self._li is None and self._cell is None and self._head is None:
                self._buf = []
            self._skip = [tag, 1, False]
            return
        if (tag in ("th", "td") and self._table
                and _NAV_CELL in (dict(attrs).get("class") or "").split()):
            self._skip = ["table", 1, True]  # the rest of this table is the box
            return
        if "redirectMsg" in (dict(attrs).get("class") or ""):
            self.redirect = True
        if tag == "br":
            (self._prebuf if self._pre else self._cell if self._cell is not None
             else self._headbuf if self._head is not None else self._buf).append(
                "\n" if self._pre else " ")
            return
        if self._cell is not None:           # inside a table cell: everything is cell text
            if tag == "table":
                self._table += 1
            if tag in _BLOCK_TAGS or tag in ("li", "tr", "td", "th", "pre") or tag in _HEADINGS:
                self._cell.append(" ")
            return
        if tag in _HEADINGS:
            self._flush()
            self._head, self._headbuf = _HEADINGS[tag], []
        elif tag == "pre":
            self._flush()
            self._pre += 1
            self._prebuf = []
        elif tag in ("ul", "ol"):
            self._flush()
            self._lists.append([tag, 0])
        elif tag == "li":
            self._flush()
            if not self._lists:               # a stray <li>: treat as a one-item list
                self._lists.append(["ul", 0])
            cur = self._lists[-1]
            cur[1] += 1
            self._li = (len(self._lists) - 1, f"{cur[1]}. " if cur[0] == "ol" else "- ")
        elif tag == "table":
            self._flush()
            self._table += 1
        elif tag == "tr":
            if self._table == 1:
                self._row = []
        elif tag in ("td", "th"):
            if self._table == 1 and self._row is not None:
                self._cell = []
        elif tag in _BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag):
        if self._skip is not None:
            if tag == self._skip[0]:
                self._skip[1] -= 1
                if self._skip[1] == 0:
                    ends_table = self._skip[2]
                    self._skip = None
                    if ends_table:
                        self._table -= 1
                        if not self._table:
                            self._row = self._cell = None
            return
        if self._cell is not None:
            if tag == "table" and self._table > 1:
                self._table -= 1
            elif tag in ("td", "th") and self._table == 1:
                self._row.append(squash("".join(self._cell)))
                self._cell = None
            elif tag in _BLOCK_TAGS or tag == "li":
                self._cell.append(" ")
            return
        if tag in _HEADINGS and self._head is not None:
            text = squash("".join(self._headbuf))
            if text:
                self.blocks.append(Block("h", text, level=self._head))
            self._head = None
        elif tag == "pre" and self._pre:
            self._pre -= 1
            if not self._pre:
                lines = [ln.rstrip() for ln in "".join(self._prebuf).splitlines()]
                while lines and not lines[0].strip():
                    lines.pop(0)
                while lines and not lines[-1].strip():
                    lines.pop()
                if lines:
                    self.blocks.append(Block("code", "\n".join(lines)))
                self._prebuf = []
        elif tag in ("ul", "ol"):
            self._flush()
            if self._lists:
                self._lists.pop()
        elif tag == "li":
            self._flush()
        elif tag == "tr":
            if self._table == 1 and self._row is not None:
                if any(self._row):
                    self.blocks.append(Block("row", " | ".join(self._row)))
                self._row = None
        elif tag == "table":
            if self._table:
                self._table -= 1
            if not self._table:
                self._row = None
        elif tag in _BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if self._skip is not None:
            return
        if self._head is not None:
            self._headbuf.append(data)
        elif self._cell is not None:
            self._cell.append(data)
        elif self._pre:
            self._prebuf.append(data)
        elif self._table and self._row is not None:
            return                             # stray text between cells
        else:
            self._buf.append(data)


def parse(raw: str) -> Article:
    """The article of a MediaWiki page as blocks, in reading order."""
    p = _Parser()
    p.feed(article_html(raw or ""))
    p.close()
    p._flush()
    return Article(blocks=p.blocks, has_toc=p.has_toc, redirect=p.redirect)


def sections(blocks: list, levels: tuple = (1, 2, 3)) -> tuple[list, list]:
    """(intro blocks, [(heading, blocks)]). A heading of one of ``levels`` opens
    a section; a deeper heading stays inside its section as an ``h`` block."""
    intro: list[Block] = []
    out: list[tuple[str, list[Block]]] = []
    cur = intro
    for b in blocks:
        if b.kind == "h" and b.level in levels:
            cur = []
            out.append((b.text, cur))
        else:
            cur.append(b)
    return intro, out


def block_text(b: Block) -> str:
    """One block as plain text."""
    if b.kind == "li":
        return "  " * b.level + b.marker + b.text
    return b.text


def render(blocks: list) -> str:
    """Blocks as plain text: a blank line between blocks, list items and table
    rows on consecutive lines."""
    out: list[str] = []
    prev = None
    for b in blocks:
        if prev is not None:
            out.append("\n" if (b.kind == prev.kind and b.kind in ("li", "row")) else "\n\n")
        out.append(block_text(b))
        prev = b
    return "".join(out)
