"""A component a design loads from a file of its own, with ``"external_tox"``: which one is
really loaded, what is known of it, and what the design gives it for nothing. The one place
both tools ask (tickets 264 and 267). A design can also name the file in the component's own
parameter, ``"parameters": {"externaltox": ...}``: its values go the same way
(``said_by_parameter``), its names are the ones of its type.

Three things the ``.tox`` decides, not the design:

  - **Its values.** TouchDesigner reads the file when the project is opened, and the values
    saved in it take the place of the design's, without a message (read live, ticket 175),
    those declared in ``customPars`` too. Only the switches of the link itself count
    (``LINK``). ``reloadcustom`` and ``reloadbuiltin``, both on when the design says nothing,
    are what brings the saved ones back. Read in 2025.33550: with ``reloadbuiltin`` off a
    built-in value of the design stays, with ``reloadcustom`` off a custom one that
    ``customPars`` declares. One that nobody declares was not read (``undeclared``).
  - **Its names.** A custom parameter is spelled with a capital first (``Scale``) and
    TouchDesigner tells it from the built-in ``scale``. The design's type for the component
    is only the placeholder's, so no name is looked up in that type's list (``is_own``).
  - **Its In and Out ops.** Those of the component TouchDesigner loads: the one
    ``subcompname`` names inside the file, else the file's root. The build reads the file
    (``component_manifest.manifest_from_tox``); td_validate does not, and says so for each
    wire it could not check (``not_read``).

A ``subcompname`` the file does not hold, and a file that is not there, leave an empty
component, and TouchDesigner says nothing (read live). So the answer has to: a wire that
cannot be written without the file is refused, one that can is named in a warning.
"""
from __future__ import annotations

import difflib
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from . import custom_pars as _custom_pars
from . import param_names as _names
from . import param_values as _values

# The switches of the link, on the page every COMP has. The build writes the first three.
LINK = frozenset((
    "externaltox", "enableexternaltox", "subcompname", "enableexternaltoxpulse",
    "reloadcustom", "reloadbuiltin", "savebackup", "loadondemand", "relpath", "reinitnet"))

# The type word a loaded component goes by in the name step (core/menu_values.py): the
# design's is the placeholder's.
LOADED = "loaded"

_TOKEN = "COMP:base"        # for the names of the link: they are the same on every COMP
_MOST = 5                   # wires or components a sentence names


def path_of(node: dict) -> str:
    """The file the design names, with forward slashes; "" when it loads none."""
    return str(node.get("external_tox") or node.get("externaltox") or "").replace("\\", "/")


# --------------------------------------------------------------------------------------
# Values
# --------------------------------------------------------------------------------------

def is_own(name) -> bool:
    """Whether a parameter name of a loaded component is one of its own (custom) ones, to be
    written as it stands: in the form TouchDesigner gives those, a capital, then small
    letters and digits (ticket 251). No design lists them, the file declares them."""
    text = str(name)
    return bool(_custom_pars._NAME.match(text)) and text.lower() not in LINK


def names_given(node: dict) -> List[str]:
    """The names a loaded component is given that are its own, for the checks that look each
    name up in the list of its type: there is no list for them. A built-in parameter's name
    is all small letters and is still looked up, so a typing mistake is named (ticket 251)."""
    if node.get("palette") or not path_of(node):
        return []
    return [name for key in ("params", "parameters") if isinstance(node.get(key), dict)
            for name in node[key] if isinstance(name, str) and is_own(name)]


def _codes(params: dict) -> Dict[Any, str]:
    """{name as given: the parameter it is, in lower case}; its own keep their name."""
    others = {name: value for name, value in params.items() if not is_own(name)}
    return {**{name: str(name) for name in params if is_own(name)},
            **_names.codes_given(others, _TOKEN)}


def gives(params: dict, code: str) -> bool:
    """Whether the design gives this switch of the link itself."""
    return code in _codes(params).values()


def reads_as_off(constant: str) -> bool:
    """Whether a toggle is off once a file with this constant in its line is loaded, as read
    in TouchDesigner 2025.33550 (ticket 247): off, false, an empty text and a number below 1.
    Any other word, "no" too, leaves it as it is on a new operator."""
    word = constant.strip('"').lower()
    try:
        return float(word) < 1
    except ValueError:
        return word in ("off", "false", "")


def _switched_off(params: dict, codes: dict, code: str) -> bool:
    """What the line the build writes for this value does. The value goes into the file as
    the design gives it, but for true and false; a step that writes a word another way
    ("no" as ``off``) has to be asked here too."""
    given = [params[name] for name, c in codes.items() if c == code]
    if not given:
        return False
    try:
        value, expression, _promote = _values.value_and_expr("", code, given[-1])
    except ValueError:              # refused elsewhere
        return False
    if expression:
        return False
    return not value if isinstance(value, bool) else reads_as_off(str(value))


