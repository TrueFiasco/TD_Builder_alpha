"""The file a design names for a DAT: which paths a build can use, and what is said when the
DAT comes out empty and when the name is not read (ticket 237). td_validate and both builders
ask here.

A Text DAT, a Table DAT and the Execute DATs keep their own text in ``file``
(``param_names.text_file``). A design may name the file and give no text: the build then takes
the text from that file in the output folder. Where the file is not there the DAT is empty,
and the answer said "text embedded" and "self-contained" of it.

``left_to_a_file(parts)``  the DATs whose text the design leaves to a file. td_validate has no
                           output folder, so it can say no more than that
``empty_message(...)``     the build's sentence for one of them that came out empty
``of_a_build(parts)``      a linked file that a build of some project writes for itself: the
                           names are project_name.py's, and that build refuses the design
``relative_file(...)``     the one rule for a path: below the output folder, and a file's
``unusable(tree)``         its refusals in a design, for ``design_parts.settle``, which both
                           tools ask
``not_read(parts)``        ``file`` beside the name of an operator where nothing reads it,
                           each with the way that works
``findings(parts)``        td_validate's warnings
"""
from __future__ import annotations

import json
import re
from typing import Any, List, Optional, Tuple

from . import design as _design
from . import design_parts as _parts
from . import file_parameters as _files
from . import node_layout as _layout
from . import op_paths as _op_paths
from . import param_names as _names
from . import param_values as _values
from . import project_name as _project_name

# "https://...", "file:///...": no path, although only the first letters say so.
_ADDRESS = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+://")
# What Windows takes in no file name. A project is opened there and on macOS, so the rule is
# the same wherever it is built.
_NOT_TAKEN = re.compile(r'[<>:"|?*\x00-\x1f]')


def text_given(node, given, table_data):
    """The text or the rows the design gives the DAT ``node`` to hold, or None: the text of
    the operator that links it (``given``, ``Parts.given``), else its own, as the builder
    reads it (``design_parts``)."""
    if given is None and _parts.holds_rows(node.raw, _parts.written_token(node), table_data,
                                           node.name):
        given = next((v for _, v in _parts.table_places(node.raw, table_data, node.name)), None)
    elif given is None:
        given = _parts.dat_script(node.raw)[1]
    return given or None


def _dats(tree):
    """(node, its token) of every DAT the build writes as one."""
    for node in tree.in_design_order():
        if not (node.is_container or node.is_palette or node.is_external):
            token = _parts.written_token(node)
            if token.startswith("DAT:"):
                yield node, token


def left_to_a_file(parts) -> List[Tuple[Any, str]]:
    """[(node, the file as the design names it)]: the DATs that keep their text in a file
    and get none from the design (``design_parts.settle``). In a linked build
    (``"standalone": false``) a file that another DAT of the design gives its text is filled."""
    found, filled = [], set()
    network = parts.design.network
    for node, token in _dats(parts.design):
        file = _names.text_file(node.params_or_none() or {}, node.raw.get("file"), token)
        if not file:
            continue
        text = text_given(node, parts.given.get(id(node.raw)), network.get("table_data"))
        if text is None:
            found.append((node, file))
        elif text:
            filled.add(_parts.file_key(file))
    if _design.standalone(network):
        return found
    return [(node, file) for node, file in found if _parts.file_key(file) not in filled]


def refused(name: str, file, why: str) -> str:
    return (f"operator '{name}': file path '{file}' refused ({why}). Give a path relative to the "
            f"output folder with forward slashes, e.g. 'shaders/{name}.glsl'.")


def relative_file(name: str, file) -> Tuple[str, Optional[str]]:
    """The path the design gives the DAT ``name`` for its text, with forward slashes, and the
    refusal of one that names no file below the output folder, or None. Refused and never
    mended: a path rewritten without a word links the wrong file. What only a disk can show is
    the build's to refuse (toe_builder_bridge)."""
    rel = str(file).replace("\\", "/")
    bad = [f"'{c}'" if c.isprintable() else repr(c) for c in dict.fromkeys(_NOT_TAKEN.findall(rel))]
    why = ("it is an address, not a path" if _ADDRESS.match(rel) else
           "it is absolute" if rel.startswith("/") else
           "it names a drive" if re.match(r"[A-Za-z]:", rel) else
           "it contains '..'" if ".." in rel.split("/") else
           "it names a folder" if not rel.rsplit("/", 1)[-1].strip(". ") else
           f"it contains {_or(bad)}, which Windows takes in no file name" if bad else None)
    return rel, why and refused(name, file, why)


def _text_files(tree):
    """(node, the file as the design names it) of every DAT whose own text has a file."""
    for node, token in _dats(tree):
        file = _names.text_file(node.params_or_none() or {}, node.raw.get("file"), token)
        if file:
            yield node, file


