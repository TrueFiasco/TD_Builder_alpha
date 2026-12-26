"""The name of a project, the file it becomes, and the names beside it that are the build's
own: the one rule (tickets 271 and 295).

A build writes ``<name>.toe`` or ``<name>.tox``, the unpacked project and its record into the
output folder, and the guard for a person's files (``execution/output_guard.py``) keeps what it
finds there. A name with a folder in it led the build to another place than the guard looked
at: ``shows/clock`` replaced a person's ``shows/clock.toe`` without a copy. So a name is the
name of the file alone, and what is more than that is refused, never cut to its last part: the
folder belongs into ``output_dir``.

A build that links the DATs to files (``design.linked``) puts the text of a DAT into the file the design names,
last of all. With the name of the built file, or of what the build writes beside it for itself
(``own_names``), the text stood in its place, and the answer said SUCCESS (ticket 295).

Who asks: ``design_build.run_build`` for the td_build_project tool and the command line, before
it makes the output folder, and both builders, which a script can call with a name of its own.
The guard asks for each linked file (``OutputGuard.refuses``). td_validate is not given the
name: it refuses what every build refuses, the record, and says of the other names which build
refuses them (``core/dat_files.py``).
"""
import posixpath
import re
from typing import Optional, Tuple

ENDINGS = (".toe", ".tox")
# Where the builds into a folder note what they wrote there (output_guard.py).
RECORD_NAME = ".td_builder_written.json"

_DRIVE = re.compile(r"^[A-Za-z]:")
_SEPARATOR = re.compile(r"[/\\]")
# What Windows takes in no file name. A project is opened there and on macOS, so the rule is
# the same wherever it is built.
_NOT_TAKEN = re.compile(r'[<>:"|?*\x00-\x1f]')


# The names Windows keeps for devices, with any ending and in any folder.
_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9\u00b9\u00b2\u00b3])$",
                     re.IGNORECASE)


def device(rel) -> Optional[str]:
    """The part of the path ``rel`` that Windows takes for a device, without its ending, or
    None: ``NUL`` for ``NUL``, ``aux`` for ``aux/a.txt``, ``com1`` for ``d/com1.glsl``."""
    names = (part.split(".")[0].rstrip(" ") for part in _SEPARATOR.split(str(rel)))
    return next((name for name in names if _DEVICE.match(name)), None)


def own_names(project: str) -> Tuple[str, ...]:
    """What the builds of ``project`` write into the output folder for themselves, its ``.toe``
    and its ``.tox`` alike, for the two are one project: the built file; the unpacked project
    and its list; the folder a build at work writes into (``working_folder.fresh``); the file
    before while the new one is made (``output_guard.set_aside``); the list of the components it
    loads."""
    files = [f"{project}{ending}" for ending in ENDINGS]
    return (*files, *(f"{file}{more}" for file in files for more in (".dir", ".toc", ".new")),
            *(f".{file}.previous" for file in files), f"{project}.components.md")


# A file name has 255 characters at most, and each of these is one.
LONGEST = 255 - max(map(len, own_names("")))


def given(name) -> Optional[str]:
    """The name as text, or None for one that is not given: ``None``, or nothing but blanks."""
    return None if name is None or not str(name).strip() else str(name)


def problem(name) -> Optional[str]:
    """The refusal of a name that no file in the output folder can have, or None."""
    name = given(name)
    if name is None:
        return None
    if _DRIVE.match(name) or _SEPARATOR.search(name) or name in (".", ".."):
        parts = [p for p in _SEPARATOR.split(_DRIVE.sub("", name)) if p.strip(". ")]
        alone = f": '{_legal(without_ending(parts[-1])[0])}'" if parts else ""
        more = "names a drive" if _DRIVE.match(name) else "has a folder in it"
        return (f"The project name '{name}' {more}, and a build writes into its output folder "
                f"only. Give the folder as output_dir and the name of the file alone as "
                f"project_name{alone}.")
    found = list(dict.fromkeys(_NOT_TAKEN.findall(name)))
    if found:
        shown = [repr(c) for c in found[:5]]
        said = " or ".join([", ".join(shown[:-1]), shown[-1]] if len(shown) > 1 else shown)
        return (f"The project name '{name}' cannot contain {said}, which Windows takes in no "
                f"file name. Name it '{_legal(name)}'.")
    long = len(without_ending(name)[0].encode("utf-16-le", "surrogatepass")) // 2
    if long > LONGEST:
        return (f"The project name '{name[:30]}...' is {long} characters long, and the files a "
                f"build makes of it would have names no folder takes. Give a project_name of "
                f"{LONGEST} characters at most.")
    return None