def link_off(params: Optional[dict]) -> bool:
    """Whether the design itself says that the file is not to be loaded."""
    return bool(params) and _switched_off(params, _codes(params), "enableexternaltox")


def lost_values(params: Optional[dict], node: Optional[dict] = None) -> List[str]:
    """The names, as the design gives them, of the values the file's saved ones replace:
    those of ``params`` and those the ``node`` declares with a value in ``customPars``.
    While the link is off, only the ones of its own that it does not declare: the
    placeholder has no such parameter."""
    params = params or {}
    codes = _codes(params)
    if _switched_off(params, codes, "enableexternaltox"):
        declared = _custom_pars.names_of(node)
        return sorted(str(name) for name in codes if is_own(name) and name not in declared)
    kept = {own: _switched_off(params, codes, switch)
            for own, switch in ((True, "reloadcustom"), (False, "reloadbuiltin"))}
    lost = {str(name) for name, code in codes.items()
            if code not in LINK and not kept[is_own(name)]}
    if not kept[True]:
        lost.update(_custom_pars.names_with_a_default(node))
    return sorted(lost)


def _names_of_its_type(params: dict, token: str, declared) -> dict:
    """``params`` with the names the build writes for the type's own parameters: ``Scale`` on
    a Geometry COMP is its ``scale``, unless the design declares a ``Scale``."""
    try:
        listed = _names.codes_of(token)
    except (OSError, ValueError):       # no KB to ask
        return params
    codes = _names.codes_given(params, token)
    return {codes[name] if is_own(name) and name not in declared and codes[name] in listed
            else name: value for name, value in params.items()}


def said_by_parameter(design) -> List[Tuple[str, str]]:
    """[(path, sentence)] for each COMP of ``design`` (``design.read``) that names its file in
    the parameter ``externaltox`` and gives values the file's saved ones replace. Nothing
    while the link is off: what the design gives it then stays as it is."""
    said = []
    for node in design.in_design_order():
        params = None if node.is_palette or node.is_external else node.params_or_none()
        if not params or not node.token.startswith("COMP:"):
            continue
        codes = _codes(params)
        files = [value for name, value in params.items() if codes[name] == "externaltox"]
        if not files or _values.is_empty(_values.plain(files[-1])) or link_off(params):
            continue
        try:
            value, expression, _promote = _values.value_and_expr("", "externaltox", files[-1])
        except ValueError:              # refused elsewhere
            continue
        given = _names_of_its_type(params, node.token, _custom_pars.names_of(node.raw))
        sentence = said_of(node.rel_path, str(expression or value).replace("\\", "/"),
                           lost_values(given, node.raw), unread=undeclared(given, node.raw))
        if sentence:
            said.append((node.path, sentence))
    return said


def undeclared(params: Optional[dict], node: Optional[dict] = None) -> List[str]:
    """The component's own names that the design gives a value and keeps from being reloaded
    (``reloadcustom`` off) without declaring them. Whether such a value stays was not read."""
    params = params or {}
    codes = _codes(params)
    if _switched_off(params, codes, "enableexternaltox") \
            or not _switched_off(params, codes, "reloadcustom"):
        return []
    declared = _custom_pars.names_of(node)
    return sorted(str(name) for name in codes if is_own(name) and name not in declared)


def _to_keep(names: List[str]) -> str:
    """How a design keeps the values it gives, as far as it was read in TouchDesigner."""
    own = [name for name in names if is_own(name)]
    ways = []
    if len(own) < len(names):
        ways.append('"reloadbuiltin": false in its parameters'
                    + (" for the built-in ones" if own else ""))
    if own:
        ways.append(f'"reloadcustom": false in its parameters and declare {own} in "customPars", '
                    f'each with its value as "default"')
    return "To keep them, give " + ", and ".join(ways) + "."


