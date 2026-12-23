"""The working folder a build leaves beside its output, and clearing it for the next one.

Every build writes the unpacked project as `<name>.toe.dir` / `<name>.tox.dir` plus its
`<name>.toe.toc` / `<name>.tox.toc` in the output folder, and toecollapse packs those into
the `.toe` / `.tox` beside them. They stay after the build, because the agent-eval scorer,
the build-gate scripts and the builder tests read the written `.n` / `.parm` files there.
The next build with the same name starts by removing them (ticket 71).

In a folder a sync tool watches, that removal can be refused:
- OneDrive marks the folders it syncs read-only, and Windows refuses to remove a read-only
  folder ("[WinError 5] Access is denied"). The mark is cleared on what is being removed.
- A sync tool, a virus scanner or an editor can hold a file open ("being used by another
  process", WinError 32), or keep a deleted file until it lets go (the folder is then "not
  empty"). A refusal like that is tried again for up to WAIT_S seconds.

Still refused after that, the build stops with WorkingFolderLocked: it names the path, says
what may hold it and what to do. Nothing else has been written by then, so the previous
`.toe` / `.tox` is as it was.
"""

import errno
import os
import shutil
import stat
import sys
import time
from pathlib import Path

WAIT_S = 3.0  # how long a refused removal is tried again before the build stops

# Refusals that can go away by themselves: access denied, sharing violation, lock
# violation, folder not empty (a file inside is still held).
_HELD_WINERRORS = {5, 32, 33, 145}


class WorkingFolderLocked(RuntimeError):
    """The previous build's working folder or .toc could not be removed."""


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


def clear(path: Path, artifact: str):
    """Remove `path` (the previous build's working folder or .toc) if it is there.
    `artifact` ("clock.toe") is named in the error. Raises WorkingFolderLocked."""
    path = Path(path)
    deadline = time.monotonic() + WAIT_S
    pause = 0.05
    while True:
        try:
            if not os.path.lexists(path):
                return
            _remove(path)
            return
        except FileNotFoundError:
            return
        except OSError as e:
            if _held(e) and time.monotonic() < deadline:
                time.sleep(pause)
                pause = min(pause * 2, 0.5)
                continue
            raise WorkingFolderLocked(_locked(path, artifact, e)) from e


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
