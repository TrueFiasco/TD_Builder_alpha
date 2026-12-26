"""The shader stages an operator does not run, and the ones it cannot do without (ticket 337).

A GLSL TOP comes with a pixel and a compute DAT and runs one of them; a GLSL Copy POP comes with
three and runs one, unless a method is on Custom Shader. The DAT of a stage nobody uses held
TouchDesigner's example, stood beside the operator and said nothing. TouchDesigner 2025.33550
runs without it and gives no message, so a build leaves it out and writes its parameter empty.

A stage is used when the operator runs it, or when the design has anything to do with its DAT: a
text for it, a parameter that names a DAT, a DAT of its name, or that name anywhere in the design
(a script, an expression, a wire). Where the build cannot tell which stage runs, both stay.
``"keep_helpers": true`` on an operator keeps all it comes with.

``left_out(...)``   the helper DATs of one operator a build leaves out: node_layout's
                    ``docked_children`` asks, and with it both builders and the layout
``flags(...)``      {slot: the flags} of each helper DAT: one TouchDesigner makes hidden is shown
                    when its stage runs
``emptied(tree)``   the stages a design leaves empty itself although the operator runs them:
                    (refusals, warnings), for ``design_parts.settle``, which both tools ask

What TouchDesigner says of each empty stage was read on files built for it (2025.33550). Of a
GLSL MAT, a GLSL COMP, a GLSL POP and a GLSL Advanced POP no stage can be left out.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from . import design as _design
from . import design_parts as _parts
from . import node_layout as _layout
from . import param_names as _names
from . import param_values as _values

KEEP = "keep_helpers"

# {menu: {its token: the ways to write it: in the menu's words, as one word, and by its place}};
# the first token is the one a new operator starts with. That a GLSL TOP runs its compute shader
# is decided in ``design_parts.runs_compute``.
_MODE = {"vertexpixel": ("vertexpixel", "vertex/pixelshader", "0"),
         "compute": ("compute", "computeshader", "1")}
_METHOD = {"default": ("default", "0"), "custom": ("custom", "customshader", "1")}
_TOP = {"pixel": ("mode", _MODE, "vertexpixel"), "compute": ("mode", _MODE, "compute")}
# {operator: {role: (the menu that says whether it runs, its words, the token that runs it)}}
_RUNS = {"TOP:glsl": _TOP, "TOP:glslmulti": _TOP,
         "POP:glslcopy": {"primCompute": ("primcomputemethod", _METHOD, "custom"),
                          "vertCompute": ("vertcomputemethod", _METHOD, "custom")}}

# {operator: {role: what TouchDesigner says when the stage runs and is empty}}
_ERRORS = {
    **dict.fromkeys(("TOP:glsl", "TOP:glslmulti"), {
        "pixel": "A pixel shader must be specified.",
        "compute": "No compute shader specified."}),
    "MAT:glsl": dict.fromkeys(("pixel", "vertex"),
                              "Both a vertex and a pixel shader must be specified."),
    "COMP:glsl": {"pixel": "Pixel Shader cannot be empty."},
    "POP:glslcopy": {"ptCompute": "Point Shader DAT not found"}}
_QUIET = {
    **dict.fromkeys(("POP:glsl", "POP:glsladv"), {
        "compute": "it runs no shader and passes its input through unchanged, and TouchDesigner "
                   "says nothing about it"}),
    "POP:glslcopy": {
        "primCompute": "TouchDesigner warns \"Primitive Shader DAT not found, reverting to "
                       "default shader\"",
        "vertCompute": "TouchDesigner warns \"Vertex Shader DAT not found, reverting to default "
                       "shader\""}}


def kept(op: dict) -> bool:
    """The design asks for every helper DAT of ``op``."""
    return _design.yes_or_no(op.get(KEEP)) is True


def _chosen(params: dict, codes: dict, menu: str, words: Dict[str, tuple]) -> Optional[str]:
    """The token ``menu`` is on, or None where nobody can tell (an expression, another word)."""
    if menu not in {codes.get(name, str(name).lower()) for name in params}:
        return next(iter(words))
    value = _values.plain(_design.value_of(params, menu, codes))
    if isinstance(value, dict):
        value = None if value.get("expr") or value.get("expression") else value.get("value")
    if isinstance(value, bool):
        return None
    word = "".join(str(value).lower().split())
    return next((token for token, ways in words.items() if word in ways), None)


def _runs(token: str, role: str, params: dict, codes: dict, compute: bool) -> Optional[bool]:
    """Whether an operator runs the stage ``role``; None where nobody can tell. ``compute``:
    it is written to run its compute shader."""
    if role not in _RUNS.get(token, {}):
        return True
    menu, words, wanted = _RUNS[token][role]
    chosen = "compute" if compute else _chosen(params, codes, menu, words)
    return None if chosen is None else chosen == wanted


def left_out(op: dict, name: str, token: str, op_specs, params: dict, codes: dict, beside,
             tree) -> Dict[int, str]:
    """{slot: the usual name} of the helper DATs of ``op``, called ``name``, that a build leaves
    out. ``params`` and ``codes`` as ``design.merged_params`` and ``param_names.codes_given``
    have them, ``beside`` the names on its level, ``tree`` the design (``design.read``)."""
    if token not in _RUNS or kept(op) or op.get("shader_dat") or "shader_dat" in params:
        return {}
    beside, found = beside or (), {}
    compute = _parts.runs_compute(name, op, op_specs, params, codes, beside)
    has_pixel = any(spec.get("role") == "pixel" for spec in op_specs)
    for slot, spec in enumerate(op_specs):
        role, usual = spec.get("role"), f"{name}{spec.get('suffix', '')}"
        given = _design.value_of(params, spec.get("host_param"), codes)
        if (_runs(token, role, params, codes, compute) is False
                and not _layout.link_value(given) and not _values.is_raw(given)
                and not _parts.is_text(_parts.docked_text(op, role, not has_pixel)[1])
                and usual not in beside and not tree.mentions(usual)):
            found[slot] = usual
    return found


def flags(op: dict, name: str, token: str, op_specs, params: dict, codes: dict,
          beside) -> Dict[int, str]:
    """{slot: the flags} of the helper DATs of ``op``; the arguments as for ``left_out``.
    TouchDesigner makes the compute DAT of a GLSL TOP and the two method DATs of a GLSL Copy POP
    hidden (``showDocked off``) and leaves them so when the operator runs them (read in
    2025.33550). A build knows the mode, so it shows the DAT that runs: without the unused pixel
    DAT the only shader there is would be out of sight."""
    compute = _parts.runs_compute(name, op, op_specs, params, codes, beside or ())
    found = {}
    for slot, spec in enumerate(op_specs):
        written, role = str(spec.get("flags") or "viewer 1"), spec.get("role")
        if role in _RUNS.get(token, {}) and _runs(token, role, params, codes, compute):
            written = written.replace(" showDocked off", "")
        found[slot] = written
    return found


def _is_emptied(given) -> bool:
    """The design writes the parameter empty; a plain "" is left to the build, which docks the
    helper (``param_values.is_empty``)."""
    if _values.is_raw(given):
        return not str(_values.plain(given)).strip()
    return isinstance(given, dict) and _values.is_empty(given)


def emptied(tree) -> Tuple[List[str], List[str]]:
    """(refusals, warnings): one sentence for each stage the design leaves empty and the operator
    runs, and one for a ``keep_helpers`` that is neither yes nor no."""
    specs, refused, warned = _layout.load_docked_specs(), [], []
    beside = {scope: {node.name for node in nodes} for scope, nodes in tree.scopes().items()}
    for node in tree.in_design_order():
        if node.is_container or node.is_palette:
            continue
        op, token = node.raw, _parts.written_token(node)
        if op.get(KEEP) is not None and _design.yes_or_no(op[KEEP]) is None:
            refused.append(f"'{node.rel_path}': \"{KEEP}\" must be true or false. true keeps every "
                           f"helper DAT TouchDesigner makes with the operator.")
        if token not in _ERRORS and token not in _QUIET:
            continue
        params = node.params_or_none() or {}
        codes = _names.codes_given(params, token)
        compute = _parts.runs_compute(node.name, op, specs[token], params, codes,
                                      beside.get(node.scope, ()))
        has_pixel = any(spec.get("role") == "pixel" for spec in specs[token])
        for spec in specs[token]:
            role, link = spec.get("role"), spec.get("host_param")
            error = _ERRORS.get(token, {}).get(role)
            quiet = _QUIET.get(token, {}).get(role)
            if not (error or quiet) or not _is_emptied(_design.value_of(params, link, codes)) \
                    or not _runs(token, role, params, codes, compute) \
                    or _parts.is_text(_parts.docked_text(op, role, not has_pixel)[1]):
                continue
            instead = (f"Give the shader in \"{_parts.named_field(role)}\" and take \"{link}\" "
                       f"out, or name in \"{link}\" the DAT that holds it.")
            if error:
                refused.append(f"'{node.rel_path}' ({token}) runs the shader \"{link}\" names, and "
                               f"the design leaves that empty: TouchDesigner shows the error "
                               f"\"{error}\" {instead}")
            else:
                warned.append(f"'{node.rel_path}' ({token}): the design leaves \"{link}\" empty, so "
                              f"{quiet}. {instead}")
    return refused, warned


def left_out_sentence(names) -> str:
    """What the build answer says of the DATs ``names`` (paths) that it left out."""
    shown = ", ".join(names[:20]) + (f" and {len(names) - 20} more" if len(names) > 20 else "")
    return (f"{shown}: the shader DAT(s) of a stage the operator does not run, which would hold "
            f"TouchDesigner's example only. To have one, give the operator that shader, or "
            f"\"{KEEP}\": true for all its helper DATs. Someone who switches the operator to that "
            f"stage in TouchDesigner adds the DAT by hand: it is not made again.")
