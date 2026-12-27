"""The file a design names for a DAT: which paths a build can use, and what is said when the
DAT comes out empty and when the name is not read (ticket 237). td_validate and both builders
ask here.

A Text DAT, a Table DAT and the Execute DATs keep their own text in ``file``
(``param_names.text_file``). A design may name the file and give no text: the build then takes
the text from that file in the output folder. Where the file is not there the DAT is empty,
and the answer said "text embedded" and "self-contained" of it.

A build puts the text inside the DAT, and links the DAT to its file as well unless the design
is ``"standalone": true`` (ticket 336; ``design.LINKED_BY_DEFAULT``). TouchDesigner 2025.33550
takes the file wherever it is there, also an older or an empty one, and the text inside where
it is not: so no build writes an empty file.

``left_to_a_file(parts)``  the DATs whose text the design leaves to a file. td_validate has no
                           output folder, so it can say no more than that
``taken_message(...)``     the build's sentence for one of them that has the text of its file
``empty_message(...)``     and for one that came out empty
``of_a_build(parts)``      a linked file that a build of some project writes for itself: the
                           names are project_name.py's, and that build refuses the design
``relative_file(...)``     the one rule for a path: below the output folder, and a file's
``unusable(tree)``         its refusals in a design, for ``design_parts.settle``, which both
                           tools ask
``text_in(data)``          the text of a file's bytes
``files_named(parts)``     every DAT that has its text in a file, and what the design gives it
``rows_in(file, text)``    the rows a Table DAT gets from the text of its file, and
``rows_beside(...)``       from a text the design gives beside ``file``
``linked_text(...)``       what a linked build writes into the file of a Table DAT
``table_fault(...)``       the sentence for a file TouchDesigner reads less of than there is;
``table_faults(parts)``    those that show in the design
``cut_as_their_files(parts)``  the rows in place of the text, for the build's own check
``by_expression(parts)``   the DATs that come out empty, their ``file`` being an expression
``not_utf8(error)``        what is wrong with a file ``text_in`` does not take
``linked_file_text(...)``  what a linked DAT gets from its file, and ``not_utf8_message(...)`` if
                           that is not all of it
``not_read(parts)``        ``file`` beside the name of an operator where nothing reads it,
                           each with the way that works
``not_linked(parts)``      a ``file`` that a build of one file does not link
``findings(parts)``        td_validate's warnings
"""
from __future__ import annotations

import json
import re
from typing import Any, Iterator, List, Optional, Tuple

from . import design as _design
from . import design_parts as _parts
from . import file_parameters as _files
from . import node_layout as _layout
from . import op_paths as _op_paths
from . import operator_flags as _flags
from . import param_names as _names
from . import param_values as _values
from . import project_name as _project_name

# "https://...", "file:///...": no path, although only the first letters say so.
_ADDRESS = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+://")
# What Windows takes in no file name. A project is opened there and on macOS, so the rule is
# the same wherever it is built.
_NOT_TAKEN = re.compile(r'[<>:"|?*\x00-\x1f]')
# The sign some programs put before a text they save as UTF-8. It is no part of the text.
_MARK = "\ufeff"
# The first number of a table TouchDesigner saved as .dat.
_OWN_DAT = "\0\0\0\1"
# One cell of a .csv file, in quotes or without, and the comma or the line end after it; the
# rest of a file whose last quote is never closed; and a cell with a quote mark out of place.
_CSV_CELL = re.compile(r'(?:"([^"]*(?:""[^"]*)*)"|([^",\r\n]*))(,|\r\n?|\n|\Z)')
_CSV_OPEN = re.compile(r'"([^"]*(?:""[^"]*)*)\Z')
_CSV_ODD = re.compile(r'((?:"[^"]*(?:""[^"]*)*")?[^,\r\n]*)(,|\r\n?|\n|\Z)')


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


def text_in(data: bytes) -> str:
    """The text of a file, its line ends as they are and without the byte order mark at its
    start, which TouchDesigner takes off too. Raises UnicodeDecodeError for a file that is not
    UTF-8; one with a zero byte is another encoding, or no text at all."""
    text = data.decode("utf-8")
    if "\0" in text:
        at = data.index(0)
        raise UnicodeDecodeError("utf-8", data, at, at + 1, "a zero byte")
    return text.removeprefix(_MARK)


def is_csv(file) -> bool:
    return str(file).lower().endswith(".csv")