def said_of(where: str, tox: str, names: List[str], off: bool = False,
            unread: List[str] = (), itself: str = "") -> Optional[str]:
    """The sentence of both tools for ``lost_values``, ``link_off`` and ``undeclared``, or
    None; the palette's own is ``component_registry.palette_param_drop_message``. ``itself``:
    the name of the file being built, when ``tox`` is that one, which only the build knows.
    Such a design is refused while the link is on."""
    if off:
        return (f"'{where}': \"enableexternaltox\" is off, so TouchDesigner does not load "
                f"'{tox}' when the project is opened. Until it is switched on the component "
                f"is empty and a wire at one of its In or Out ops has nothing to hold on to"
                + (f"; its values {names} name parameters it does not have before that"
                   if names else "") + "."
                + (f" '{tox}' is also the file this build writes: switched on, the new "
                   f"{itself} would load itself. Give the build another project_name."
                   if itself else ""))
    said = []
    if names:
        said.append(
            f"'{where}' loads '{tox}': its values {names} have no effect. TouchDesigner reads "
            f"the .tox when the project is opened, and the values saved in it take their "
            f"place without a message. {_to_keep(names)} Or set them after the build (e.g. "
            f"update_td_node_parameters), by menu TOKEN for menu parameters, or save them in "
            f"the .tox.")
    if unread:
        said.append(
            f"'{where}' loads '{tox}' with \"reloadcustom\" off, and its values {unread} are "
            f"for parameters the design does not declare. Whether TouchDesigner keeps such "
            f"a value is not known. Declare them in \"customPars\", each with its value as "
            f"\"default\": then it does.")
    return " ".join(said) or None


# --------------------------------------------------------------------------------------
# The component inside the file
# --------------------------------------------------------------------------------------

def take_part(params: dict) -> Optional[Tuple[Any, Optional[str]]]:
    """(value, expression or None) of the design's ``subcompname``, taken out of ``params``;
    None when it gives none. Never read as an expression unless it is written as one."""
    for name, code in _codes(params).items():
        if code == "subcompname":
            value, expression, _promote = _values.value_and_expr("", name, params.pop(name))
            return value, expression
    return None


class Part(NamedTuple):
    """What is known of the component TouchDesigner loads.

    ``inputs`` and ``outputs`` are None when nobody knows them. ``refusal`` is then the
    sentence for a wire that cannot be written without them, and ``said`` the one for the
    answer's warnings. ``wired_only``: ``said`` matters only beside a wire. ``no_wires``: no
    wire at all can reach it, so one that could be written as given is refused as well."""
    inputs: Optional[List[dict]] = None
    outputs: Optional[List[dict]] = None
    refusal: Optional[str] = None
    said: Optional[str] = None
    wired_only: bool = False
    no_wires: bool = False


def _ends(listed) -> List[dict]:
    return [{"name": d["name"], "family": (d.get("op_type") or "").split(":")[0]}
            for d in listed or []]


def _by_name(name: str) -> str:
    return (f"wire only explicit out-op paths ('{name}/<outOp>') with no inputs into "
            f"'{name}'")


def not_found(name: str, tried, built: str = "", as_tox: bool = False) -> Part:
    """The file is not where the build looked for it. A relative path begins beside the open
    project, so in a ``.tox`` beside the one that loads it (read in 2025.33550)."""
    built = built or "the built file"
    folder = f"the project that loads {built}" if as_tox else built
    shown = ", ".join(f"'{str(t)}'".replace("\\", "/") for t in tried)
    return Part(
        refusal=f"external_tox component '{name}' is wired but its .tox was not found (tried "
                f"{shown}). The builder needs the file at build time to resolve the "
                f"component's inner in/out ops — a component is never itself a data source. "
                f"Fix the path, or {_by_name(name)}.",
        said=f"external_tox component '{name}': its .tox was not found (tried {shown}). "
             f"TouchDesigner leaves such a component empty and does not say so. Put the file "
             f"there before the project is opened, or fix the path (a relative one begins in "
             f"the folder of {folder}).")


def unreadable(name: str, tox: str, kind: str, reason) -> Part:
    """``manifest_from_tox`` failed (``ComponentManifestError.kind``)."""
    if kind == "tool_missing":      # nothing is known to be wrong with the file
        return Part(
            refusal=f"external_tox component '{name}' is wired but its interface cannot be "
                    f"read: {reason} Alternatively {_by_name(name)}.",
            said=f"external_tox component '{name}': '{tox}' cannot be read here: {reason}",
            wired_only=True)
    if kind == "timeout":
        said = (f"external_tox component '{name}': {reason}. The file may be very large or "
                f"damaged; expand it once manually (expand_toe_file) to inspect it.")
        return Part(refusal=said, said=said)
    return Part(
        refusal=f"external_tox component '{name}': '{tox}' could not be read ({reason}). "
                f"Re-save the .tox from TouchDesigner, or wire only explicit out-op paths "
                f"with no inputs.",
        said=f"external_tox component '{name}': '{tox}' could not be read ({reason}), so "
             f"TouchDesigner may leave it empty. Re-save the .tox from TouchDesigner.")


