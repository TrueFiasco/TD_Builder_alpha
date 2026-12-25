"""The name of a project, and the file it becomes: the one rule (ticket 271).

A build writes ``<name>.toe`` or ``<name>.tox``, the unpacked project and its record into the
output folder, and the guard for a person's files (``execution/output_guard.py``) keeps what it
finds there. A name with a folder in it led the build to another place than the guard looked
at: ``shows/clock`` replaced a person's ``shows/clock.toe`` without a copy. So a name is the
name of the file alone, and what is more than that is refused, never cut to its last part: the
folder belongs into ``output_dir``.

Who asks: ``design_build.run_build`` for the td_build_project tool and the command line, before
it makes the output folder, and both builders, which a script can call with a name of its own.
td_validate is not given the name.
"""
import re
from typing import Optional, Tuple

ENDINGS = (".toe", ".tox")

_DRIVE = re.compile(r"^[A-Za-z]:")
_SEPARATOR = re.compile(r"[/\\]")
# What Windows takes in no file name. A project is opened there and on macOS, so the rule is
# the same wherever it is built.
_NOT_TAKEN = re.compile(r'[<>:"|?*\x00-\x1f]')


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
