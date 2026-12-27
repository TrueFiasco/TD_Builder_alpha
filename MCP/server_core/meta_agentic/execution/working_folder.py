"""The working folder a build leaves beside its output, and clearing it for the next one.

Every build leaves the unpacked project as `<name>.toe.dir` / `<name>.tox.dir` plus its
`<name>.toe.toc` / `<name>.tox.toc` in the output folder, and toecollapse packs those into
the `.toe` / `.tox` beside them. They stay after the build, because the agent-eval scorer,
the build-gate scripts and the builder tests read the written `.n` / `.parm` files there.

A build writes into a folder of its own beside them, `<name>.toe.new` (`fresh`). It gets the
place of `<name>.toe.dir` when the design has passed every check, and only then is anything
there touched (ticket 271; `output_guard.OutputGuard.put_project`: what the builder made
goes, anything else is kept under Backup/). However a build ends, its `.new` folder goes; one
that lies there is of a program that was stopped from outside, and can be deleted. Builds of
one name in one process follow each other (`take_turn`).

In a folder a sync tool watches, removing the old folder can be refused:
- OneDrive marks the folders it syncs read-only, and Windows refuses to remove a read-only
  folder ("[WinError 5] Access is denied"). The mark is cleared on what is being removed.
- A sync tool, a virus scanner or an editor can hold a file open ("being used by another
  process", WinError 32), or keep a deleted file until it lets go (the folder is then "not
  empty"). A refusal like that is tried again for up to WAIT_S seconds.

Still refused after that, the build stops with WorkingFolderLocked: it names the path, says
what may hold it and what to do. The previous `.toe` / `.tox` is as it was.

When the new folder is written, `open_ahead` opens its files side by side (ticket 178). On
Windows the first program to open a new file waits until the virus scanner has looked at it,
and what comes next reads the files one after another: the build's own check, toecollapse.
"""

import errno
import functools
import hashlib
import itertools
import os
import shutil
import stat
import sys
import threading
import time
import weakref
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

WAIT_S = 3.0  # how long a refused removal is tried again before the build stops

# Refusals that can go away by themselves: access denied, sharing violation, lock
# violation, folder not empty (a file inside is still held).
_HELD_WINERRORS = {5, 32, 33, 145}


SCANNED_S = 0.001   # opening a new file takes longer than this where a scanner looks at it

# The threads that open the files. They are started when they are first needed and kept:
# starting them anew for each build costs half of what they win.
_openers = ThreadPoolExecutor(max_workers=8, thread_name_prefix="new files")


class WorkingFolderLocked(RuntimeError):
    """The previous build's working folder or .toc could not be removed, or another program
    has put its own there."""


def _held(e: OSError) -> bool:
    return (isinstance(e, PermissionError)
            or getattr(e, "winerror", None) in _HELD_WINERRORS
            or e.errno in (errno.ENOTEMPTY, errno.EBUSY))


def _writable_then_again(func, path, exc):
    """rmtree's error hook. Gone already is fine (a sync tool removes files too). On
    Windows a read-only file or folder is made writable (os.chmod changes only the
    read-only mark there) and removed again; anything else goes back to the caller."""
    if isinstance(exc, FileNotFoundError):
        return
    if os.name == "nt" and isinstance(exc, PermissionError) and func in (os.unlink, os.remove,
                                                                         os.rmdir):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            pass
    raise exc


def _remove(path: Path):
    if path.is_dir() and not path.is_symlink():
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=_writable_then_again)
        else:
            shutil.rmtree(path, onerror=lambda f, p, info: _writable_then_again(f, p, info[1]))
    else:
        try:
            path.unlink()
        except OSError as e:
            _writable_then_again(os.unlink, str(path), e)


def _while_held(do):
    """`do()`, tried again for up to WAIT_S seconds while a refusal can go away by itself."""
    deadline = time.monotonic() + WAIT_S
    pause = 0.05
    while True:
        try:
            return do()
        except OSError as e:
            if not _held(e) or time.monotonic() >= deadline:
                raise
        time.sleep(pause)
        pause = min(pause * 2, 0.5)


