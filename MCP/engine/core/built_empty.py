"""Components TouchDesigner fills when it makes one, and a build writes empty (ticket 249).

TouchDesigner puts operators into a new Button, Slider, Field, Table, Animation and Time COMP:
the label, the knob, the tables of the keys, the Out op. A build writes the component and what
the design lists inside it. One of these that lists nothing is empty in the built file and
stays so when it opens: a panel shows a bare rectangle, and a wire from its ``out1`` is dropped
without an error (read in TouchDesigner 2025.33550). Both tools say it, and name what works in
its place.

``KINDS`` says what a new one holds, read from components that TouchDesigner 2025.33550 made
and saved. The palette widgets come from the palette list (``component_registry``). Not meant
is a Geometry, Camera or Light COMP: a new one holds something too, but is there to be filled.
A Bone COMP is built empty as well, which neither tool says yet.

The Annotate COMP is a case of its own (ticket 282). What it shows, and its parameters with a
capital letter (``Titletext``, ``Bodytext``, ``Mode``, ``Backcolorr`` ..., which the KB lists
like built-in ones), come with a clone of TouchDesigner's own component. A build writes no
``clone`` line, so the component is empty and the lines of these parameters are skipped when
the file opens (read in 2025.33550: a warning in the log, none on the component). With a
``clone`` in the design both arrive.

  ``left_empty(node)``
      which of these types a component is, when nothing is inside it and nothing fills it.
  ``findings(design)``
      what both tools warn about: one sentence per type, which names the components.
  ``notes(design)``
      the sentence about the Annotate COMPs, one for all of them: which are empty, and which
      of the values given to them are lost. ``findings`` holds it too.
  ``no_output(kind, ...)``
      the same about a wire out of one, for the sentence that refuses it (core/wires.py
      ``no_out_ops``). "Add an Out op inside it" is no help: that one carries nothing.
"""
from __future__ import annotations

import re
from typing import Dict, List, NamedTuple, Optional, Tuple

from . import component_registry as _registry
from . import custom_pars as _custom_pars
from . import design as _design
from . import param_names as _names
from .operator_flags import _listed

CODE = "COMPONENT_BUILT_EMPTY"         # td_validate's
WIDGETS_IN = "UI/Basic Widgets"        # the palette folder of the widgets


class Kind(NamedTuple):
    """``puts``: what TouchDesigner puts into a new one. ``shown``: the palette widget the
    sentences write out, when the palette list has it. ``mouse``: the panel values that say
    what is done with it, for a panel that is used with the mouse. ``other``: an operator that
    does the job as it is built. ``wired``: whether that one has an output for a wire."""
    puts: str
    shown: str = ""
    mouse: str = ""
    other: str = ""
    wired: bool = False


KINDS: Dict[str, Kind] = {
    "button": Kind("a label, an output 'out1'", "buttonToggle", mouse="state"),
    "slider": Kind("a knob, a label, an output 'out1'", "sliderVert", mouse="u v"),
    # "Field COMP deprecated build 2022.24200, use Text COMP" (the KB's page of it)
    "field": Kind("the text it shows, an output 'out1'", "fieldString", other=(
        "use a Text COMP: it replaced the Field COMP and needs nothing inside")),
    "table": Kind("the tables that describe its cells, an input 'in1'", other=(
        "use a Table DAT, if it is for rows of data"), wired=True),
    "animation": Kind("the tables of its keys, an input 'in', an output 'out'"),
    "time": Kind("the operators of its clock"),
}


def left_empty(comp: dict, listed: Optional[dict] = None) -> str:
    """The type, as a key of ``KINDS``, of a component that a build leaves empty: the design
    lists nothing inside it, and nothing fills it when the file opens. "" for any other one.
    ``listed`` as in ``design.merged_params``."""
    from .wires import filled_elsewhere     # which asks this module too
    kind = _design.base_type(comp).lower()
    ops, _, nested = _design.children(comp)
    return kind if (kind in KINDS and not ops and not nested
                    and not filled_elsewhere(comp, listed)) else ""