def loaded(name: str, tox: str, read: dict, part) -> Part:
    """The component TouchDesigner loads for ``name`` from the file ``read``
    (``manifest_from_tox``), when the design's ``subcompname`` is ``part`` (``take_part``)."""
    manifest = read.get("manifest") or {}
    value, expression = part or (None, None)
    if expression:
        return Part(
            refusal=f"external_tox component '{name}' is wired but its \"subcompname\" is an "
                    f"expression, so which component of '{tox}' is loaded is not known before "
                    f"TouchDesigner runs it. Give the component's name as text, or "
                    f"{_by_name(name)}.",
            said=f"external_tox component '{name}': its \"subcompname\" is an expression, so "
                 f"which component of '{tox}' is loaded is not known here.",
            wired_only=True)
    asked = str(value).strip("/ ") if value is not None else ""
    if not asked:
        if not manifest.get("wrapper"):
            return Part(_ends(manifest.get("inputs")), _ends(manifest.get("outputs")))
        inner = read.get("subcompname") or (manifest.get("interface_path") or "").split("/")[-1]
        way = (f"Set \"parameters\": {{\"subcompname\": \"{inner}\"}} on '{name}' so "
               f"TouchDesigner loads the inner component directly")
        return Part(
            refusal=f"'{name}' references a wrapper-style .tox ({tox}; interface at "
                    f"'{manifest.get('interface_path')}'): its in/out ops are not direct "
                    f"children of the loaded root, so wires cannot bind. {way}, or register "
                    f"the component in the user registry (registration records its "
                    f"subcompname, and the \"palette\" field then emits it automatically; a "
                    f"raw external_tox reference still needs the explicit parameter).",
            said=f"'{name}' references a wrapper-style .tox ({tox}): its In and Out ops are "
                 f"in '{manifest.get('interface_path')}', one level below what is loaded, so "
                 f"nothing can be wired to '{name}' as it stands. {way}.",
            no_wires=True)
    inside = read.get("parts")
    if inside is None:              # a reading that knows its interface only
        return Part(_ends(manifest.get("inputs")), _ends(manifest.get("outputs")))
    found = inside["components"].get(asked)
    if found is None and asked == inside["root"]:   # the root by its own name
        found = inside["components"][""]
    if found is not None:
        return Part(_ends(found["inputs"]), _ends(found["outputs"]))
    held = [c for c in inside["components"] if c]
    near = difflib.get_close_matches(asked.lower(), [c.lower() for c in held], 1, 0.6)
    held.sort(key=lambda c: (c.lower() not in near, c.count("/"), c))
    shown = ", ".join(f"'{c}'" for c in held[:_MOST]) + (
        f" and {len(held) - _MOST} more" if len(held) > _MOST else "")
    why = (f"'{tox}' holds no component '{asked}', which its \"subcompname\" names "
           + (f"(it holds {shown})" if held else "(it holds none)"))
    return Part(
        refusal=f"external_tox component '{name}' is wired but {why}, so there is nothing to "
                f"wire to.",
        said=f"external_tox component '{name}': {why}. TouchDesigner leaves such a component "
             f"empty and does not say so.",
        no_wires=True)


# --------------------------------------------------------------------------------------
# Wires nobody could check
# --------------------------------------------------------------------------------------

def _wires(labels: List[str]) -> str:
    return f"{', '.join(labels[:_MOST])}{' ...' if len(labels) > _MOST else ''}"


def not_read(where: str, tox: str, labels: List[str]) -> str:
    """td_validate's sentence for the wires of a component whose file only the build reads."""
    return (f"'{where}' loads the external .tox '{tox}', whose In/Out ops td_validate cannot "
            f"read, so {len(labels)} wire(s) were not checked: {_wires(labels)}. The build "
            f"reads the .tox and stops with a clear error if a wire does not fit; when it "
            f"cannot read the file, it says so and writes only wires out of an Out op named in "
            f"the design. Register the .tox with register_component to have them checked "
            f"here.")


def written_unchecked(said: str, labels: List[str]) -> str:
    """The build's sentence for a file it could not read (``Part.said``), with the wires it
    wrote as the design gives them."""
    if not labels:
        return said
    return (f"{said} {len(labels)} wire(s) were written without a check: {_wires(labels)}. "
            f"TouchDesigner drops a wire from an Out op that is not there.")


def two_components(label: str, node: dict) -> Optional[str]:
    """What is wrong with an operator that names two components to load, or None."""
    if not node.get("palette") or not path_of(node):
        return None
    return (f"{label} gives both \"palette\" ('{node['palette']}') and \"external_tox\" "
            f"('{path_of(node)}'), and one operator loads one component. Keep \"palette\" for "
            f"a registered component, or \"external_tox\" for a .tox file of your own.")
