"""
§6.5 Concepts / Glossary — concept chunks (vocabulary grounding).

One chunk per term from concept_semantic_descriptions.yaml (clean Haiku
definitions), with ≤5 canonical related operators derived by inverting
operators.json `.concepts` (so related ops are guaranteed canonical names, not
the ~40% non-canonical fragments the old related_operators field carried).

Concept chunks carry meta.term (not name/python_class), so bears_identity is
False and they pass the name-integrity gate untouched.

That file was written once, by a model, from an older page list, so it has no
term for many wiki pages of the registry (159 page names when ticket 73 was
written). Every page record with real text and no term gets an entry made from
the page itself (page_rows): its name and the first sentences of its text. No
model is called. Redirects, empty pages, bare category listings, wiki talk and
system pages and second copies of a page get none, and the build prints how
many of each it skipped.

The stub text of EVERY page's entry, the ones that file holds and the ones made
from the page, comes out of one function: page_stub (page record in, stub out).
A new source of stubs goes there and nowhere else. Its first source is the stub
ticket 56 wrote for the page in own words (the tracked KB/guide_stubs.json,
looked up by the record's `file` with the server's own rule: only a stub written
for the page's title). An entry of a page ends in the call that reads the page
(`get_operator_info(operator_name='guide:<page>')`), named as the server names it.

Which page an entry reads, and whether that page has text, is one rule shared with
the server (GuidePages.entry_page and has_text in guide_pages.py; review finding 36):
an entry the build leaves without a call is one the server does not rewrite at answer
time. A term the term file writes without "Palette:" (rgbContrast) reads the palette
page the server finds for it; a page of fewer than MIN_TEXT characters gets no call.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Callable, Iterable, Optional

import yaml

import chunking
import common as C


# Checked facts added to a concept's chunk (ticket 05; "C4 n" is the row of the check).
# Kept here because the definitions come from an untracked corpus file. A term that
# file does not hold stops the build: the note would reach nobody. An entry (stub, note and
# call) must fit what the embedding model reads (chunking.EMBED_TEXT_TOKENS); a fact there is
# no room for goes into a recipe. tests/retrieval_user/test_concept_notes_fit.py checks it.
CONCEPT_NOTES: dict[str, str] = {
    "Cook":  # C4 19, 36
        "NOTE: a CHOP that nothing pulls does not cook, and a viewer flag on an operator "
        "nobody is looking at does not make it cook.",
    "Optimized Python Expressions":  # C4 35
        "NOTE: simple references and maths are cheaper than conditionals or function calls "
        "(about 2x in an Expression CHOP). An expression is re-run when what it reads "
        "changes, so every frame only if it reads time or something that changes every "
        "frame.",
    "Pattern Matching":  # C4 23
        "NOTE: in CHOP parameters use * (any text), ? (one character), [xyz] (tx ty tz from "
        "t[xyz]), [0-2] (0 1 2), [0-6:2] (0 2 4 6), a space or | for \"or\", and ~ to exclude "
        "(* ~chan1 is all but chan1). No spaces inside brackets. ^ does not exclude there.",
    # --- tickets 42 to 47, seen on 2025.33550 alone ---
    "Parameter":  # T42 F10
        "NOTE: a menu parameter set from Python takes one of its menuNames. Any other word, "
        "the right word in the wrong case included, raises no error and picks the first "
        "entry, so read the value back.",
    "Extensions":  # T46 F2, F6, F11
        "NOTE: a component can hold more than four extensions. One is made when it is first "
        "used, and again whenever its DAT's text or an extension parameter changes.",
    "lister COMP":  # T47 F2, F4, F5, F26, F27; Lister 1.22.4. More names: the lister_* recipes
        "NOTE: the palette's lister.tox unpacks to a Base COMP holding lister (the List COMP "
        "with the parameters), listerConfig (tables and looks) and help. Leave its callbacks "
        "parameter at ./internalCallbacks: your functions go in the DAT that Callbackdat "
        "names. Exact names: Refresh, Inputtabledat, Inputtablehasheaders, "
        "Refreshoninputchange, Autosyncinputtable, Autodefinecols (on by default), Rawdata, "
        "Header, Sizablecols, Clickableheader (Off, Set Sort and Filter Column, Set Sort "
        "Column, Set Filter Column), Selectablerows, Multiplerowselect, Dragtoreorderrows, "
        "Rowstriping, Lockconfigs, Configcomp. Looks (master, header, rowSelect, button and "
        "others) are Text COMPs, only btnImage* are TOPs; the row height is the h of master. "
        "The define table holds colours as r g b a.",
    "Palette:treeLister":  # T47 F2, F6; F32 is the recipe tree_lister_json
        "NOTE: treeLister.tox unpacks to a Base COMP holding treeListerConfig and treeLister, a "
        "Container COMP with the parameters and a lister inside. Tree page: Collapseall, "
        "Expandall, Reloadinput, Treeinputtabledat, Inputmode, Pathseparator, Numericpath, "
        "Usedefaultroots, Roots, Showroots, Clickcornertorefresh, Hscrollbar, Vscrollbar, "
        "Alphabetizetree.",
}


def _concept_to_ops(idn: C.Identity) -> dict[str, list[str]]:
    inv: dict[str, set] = {}
    for o in idn.operators:
        nm = o.get("name")
        for c in (o.get("concepts") or []):
            inv.setdefault(C._norm(c), set()).add(nm)
    return {k: sorted(v) for k, v in inv.items()}


# --- an entry for every page with real text (ticket 73) ----------------------
LEAD_CHARS = 300             # the model-written stubs run 140-309 characters
# "Redirect to:" is a resolved redirect page; "1. REDIRECT X" is `#REDIRECT [[X]]` left
# as wiki text, which renders as a one-item numbered list.
_REDIRECT = re.compile(r"^(?:Redirect to:|(?:\d+\.\s*)?REDIRECT\s)")
_CATEGORY_ONLY = re.compile(r"^The following \d+ pages are in this category, out of \d+ total\.$")
_SYSTEM_PAGES = ("Talk:", "MediaWiki:")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def page_skip_reason(rec: dict) -> Optional[str]:
    """Why a page record gets no search entry, or None when it has real text."""
    text = " ".join((rec.get("full_content") or "").split())
    if rec.get("redirect") or _REDIRECT.match(text):
        return "redirect"
    if len(text) < _guide_pages().MIN_TEXT:          # the server's rule (has_text)
        return "empty"
    if _CATEGORY_ONLY.match(text):
        return "category_listing"
    if str(rec.get("name") or "").startswith(_SYSTEM_PAGES):
        return "system_page"
    return None


def _lead(text: str, limit: int = LEAD_CHARS) -> str:
    """The first whole sentences of ``text`` within ``limit`` characters; a
    first sentence longer than that is cut at a word and ends in an ellipsis."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    out = ""
    for sent in _SENTENCE_END.split(text):
        cand = f"{out} {sent}" if out else sent
        if len(cand) > limit:
            break
        out = cand
    if out:
        return out
    return text[:limit].rsplit(" ", 1)[0] + "…"