def clones_nothing(node: dict, clone) -> bool:
    """A Button or Slider COMP whose ``clone`` names TouchDesigner's own, as a new one has it.
    Read in 2025.33550, as an expression and as a path: the parameter finds its master, and
    the component stays empty when the file opens. The clone of another master was not read,
    nor one of the other four types. No rule for every type: it does fill an Annotate COMP."""
    kind = KINDS.get(_design.base_type(node).lower())
    return bool(kind and kind.mouse) and "defaultcomps" in str(clone).lower()


class Widget(NamedTuple):
    name: str
    others: List[str]       # ... that have the same output
    out: str
    family: str

    def reference(self, name: str) -> str:
        """The operator to write in place of ``name``, and which other widgets there are."""
        return (f'{{"name": "{name}", "palette": "{self.name}"}}'
                + (f" (or {', '.join(self.others)})" if self.others else ""))


def widget(kind: str) -> Optional[Widget]:
    """The palette widget that is a working one of that type: of those in the palette's own
    folder that are called by the type (``sliderVert``, ``buttonToggle``) the one ``KINDS``
    shows, else the first. None for a type that has none, and without the palette list."""
    listed = (_registry.load_registry().get("components") or {}).items()
    path = re.compile(rf"{re.escape(WIDGETS_IN)}/{kind}[A-Z0-9]\w*\.tox")
    outs = {name: _registry.connectors(spec)["outputs"][:1] for name, spec in listed
            if path.fullmatch(str(spec.get("tox_path") or "").replace("\\", "/"))}
    names = sorted(name for name in outs if outs[name])
    if not names:
        return None
    shown = KINDS[kind].shown if KINDS[kind].shown in names else names[0]
    return Widget(shown, [n for n in names if n != shown and outs[n] == outs[shown]],
                  outs[shown][0]["name"], outs[shown][0]["family"])


def _a(kind: str) -> str:
    return f"a{'n' if kind[0] in 'aeiou' else ''} {kind.capitalize()} COMP"


def _panel_chop(kind: str, name: str) -> str:
    return f"a Panel CHOP beside it (\"component\": \"{name}\", \"select\": \"{KINDS[kind].mouse}\")"


def _sentence(kind: str, paths: List[str], cloned: bool) -> str:
    new, name, working = KINDS[kind], paths[0].rpartition("/")[2], widget(kind)
    ways = [f"use the palette's widget instead, {working.reference(name)}: its output is "
            f"'{working.out}', and its parameters (label, size) are set after the build"
            ] if working else []
    if new.mouse:
        ways.append("list inside it what it should show: a Text COMP with \"clickthrough\": "
                    "true is a label")
    elif not working:
        ways += ["list those inside it", "make one in TouchDesigner, save it as a .tox and give "
                 "that file in \"external_tox\""]
    if new.other:
        ways.append(new.other)
    said = [f"{_listed(paths)} ({kind.capitalize()} COMP) will be empty: TouchDesigner fills "
            f"{_a(kind)} itself when it makes one ({new.puts}), but the build writes only what "
            f"the design lists."]
    if cloned:
        said.append("A \"clone\" parameter does not fill one when the file opens.")
    said += [f"Or {way}." if i else f"{way[0].upper()}{way[1:]}." for i, way in enumerate(ways)]
    if new.mouse:
        said.append(f"What the mouse does on it is read without any of this: op('{name}').panel."
                    f"{new.mouse.split()[0]}, or {_panel_chop(kind, name)}.")
    return " ".join(said)


def findings(design) -> List[str]:
    """One sentence for each type of ``design`` (``design.read``) that a build leaves empty,
    at every depth. A warning, never an error: an empty button is a place to click on."""
    found: Dict[str, Tuple[List[str], List[bool]]] = {}
    for node in design.in_design_order():
        # its children may also be written elsewhere: the "parent" form of a .tox
        kind = left_empty(node.raw, node.listed) \
            if node.family == "COMP" and not node.children() else ""
        if kind:
            paths, cloned = found.setdefault(kind, ([], []))
            paths.append(node.rel_path)
            cloned.append(clones_nothing(node.raw, _design.value_of(node.params, "clone")))
    return [_sentence(kind, paths, any(cloned))
            for kind, (paths, cloned) in found.items()] + notes(design)


