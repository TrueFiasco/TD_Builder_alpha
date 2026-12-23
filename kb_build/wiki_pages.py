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
those records keep the text they have. So does a record with no file, unless
its old text is the same as a page that was read again: then it is that page's
second copy and follows it.

Nothing is downloaded. With no wiki folder (CI, another machine) every record
is left as it is and counted.
"""
from __future__ import annotations

import html
import re
from collections import Counter
from pathlib import Path

import wiki_html

PARSER = "kb_build/wiki_html.py"
_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S | re.I)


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
      copied      records with no usable file that follow the page they copy
      no_source   records with no page file (left as they are)
      other_page  records whose file is another page (left as they are)
    """
    wiki_dir = Path(wiki_dir)
    stats = {"records": len(concepts), "reparsed": 0, "renamed": 0, "copied": 0,
             "no_source": 0, "other_page": 0, "inputs": []}
    shared = {n for n, k in Counter(c.get("name") for c in concepts).items() if k > 1}
    old_text = {id(c): wiki_html.squash(c.get("full_content") or "") for c in concepts}
    by_old_text: dict[str, dict] = {}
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
        if redirect:
            c["redirect"] = True
        if c.get("name") in shared and heading and heading != c["name"]:
            c["name"] = heading
            stats["renamed"] += 1
        stats["reparsed"] += 1
        stats["inputs"].append(path)
        if len(old_text[id(c)]) > 20:
            by_old_text.setdefault(old_text[id(c)], c)

    for c, why in left:
        twin = by_old_text.get(old_text[id(c)])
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
    return stats


def summary(stats: dict) -> dict:
    """The counts without the file list (for the registry's metadata)."""
    return {"parser": PARSER, **{k: v for k, v in stats.items() if k != "inputs"}}


def _n(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def summary_line(stats: dict) -> str:
    return (f"  concept pages: {stats['records']} records, {stats['reparsed']} read again from "
            f"their wiki page (lists, code and tables kept), {stats['renamed']} renamed to "
            f"their own page name, {_n(stats['copied'], 'copy', 'copies')} of another page; "
            f"left as they were: {stats['no_source']} with no page file, "
            f"{stats['other_page']} whose file is another page")
