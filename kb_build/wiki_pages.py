"""
Concept pages: their own names and their whole text, read again from the wiki
HTML of the build corpus (ticket 73, faults 3 and 4).

The page records in the registry (`operators.json` -> `concepts`) were written
on 2025-12-05 by a parser that is not in this repository. Two things it got
wrong are repaired here, each build, from the page's HTML file in
``Resources/Learn/OfflineHelp/https.docs.derivative.ca`` (the folder the HTML
authoring guides are already read from):

  * NAME. It named a page by its <title>. The wiki styles that title: every
    palette page reads "COMP" (131 records) and every family page
    "TouchDesigner Documentation" (14). A record that shares its name with
    another record takes the page's own first heading (`Palette:bitwigNote`,
    `CHOP`). A record whose name is its own keeps it: the search stubs are
    keyed by those names.
  * TEXT. It kept paragraphs and dropped list items, code blocks and table
    cells (56 % of the article text survived). `sections` and `full_content`
    are rewritten from wiki_html.parse, which keeps them as plain text.

A record is only rewritten from a file that is its page: the file's title or
first heading must give the record's name. The numbered files (`index_46.htm`)
of this corpus are OTHER pages than the records of the same file name, so
those records keep the text they have. So does a record with no file.

COPIES (ticket 89). A record that was not read again follows a page that was,
taking its text, only when it IS that page. The same old text is not enough:
the 2025 parse gave different pages the same text (four category pages share
one listing line). The old text must be the same AND one of these must hold:

  * the record carries the page's own first heading as its name (a redirect:
    `Vertical_Sync_and_Horizontal_Tearing.htm` is named `Perfect Playback`);
  * its name is that heading under `Experimental:`, where the wiki keeps the
    experimental build's copy of an article;
  * its file is a numbered one (`index_59.htm`), which names no page, it has
    the same styled title as the page (`COMP`), and every page that holds
    this old text is that one page.

A record whose file name is a page's (`Palette-moviePlayer_Ext.htm`) and whose
name is not the other page's heading is a page of its own: it keeps its text.
A copy says which file it follows (`copy_of`), the build prints each one, and
a later pass over the result follows the same file again.

Nothing is downloaded. With no wiki folder (CI, another machine) every record
is left as it is and counted.
"""
from __future__ import annotations

import html
import re
from collections import Counter
from pathlib import Path
from typing import Optional

import wiki_html

PARSER = "kb_build/wiki_html.py"
_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S | re.I)
# `index.htm`, `index_59.htm`: the mirror's own names for a page. No page name is in them.
_NUMBERED_FILE = re.compile(r"index(_\d+)?\.html?", re.I)
_EXPERIMENTAL = "Experimental:"
_MIN_SAME_TEXT = 20        # an old text no longer than this ("Redirect to:") says nothing

# why a record follows a page (printed by the build)
BY_NAME = "it carries the page's own name"
BY_EXPERIMENTAL = "the Experimental: copy of the page"
BY_TEXT = "a numbered file with the text of this page alone"
BY_EARLIER_PASS = "found by an earlier pass"


def _legacy_name(raw: str) -> str:
    """The name the 2025 parser gave a page: its <title> up to the first ' - '."""
    m = _TITLE_RE.search(raw or "")
    if not m:
        return ""
    return wiki_html.squash(html.unescape(m.group(1))).split(" - ")[0].strip()


def page_sections(raw: str) -> tuple[list[dict], bool]:
    """([{title, content}], the page is a redirect) from a page's HTML. Text
    before the first heading is "Introduction", or "Main Content" on a page
    with no headings (the name the old records use)."""
    art = wiki_html.parse(raw)
    intro, secs = wiki_html.sections(art.blocks, levels=(1, 2, 3))
    out: list[dict] = []
    if intro:
        out.append({"title": "Introduction" if secs else "Main Content",
                    "content": wiki_html.render(intro)})
    out.extend({"title": h, "content": wiki_html.render(b)} for h, b in secs if b)
    return out, art.redirect