STUB_GUIDE = "guide_stub"        # the stub ticket 56 wrote for the page (KB/guide_stubs.json)
STUB_WRITTEN = "stub_file"       # the stub the stubs file holds for the page
STUB_FROM_PAGE = "wiki_page"     # the first sentences of the page's own text

# A tracked file of the checkout this code sits in, like the expertise files.
GUIDE_STUBS = C.REPO / "KB" / "guide_stubs.json"


def _guide_pages():
    """MCP/server_core/guide_pages.py, the module the server answers pages from: the
    build names a page and picks its stub by the server's own rules."""
    mod = sys.modules.get("guide_pages")
    if mod is None:
        path = C.REPO / "MCP" / "server_core" / "guide_pages.py"
        spec = importlib.util.spec_from_file_location("guide_pages", str(path))
        mod = importlib.util.module_from_spec(spec)
        sys.modules["guide_pages"] = mod
        spec.loader.exec_module(mod)
    return mod


def _stub_text(entry: dict) -> str:
    return " ".join(str(entry.get("stub") or "").split())


def _why_no_stubs(doc, entries: dict) -> Optional[str]:
    """What is wrong with a stub file that the server reads without fault but that gives
    no stub (``entries``: its stub entries, as stub_entries reads them), or None when an
    entry holds a stub text (ticket 125). The likely hand edits get a sentence of their
    own: the entries under another key, with no key around them, the stub field renamed."""
    if any(_stub_text(e) for e in entries.values()):
        return None
    if entries:
        n = len(entries)
        return ('holds no stubs: its one entry has no "stub" text' if n == 1 else
                f'holds no stubs: none of its {n} entries has a "stub" text')
    if isinstance(doc, dict) and doc and "pages" not in doc:
        first = json.dumps(str(next(iter(doc))))[:60]
        keys = (f"its one key is {first}" if len(doc) == 1 else
                f"it has {len(doc)} other keys, the first {first}")
        return (f'holds no stubs: it has no "pages" key ({keys}); the entries go under '
                f'it: {{"pages": {{file: entry}}}}')
    if isinstance(doc, dict) and "pages" in doc:
        return f'holds no stubs: its "pages" is {json.dumps(doc["pages"])[:40]}'
    return f"holds no stubs: its content is {json.dumps(doc)[:40]}"


