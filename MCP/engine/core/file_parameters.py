"""Which parameters of an operator name a file or a folder (ticket 128).

``file_parameters.json`` beside this file holds, per build token (``TOP:moviefilein``),
the codes of the parameters TouchDesigner 2025.33550 gives the style File or Folder, each
as ``file`` or ``folder``. scripts/gen_file_parameters.py writes it from a measurement of
that build; the KB keeps no style, so the list ships with the engine and the build needs
no knowledge base to say which files a built file names. Style FileSave (a file the
operator writes) is not in it.

  ``kind(token, code)``    "file", "folder" or None.
  ``named(token, code, value)``
      what a constant a design gives such a parameter names: None when it names nothing
      a built file has to carry (empty, a web address, a place in TouchDesigner's own
      folders, ``$TT/...`` or ``$TFS/...``, where many declared defaults point), else
      (the path, "file" or "folder", True when it is not relative: a drive, a root, a
      network share or another ``$`` variable). A relative path is given with ``/``.
      An expression is never passed here: what it names is known only when it runs.

An operator type the file does not know (a newer TouchDesigner) has no file parameter
here, and a file that cannot be read gives none at all.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, Optional, Tuple

DATA = Path(__file__).with_name("file_parameters.json")
KINDS = ("file", "folder")

_table: Optional[Dict[str, Dict[str, str]]] = None

# "http://...", "https://...", "rtsp://...": TouchDesigner fetches it, nothing is carried.
_WEB = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
# "C:/media/a.mov", "C:\\media", "/Users/me/a.mov", "\\\\server\\share\\a.mov", "$MEDIA/a.mov"
_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[\\/]|[\\/]|\$)")
# TouchDesigner's own folders (the samples and the program's files): they come with it.
_OWN = re.compile(r"^\$(?:TT|TFS)(?:[\\/]|$)")


def table() -> Dict[str, Dict[str, str]]:
    """{token: {code: "file" | "folder"}}; empty when the file cannot be read."""
    global _table
    if _table is None:
        try:
            data = json.loads(DATA.read_text(encoding="utf-8"))
            _table = {str(t): {str(c): k for c, k in codes.items() if k in KINDS}
                      for t, codes in (data.get("operators") or {}).items()
                      if isinstance(codes, dict)}
        except (OSError, ValueError, AttributeError):
            _table = {}
    return _table


def kind(token: str, code: str) -> Optional[str]:
    return table().get(str(token), {}).get(str(code).lower())


def named(token: str, code: str, value) -> Optional[Tuple[str, str, bool]]:
    k = kind(token, code)
    if k is None or not isinstance(value, str):
        return None
    path = value.strip()
    if len(path) >= 2 and path[0] == path[-1] == '"':
        path = path[1:-1].strip()
    if not path or _WEB.match(path) or _OWN.match(path):
        return None
    absolute = bool(_ABSOLUTE.match(path))
    if not absolute:
        path = path.replace("\\", "/")
    return path, k, absolute