def refresh(concepts: list, wiki_dir: Path) -> dict:
    """Rewrite each page record's name (when shared) and text from its wiki
    HTML, in place. Returns the counts and ``inputs``, the files that were used.

      reparsed    records rewritten from their own page file
      renamed     records that shared a name and now carry their own
      copied      records with no usable file that are a page that was read
                  again, and follow it (see COPIES in the module's text)
      no_source   records with no page file (left as they are)
      other_page  records whose file is another page (left as they are)
      copies      one {file, name, follows, why} for each copied record
    """
    wiki_dir = Path(wiki_dir)
    stats = {"records": len(concepts), "reparsed": 0, "renamed": 0, "copied": 0,
             "no_source": 0, "other_page": 0, "inputs": [], "copies": []}
    shared = {n for n, k in Counter(c.get("name") for c in concepts).items() if k > 1}
    old_name = {id(c): c.get("name") for c in concepts}
    old_text = {id(c): wiki_html.squash(c.get("full_content") or "") for c in concepts}
    read: dict[str, dict] = {}                  # file -> the record read again from it
    own_name: dict[int, str] = {}               # that record -> its page's own name
    by_old_text: dict[str, list[dict]] = {}
    left: list[tuple[dict, str]] = []

    for c in concepts:
        path = wiki_dir / str(c.get("file") or "")
        if not c.get("file") or not path.is_file():
            left.append((c, "no_source"))
            continue
        raw = path.read_text(encoding="utf-8", errors="replace")
        heading = wiki_html.first_heading(raw)
        if c.get("name") not in (heading, wiki_html.title_name(raw), _legacy_name(raw)):
            left.append((c, "other_page"))
            continue
        secs, redirect = page_sections(raw)
        c["sections"] = secs
        c["full_content"] = "\n\n".join(s["content"] for s in secs)
        c["text_source"] = PARSER
        c.pop("copy_of", None)                  # read from its own page: it follows no other
        if redirect:
            c["redirect"] = True
        if c.get("name") in shared and heading and heading != c["name"]:
            c["name"] = heading
            stats["renamed"] += 1
        stats["reparsed"] += 1
        stats["inputs"].append(path)
        read[c["file"]] = c
        own_name[id(c)] = heading or wiki_html.title_name(raw)
        if len(old_text[id(c)]) > _MIN_SAME_TEXT:
            by_old_text.setdefault(old_text[id(c)], []).append(c)

    def page_of(c: dict) -> tuple[Optional[dict], str]:
        """(the record of the page that ``c`` is, why), or (None, "")."""
        earlier = read.get(c.get("copy_of") or "")
        if earlier is not None:
            return earlier, BY_EARLIER_PASS
        same_text = by_old_text.get(old_text[id(c)], [])
        name = old_name[id(c)]
        if not name:
            return None, ""
        for page in same_text:
            if name == own_name[id(page)]:
                return page, BY_NAME
            if name == _EXPERIMENTAL + own_name[id(page)]:
                return page, BY_EXPERIMENTAL
        if (_NUMBERED_FILE.fullmatch(str(c.get("file") or ""))
                and len({own_name[id(page)] for page in same_text}) == 1):
            for page in same_text:
                if name == old_name[id(page)]:      # the same styled title
                    return page, BY_TEXT
        return None, ""

    for c, why in left:
        twin, proof = page_of(c)
        if twin is None:
            stats[why] += 1
            continue
        c["sections"] = [dict(s) for s in twin["sections"]]
        c["full_content"] = twin["full_content"]
        c["text_source"] = PARSER
        c["copy_of"] = twin["file"]
        if c.get("name") in shared and c["name"] != twin["name"]:
            c["name"] = twin["name"]
            stats["renamed"] += 1
        stats["copied"] += 1
        stats["copies"].append({"file": c.get("file"), "name": c["name"],
                                "follows": twin["file"], "why": proof})
    return stats


def summary(stats: dict) -> dict:
    """The counts without the two lists (for the registry's metadata; a copied
    record says itself which file it follows, in ``copy_of``)."""
    return {"parser": PARSER,
            **{k: v for k, v in stats.items() if k not in ("inputs", "copies")}}


def _n(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def summary_line(stats: dict) -> str:
    """What the build prints: the counts, then one line for each copied record
    with the file it follows and why."""
    lines = [f"  concept pages: {stats['records']} records, {stats['reparsed']} read again from "
             f"their wiki page (lists, code and tables kept), {stats['renamed']} renamed to "
             f"their own page name, {_n(stats['copied'], 'copy', 'copies')} of another page; "
             f"left as they were: {stats['no_source']} with no page file, "
             f"{stats['other_page']} whose file is another page"]
    lines += [f"    {cp['file']} ({cp['name']}) follows {cp['follows']}: {cp['why']}"
              for cp in stats.get("copies", ())]
    return "\n".join(lines)