def is_own_dat(file, text: Optional[str]) -> bool:
    """A table in the form TouchDesigner writes itself, the only one it reads from a .dat."""
    return str(file).lower().endswith(".dat") and (text or "").startswith(_OWN_DAT)


def linked_file_text(data: bytes) -> Tuple[str, Optional[UnicodeDecodeError]]:
    """What a DAT told to read UTF-8 gets from a file it links, and what is wrong with it, if
    TouchDesigner does not read it whole. It takes UTF-16 with its byte order mark all the same
    (2025.33550; read for the little-endian one, which Windows writes)."""
    try:
        return text_in(data), None
    except UnicodeDecodeError as error:
        if data.startswith(b"\xff\xfe") and not data.startswith(b"\xff\xfe\0\0"):
            return data[2:].decode("utf-16-le", "replace"), None
        return data.decode("utf-8", "replace"), error


def not_utf8_message(dat: str, token: str, file: str, error: UnicodeDecodeError) -> str:
    """A linked build's sentence for such a file. What TouchDesigner makes of it was read for a
    Text and a Table DAT and a file in cp1252; one with zero bytes is another case."""
    said = (f"'{dat}': the file '{file}' {not_utf8(error)}, and TouchDesigner is told to read it "
            f"as UTF-8")
    empty = {"DAT:text": "the DAT", "DAT:table": "each cell with such a letter"}.get(token)
    if empty and b"\0" not in error.object:
        return (f"{said}: it leaves {empty} empty, without a word. Save it as UTF-8, or set the "
                f"parameter \"defaultreadencoding\" to \"autodetect\".")
    return (f"{said}. Save it as UTF-8, or name its encoding in the parameter "
            f"\"defaultreadencoding\".")


def not_utf8(error: UnicodeDecodeError) -> str:
    return (f"is not UTF-8 (byte 0x{error.object[error.start]:02x} at position "
            f"{error.start})")


def _csv_rows(text: str) -> Iterator[Tuple[List[str], str, Optional[int]]]:
    """Each row of the text of a .csv file: (its cells, the text of those without quotes, where
    its first cell with a quote mark out of place begins). As TouchDesigner reads it (2025.33550,
    ticket 265): cut at commas, a cell in quotes holds commas, line ends and doubled quotes, an
    empty line is no row, and a quote never closed takes the rest of the file into its cell.

    A quote out of place has csv no rule for, and TouchDesigner drops the whole file: such a cell
    is given here as it stands, its quotes with it."""
    at, end = 0, ""
    while at < len(text):
        cells, bare, odd = [], [], None
        while True:
            cell = _CSV_CELL.match(text, at)
            if cell:
                quoted, plain, end = cell.groups()
                cells.append(plain if quoted is None else quoted.replace('""', '"'))
                bare.append(plain or "")
            else:
                odd = at if odd is None else odd
                cell = _CSV_OPEN.match(text, at)
                if cell:
                    end = ""
                    cells.append(cell[1].replace('""', '"'))
                else:
                    cell = _CSV_ODD.match(text, at)
                    end = cell[2]
                    cells.append(cell[1])
                bare.append(cells[-1])
            line, at = at, cell.end()
            if end != ",":
                break
        if len(cells) > 1 or cells[0] or text.startswith('"', line):
            yield cells, ",".join(bare), odd


def _heads_with_tabs(text: str) -> bool:
    """No comma parts the first row of a .csv, and there is a tab in it outside quotes."""
    cells, bare, _ = next(_csv_rows(text), ([], "", None))
    return len(cells) == 1 and "\t" in bare


def rows_in(file, text: str) -> List[List[str]]:
    """The rows a Table DAT gets from ``text``, the text of ``file``. TouchDesigner goes by the
    ending: a .csv is cut at its commas (``_csv_rows``), any other file at its tabs, and there
    quotes stay in the cells.

    Where TouchDesigner reads less than there is (``table_fault``), the cells are kept: one with
    a quote out of place as it stands, a .csv that has tabs in place of commas is cut at them,
    and a carriage return alone ends a line everywhere, not only in a .csv."""
    if not is_csv(file) or _heads_with_tabs(text):
        return _parts.tsv_rows(text.replace("\r\n", "\n").replace("\r", "\n"))
    return [cells for cells, _, _ in _csv_rows(text)]