def clear(path: Path, artifact: str):
    """Remove `path` (the previous build's working folder or .toc) if it is there.
    `artifact` ("clock.toe") is named in the error. Raises WorkingFolderLocked."""
    path = Path(path)
    try:
        _while_held(lambda: _remove(path) if os.path.lexists(path) else None)
    except FileNotFoundError:
        return
    except OSError as e:
        raise WorkingFolderLocked(_locked(path, artifact, e)) from e


def discard(path: Path):
    """`clear` for a folder this build made for itself: one that will not go is no reason to
    stop, nor to hide why the build stopped."""
    try:
        clear(path, Path(path).name)
    except (OSError, WorkingFolderLocked):
        pass


# ---------------------------------------------------------------------------
# A folder of its own for each build, put in place when it is finished (ticket 271)
# ---------------------------------------------------------------------------
# What a system leaves in a folder by itself when somebody looks at it.
_BY_ITSELF = {".ds_store", "thumbs.db", "desktop.ini"}


def make_output_folder(output_dir) -> Path:
    """The folder a build writes into, made when it is not there. A path that can be no folder
    is refused in a sentence (ticket 300): the answer was the system's text alone, "[WinError
    183] Cannot create a file when that file already exists"."""
    folder = Path(output_dir)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        return folder
    except (OSError, ValueError) as e:      # ValueError: a zero character
        file = next((at for at in (folder, *folder.parents) if _is_file(at)), None)
        why = ("it is a file" if file == folder else f"'{file}' is a file" if file else
               "it holds a character that no path can have" if isinstance(e, ValueError) else
               e.strerror or e)
        shown = str(folder).replace("\0", "\\0")
        raise ValueError(f"The build cannot use the output_dir '{shown}': {why}. Give the path "
                         f"of a folder.") from e


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except (OSError, ValueError):
        return False


def fresh(output_dir: Path, artifact: str) -> Path:
    """An empty folder for one build of `artifact` to write into: `clock.toe.new`, as long as
    `clock.toe.dir`, so no path in it is longer than it will be. The next build gets
    `clock.toe.new2`."""
    for n in itertools.count(1):
        place = Path(output_dir, f"{artifact}.new{n if n > 1 else ''}")
        if made_alone(place):
            return place


def made_alone(place: Path) -> bool:
    """Make the folder `place` for one build alone, also of another process; False when it is
    there. One that cannot be made is said with what to change (ticket 300)."""
    try:
        os.mkdir(place)
        return True
    except FileExistsError:
        return False
    except OSError as e:
        # The folder it goes into is there. Windows says 206 or 3 for a path that is too long.
        long = e.errno == errno.ENAMETOOLONG or getattr(e, "winerror", None) in (3, 206)
        raise ValueError(
            f"The build cannot make its folder '{place.name}' in the output_dir "
            f"'{place.parent}' ({e.strerror or e}). "
            + ("Give a shorter output_dir or project_name." if long else
               "Give an output_dir it may write into.")) from e


def digest(path: Path) -> Optional[str]:
    """What is in a file, or in all files of a folder by their paths, as one text. "" for a
    folder without a file, None for what cannot be read whole. The files of a folder are read
    eight at a time, for the reason `open_ahead` gives."""
    def stop(e):
        raise e
    files = []
    try:
        if not path.is_dir():
            return _file_digest(path)
        for at, folders, names in os.walk(path, onerror=stop):
            if any(os.path.islink(os.path.join(at, f)) for f in folders):
                return None         # os.walk leaves out what is behind it
            files += [Path(at, name) for name in names if name.lower() not in _BY_ITSELF]
    except OSError:
        return None
    held = {file.relative_to(path).as_posix(): of
            for file, of in zip(files, _openers.map(_file_digest, files))}
    if None in held.values():
        return None
    whole = "".join(f"{rel}\0{held[rel]}\n" for rel in sorted(held))
    return hashlib.sha256(whole.encode("utf-8", "surrogatepass")).hexdigest() if held else ""


def _file_digest(file: Path) -> Optional[str]:
    try:
        return hashlib.sha256(file.read_bytes()).hexdigest()
    except OSError:
        return None


def move(source: Path, target: Path):
    """Give a file or a folder another place on the same disk. Windows refuses to move a
    folder with an open file inside: that is tried again, then the OSError is the caller's."""
    _while_held(lambda: os.replace(source, target))