def unusable(tree) -> List[str]:
    """One sentence for each DAT whose own text is to come from a path no build can use, also
    when the design gives the text: a linked build would write it there. The record of the
    folder is such a path in a linked build (ticket 295)."""
    linked = not _design.standalone(tree.network)
    said = [relative_file(node.name, file)[1]
            or linked and _project_name.record_refused(node.rel_path, file)
            for node, file in _text_files(tree)]
    return [sentence for sentence in said if sentence]


def of_a_build(parts) -> List[str]:
    """One sentence for each DAT of a linked build whose file the build of some project writes
    for itself: ``glow.toe`` in a project of another name is a file like any other."""
    if _design.standalone(parts.design.network):
        return []
    said = [_project_name.own_warning(node.rel_path, file)
            for node, file in _text_files(parts.design)]
    return [sentence for sentence in said if sentence]


def _held(token: str) -> str:
    return "rows" if token == "DAT:table" else "text"


def _left_message(node, file: str) -> str:
    word = _held(_parts.written_token(node))
    return (f"'{node.rel_path}': the design gives it no {word}, only the file '{file}'. The "
            f"build takes the {word} from that file in the output folder, where td_validate "
            f"does not look; without the file '{node.rel_path}' comes out empty. Put the "
            f"{word} in the design, or the file in that folder before the build.")


def empty_message(dat: str, token: str, file: str, there: bool, artifact: str = "") -> str:
    """The build's sentence for the DAT at ``dat`` that came out empty. ``there``: the file is
    in the output folder and holds nothing. ``artifact``: the built file that holds the DAT's
    text; none for a build that links the file."""
    word = _held(token)
    none = f"the design gives it no {word}, and"
    if not artifact:
        return (f"'{dat}' is empty: {none} "
                + (f"the file '{file}' it links is empty." if there else
                   f"there was no file '{file}' in the output folder, so the build puts an "
                   f"empty one there.")
                + f" Write the {word} in that file, or put it in the design.")
    if there:
        return (f"'{dat}' is empty in {artifact}: {none} the file '{file}' in the output folder "
                f"is empty. Put the {word} in the design, or in that file, and build again.")
    return (f"'{dat}' is empty in {artifact}: {none} there is no file '{file}' in the output "
            f"folder, where the build looks for it. Put the {word} in the design, or that file "
            f"in the output folder, and build again.")


def _shown(value, most: int = 80) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= most else text[:most - 3] + "..."


def _or(words) -> str:
    return " or ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def _link(node, code: str, given) -> Tuple[Optional[str], bool]:
    """(the text the parameter ``code`` is written with, it is an expression)."""
    try:
        value, expr, promote = _values.value_and_expr(node.rel_path, code, given)
    except ValueError:                  # a value no build writes; another check names it
        return None, False
    if expr or (promote and isinstance(value, str) and _values.is_expression(value, code)):
        return None, True
    return (value.strip() if isinstance(value, str) else None), False


def _dat_at(parts, node, text: Optional[str]) -> Tuple[Optional[Any], bool, bool]:
    """(the operator of the design ``text`` finds from a parameter of ``node``, whether it is
    a DAT that keeps its text in a file, whether it has one). A path from the root is not
    followed: in a .tox nobody can tell what it finds."""
    root = (parts.design.root,)
    place = _op_paths.finds(root + node.scope + (node.name,), text) \
        if text and not text.startswith("/") else None
    dat = next((n for n in parts.design.walk() if root + n.scope + (n.name,) == place), None)
    if dat is None or dat is node:
        return None, False, False
    keeps = not dat.is_container and _parts.written_token(dat) in _names.DATS_WITH_OWN_TEXT_FILE
    given = None if id(dat.raw) in parts.defaulted else parts.given.get(id(dat.raw))
    return dat, keeps, keeps and text_given(
        dat, given, parts.design.network.get("table_data")) is not None


def _instead(held: str, thing: str, fields, dats) -> str:
    """... where the operator reads no DAT of the design yet."""
    said = f"give its {held} as {_or(fields)}"
    if thing != "file":                                        # no DAT takes this path
        return f"{said}."
    kind = "Table DAT" if held == "rows" else "Text DAT"
    return f"{said}, or the file to a {kind} named {_or(dats)} beside it."