class GuideIndex:
    """The page records as the server sees them, with the stubs of KB/guide_stubs.json.
    Looked up by the record's ``file``. A page with no text to read (the server's
    has_text) has neither a stub nor a call."""

    def __init__(self, concepts: Iterable[dict], stubs: dict):
        self._g = _guide_pages()
        concepts = list(concepts)
        self.pages = self._g.GuidePages(concepts, stubs, None)
        self._by_file = {p.key: p for p in self.pages.pages}
        self._rec_by_file: dict[str, dict] = {}
        for r in concepts:
            if isinstance(r, dict):
                self._rec_by_file.setdefault(str(r.get("file") or r.get("name") or ""), r)

    @classmethod
    def load(cls, concepts: Iterable[dict]) -> "GuideIndex":
        """A stub file that is missing, not JSON, of the wrong shape (ticket 85) or with
        no stub in it (ticket 125) stops the build. The server goes on without stubs and
        says so; a build that did would write every page's first sentences in place of
        its stub, and its lines would read as on a good file."""
        doc = json.loads(Path(GUIDE_STUBS).read_text(encoding="utf-8"))
        entries, why = _guide_pages().stub_entries(doc)
        why = why or _why_no_stubs(doc, entries)
        if why:
            raise ValueError(f"{GUIDE_STUBS} {why}")
        return cls(concepts, doc)

    def written(self) -> int:
        """How many entries of the stub file hold a stub text."""
        return sum(1 for e in self.pages.stubs.values() if _stub_text(e))

    def page(self, rec: dict):
        """The page an entry made from ``rec`` reads: the record's own page (by its file)
        when it has text to read, else the page the server finds for the record's name
        (GuidePages.entry_page), else None."""
        p = self._by_file.get(str(rec.get("file") or rec.get("name") or ""))
        if p is not None and self._g.has_text(p):
            return p
        return self.pages.entry_page(str(rec.get("name") or ""))

    def record(self, term: str) -> Optional[dict]:
        """The record of the page the server finds for ``term`` (GuidePages.entry_page),
        for a term no record is named: the term file writes a palette component without
        "Palette:" (rgbContrast for the Palette:rgbContrast page)."""
        p = self.pages.entry_page(term)
        return self._rec_by_file.get(p.key) if p is not None else None

    def match(self, rec: dict) -> tuple[Optional[str], dict]:
        p = self.page(rec)
        return self.pages.match(p) if p is not None else (None, {})

    def entry(self, rec: dict) -> dict:
        return self.match(rec)[1]

    def pointer(self, rec: dict) -> str:
        """How the entry of this page ends: the call that reads it, or nothing."""
        p = self.page(rec)
        return self._g.read_suffix(p) if p is not None else ""


def page_stub(rec: dict, existing: Optional[str] = None,
              guide: Optional[GuideIndex] = None) -> tuple[str, str]:
    """The stub of one wiki page: page record in, (stub text, its source) out.

    The stub text of every page's search entry comes from here, so this is the
    one place to change where stubs come from. The sources, first hit wins:

      1. ``guide``: the stub ticket 56 wrote for this page, looked up by the
         record's ``file`` (on every record, no two records share one, no rename
         touches it), only if it was written for the page's title;
      2. ``existing``: the stub the stubs file already holds for this page;
      3. the first sentences of the page's own text. No model.

    Each source has a name of its own: only a STUB_FROM_PAGE text is shortened
    to fit the embedding model, a written one never is.
    """
    if guide is not None:
        written = _stub_text(guide.entry(rec))
        if written:
            return written, STUB_GUIDE
    if existing:
        return existing, STUB_WRITTEN
    return _lead(rec.get("full_content") or ""), STUB_FROM_PAGE


def _pages_by_name(concepts: Iterable[dict]) -> dict[str, dict]:
    """{normalised name: page record}. Of records that share a name, the first
    with real text."""
    out: dict[str, dict] = {}
    for rec in concepts:
        if not isinstance(rec, dict) or not rec.get("name"):
            continue
        key = C._norm(str(rec["name"]))
        if key not in out or (page_skip_reason(out[key]) and not page_skip_reason(rec)):
            out[key] = rec
    return out