def put(new: Path, folder: Path):
    """The finished folder `new` becomes `folder`, where nothing is, whole or not at all. When
    another program goes on holding a file in it, it is copied, and `new` goes as far as it
    can."""
    try:
        move(new, folder)
    except OSError:
        if os.path.lexists(folder):
            raise WorkingFolderLocked(
                f"Build stopped: another program wrote '{folder.name}' into the output folder "
                f"while this build was at work, and it was left as it is. Build again, or give "
                f"each build its own project_name.") from None
        os.mkdir(folder)
        try:
            shutil.copytree(new, folder, dirs_exist_ok=True)
        except BaseException:
            discard(folder)
            raise
        discard(new)


class _Turn:
    def __init__(self):
        self.lock = threading.Lock()
        self.made = set()       # the files that builds of this name made one after another


_turns = weakref.WeakValueDictionary()      # one for each name with a build at work
_turns_lock = threading.Lock()


def take_turn(output_dir: Path, project: str):
    """Wait until no other build in this process writes `project` into `output_dir`: (the
    turn, for `end_turn`; the files made by the builds that were waited for). Two at once
    shared one working folder: one ended with "part(s) of the design are not in what was
    written", or both with SUCCESS and the file of the second design."""
    key = os.path.normcase(os.path.realpath(output_dir)), project.casefold()
    with _turns_lock:
        turn = _turns.get(key)
        if turn is None:
            turn = _turns[key] = _Turn()
    if turn.lock.acquire(blocking=False):
        return turn, set()
    turn.lock.acquire()
    return turn, turn.made


def end_turn(turn: _Turn, made: Optional[str]):
    """The build is over; `made` is the file it made, if any."""
    turn.made |= {made} if made else set()
    turn.lock.release()


def in_its_turn(build):
    """For the build function of a builder: however the build ends, the builder's
    `_build_over(what it returned)` lets its unfinished folder go and the next build of that
    name start."""
    @functools.wraps(build)
    def one_build(self, *args, **kwargs):
        made = None
        try:
            made = build(self, *args, **kwargs)
            return made
        finally:
            self._build_over(made)
    return one_build


def one_file(path) -> str:
    """One spelling for one file, whatever the way to it and the case of its letters."""
    try:
        return os.path.normcase(os.path.realpath(path)).casefold()
    except (OSError, ValueError):       # ValueError: a name with a NUL character
        return str(path)


def open_ahead(folder: Path, entries):
    """Open every file of `entries` in `folder` once, eight at a time, and come back when
    all have been opened: whoever reads them next no longer waits for each. The 171 files of
    a project with 80 operators, on a computer in full use: 4.4 s to pack them, 0.8 s to open
    them like this and pack them. A file that cannot be opened is left to its reader, who
    knows what that means.

    Where no scanner makes a program wait there is nothing to win, and handing a file to a
    thread takes longer than opening it. The first files show which it is: when three open at
    once, the rest is left alone."""
    paths = iter([os.path.join(folder, entry) for entry in entries])
    for path in itertools.islice(paths, 3):
        began = time.perf_counter()
        _open(path)
        if time.perf_counter() - began > SCANNED_S:
            list(_openers.map(_open, paths))
            return


def _open(path):
    try:
        open(path, "rb").close()
    except (OSError, ValueError):       # ValueError: a name with a NUL character
        pass


def _locked(path: Path, artifact: str, e: OSError) -> str:
    """The answer for a removal that stays refused: the path, the item inside it that
    was refused, what may hold it and what to do. No bare Windows error."""
    what = "working folder" if path.is_dir() else "file"
    held = ""
    if getattr(e, "filename", None):
        try:
            inner = Path(e.filename).relative_to(path)
            held = f"'{inner}' inside it " if str(inner) != "." else ""
        except ValueError:
            held = f"'{e.filename}' "
    why = e.strerror or str(e)
    tried = f"still refused after {WAIT_S:g} s" if _held(e) else "refused"
    return (f"Build stopped: could not remove the {what} '{path}' that the previous build "
            f"left beside '{artifact}' ({held}{tried}: {why}). A sync tool such as OneDrive "
            f"or Dropbox, or another program, may be holding it. The previous '{artifact}' "
            f"was not touched. Build to an output_dir outside the synced folder (or under "
            f"another project name), or pause syncing or close that program and build again.")