def _legal(name: str) -> str:
    return _NOT_TAKEN.sub("_", name)


def without_ending(name: str) -> Tuple[str, Optional[str]]:
    """(``name`` without the ending of a built file, that ending or None). The build adds the
    ending itself, so ``fx.tox`` became ``fx.tox.tox``. One is taken off and no more, only
    these two (``set.v2`` stays whole), and only when it leaves a name."""
    stem, dot, end = str(name).rpartition(".")
    if dot + end.lower() in ENDINGS and stem.strip(". "):
        return stem, dot + end
    return str(name), None


# ---------------------------------------------------------------------------
# The file of a DAT (ticket 295)
# ---------------------------------------------------------------------------
def one_spelling(rel) -> str:
    """One text for every way to write one path below the output folder: ``./Text/a.txt`` and
    ``text\\a.txt`` are one file on Windows and macOS, and Windows takes ``a.txt.`` and
    ``a.txt `` for ``a.txt``. Elsewhere this says "the same" once too often."""
    return without_capitals("/".join(_plain(part) for part in _parts(rel)))


def without_capitals(name: str) -> str:
    """``name`` as Windows and macOS compare names, letter by letter."""
    return "".join(c.upper() if len(c.upper()) == 1 else c for c in name)


def _parts(rel) -> list:
    return posixpath.normpath(str(rel).replace("\\", "/")).split("/")


def _plain(part: str) -> str:
    return part.rstrip(". ") or part


def own_name(project: str, rel) -> Optional[str]:
    """The name of ``own_names(project)`` that the path ``rel`` below the output folder is, or
    lies in: ``glow.toe.dir`` for ``Glow.toe.dir/notes.txt``. None for any other path, and for a
    file of such a name in a folder below."""
    first = one_spelling(_parts(rel)[0])
    return next((name for name in own_names(project) if one_spelling(name) == first), None)


def whose(rel) -> Optional[str]:
    """The project whose builds write the path ``rel`` for themselves, or None: ``Glow`` for
    ``Glow.toe.dir/notes.txt``."""
    first = _plain(_parts(rel)[0])
    for name in own_names("\0"):
        before, after = name.split("\0")
        project = first[len(before):-len(after)]
        if project.strip(". ") and first.startswith(before) and first.lower().endswith(after):
            return project
    return None


def record_refused(dat: str, file, at=None) -> Optional[str]:
    """The refusal of the DAT ``dat`` when its ``file`` is the record of the folder, which every
    build writes whatever its name: td_validate's sentence and the build's. ``at``: the path as
    the disk has it, for the build."""
    if one_spelling(at or file) != one_spelling(RECORD_NAME):
        return None
    return (f"'{dat}' links '{file}', where every build notes what it wrote into that folder. "
            f"Give the DAT another file.")


def own_refused(dat: str, file, project: str, name: str, artifact: str, another: bool) -> str:
    """The build's refusal of a ``file`` that a build of ``project`` writes for itself as
    ``name`` (``own_name``). ``artifact``: the file this build makes. ``another``: another
    project_name helps."""
    what = ("which is the file this build writes" if one_spelling(file) == one_spelling(artifact)
            else f"and a build of '{project}' writes '{name}' itself")
    return (f"'{dat}' links '{file}', {what}. Give the DAT another file"
            + (", or the build another project_name." if another else "."))


def own_warning(dat: str, file) -> Optional[str]:
    """td_validate's sentence for such a ``file``, or None: the build of one name refuses the
    design, and it is not told the name."""
    project = whose(file)
    return project and (
        f"'{dat}' links '{file}', and a build with the project_name '{project}' writes "
        f"'{own_name(project, file)}' itself, so it refuses this design. Give the DAT another "
        f"file, or the build another project_name.")