def _is_cut_at_tabs(text: str) -> bool:
    """Whether the tabs part the cells of a text the design gives a Table DAT beside a .csv. It
    may be the text of a table, which has tabs between its cells, or the text of that file: the
    first if no comma parts its first row, or if every line has as many tabs and not as many
    commas."""
    if "\t" not in text:
        return False
    if _heads_with_tabs(text):
        return True
    lines = [line for line in re.split(r"[\r\n]+", text) if line]
    return ("\t" in _bare_first_row(text) and len({line.count("\t") for line in lines}) == 1
            and len({len(cells) for cells, _, _ in _csv_rows(text)}) > 1)


def _bare_first_row(text: str) -> str:
    return next(_csv_rows(text), ([], "", None))[1]


def rows_beside(file, text: str) -> List[List[str]]:
    """The rows of a text the design gives a Table DAT beside ``file``."""
    return rows_in("" if is_csv(file) and _is_cut_at_tabs(text) else file, text)


def file_text(token: str, file, given) -> str:
    """What a linked build writes into ``file``, the file of a DAT of ``token``, for the text or
    the rows ``given``."""
    return linked_text(file, given) if token == "DAT:table" or isinstance(given, list) else given


def held_text(token: str, file, text: str):
    """What a DAT of ``token`` holds of ``text``, the text of its file: a text, the rows of a
    table, or None for nothing."""
    if holds_nothing(token, text):
        return None
    return rows_in(file, text) if token == "DAT:table" else text


def linked_text(file, given) -> str:
    """What a linked build writes into ``file``, the file of a Table DAT, for the text or the
    rows ``given``: such that TouchDesigner reads the same cells from it. The text of a .csv
    stands there as the design gives it, unless TouchDesigner would not read it."""
    if isinstance(given, str):
        if is_csv(file) and not (_is_cut_at_tabs(given) or _stray_quote(given)):
            return given
        given = rows_beside(file, given) if is_csv(file) else given
    if not is_csv(file):
        return _parts.table_file_text(given)
    rows = _parts.table_rows(given)
    wide = max(map(len, rows), default=0)       # an empty line would be no row
    # (a tab in the only column would look like a table cut at tabs)
    odd = re.compile(r'[",\r\n\t]' if wide == 1 else r'[",\r\n]')
    return "".join((",".join(_in_csv(cell, odd) for cell in row + [""] * (wide - len(row))) or '""')
                   + "\n" for row in rows)


def _in_csv(cell: str, odd) -> str:
    return '"' + cell.replace('"', '""') + '"' if odd.search(cell) else cell


def _stray_quote(text: str) -> Optional[int]:
    """The line of a .csv file with the first quote mark that stands where csv has none: inside
    a cell without quotes, beside the quotes of one, or never closed."""
    at = next((odd for _, _, odd in _csv_rows(text) if odd is not None), None) \
        if '"' in text else None
    return None if at is None else 1 + len(re.findall(r"\r\n?|\n", text[:at]))


def holds_nothing(token: str, text: str) -> bool:
    """A DAT of ``token`` that takes ``text`` from its file is empty."""
    return not (text.strip("\r\n") if token == "DAT:table" else text)


def table_fault(dat: str, file: str, text: Optional[str], linked: bool,
                of_the_design: bool = False) -> Optional[str]:
    """The sentence for a Table DAT of whose file TouchDesigner reads less than there is, or
    None (each read on 2025.33550, ticket 265). ``text``: what the file holds, or with
    ``of_the_design`` the text the design gives (None for rows), which ``linked_text`` writes
    such that the quotes and the tabs are right."""
    if linked and file.lower().endswith(".dat") and not is_own_dat(file, text):
        return (f"'{dat}': TouchDesigner reads a table from a .dat file only in the form it writes "
                f"itself, and nothing from the text in '{file}'. Name the file .tsv or .csv.")
    if text is None:
        return None
    if not is_csv(file):
        alone = None if of_the_design else re.search(r"\r(?!\n|\Z)", text)
        if not alone or file.lower().endswith(".dat"):
            return None
        line = 1 + len(re.findall(r"\r\n?|\n", text[:alone.start()]))
        return (f"'{dat}': line {line} of the file '{file}' ends with a carriage return alone. "
                f"TouchDesigner drops it and runs the two cells beside it together"
                + ("" if linked else ", where this build ended the line")
                + ". Save the file with the line ends of Windows or Unix.")
    cells, first, _ = next(_csv_rows(text), ([], "", None))
    if of_the_design and "\t" in first:
        cut, other = ("tabs", "commas") if _is_cut_at_tabs(text) else ("commas", "tabs")
        return None if len(cells) == 1 else (
            f"'{dat}': the first line of its text has tabs and commas. The text is cut at its "
            f"{cut}. If the {other} part the cells, give them as \"rows\".")
    if len(cells) == 1 and ("\t" in first or ";" in first):
        what = "tabs" if "\t" in first else "semicolons"
        return (f"'{dat}': no comma in the first line of "
                + ("its text" if of_the_design else f"the file '{file}'")
                + f", but {what}. TouchDesigner cuts a .csv at its commas only, not at its {what}"
                + (" as this build did" if what == "tabs" and not linked else "")
                + ". Put commas between its cells"
                + (", or name it .tsv." if what == "tabs" else "."))
    line = _stray_quote(text) if linked and not of_the_design else None
    if line is None:
        return None
    return (f"'{dat}': the file '{file}' has a quote mark in line {line} where a .csv has none. "
            f"TouchDesigner reads the whole table as empty then, or all that follows as one cell, "
            f"and says so only in its log. Put that cell in quotes and double each quote mark "
            f"inside it.")


