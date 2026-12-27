"""An Annotate COMP is built empty, and both tools say so (ticket 282).

A note shows nothing of its own. Its title, its text and its parameters with a capital letter
(``Titletext``, ``Bodytext``, ``Mode``, ``Backcolorr`` ..., which the KB lists like built-in
ones) come with a clone of TouchDesigner's own component. A build writes no line that asks for
the clone, so the component is empty and the lines of these parameters are skipped when the file
opens: no error, a warning in the log alone (read in TouchDesigner 2025.33550).

Why the build does not write the lines TouchDesigner saves with a note: a file with seven notes
was loaded and read. In the five that held all these lines, and no ``customPars``, every value
arrived and was shown. The next file, the same seven notes and two more, crashed TouchDesigner
while it loaded. The cause is not known, so the build adds no such line of its own. A ``clone``
the design gives is written, as any parameter is.

Read as well: the clone alone shows no text and its inside reports errors; with
``parentshortcut`` other errors stay. Without an error were the notes that also had the lines
of the extension (``ext0object`` ...), so only one with all three is passed over in silence.
Names declared in ``customPars`` hold their value and show nothing.

  ``findings(design)``
      what both tools say, one sentence for all notes: which are empty, which hold a clone that
      is not whole, which of the values given are lost, and which names are no parameter of
      a note at all. ``built_empty.findings`` holds it.

The size of a note, and that one overlaps nothing, is in ``core/node_layout.py``.
"""
from __future__ import annotations

from typing import List, Tuple

from . import custom_pars as _custom_pars
from . import design as _design
from . import operator_flags as _flags      # as a module: see built_empty
from . import param_names as _names
from . import param_values as _values
from .node_layout import NOTE

_MASTER = "op.tdannotate"           # TouchDesigner's own, in an expression


def _lost_values(node) -> Tuple[List[str], List[str]]:
    """The values given to a note that only its clone would bring, as the design writes them:
    those TouchDesigner spells with a capital letter, but for what ``customPars`` declares.
    Apart from them the names in capitals that the KB does not list for a note, each with the
    one it is a misspelling of."""
    params, own = node.params_or_none() or {}, {
        str(name).lower() for name in _custom_pars.declared_names(node.raw)}
    given_lower, lost, unknown = {str(name).lower() for name in params}, [], []
    try:
        listed = _names.codes_of(NOTE)
    except (OSError, ValueError, ImportError):          # no KB to ask
        listed = {}
    capitals = [code for codes in listed.values() for code in codes if code[:1].isupper()]
    for name in params:
        try:
            code = str(_names.written_name(NOTE, NOTE, name, given_lower))
        except (OSError, ValueError, ImportError):      # no KB to ask
            code = str(name)
        if code[:1].isupper() and not {code.lower(), str(name).lower()} & own:
            if not listed or code.lower() in listed:
                lost.append(str(name))
            else:
                near = _design.near_key(str(name), capitals)
                unknown.append(f"\"{name}\" of '{node.rel_path}'"
                               + (f" (did you mean \"{near}\"?)" if near else ""))
    return lost, unknown


def _more(names: List[str], most: int, what: str) -> str:
    return f" and {len(names) - most} more{what}" if len(names) > most else ""


def findings(design) -> List[str]:
    """What a build of the Annotate COMPs of ``design`` loses, in one sentence."""
    from .wires import filled_elsewhere     # which asks built_empty, and that one asks here
    empty, cloned, shortcut, lost, unknown = [], [], [], [], []
    for node in design.in_design_order():
        if node.family != "COMP" or _design.base_type(node.raw).lower() != "annotate":
            continue
        params = node.params_or_none() or {}
        if _MASTER in str(_design.value_of(params, "clone")).lower():
            if _values.is_empty(_design.value_of(params, "parentshortcut")):
                cloned.append(node.rel_path)
            elif _values.is_empty(_design.value_of(params, "ext0object")):
                shortcut.append(node.rel_path)
            continue
        if filled_elsewhere(node.raw, node.listed):
            continue
        ops, _wires, nested = _design.children(node.raw)
        if not (ops or nested or node.children()):
            empty.append(node.rel_path)
        names, no_names = _lost_values(node)
        unknown += no_names
        if names:
            lost.append(", ".join(f'"{n}"' for n in names[:5]) + _more(names, 5, "")
                        + f" of '{node.rel_path}'")
    said = []
    if empty:
        said.append(f"{_flags._listed(empty)} (Annotate COMP) will be empty and show no text: "
                    f"TouchDesigner fills an Annotate COMP when it makes one, and the build "
                    f"writes only what the design lists.")
    if cloned:
        said.append(f"{_flags._listed(cloned)} (Annotate COMP) will show no text: \"clone\" without "
                    f"the other lines TouchDesigner saves with it does not make it whole, and "
                    f"its inside reports errors. Leave \"clone\" out.")
    if shortcut:
        said.append(f"{_flags._listed(shortcut)} (Annotate COMP) will not be whole: with "
                    f"\"clone\" and \"parentshortcut\" and no extension its inside reports errors. Whether it "
                    f"shows its text was not checked in TouchDesigner. Leave \"clone\" and "
                    f"\"parentshortcut\" out.")
    if lost:
        said.append(f"Lost in the built file: {'; '.join(lost[:3])}"
                    f"{_more(lost, 3, ' such components')}. An Annotate COMP has these "
                    f"parameters only with what TouchDesigner puts into it.")
    if unknown:
        said.append(f"The knowledge base lists no such parameter of an Annotate COMP: "
                    f"{', '.join(unknown[:3])}{_more(unknown, 3, '')}.")
    if said:
        said.append("Put the words in a Text DAT beside it (\"content\"), or make the note in "
                    "TouchDesigner once the file is open.")
    return [" ".join(said)] if said else []
