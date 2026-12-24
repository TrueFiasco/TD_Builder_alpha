"""Which parameters of an operator name a file or a folder (ticket 128).

``file_parameters.json`` beside this file holds, per build token (``TOP:moviefilein``),
the codes of the parameters TouchDesigner 2025.33550 gives the style File, Folder or
FileSave, each with its style. kb_build/gen_file_parameters.py writes it from a
measurement of that build. The list ships with the engine, so the build needs no knowledge
base to say which files a built file names; the KB build reads the same file. Style
FileSave (a file the operator writes) is passed over here: nothing has to carry it. Four
writers TouchDesigner gives the style File are FileSave in the list (its ``_about``).

  ``style(token, code)``   "File", "Folder" or None.
  ``has(token, code)``     the operator has that parameter, a file it writes included.
  ``on_the_web(path)``     it is a web address (``https://...``), which nothing carries.
  ``is_address(code)``     that built-in parameter takes an address (Web Render TOP ``url``).
  ``named(style, value, default=None, address=False)``
      what a constant a design gives a parameter of that style names: None when it names
      nothing a built file has to carry (empty, the declared ``default``, a web address,
      a place in TouchDesigner's own folders ``$TT/...`` or ``$TFS/...``), else (the path,
      True when it is not relative: a drive, a root, a network share, a ``file://``
      address or another ``$`` variable). A relative path is given with ``/``. In a
      parameter that takes an ``address`` a text without a scheme is one
      (``www.example.com``, ``about:blank``), and only a ``file:`` address or a path that is
      not relative is a file. An expression is never passed here: what it names is known
      only when it runs.

An operator type the file does not know (a newer TouchDesigner) has no file parameter
here, and a file that cannot be read gives none at all.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, Optional, Tuple

DATA = Path(__file__).with_name("file_parameters.json")
STYLES = ("File", "Folder")

_all: Optional[Dict[str, Dict[str, str]]] = None
_table: Optional[Dict[str, Dict[str, str]]] = None

# "http://...", "https://...", "rtsp://...": TouchDesigner fetches it, nothing is carried.
# "file:///..." is no such address: it names a file of this machine.
_WEB = re.compile(r"^(?!(?i:file):)[A-Za-z][A-Za-z0-9+.-]*://")
# "C:/media/a.mov", "C:\\media", "/Users/me/a.mov", "\\\\server\\share\\a.mov", "$MEDIA/a.mov",
# "file:///C:/pages/a.html"
_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[\\/]|[\\/]|\$|(?i:file):[\\/])")
# The built-in parameters that take an address, a file only as "file:..." (ticket 269).
_ADDRESSES = ("url",)
_FILE_ADDRESS = re.compile(r"^(?i:file):")
# TouchDesigner's own folders (the samples and the program's files): they come with it.
_OWN = re.compile(r"^\$(?:TT|TFS)(?:[\\/]|$)")


def _listed() -> Dict[str, Dict[str, str]]:
    """{token: {code: style}}, FileSave too; empty when the file cannot be read."""
    global _all
    if _all is None:
        try:
            data = json.loads(DATA.read_text(encoding="utf-8"))
            _all = {str(t): {str(c): s for c, s in codes.items()}
                    for t, codes in (data.get("operators") or {}).items()
                    if isinstance(codes, dict)}
        except (OSError, ValueError, AttributeError):
            _all = {}
    return _all


def table() -> Dict[str, Dict[str, str]]:
    """{token: {code: "File" | "Folder"}}; empty when the file cannot be read."""
    global _table
    if _table is None:
        _table = {t: {c: s for c, s in codes.items() if s in STYLES}
                  for t, codes in _listed().items()}
    return _table


def style(token: str, code: str) -> Optional[str]:
    return table().get(str(token), {}).get(str(code).lower())


def has(token: str, code: str) -> bool:
    return str(code).lower() in _listed().get(str(token), {})


def on_the_web(path) -> bool:
    """Whether TouchDesigner fetches it from a web address (``https://...``)."""
    return bool(_WEB.match(str(path).strip()))


def is_address(code: str) -> bool:
    return str(code).lower() in _ADDRESSES


def named(style: Optional[str], value, default=None,
          address: bool = False) -> Optional[Tuple[str, bool]]:
    if style not in STYLES or not isinstance(value, str):
        return None
    path = value.strip()
    if len(path) >= 2 and path[0] == path[-1] == '"':
        path = path[1:-1].strip()
    if not path or _WEB.match(path) or _OWN.match(path):
        return None
    if isinstance(default, str) and path == default.strip():
        return None
    absolute = bool(_ABSOLUTE.match(path))
    if address:
        is_file = _FILE_ADDRESS.match(path) or (absolute and not path.startswith("//"))
        return (path, True) if is_file else None
    return (path if absolute else path.replace("\\", "/")), absolute
