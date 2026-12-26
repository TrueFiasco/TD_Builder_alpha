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

The Annotate COMP is a case of its own (ticket 282): with its inside it loses the values given
to it as well. What is said of one is in ``core/annotate.py``.

An FBX, glTF In and USD COMP (``MODELS``, ticket 317) make what is inside them from the model
file they name, and only when their Import parameter is pulsed. A build writes the name of the
file and nothing inside. Read in 2025.33550: a built file with one of each, the models beside
it, stays empty (0 operators at once and 20 s later, no error, no warning), the glTF In COMP
also with Auto Import on. A pulse on Import fills each one, and saved, it stays filled.

  ``left_empty(node)``
      which of these types a component is, when nothing is inside it and nothing fills it.
  ``waits_for_import(node)``
      the same of a model component that names a file: it stays empty until Import is pulsed.
  ``findings(design)``
      what both tools warn about: one sentence per type, which names the components, and
      what ``annotate.findings`` says.
  ``no_output(kind, ...)``
      the same about a wire out of one, for the sentence that refuses it (core/wires.py
      ``no_out_ops``). "Add an Out op inside it" is no help: that one carries nothing.
"""
from __future__ import annotations

import re
from typing import Dict, List, NamedTuple, Optional, Tuple

from . import annotate as _annotate
from . import component_registry as _registry
from . import design as _design
from . import operator_flags as _flags      # as a module: it loads this one (by way of wires)
from . import param_values as _values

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


# The components that make the operators of a model from a file, and only when "imp" is
# pulsed: Import, a pulse in the KB of all three. As a new one has it, the glTF In COMP has
# Auto Import ("autoimport") on, and it did not import either (read in 2025.33550).
MODELS: Dict[str, str] = {"fbx": "FBX COMP", "gltfin": "glTF In COMP", "usd": "USD COMP"}
_AUTO = {"gltfin": ', also with Auto Import ("autoimport") on, as a new one has it'}


def left_empty(comp: dict, listed: Optional[dict] = None) -> str:
    """The type, as a key of ``KINDS``, of a component that a build leaves empty: the design
    lists nothing inside it, and nothing fills it when the file opens. "" for any other one.
    ``listed`` as in ``design.merged_params``."""
    from .wires import filled_elsewhere     # which asks this module too
    kind = _design.base_type(comp).lower()
    ops, _, nested = _design.children(comp)
    return kind if (kind in KINDS and not ops and not nested
                    and not filled_elsewhere(comp, listed)) else ""


def waits_for_import(comp: dict, listed: Optional[dict] = None) -> str:
    """The type, as a key of ``MODELS``, of a model component that names a file and that a
    build leaves empty: the design lists nothing inside it, and no ``.tox`` or clone fills it.
    "" for any other one, and for one with no file: nothing waits for a pulse there. The file
    may be given under any name the build writes as ``file``, such as the KB's label
    "fbxfile" (``param_names.codes_given``)."""
    from .param_names import codes_given
    from .wires import filled_elsewhere     # which asks this module too
    kind = _design.base_type(comp).lower()
    ops, _, nested = _design.children(comp)
    if kind not in MODELS or ops or nested or filled_elsewhere(comp, listed):
        return ""
    try:
        params = _design.merged_params(comp, listed)
    except ValueError:      # a parameter key that is not an object: the build refuses it
        return ""
    file = _design.value_of(params, "file", codes_given(params, f"COMP:{kind}"))
    return "" if _values.is_empty(_values.plain(file)) else kind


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
    said = [f"{_flags._listed(paths)} ({kind.capitalize()} COMP) will be empty: TouchDesigner fills "
            f"{_a(kind)} itself when it makes one ({new.puts}), but the build writes only what "
            f"the design lists."]
    if cloned:
        said.append("A \"clone\" parameter does not fill one when the file opens.")
    said += [f"Or {way}." if i else f"{way[0].upper()}{way[1:]}." for i, way in enumerate(ways)]
    if new.mouse:
        said.append(f"What the mouse does on it is read without any of this: op('{name}').panel."
                    f"{new.mouse.split()[0]}, or {_panel_chop(kind, name)}.")
    return " ".join(said)


def _model_sentence(kind: str, paths: List[str]) -> str:
    """Of model components: what was read to fill them, and nothing more."""
    return (f"{_flags._listed(paths)} ({MODELS[kind]}) will be empty when the file opens: the "
            f"build writes the name of its model file, and TouchDesigner makes the operators of "
            f"the model inside only when its Import parameter (\"imp\") is pulsed"
            f"{_AUTO.get(kind, '')}. Open the project with the file in its place, pulse Import "
            f"once and save: saved, it stays filled. Import also writes a folder TDImportCache "
            f"beside the project.")


def findings(design) -> List[str]:
    """One sentence for each type of ``design`` (``design.read``) that a build leaves empty,
    at every depth, in the order the design gives them. A warning, never an error: an empty
    button is a place to click on, and a model may be imported once the file is open."""
    found: Dict[str, Tuple[List[str], List[bool]]] = {}
    for node in design.in_design_order():
        kind = ((left_empty(node.raw, node.listed) or waits_for_import(node.raw, node.listed))
                if node.family == "COMP" else "")
        if kind:
            paths, cloned = found.setdefault(kind, ([], []))
            paths.append(node.rel_path)
            cloned.append(kind in KINDS
                          and clones_nothing(node.raw, _design.value_of(node.params, "clone")))
    return [_model_sentence(kind, paths) if kind in MODELS else _sentence(kind, paths, any(cloned))
            for kind, (paths, cloned) in found.items()] + _annotate.findings(design)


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
