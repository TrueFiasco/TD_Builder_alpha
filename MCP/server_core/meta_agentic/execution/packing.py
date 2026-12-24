"""Packing a working folder into its .toe / .tox, and the proof that all of it is inside.

toecollapse packs the entries of the `.toc` in order. At the first one it cannot open it
stops, writes the file with what it has so far and returns 0 (ticket 209): a project named
"My Show" came out as a .tox with nothing in it, a container "Audio Analysis" took everything
listed after it along, and the build said SUCCESS. Measured with 2025.33550, it stops at a
name with a space or a letter outside ASCII, a file that is not there and a path over 260
characters. It names the entry on stderr. One loss it does not name: two entries that differ
only in upper and lower case are one file on Windows, so the second takes the first's place.

So every packed file is read back with toeexpand, TouchDesigner's own program for it, into a
temporary folder, and the list it gives is compared with the `.toc`. A file that lacks an
entry is removed and the build stops with PackedFileIncomplete, which names the first one.

toeexpand can stop half way as well (``half_expanded``, ticket 228).
"""

import re
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import List, Optional, Tuple

from paths import resolve_td_tool, td_tool_flags

from . import working_folder

# Hang-guard for the two programs. Generous (both are normally fast); this only catches a
# genuinely stuck process so the build can't block forever. NOTE: the MCP *client* may impose
# a much shorter tool-call timeout (~45s) that the server cannot override -- on a client
# timeout the file usually still completes on disk.
TIMEOUT_S = 300

_NOT_FOUND = re.compile(r"Unable to find file (.+?)\s*$", re.MULTILINE)
_NOT_WRITTEN = re.compile(r"Unable to create file '(.+?)'\s*$", re.MULTILINE)
_UNREADABLE = re.compile(r"[^\x21-\x7e]")   # a space, a control character, not ASCII
_LONGEST_PATH = 259                          # Windows' limit for a program without long paths


class PackedFileIncomplete(RuntimeError):
    """toecollapse made a file that lacks entries of its `.toc`."""


def pack(toecollapse, toc: Path, log, warn) -> Optional[Path]:
    """Pack the folder of `toc` ("x.tox.toc" -> "x.tox") and check the file. Returns its
    path, or None when toecollapse failed (`log` has the reason). `warn` gets one message
    when the file could not be read back, so nobody takes it for checked."""
    toc = Path(toc)
    packed = toc.with_suffix("")
    if toc.is_file():
        working_folder.open_ahead(toc.with_suffix(".dir"), _entries(toc))
    try:
        # Bytes, not text: the programs answer in UTF-8, which the console's code page
        # cannot always decode.
        done = subprocess.run([str(toecollapse), str(toc)], capture_output=True,
                              timeout=TIMEOUT_S, creationflags=td_tool_flags())
    except subprocess.TimeoutExpired:
        # A genuinely stuck toecollapse -- fail cleanly instead of blocking forever.
        log(f"[ERROR] toecollapse exceeded {TIMEOUT_S}s and was aborted. "
            f"If your MCP client also reported a timeout (~45s) the build may still have "
            f"completed on disk at {packed} -- check there before rebuilding.")
        return None
    said = _text(done.stderr)
    if done.returncode != 0:
        log(f"[ERROR] toecollapse failed with return code {done.returncode}")
        if said:
            log(f"  stderr: {said}")
        return None
    if not packed.is_file() or not packed.stat().st_size:
        log(f"[ERROR] Collapse failed: {said}")
        return None
    try:
        _check(toecollapse, toc, packed, said, log, warn)
    except PackedFileIncomplete as e:
        try:
            packed.unlink()
        except OSError:
            raise PackedFileIncomplete(f"{e} The incomplete '{packed.name}' could not be "
                                       f"removed: delete it.") from None
        raise
    return packed


def half_expanded(folder: Path, said=b"", toeexpand=None) -> Optional[str]:
    """What is missing in the folder toeexpand made of a file ("x.tox.dir"), as a sentence
    for whoever reads it, or None when it is whole as far as can be seen.

    `said` is the program's stderr. It has to be asked first: at a file it cannot write
    toeexpand stops, and its list ends there too, so list and folder agree. Its return code
    tells nothing (measured: 0 after such a stop, 1 after a good run)."""
    folder = Path(folder)
    packed, toc = folder.stem, folder.with_suffix(".toc")
    listed = _entries(toc) if toc.is_file() else []
    stopped = _NOT_WRITTEN.search(_text(said))
    if stopped:
        at, reason = stopped.group(1), "It gives no reason."
        length = len(str(folder / at))
        if length > _LONGEST_PATH:
            reason = (
                f"Its path is {length} characters long here, in a temporary folder, and "
                f"toeexpand writes {_LONGEST_PATH} at most. To read all of it, copy the file "
                f"to a folder with a short path, e.g. C:\\t, run '{toeexpand or 'toeexpand'}' "
                f"on the copy and pass the folder that makes (C:\\t\\{packed}.dir).")
        return (f"Only a part of '{packed}' was read. TouchDesigner's toeexpand stopped at "
                f"'{at}' and left out that and everything after it; {len(listed)} files were "
                f"read. {reason} What is missing in this answer may well be in the file.")
    lost = [entry for entry in listed if not (folder / entry).is_file()]
    if lost:
        return (f"Only a part of '{packed}' was read: {len(lost)} of the {len(listed)} files "
                f"that '{toc.name}' lists are not in '{folder.name}' or cannot be opened, the "
                f"first is '{lost[0]}'. What is missing in this answer may well be in the "
                f"file.")
    return None


def _text(raw) -> str:
    return (raw or b"").decode("utf-8", errors="replace").strip()


