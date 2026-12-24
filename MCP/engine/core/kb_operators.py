"""The KB's list of operators, read once for a process (ticket 178).

``KB/operators.json`` is 36 MB: a parse takes a second of processor time and more, and for a
moment some 340 MB of memory. Four modules of the engine take a table of their own out of
its list of operators:

  ``core/operator_registry.py``             the operators and parameters td_validate knows
  ``validation/grounding_validator.py``     the family an operator name belongs to
  ``core/op_types.py``                      the token the build writes for a name, and the
                                            operators TouchDesigner retired (ticket 278)
  ``core/input_limits.py``                  the operator type a token stands for

``entries(path)`` gives them that list: the first call reads the file, keeps the texts the
four need (a tenth of the file) and lets the rest go; every later call gets the same list,
until the file on disk is another one. What is kept is texts in tuples, so no reader can
change what another one gets. A reader makes its own objects from it.

Not from here: the whole parsed file (``param_names.load_kb``), the starting values
(``starting_values.py``) and the menu lists (``menu_index.py``), which other fields hold.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple, Optional, Tuple


class KbParameter(NamedTuple):
    """One parameter as the KB describes it."""
    code: str
    display_name: str
    description: str
    section: str
    former_names: Tuple[str, ...]       # names TouchDesigner had for it before


class KbOperator(NamedTuple):
    """One entry of the KB's list. A text it lacks is empty; without a build token or a
    class it has None there."""
    type: Optional[str]                 # "operator"
    name: str                           # "Noise CHOP"
    family: str
    summary: str
    build_token: Optional[str]          # "CHOP:noise", what TouchDesigner saves
    python_class: Optional[str]         # "noiseCHOP_Class"
    parameters: Tuple[KbParameter, ...]
    lifecycle: Optional[str] = None     # "renamed", "replaced", "deprecated": retired
    successor: Optional[str] = None     # "Force Radial POP", the KB's name of what replaced it


# The list last read, with the path, time and size of its file.
_kept: Optional[Tuple[tuple, Tuple[KbOperator, ...]]] = None


def _read(path: Path) -> Tuple[KbOperator, ...]:
    # Bytes, decoded in one go: read as text, 36 MB take half as long again.
    data = json.loads(path.read_bytes().decode("utf-8"))
    return tuple(
        KbOperator(
            o.get("type"), o.get("name", ""), o.get("family", ""), o.get("summary", ""),
            o.get("build_token"), o.get("python_class"),
            tuple(KbParameter(p.get("code", ""), p.get("display_name", ""),
                              p.get("description", ""), p.get("section", ""),
                              tuple(p.get("former_names") or ()))
                  for p in o.get("parameters", [])),
            o.get("lifecycle"), o.get("successor"))
        for o in data.get("operators", []))


def entries(path=None) -> Tuple[KbOperator, ...]:
    """The operator list of ``KB/operators.json``, or of the file at ``path``. Raises what
    reading and parsing raise (OSError, ValueError); a file that raised is read again."""
    global _kept
    if path is None:
        from paths import KB_OPERATORS as path  # lazy: repo-root module
    path = Path(path)
    state = path.stat()
    key = (str(path), state.st_mtime_ns, state.st_size)
    kept = _kept
    if kept is None or kept[0] != key:
        _kept = kept = (key, _read(path))
    return kept[1]
