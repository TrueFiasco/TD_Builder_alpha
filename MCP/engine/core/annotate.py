"""An Annotate COMP is built as TouchDesigner saves one (ticket 282).

A note shows nothing of its own. Its title, its text and its parameters with a capital letter
(``Titletext``, ``Bodytext``, ``Mode``, ``Backcolorr`` ..., which the KB lists like built-in
ones) come with a clone of TouchDesigner's own component. Without the lines that ask for that
clone the component is empty, and the lines of these parameters are skipped when the file opens:
no error, a warning in the log alone.

``LINES`` are those lines: the nine in every Annotate COMP of a file TouchDesigner saved, and
``enablecloning``. All read in TouchDesigner 2025.33550, on files made for it:

  the nine and ``enablecloning``   the title, the text, the mode, the colours and the sizes
                                   arrive and are shown; no error
  the nine alone                   the inside arrives, every value given is lost
  ``clone`` alone                  the inside reports errors: it looks for ``parent.Annotate``
  with ``customPars``              the names declared take the place of all the others: the
                                   texts are lost and the inside reports errors

They stand first in the ``.parm`` file, as they did in the files that were read. A line the
design gives itself is kept.

  ``write(parts, folder)``
      the build's pass, once for both builders, after the last operator is written.
  ``findings(design)``
      what both tools say of a note that is NOT built whole: the design puts operators inside
      it, declares ``customPars`` on it, or switches off what fills it. ``built_empty.findings``
      holds these sentences.

The size of a note, and that one overlaps nothing, is in ``core/node_layout.py``.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional

from . import custom_pars as _custom_pars
from . import design as _design
from . import param_names as _names
from . import param_values as _values
from .node_layout import NOTE
from .operator_flags import _listed

# As TouchDesigner writes them; the first word is the parameter.
LINES = (
    "opviewer 288 ./annotation",
    "encloseops 273 on \"me.EncloseOPs if hasattr(me, 'EncloseOPs') else True\"",
    "includeinorder 0 on",
    "layerzone 49 belowgrid \"0 if hasattr(me, 'EncloseOPs') and me.EncloseOPs else 1\"",
    "ext0object 256 op.TDAnnotate.mod.AnnotateExt.AnnotateExt(me)",
    'ext0name 256 ""',
    "ext0promote 256 on",
    "parentshortcut 256 Annotate",
    "clone 49 \"\" \"op.TDAnnotate.op('annotate', includeUtility=True)\"",
    "enablecloning 0 on",
)
_CODES = tuple(line.split(None, 1)[0] for line in LINES)
_MASTER = "op.tdannotate"           # TouchDesigner's own, in an expression
_OFF = ("0", "off", "false", "no")
# One line of a .parm file: a quoted text in it may go on over several.
_ENTRY = re.compile(r'(?:"(?:\\.|[^"\\])*"|[^"\n])*\n', re.S)

WHOLE, ELSEWHERE, INSIDE, DECLARED, OFF = "whole", "elsewhere", "inside", "declared", "off"


def is_note(node) -> bool:
    return node.family == "COMP" and _design.base_type(node.raw).lower() == "annotate"


def built(node) -> str:
    """How an Annotate COMP of the design comes out: ``WHOLE`` with ``LINES``; ``ELSEWHERE``
    when something else fills it, which the design knows best; or what keeps it from it."""
    from .wires import is_reference     # which asks built_empty, and that one asks here
    raw, params = node.raw, node.params_or_none()
    if params is None or is_reference(raw):
        return ELSEWHERE

    def given(name):
        value = _values.plain(_design.value_of(params, name))
        if isinstance(value, dict) and not value.get("expr") and not value.get("expression"):
            return value.get("value", value)
        return value
    if not _values.is_empty(given("externaltox")):
        return ELSEWHERE
    clone = _design.value_of(params, "clone")
    own_master = _MASTER in str(clone).lower()
    ops, _wires, nested = _design.children(raw)
    inside = bool(ops or nested or node.children())
    declared = _custom_pars.has_custom_pars(raw)
    if not _values.is_empty(given("clone")) and (not own_master or inside or declared):
        return ELSEWHERE
    if inside:
        return INSIDE
    if declared:
        return DECLARED
    if str(given("enablecloning")).strip().lower() in _OFF \
            or (clone is not None and not own_master):
        return OFF
    return WHOLE


def whole_text(text: str) -> str:
    """``text``, the ``.parm`` file of a note, with ``LINES`` at its head: a line it has
    already stands there in place of ours."""
    if not (text.startswith("?\n") and text.endswith("?\n")):
        return text
    body, there, rest = text[2:-2], {}, []       # type: str, Dict[str, str], List[str]
    entries = _ENTRY.findall(body)
    if "".join(entries) != body:    # a quote with no end, which the builder does not write
        return text
    for entry in entries:
        code = entry.split(" ", 1)[0]
        if code in _CODES:
            there[code] = entry     # (written twice, the last one counts)
        else:
            rest.append(entry)
    head = [there.get(code, line + "\n") for code, line in zip(_CODES, LINES)]
    return "".join(["?\n", *head, *rest, "?\n"])


def write(parts, folder) -> int:
    """The build's pass: how many notes of the design (``parts``, from
    ``design_parts.settle``) were made whole in the working folder ``folder``."""
    wrote = 0
    for node in parts.design.walk() if parts is not None and folder is not None else ():
        if node.kind == "parent" or not is_note(node) or built(node) != WHOLE:
            continue
        path = Path(folder) / (node.path + ".parm")
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue                # the build's own check names a node that is missing
        path.write_bytes(whole_text(text).encode("utf-8"))
        wrote += 1
    return wrote


def _lost_values(node) -> List[str]:
    """The values given to a note that only its clone would bring, as the design writes
    them: TouchDesigner spells these names with a capital letter."""
    params = node.params_or_none() or {}
    given_lower, lost = {str(name).lower() for name in params}, []
    for name in params:
        try:
            code = str(_names.written_name(NOTE, NOTE, name, given_lower))
        except (OSError, ValueError, ImportError):      # no KB to ask
            code = str(name)
        if code[:1].isupper():
            lost.append(str(name))
    return lost


def _more(names: List[str], most: int, what: str) -> str:
    return f" and {len(names) - most} more{what}" if len(names) > most else ""


def findings(design) -> List[str]:
    """What a build loses of the Annotate COMPs of ``design``, one sentence per reason."""
    inside, declared, off = [], [], []
    for node in design.in_design_order():
        how: Optional[str] = built(node) if is_note(node) else None
        if how == DECLARED:
            declared.append(node.rel_path)
        elif how == OFF:
            off.append(node.rel_path)
        elif how == INSIDE:
            lost = _lost_values(node)
            if lost:
                inside.append(", ".join(f'"{n}"' for n in lost[:5]) + _more(lost, 5, "")
                              + f" of '{node.rel_path}'")
    said = []
    if inside:
        said.append(
            f"Lost in the built file: {'; '.join(inside[:3])}{_more(inside, 3, ' such components')}"
            f". An Annotate COMP has these parameters only with the inside TouchDesigner gives "
            f"it, and the design puts operators of its own there. List them beside it instead, "
            f"each with a \"position\" within the size of the note: it holds what it lies round.")
    if declared:
        said.append(
            f"{_listed(declared)} (Annotate COMP) will be empty and show no text: \"customPars\" "
            f"takes the place of the parameters TouchDesigner gives it. Leave \"customPars\" "
            f"out, and give \"Titletext\", \"Bodytext\" ... in \"parameters\" alone.")
    if off:
        said.append(
            f"{_listed(off)} (Annotate COMP) will be empty and show no text: the design switches "
            f"off what fills it. Leave \"clone\" and \"enablecloning\" out.")
    return said