def _entries(toc: Path) -> List[str]:
    """The entries of a `.toc`. Only a component's has a first line of its own ("# 4 0 0 0 1");
    a "#" further down is part of a name."""
    text = toc.read_text(encoding="utf-8", errors="replace")
    lines = [ln for ln in text.split("\n") if ln]
    return lines[1:] if lines and lines[0].startswith("# ") else lines


def _check(toecollapse, toc: Path, packed: Path, said: str, log, warn):
    asked = _entries(toc)
    back, unread = _read_back(toecollapse, packed, asked)
    if back is None:
        stopped = _NOT_FOUND.search(said)
        if stopped:
            at = stopped.group(1).replace("\\", "/").rpartition(f"/{toc.stem}.dir/")[2]
            if at not in asked:     # it writes "a.b" for "a b", and other letters in two
                at = next((e for e in asked if _UNREADABLE.search(e)), at)
            raise PackedFileIncomplete(
                f"Build stopped: '{packed.name}' came out incomplete and was removed. "
                f"TouchDesigner's toecollapse stopped at '{at}' and left that and everything "
                f"after it out. {_why(toc, asked, at, said)} An earlier '{packed.name}' is as "
                f"it was.")
        warn(f"'{packed.name}' was packed but not checked: {unread}, so nothing read it back "
             f"to see that all {len(asked)} parts of the project are inside.")
        return
    lost = _lost(asked, back)
    if lost:
        raise PackedFileIncomplete(
            f"Build stopped: '{packed.name}' came out incomplete and was removed. Of the "
            f"{len(asked)} files the project is made of, {len(lost)} "
            f"{'is' if len(lost) == 1 else 'are'} not in it; the first is '{lost[0]}'. "
            f"{_why(toc, asked, lost[0], said)} An earlier '{packed.name}' is as it was.")
    log(f"  Read back: all {len(asked)} files are in {packed.name}")


def _lost(asked: List[str], back: List[str]) -> List[str]:
    """The entries of `asked` that did not come back, in their order."""
    left, lost = Counter(back), []
    for entry in asked:
        if left[entry]:
            left[entry] -= 1
        else:
            lost.append(entry)
    return lost


def _read_back(toecollapse, packed: Path, asked: List[str]) -> Tuple[Optional[List[str]], str]:
    """(the entries of the packed file, "") or (None, why it could not be read back)."""
    toeexpand = _toeexpand_for(toecollapse)
    if toeexpand is None:
        return None, "TouchDesigner's toeexpand was not found"
    try:
        # Under a plain short name in a folder of its own: the file's name may be one the
        # program cannot read, and the output folder must hold nothing of this.
        with tempfile.TemporaryDirectory(prefix="tdb_", ignore_cleanup_errors=True) as folder:
            copy = Path(folder) / f"p{packed.suffix}"
            shutil.copyfile(packed, copy)
            # Its return code says nothing: it is 1 after a good run as well.
            done = subprocess.run([str(toeexpand), copy.name], cwd=folder, capture_output=True,
                                  timeout=TIMEOUT_S, creationflags=td_tool_flags())
            listed = copy.with_name(copy.name + ".toc")
            if listed.is_file():
                back = _entries(listed)
                # toeexpand stops at a path over the limit too, and this folder can be deeper
                # than the project's: that is no loss in the packed file.
                first = next(iter(_lost(asked, back)), "")
                if len(str(copy.with_name(copy.name + ".dir") / first)) > _LONGEST_PATH:
                    return None, f"the path of '{first}' is too long for toeexpand"
                return back, ""
    except subprocess.TimeoutExpired:
        return None, f"toeexpand did not finish in {TIMEOUT_S} s"
    except OSError as e:
        return None, f"toeexpand could not be run ({e.strerror or e})"
    raise PackedFileIncomplete(
        f"Build stopped: '{packed.name}' cannot be read back and was removed. TouchDesigner's "
        f"toeexpand found no project in it ({_text(done.stderr)[:200] or 'it gave no reason'}). "
        f"An earlier '{packed.name}' is as it was.")


def _toeexpand_for(toecollapse) -> Optional[Path]:
    """The toeexpand of the same TouchDesigner as `toecollapse`, else the one found."""
    beside = Path(toecollapse)
    beside = beside.with_name(beside.name.replace("toecollapse", "toeexpand"))
    if beside != Path(toecollapse) and beside.is_file():
        return beside
    return resolve_td_tool("toeexpand")


def _why(toc: Path, asked: List[str], lost: str, said: str) -> str:
    """Why this entry is not in the file and what to do, as far as it can be known."""
    *folders, last = lost.split("/")
    for name in (*folders, last.rpartition(".")[0] or last):
        if _UNREADABLE.search(name):
            return (f"TouchDesigner's toecollapse cannot read a space, an umlaut or any other "
                    f"character outside ASCII in a name, and leaves out everything from there "
                    f"on. Rename '{name}' and build again.")
    twin = next((e for e in asked if e != lost and e.lower() == lost.lower()), None)
    if twin:
        return (f"It and '{twin}' differ only in upper and lower case, which is one file on "
                f"this computer. Rename one of the two and build again.")
    path = toc.with_suffix(".dir") / lost
    if len(str(path)) > _LONGEST_PATH:
        return (f"Its path is {len(str(path))} characters long and TouchDesigner's toecollapse "
                f"reads {_LONGEST_PATH} at most. Build to an output_dir with a shorter path, or "
                f"give the containers shorter names.")
    if not path.is_file():
        return (f"It is no longer in the working folder '{path.parent}'. Another program, such "
                f"as a sync tool, may have moved it: build again, or to another output_dir.")
    return f"TouchDesigner's toecollapse said: {said or 'nothing'}."