def table_faults(parts) -> List[str]:
    """``table_fault`` for each Table DAT that has a ``file`` and gets its text or its rows from
    the design."""
    linked = _design.linked(parts.design.network, "named")
    said = [table_fault(node.rel_path, file, given if isinstance(given, str) else None, linked,
                        of_the_design=True)
            for node, token, file, given in files_named(parts) if token == "DAT:table" and given]
    return [sentence for sentence in said if sentence]


def cut_as_their_files(parts) -> None:
    """The texts of ``parts`` that a build cuts at commas, as their rows: what the design gives
    a Table DAT as a text beside a .csv. The build's own check compares them with the table."""
    files = {node.path: file for node, token, file, _ in files_named(parts)
             if token == "DAT:table"}
    for text in parts.texts:
        if isinstance(text.value, str) and is_csv(files.get(text.dat)):
            text.value = rows_beside(files[text.dat], text.value)


def _dats(tree):
    """(node, its token) of every DAT the build writes as one."""
    for node in tree.in_design_order():
        if not (node.is_container or node.is_palette or node.is_external):
            token = _parts.written_token(node)
            if token.startswith("DAT:"):
                yield node, token


def _given(parts, node):
    return text_given(node, parts.given.get(id(node.raw)),
                      parts.design.network.get("table_data"))


def files_named(parts) -> Iterator[Tuple[Any, str, str, Any]]:
    """(node, its token, the file as the design names it, the text or the rows the design gives
    it or None) of every DAT that keeps its text in a file."""
    for node, token in _dats(parts.design):
        file = _names.text_file(node.params_or_none() or {}, node.raw.get("file"), token)
        if file:
            yield node, token, file, _given(parts, node)


def left_to_a_file(parts) -> List[Tuple[Any, str]]:
    """[(node, the file as the design names it)]: the DATs that keep their text in a file
    and get none from the design (``design_parts.settle``). In a build that links them
    (``design.linked``) a file that another DAT of the design gives its text is filled."""
    named = list(files_named(parts))
    found = [(node, file) for node, _, file, given in named if given is None]
    if not _design.linked(parts.design.network, "named"):
        return found
    filled = {_parts.file_key(file) for _, _, file, given in named if given}
    return [(node, file) for node, file in found if _parts.file_key(file) not in filled]


def _is_loaded(params: dict) -> bool:
    """Whether a switch is on with which TouchDesigner loads a DAT's file by itself. Either one is
    enough, also where ``file`` is an expression (read on 2025.33550)."""
    given = {str(key).lower(): value for key, value in params.items()}
    for code in ("loadonstart", "syncfile"):
        value = given.get(code)
        if isinstance(value, dict):
            value = value.get("value", value.get("raw"))
        if value is not None and _flags.is_on(value):
            return True
    return False


