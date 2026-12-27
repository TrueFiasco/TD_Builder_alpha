"""The how-to skill's files, by name, for a client that cannot load skills (ticket 307).

The skill ``Agents/td-builder-howto/`` is a short SKILL.md and a file beside it
for each subject. A client that loads skills reads them from its own skills
folder, where ``scripts/install_skills.py`` copied them. A client that cannot
has only the server, so ``get_expert_prompt(skill_file=...)`` returns the same
files from the repo's folder.

One list for the lint, the installer and the server: the names are what
``skill_files()`` in ``scripts/skill_lint.py`` lists, loaded from that file.
This module has no listing of its own and the repo holds no second copy of a
file, so what the installer would copy is what the server sends.

Pure names and file text: the answers (the whole file, or one part of a long
one) are built by mcp_server.py, which owns the answer budget.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Callable, List

SKILL = "td-builder-howto"   # the folder under Agents/, and the skill's name
LIST = "list"                # the skill_file value that asks for the names

# The lint is code of this checkout, beside the server's own.
_LINT_FILE = Path(__file__).resolve().parents[2] / "scripts" / "skill_lint.py"
_LINT_MODULE = "_td_builder_skill_lint"


class SkillFilesUnavailable(Exception):
    """The skill's files cannot be listed or read; the message says why."""


def lister() -> Callable[[Path], List[str]]:
    """``skill_files`` of scripts/skill_lint.py, the function the installer copies by."""
    module = sys.modules.get(_LINT_MODULE)
    if module is None:
        try:
            spec = importlib.util.spec_from_file_location(_LINT_MODULE, str(_LINT_FILE))
            module = importlib.util.module_from_spec(spec)
            sys.modules[_LINT_MODULE] = module   # its dataclasses look their module up
            spec.loader.exec_module(module)
        except Exception as e:
            sys.modules.pop(_LINT_MODULE, None)
            raise SkillFilesUnavailable(
                "scripts/skill_lint.py, which lists a skill's files, could not be "
                f"loaded ({type(e).__name__}: {e})") from e
    return module.skill_files


def names(skill_dir: Path) -> List[str]:
    """The skill's files as the installer lists them: sorted, relative, with ``/``."""
    if not Path(skill_dir).is_dir():
        raise SkillFilesUnavailable(
            f'the "{SKILL}" skill folder (Agents/{SKILL}) is not in this install')
    return lister()(Path(skill_dir))


def text(skill_dir: Path, name: str) -> str:
    """The text of the skill's file ``name``: the file's own bytes, read as UTF-8, with
    its line ends as they are. Only a name of ``names(skill_dir)`` is opened, so no
    path leaves the folder and no file the installer skips is sent."""
    if not isinstance(name, str) or name not in names(skill_dir):
        raise SkillFilesUnavailable(f'{name!r} is not a file of the "{SKILL}" skill')
    try:
        return (Path(skill_dir) / name).read_bytes().decode("utf-8")
    except UnicodeDecodeError as e:
        raise SkillFilesUnavailable(
            f"{name} is not UTF-8 text, so it cannot be sent as an answer") from e
    except OSError as e:
        raise SkillFilesUnavailable(f"{name} could not be read ({type(e).__name__})") from e