def page_rows(concepts: Iterable[dict], stub_terms: Iterable[str], inv: dict,
              count: Callable[[str], int],
              guide: Optional[GuideIndex] = None) -> tuple[list[dict], dict]:
    """(rows, counts): one entry per page record that has real text and no
    stub term. ``inv`` = {normalised name: related operators} as for the stubs.
    With ``guide`` an entry takes the page's written stub and ends in its call."""
    have = {C._norm(t) for t in stub_terms}
    stats = {"pages": 0, "with_stub": 0, "added": 0, "redirect": 0, "empty": 0,
             "category_listing": 0, "system_page": 0, "same_name": 0}
    rows: list[dict] = []
    seen: set[str] = set()
    for rec in concepts:
        if not isinstance(rec, dict) or not rec.get("name"):
            continue
        stats["pages"] += 1
        name = str(rec["name"])
        if C._norm(name) in have:
            stats["with_stub"] += 1
            continue
        why = page_skip_reason(rec)
        if why:
            stats[why] += 1
            continue
        rid = f"concept:{C.slug(name)}"
        if rid in seen:
            stats["same_name"] += 1
            continue
        seen.add(rid)
        related = inv.get(C._norm(name), [])[:5]
        rel = f" Related operators: {', '.join(related)}." if related else ""
        head = f"CONCEPT: {name} — "
        stub, source = page_stub(rec, None, guide)
        end = guide.pointer(rec) if guide is not None else ""
        if (source == STUB_FROM_PAGE
                and count(f"{head}{stub}{rel}{end}") > chunking.EMBED_TEXT_TOKENS):
            stub = chunking.split_blocks(
                [stub], count, chunking.EMBED_TEXT_TOKENS - count(f"{head}{rel}{end}"))[0]
        rows.append(C.make_row(
            rid, f"{head}{stub}{rel}{end}", "concept", C.STORE_CONCEPT,
            {"term": name, "license_tier": "public", "entry_source": source}))
        stats["added"] += 1
    return rows, stats


def stub_count_line(written: int, carry: int) -> str:
    """How many stubs the stub file gave and how many search entries took one (ticket
    125): a stub file that lost most of its stubs shows here."""
    return (f"[concepts] {written} written {'stub' if written == 1 else 'stubs'} in "
            f"{Path(GUIDE_STUBS).name}; {carry} search "
            f"{'entry carries' if carry == 1 else 'entries carry'} one")


def page_summary_line(stats: dict) -> str:
    def n(key: str, one: str, many: str) -> str:
        return f"{stats[key]} {one if stats[key] == 1 else many}"
    return (f"[concepts] {stats['pages']} page records: {stats['with_stub']} already have an "
            f"entry, {n('added', 'new entry', 'new entries')} from the page text; none on "
            f"purpose for {n('redirect', 'redirect', 'redirects')}, "
            f"{n('empty', 'empty page', 'empty pages')}, "
            f"{n('category_listing', 'category listing', 'category listings')}, "
            f"{n('system_page', 'wiki system page', 'wiki system pages')}, "
            f"{n('same_name', 'second copy of a page', 'second copies of a page')}")


def build(idn: C.Identity, count: Optional[Callable[[str], int]] = None) -> list[dict]:
    rows: list[dict] = []
    inv = _concept_to_ops(idn)
    cs = yaml.safe_load((C.HAIKU / "concept_semantic_descriptions.yaml").read_text(encoding="utf-8")) or {}
    unknown = sorted(set(CONCEPT_NOTES) - set(cs))
    if unknown:
        raise ValueError(f"CONCEPT_NOTES names concepts the corpus does not hold: "
                         f"{', '.join(unknown)}")
    concepts = getattr(idn, "concepts", None) or []
    guide = GuideIndex.load(concepts)
    page_of = _pages_by_name(concepts)
    carry = 0                            # search entries that carry a written stub
    for term, definition in cs.items():
        d = " ".join(str(definition or "").split())
        page = page_of.get(C._norm(term)) or guide.record(term)
        end = ""                         # a term that is no page points nowhere
        if page is not None:             # the term is a page: its stub, from the one function
            d, source = page_stub(page, d, guide)
            carry += source == STUB_GUIDE
            end = guide.pointer(page)
        related = inv.get(C._norm(term), [])[:5]
        rel = f" Related operators: {', '.join(related)}." if related else ""
        note = f" {CONCEPT_NOTES[term]}" if term in CONCEPT_NOTES else ""
        text = f"CONCEPT: {term} — {d}{rel}{note}{end}"
        rows.append(C.make_row(
            f"concept:{C.slug(term)}", text, "concept", C.STORE_CONCEPT,
            {"term": term, "license_tier": "public"}))
    pages, stats = page_rows(concepts, cs, inv, count or chunking.token_counter(), guide)
    rows.extend(pages)
    carry += sum(1 for r in pages if r["meta"].get("entry_source") == STUB_GUIDE)
    print(page_summary_line(stats))
    print(stub_count_line(guide.written(), carry))
    return rows


INPUTS = [C.HAIKU / "concept_semantic_descriptions.yaml", GUIDE_STUBS]