NOTE = "COMP:annotate"      # its token


def _lost_values(node) -> List[str]:
    """The parameters given to an Annotate COMP that only its clone would bring, as the
    design writes them: those TouchDesigner spells with a capital letter, as every custom
    parameter, but for those the design declares itself (``customPars``)."""
    params, own = node.params_or_none() or {}, {
        str(name).lower() for name in _custom_pars.declared_names(node.raw)}
    given_lower, lost = {str(name).lower() for name in params}, []
    for name in params:
        try:
            code = str(_names.written_name(NOTE, NOTE, name, given_lower))
        except (OSError, ValueError, ImportError):      # no KB to ask
            code = str(name)
        if code[:1].isupper() and not {code.lower(), str(name).lower()} & own:
            lost.append(str(name))
    return lost


def notes(design) -> List[str]:
    """What a build of the Annotate COMPs of ``design`` loses, in one sentence."""
    from .wires import filled_elsewhere     # which asks this module too
    empty, lost = [], []
    for node in design.in_design_order():
        if node.family != "COMP" or _design.base_type(node.raw).lower() != "annotate" \
                or filled_elsewhere(node.raw, node.listed):
            continue
        ops, _, nested = _design.children(node.raw)
        if not (ops or nested or node.children()):
            empty.append(node.rel_path)
        names = _lost_values(node)
        if names:
            shown = ", ".join(f'"{n}"' for n in names[:5])
            more = f" and {len(names) - 5} more" if len(names) > 5 else ""
            lost.append(f"{shown}{more} of '{node.rel_path}'")
    said = []
    if empty:
        said.append(f"{_listed(empty)} (Annotate COMP) will be empty: TouchDesigner fills an "
                    f"Annotate COMP itself when it makes one (the title, the text, the "
                    f"parameters for them), but the build writes only what the design lists.")
    if lost:
        more = f", and {len(lost) - 3} more such components" if len(lost) > 3 else ""
        said.append(f"Lost in the built file: {'; '.join(lost[:3])}{more}. An Annotate COMP has "
                    f"these parameters only with what TouchDesigner puts into it.")
    if said:
        said.append("Put the words in a Text DAT beside it (\"content\"), or make the note in "
                    "TouchDesigner, save it as a .tox and give that file in \"external_tox\".")
    return [" ".join(said)] if said else []


def design_findings(builder_json, as_tox: bool = False) -> List[str]:
    """td_validate's half: ``findings`` of a builder-shape design."""
    return findings(_design.read(builder_json, as_tox=as_tox))


def no_output(kind: str, comp: str, written: str) -> str:
    """Why the component ``comp`` of that type, with nothing listed inside it, is no source,
    and what is. ``written``: its name as the wire gives it."""
    new, name, working = KINDS[kind], comp.rpartition("/")[2], widget(kind)
    if working:
        way = (f"Use the palette's widget instead, {working.reference(name)}, and wire from its "
               f"Out op, a {working.family}: \"from\": \"{written}/{working.out}\".")
    else:
        way = (f"List what makes its data inside '{comp}' as well, e.g. \"operators\": "
               f"[{{\"name\": \"lfo1\", \"type\": \"lfo\", \"family\": \"CHOP\"}}, "
               f"{{\"name\": \"out1\", \"type\": \"out\", \"family\": \"CHOP\", "
               f"\"inputs\": [\"lfo1\"]}}], and wire from that: \"from\": \"{written}/out1\".")
    other = (f"wire from {_panel_chop(kind, name)}" if new.mouse else
             new.other if new.wired else "")    # a Text COMP is no source either
    return (f"TouchDesigner fills {_a(kind)} itself when it makes one, but the build writes only "
            f"what the design lists, so '{comp}' is empty and has no output. An Out op added "
            f"alone would carry nothing. {way}" + (f" Or {other}." if other else ""))