def _for_helper(parts, node, spec: dict, given, held: str, thing: str):
    """What works for one helper DAT of ``node`` whose link parameter the design gives as
    ``given``: (the field for its text, the name for a DAT of the design) while both are open,
    else a sentence without a capital, "" when nothing works. The build reads the DAT the link
    names, or the one called ``<name><suffix>`` (``design_parts``, ``node_layout``)."""
    code, own = str(spec.get("host_param")).lower(), f"{node.name}{spec['suffix']}"
    plain = _values.plain(given)
    linked = bool(plain) or _values.is_raw(given)
    text, is_expression = _link(node, code, given) if linked else (own, False)
    dat, keeps, full = _dat_at(parts, node, text)
    if (not linked or _parts.plain_name(plain)) and (dat is None or keeps and not full):
        return f"\"{_parts.role_fields(spec['role'])[0]}\"", f"'{text}'"
    if keeps:
        which = f"the DAT its \"{code}\" names" if linked else "the DAT beside it that it reads"
        return (f"give the {thing} to '{dat.rel_path}', {which}"
                + (f", in place of the {held} there." if full else "."))
    if not linked:
        return ""
    without = _for_helper(parts, node, spec, None, held, thing)
    if isinstance(without, tuple):
        without = _instead(held, thing, without[:1], without[1:])
    said = f"its parameter \"{code}\" is "
    if is_expression:
        said += (f"an expression, and no build can tell which DAT it names: give the {thing} to "
                 f"that DAT in place of its {held}")
        return f"{said}, or take that parameter out and {without}" if without else f"{said}."
    said += f"{_shown(plain)}: take that parameter out"
    return f"{said} and {without}" if without else f"{said}."


def _way(parts, node, token: str, file) -> str:
    """What does what a ``file`` on this operator, which has no such parameter, may have
    meant: a sentence with a space before it, or "" when nothing does."""
    if isinstance(file, str) and file.lower().endswith(".tox") and \
            _files.style(token, "externaltox"):
        return (" To load the component from that file give it as \"external_tox\""
                + (" and take out what the design lists inside it." if node.children() else "."))
    docked = _layout.load_docked_specs()
    specs = [spec for spec in docked.get(token) or [] if spec.get("dat") in ("text", "table")]
    if not specs:
        return ""
    held = "rows" if all(spec["dat"] == "table" for spec in specs) else "text"
    thing = held if isinstance(file, str) and relative_file(node.name, file)[1] else "file"
    pixel = [spec for spec in specs if spec.get("role") == "pixel"]
    params = node.params_or_none() or {}
    codes = _names.codes_given(params, token)
    ways = []
    for spec in pixel + [spec for spec in specs if spec not in pixel]:
        field, text = _parts.docked_text(node.raw, spec["role"], not pixel,
                                         _parts.script_in_callbacks(token, docked))
        ways.append(f"its {held} {'are the ones' if held == 'rows' else 'is the one'} in "
                    f"\"{field}\"." if _parts.is_text(text) else _for_helper(
                        parts, node, spec, _design.value_of(
                            params, str(spec.get("host_param")).lower(), codes), held, thing))
    # A file on a GLSL TOP or MAT is its pixel shader; elsewhere any helper may be meant.
    meant = ways[:1] if pixel else ways
    if any(isinstance(way, tuple) for way in meant):
        said = _instead(held, thing, *zip(*[way for way in ways if isinstance(way, tuple)]))
    else:
        said = meant[0]
    return said and f" {said[0].upper()}{said[1:]}"


def not_read(parts) -> List[str]:
    """One sentence for each ``file`` beside the name of an operator that no build reads: on
    an operator that has no such parameter or is no DAT, and one of two that differ
    (``design.merged_params`` and ``param_names.take_file_link`` say which one stands)."""
    said = []
    for node in parts.design.in_design_order():
        own = node.raw.get("file")
        if own is None or own is False or own == "" or node.kind == "parent":
            continue
        token = _parts.written_token(node)
        who = f"'{node.rel_path}' ({token or 'a palette component'})"
        if not _files.has(token, "file"):
            said.append(f"{who} has no parameter \"file\", so \"file\" beside \"name\" has no "
                        f"effect here.{_way(parts, node, token, own)}")
            continue
        if not _design.is_dat(node.raw):
            said.append(f"{who}: \"file\" beside \"name\" is read on a DAT only, so it has no "
                        f"effect here. Give it under \"parameters\".")
            continue
        under = [v for k, v in (node.params_or_none() or {}).items() if str(k).lower() == "file"]
        if not under or under[-1] == own:
            continue
        used = _names.text_file({"file": under[-1]}, own, token) or under[-1]
        lost = under[-1] if used == own else own
        said.append(f"'{node.rel_path}' gives \"file\" twice, beside \"name\" and under "
                    f"\"parameters\": {_shown(used)} is used, {_shown(lost)} is not read. Give "
                    f"it once.")
    return said


def findings(parts) -> List[Tuple[str, str]]:
    """What td_validate warns about: [(its code, the sentence)]."""
    if parts is None:
        return []
    return ([("FILE_OF_A_BUILD", said) for said in of_a_build(parts)] +
            [("TEXT_LEFT_TO_A_FILE", _left_message(node, file))
             for node, file in left_to_a_file(parts)]
            + [("FILE_NOT_READ", said) for said in not_read(parts)])
