"""Check KB/guide_stubs.json, the own-words stubs of the KB's guide pages (ticket 56).

    py -3.11 scripts/check_guide_stubs.py [--help-root DIR] [--strict]

The stubs file is tracked in a public repo and describes someone else's
documentation, so it must hold our own words and nothing about any machine or
person. This script fails (exit 1) when

  - a stub shares a run of RUN (8) or more words with its page;
  - any string of the file looks like a network address, an e-mail address, a web
    address, a user folder, or a value TouchDesigner fills from the machine
    (kb_build/machine_menus.py, the rule of pull request 103).

It also lists, failing on them only with --strict,

  - pages that hold text and have no stub that fits them (the agent gets the
    page's first words instead);
  - stubs written from older text. Each stub names the raw file it was written
    about (``source``, in the offline help the KB build reads, or a markdown guide
    of the repo) and that file's hash. A stub whose file has changed since, or,
    with no source on record, whose page's parsed text has, is still served as it
    is: the agent's answer never says so. This list is where a person sees it, to
    rewrite those stubs (the same way they were written: by Sonnet subagents from
    the page text, checked here).

Run it after a KB build and before committing a change to the stubs file. Needs
the KB (KB/operators.json); the older-text check by source needs the offline help
folder of kb_build/common.py (WIKI_DOCS), or --help-root.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import guide_pages as gp  # noqa: E402
from kb_build import machine_menus as M  # noqa: E402  (pure: no KB, no TouchDesigner)

RUN = 8                                  # words in a row a stub may not share with its page
_WORD = re.compile(r"[a-z0-9]+")
_NOT_TEXT = ("text_sha256", "source_sha256", "written")
_SHAPES = (
    ("an address", re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")),     # any dotted quad
    ("an e-mail address", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("a web address", re.compile(r"\b[a-z][a-z0-9+.-]*://|\bwww\.", re.I)),
    ("a user folder", re.compile(r"\b[A-Za-z]:\\+Users\\|/Users/|/home/", re.I)),
)


def _words(text: str) -> List[str]:
    return _WORD.findall((text or "").lower())


def copied_run(stub: str, text: str, n: int = RUN) -> Optional[str]:
    """The first run of ``n`` words ``stub`` shares with ``text`` (case and
    punctuation ignored), or None."""
    page = _words(text)
    runs = {tuple(page[i:i + n]) for i in range(len(page) - n + 1)}
    mine = _words(stub)
    for i in range(len(mine) - n + 1):
        if tuple(mine[i:i + n]) in runs:
            return " ".join(mine[i:i + n])
    return None


def data_findings(doc: dict) -> List[str]:
    """'<key> <field>: <what it looks like>' for every string that looks like data
    about a machine or a person. Never quotes the value."""
    out = []
    pages = doc.get("pages") or {}
    top = {k: v for k, v in doc.items() if k != "pages"}
    for key, entry in [("(file)", top), *pages.items()]:
        stack = [(f, v) for f, v in (entry or {}).items()]
        while stack:
            field, v = stack.pop()
            if field in _NOT_TEXT:
                continue
            if isinstance(v, dict):
                stack.extend((f"{field}.{f}", x) for f, x in v.items())
            elif isinstance(v, list):
                stack.extend((field, x) for x in v)
            elif isinstance(v, str):
                what = M.machine_shape(v)
                what = what or next((w for w, rx in _SHAPES if rx.search(v)), None)
                if what:
                    out.append(f"{key} {field}: {what}")
    return sorted(out)


def _source_sha(path: Path) -> str:
    """A raw help file: its bytes. A markdown guide: its text with one kind of line
    end, so a checkout's line endings do not change it."""
    if path.suffix.lower() == ".md":
        return hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def older_text(pages: "gp.GuidePages", help_root: Optional[Path], repo: Path = REPO
               ) -> Tuple[List[Tuple[str, str, str]], str]:
    """([(page, stub key, why)], note): stubs written from older text, and what
    could not be checked."""
    older, unchecked = [], 0
    for page in pages.pages:
        key, e = pages.match(page)
        if not e.get("stub"):
            continue
        src = e.get("source")
        if src:
            root = repo if str(src).startswith("KB/") else help_root
            path = Path(root) / src if root else None
            if path is None or not path.is_file():
                unchecked += 1
                continue
            if _source_sha(path) != e.get("source_sha256"):
                older.append((page.page, key, "source file changed"))
        elif e.get("text_sha256") and e["text_sha256"] != page.text_sha256:
            older.append((page.page, key, "parsed text changed"))
    note = (f"{unchecked} stub(s) not checked by source: their file is not under "
            f"{help_root or 'the offline help folder'}") if unchecked else ""
    return older, note


def run_checks(pages: "gp.GuidePages", doc: dict, help_root: Optional[Path],
               repo: Path = REPO) -> Dict[str, list]:
    copied, no_stub, placed = [], [], set()
    for page in pages.pages:
        key, e = pages.match(page)
        if key:
            placed.add(key)
        if not e.get("stub"):
            if page.kind not in gp.NO_TEXT:
                no_stub.append(page.page)
            continue
        text = "\n".join(t for _, t in page.sections)
        runs = (copied_run(str(e[f]), text) for f in ("stub", "when", "note") if e.get(f))
        run = next((r for r in runs if r), None)
        if run:
            copied.append((page.page, key, run))
    older, note = older_text(pages, help_root, repo)
    return {"copied": copied, "data": data_findings(doc), "no_stub": no_stub,
            "older": older, "older_note": [note] if note else [],
            "unplaced": sorted(set(pages.stubs) - placed)}


def _default_help_root() -> Optional[Path]:
    try:
        from kb_build.common import WIKI_DOCS
    except Exception:                                   # noqa: BLE001
        return None
    return Path(WIKI_DOCS)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--help-root", type=Path, default=None,
                    help="the offline help folder the stubs' sources are under")
    ap.add_argument("--strict", action="store_true",
                    help="also fail on pages without a stub and on stubs from older text")
    args = ap.parse_args(argv)
    help_root = args.help_root or _default_help_root()
    doc = json.loads(gp.STUBS_PATH.read_text(encoding="utf-8"))
    ops = REPO / "KB" / "operators.json"
    if not ops.is_file():
        print(f"check_guide_stubs: the KB is not fetched ({ops} missing)", file=sys.stderr)
        return 2
    with contextlib.redirect_stdout(io.StringIO()):
        records = json.loads(ops.read_text(encoding="utf-8")).get("concepts") or []
    pages = gp.GuidePages.load(records)
    found = run_checks(pages, doc, help_root)

    def show(title, rows):
        print(f"{title}: {len(rows)}")
        for r in rows[:50]:
            print("  " + (" | ".join(r) if isinstance(r, tuple) else str(r)))
        if len(rows) > 50:
            print(f"  ... and {len(rows) - 50} more")

    print(f"check_guide_stubs: {len(doc.get('pages') or {})} stubs, {len(pages.pages)} pages")
    show(f"stubs sharing {RUN} words in a row with their page (fails)", found["copied"])
    show("strings that look like machine or personal data (fails)", found["data"])
    show("pages with text and no stub (the agent gets their first words)", found["no_stub"])
    show("stubs written from older text (still served; rewrite them)", found["older"])
    for n in found["older_note"]:
        print("  " + n)
    show("stubs that fit no page of this KB (as a record a markdown guide replaces)",
         found["unplaced"])
    bad = found["copied"] or found["data"]
    if args.strict:
        bad = bad or found["no_stub"] or found["older"]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