def by_expression(parts) -> List[str]:
    """One sentence for each DAT whose ``file`` is an expression and which gets no text and no
    rows from the design: it was empty without a word. (That the file has to travel with the
    project is said in ``files_needed``, ticket 269.)"""
    said = []
    for node, token in _dats(parts.design):
        if not _names.file_expression(node.params_or_none() or {}, node.raw.get("file"), token) \
                or _given(parts, node) is not None:
            continue
        word = _held(token)
        said.append(f"'{node.rel_path}': its \"file\" is an expression, and a build reads no file "
                    f"through one. The design gives it no {word}, so '{node.rel_path}' comes out "
                    f"of the build empty."
                    + (" \"sync\" is not read either." if _flags.is_on(node.raw.get("sync"))
                       else "")
                    + (" TouchDesigner fills it when it loads the built file, if the file is there."
                       if _is_loaded(node.params_or_none() or {}) else
                       f" Put the {word} in the design, give the path as plain text, or switch on "
                       f"\"loadonstart\" in its parameters: TouchDesigner loads the file then."))
    return said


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
    device = _project_name.device(rel)
    why = ("it is an address, not a path" if _ADDRESS.match(rel) else
           "it is absolute" if rel.startswith("/") else
           "it names a drive" if re.match(r"[A-Za-z]:", rel) else
           "it contains '..'" if ".." in rel.split("/") else
           "it names a folder" if not rel.rsplit("/", 1)[-1].strip(". ") else
           f"it contains {_or(bad)}, which Windows takes in no file name" if bad else
           f"'{device}' is the name of a device to Windows, and no file can have it" if device
           else None)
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
    linked = _design.linked(tree.network, "named")
    said = [relative_file(node.name, file)[1]
            or linked and _project_name.record_refused(node.rel_path, file)
            for node, file in _text_files(tree)]
    return [sentence for sentence in said if sentence]


def of_a_build(parts) -> List[str]:
    """One sentence for each DAT of a linked build whose file the build of some project writes
    for itself: ``glow.toe`` in a project of another name is a file like any other."""
    if not _design.linked(parts.design.network, "named"):
        return []
    said = [_project_name.own_warning(node.rel_path, file)
            for node, file in _text_files(parts.design)]
    return [sentence for sentence in said if sentence]


def not_linked(parts) -> List[str]:
    """One sentence for each DAT whose ``file`` a build of one file does not link."""
    if _design.linked(parts.design.network, "named"):
        return []
    return [f"'{node.rel_path}': the file '{file}' is not linked, since this build puts every "
            f"text into the built file alone. Give the design \"standalone\": false to have it "
            f"linked as well." for node, _, file, _ in files_named(parts)]


def _held(token: str) -> str:
    return "rows" if token == "DAT:table" else "text"


def _left_message(node, file: str) -> str:
    word = _held(_parts.written_token(node))
    return (f"'{node.rel_path}': the design gives it no {word}, only the file '{file}'. The "
            f"build takes the {word} from that file in the output folder, where td_validate "
            f"does not look; without the file '{node.rel_path}' comes out empty. Put the "
            f"{word} in the design, or the file in that folder before the build.")


def taken_message(dat: str, token: str, file: str) -> str:
    """The build's sentence for the DAT at ``dat`` that has its text from the ``file`` the design
    names, which was in the output folder: td_validate says that it will (``_left_message``)."""
    word = _held(token)
    return (f"'{dat}': the design gives it no {word}, so it has the {word} of the file '{file}', "
            f"which was in the output folder.")


def empty_message(dat: str, token: str, file: str, there: bool, artifact: str,
                  linked: bool = False) -> str:
    """The build's sentence for the DAT at ``dat`` that came out empty in ``artifact``, the built
    file. ``there``: the file is in the output folder and holds nothing. ``linked``: the build
    links the DAT to it all the same."""
    word = _held(token)
    none = f"the design gives it no {word}, and"
    kept = f" The DAT is linked to '{file}' all the same." if linked else ""
    if there:
        return (f"'{dat}' is empty in {artifact}: {none} the file '{file}' in the output folder "
                f"is empty. Put the {word} in the design, or in that file, and build again.{kept}")
    return (f"'{dat}' is empty in {artifact}: {none} there is no file '{file}' in the output "
            f"folder, where the build looks for it. Put the {word} in the design, or that file "
            f"in the output folder, and build again.{kept}")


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


def instead_of_file(parts, node, file) -> str:
    """What does what a path given to ``node`` under a key nobody reads may have meant, on an
    operator without a parameter ``file`` (``_way``); core/node_keys.py asks."""
    return _way(parts, node, _parts.written_token(node), file)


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
        if not under:
            continue
        own, other = (_names.constant_file(v) or v for v in (own, under[-1]))
        if other == own:
            continue
        used = _names.text_file({"file": other}, own, token) or other
        lost = other if used == own else own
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
            + [("FILE_NOT_LINKED", said) for said in not_linked(parts)]
            + [("FILE_NOT_READ", said) for said in not_read(parts)]
            + [("FILE_BY_EXPRESSION", said) for said in by_expression(parts)]
            + [("TABLE_FILE", said) for said in table_faults(parts)])
