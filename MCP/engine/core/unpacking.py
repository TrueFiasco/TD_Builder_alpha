"""Unpacking a .toe or .tox with TouchDesigner's toeexpand, and what may be missing then.

For everybody who reads a packed file: expand_toe_file, the reading of a component file
(core/component_manifest.py) and td_fixture_pipeline.py. (The build reads its own packed file
back in server_core/meta_agentic/execution/packing.py.)

toeexpand makes a folder "x.tox.dir" and a list "x.tox.toc" of the files in it. At the first
path Windows finds too long it stops, and its list ends there too, so nothing but its own
words tells that the rest is missing (tickets 228 and 252).
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

LONGEST_PATH = 259     # Windows' limit for a program without long paths,
LONGEST_FOLDER = 247   # and for a folder: it keeps room for a file's name in it

_NOT_WRITTEN = re.compile(r"Unable to create file '(.+?)'\s*$", re.MULTILINE)
_NUMBER = re.compile(r" (\d+)$")
_SHOWN = 3
_LONGEST_NAME = 300    # of a file in a sentence: more than any path that can be unpacked


def in_short(text: str, most: int = 60) -> str:
    """A piece of a damaged file as a sentence names it. A word there can have any length,
    and the sentence is a part of an answer that may not."""
    return text if len(text) <= most else text[:most - 3] + "..."


def on_disk(entry: str) -> str:
    """A line of the list as the name of its file. Two operators whose names differ only in
    capitals are one name to Windows, so TouchDesigner numbers the second one's files: the
    list says "box/snare.n 2" and the folder has "box/snare.n.2"."""
    return _NUMBER.sub(r".\1", entry)


def without_number(entry: str) -> str:
    """"box/snare.n 2" -> "box/snare.n", the file's name in the project."""
    return _NUMBER.sub("", entry)


def unpack(src: Path, toeexpand, work: Path, timeout_s: float
           ) -> Tuple[Optional[Path], "subprocess.CompletedProcess"]:
    """(the folder made of `src` in the empty folder `work`, or None; the finished program).

    The copy gets a short name: the name of the file is a part of every path in the folder,
    and a long one alone took a third of the operators and every wire away (ticket 252). So
    whoever needs the file's own name takes it from `src`. Raises TimeoutExpired."""
    from paths import td_tool_flags
    copy = Path(work) / f"p{Path(src).suffix.lower()}"
    shutil.copyfile(src, copy)
    # Bytes, not text: it answers in UTF-8, which the console's code page cannot always
    # decode. Its return code is 1 after a good run too.
    done = subprocess.run([str(toeexpand), str(copy)], cwd=str(work), capture_output=True,
                          timeout=timeout_s, creationflags=td_tool_flags())
    folder = copy.with_name(copy.name + ".dir")
    return (folder if folder.is_dir() else None), done


def half_expanded(folder: Path, said: bytes = b"", toeexpand=None,
                  packed: Optional[str] = None) -> Optional[str]:
    """What is missing in the folder toeexpand made of the file `packed`, as a sentence for
    whoever reads it, or None when it is whole as far as can be seen.

    `said` is the program's stderr. It has to be asked first: at a file it cannot write
    toeexpand stops, and its list ends there too, so list and folder agree. Its return code
    tells nothing (measured: 0 after such a stop, 1 after a good run)."""
    folder = Path(folder)
    packed, toc = packed or folder.stem, folder.with_suffix(".toc")
    listed = _listed(toc)
    stopped = _NOT_WRITTEN.search((said or b"").decode("utf-8", errors="replace"))
    if stopped:
        at, reason = stopped.group(1), "It gives no reason."
        path, inside = len(str(folder / at)), len(str((folder / at).parent))
        if path > LONGEST_PATH:
            reason = (f"Its path is {path} characters long where the file was unpacked, and "
                      f"toeexpand writes {LONGEST_PATH} at most.")
        elif inside > LONGEST_FOLDER:
            reason = (f"The path of its folder is {inside} characters long where the file was "
                      f"unpacked, and Windows makes folders of {LONGEST_FOLDER} at most.")
        if max(path - LONGEST_PATH, inside - LONGEST_FOLDER) > 0:
            short = f"C:\\t\\p{Path(packed).suffix}"
            reason += (f" To read all of it, copy the file to a folder with a short path and "
                       f"give it a short name there, e.g. {short}, run "
                       f"'{toeexpand or 'toeexpand'}' on the copy and pass the folder that "
                       f"makes ({short}.dir).")
        return (f"Only a part of '{packed}' was read. TouchDesigner's toeexpand stopped at "
                f"'{in_short(at, _LONGEST_NAME)}' and left out that and everything after it; "
                f"{len(listed)} files were "
                f"read. {reason} What is missing in this answer may well be in the file.")
    lost = [entry for entry in listed if not (folder / on_disk(entry)).is_file()]
    if lost:
        return (f"Only a part of '{packed}' was read: {len(lost)} of the {len(listed)} files "
                f"that '{toc.name}' lists are not in '{folder.name}' or cannot be opened, the "
                f"first is '{in_short(lost[0], _LONGEST_NAME)}'. What is missing in this "
                f"answer may well be in the file.")
    return None


def _listed(toc: Path) -> List[str]:
    """The lines of a list that name a file. Only a component's has a first line of its own
    ("# 4 0 0 0 1"); a "#" further down is part of a name."""
    if not toc.is_file():
        return []
    lines = [ln for ln in toc.read_text(encoding="utf-8", errors="replace").split("\n") if ln]
    return lines[1:] if lines and lines[0].startswith("# ") else lines


def not_taken_in(lines: List[str]) -> Optional[str]:
    """The sentence for the lines the parser could not take in (TDNetwork.not_read)."""
    if not lines:
        return None
    one = len(lines) == 1
    more = f", and {len(lines) - _SHOWN} more" if len(lines) > _SHOWN else ""
    return (f"{len(lines)} line{'' if one else 's'} of the project's files "
            f"{'says' if one else 'say'} something this reader cannot take in, and the answer "
            f"is without {'it' if one else 'them'}: {'; '.join(lines[:_SHOWN])}{more}. "
            f"mode='full' has the files as they are.")
