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
``relative_file(...)``     the one rule for a path: below the output folder, and a file's
``unusable(tree)``         its refusals in a design, for ``design_parts.settle``, which both
                           tools ask
``not_read(parts)``        ``file`` beside the name of an operator where nothing reads it,
                           each with the way that works
``findings(parts)``        td_validate's warnings: the first and the third
"""
from __future__ import annotations

import json
import posixpath
import re
from typing import Any, List, Optional, Tuple

from . import design as _design
from . import design_parts as _parts
from . import file_parameters as _files
from . import node_layout as _layout
from . import operator_flags as _flags
from . import param_names as _names
from . import param_values as _values

# "https://...", "file:///...": no path, although only the first letters say so.
_ADDRESS = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+://")
# What Windows takes in no file name. A project is opened there and on macOS, so the rule is
# the same wherever it is built.
_NOT_TAKEN = re.compile(r'[<>:"|?*\x00-\x1f]')


def text_given(raw: dict, given, table_data, name):
    """The text or the rows the design gives the DAT ``raw`` to hold, or None: the text of the
    operator that links it (``given``, ``Parts.given``), its own text, its own rows or those of
    ``table_data``."""
    if isinstance(given, (str, list)) and given:
        return given
    text = _parts.dat_script(raw)[1]
    if isinstance(text, str):
        return text
    rows = _parts.dat_rows(raw, table_data, name)[1]
    return rows if isinstance(rows, list) else None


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
        text = text_given(node.raw, parts.given.get(id(node.raw)), network.get("table_data"),
                          node.name)
        if text is None:
            found.append((node, file))
        elif text:
            filled.add(_one_spelling(file))
    if _flags.is_on(network.get("standalone", True)):
        return found
    return [(node, file) for node, file in found if _one_spelling(file) not in filled]


def _one_spelling(file: str) -> str:
    """The same text for the spellings of one file, as the build tells files apart
    (``output_guard._key``)."""
    return posixpath.normpath(file.replace("\\", "/")).casefold()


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


def unusable(tree) -> List[str]:
    """One sentence for each DAT whose own text is to come from a path no build can use, also
    when the design gives the text: a linked build would write it there."""
    named = [(node.name, _names.text_file(node.params_or_none() or {}, node.raw.get("file"),
                                          token)) for node, token in _dats(tree)]
    said = [relative_file(name, file)[1] for name, file in named if file]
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


def _way(node, token: str, file) -> str:
    """What does what a ``file`` on this operator, which has no such parameter, may have
    meant: a sentence with a space before it, or "" when nothing does."""
    if isinstance(file, str) and file.lower().endswith(".tox") and \
            _files.style(token, "externaltox"):
        return " To load the component from that file give it as \"external_tox\"."
    params = {str(k).lower(): v for k, v in (node.params_or_none() or {}).items()}
    fields, dats, kinds = [], [], []
    specs = _layout.load_docked_specs().get(token) or []
    for spec in sorted(specs, key=lambda spec: spec.get("role") != "pixel"):
        if spec.get("dat") not in ("text", "table"):
            continue
        # The DAT the design links itself takes the helper's place (design_parts).
        link = _values.plain(params.get(str(spec.get("host_param")).lower()))
        fields.append(f"\"{_parts.role_fields(spec['role'])[0]}\"")
        dats.append(f"'{link}'" if _parts.plain_name(link) else f"'{node.name}{spec['suffix']}'")
        kinds.append(spec["dat"])
    if not fields:
        return ""
    held, kind = ("rows", "Table DAT") if set(kinds) == {"table"} else ("text", "Text DAT")
    if isinstance(file, str) and relative_file(node.name, file)[1]:
        return f" Give its {held} as {_or(fields)}."            # no DAT takes this path
    return (f" Give its {held} as {_or(fields)}, or the file to a {kind} named {_or(dats)} "
            f"beside it.")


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
                        f"effect here.{_way(node, token, own)}")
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
    return ([("TEXT_LEFT_TO_A_FILE", _left_message(node, file))
             for node, file in left_to_a_file(parts)]
            + [("FILE_NOT_READ", said) for said in not_read(parts)])
