"""A design through td_validate, td_build_project and the two builders, and what is in the
files they wrote.

For tests that ask what a design means (ticket 97). The two tools are called as a caller
calls them; the builders are called without the KB, for the lane that has none. The step
that needs TouchDesigner's own program (the collapse into one file) is replaced, so
everything here runs where TouchDesigner is not installed.

The files are read with decoders of their own, written from files TouchDesigner saved and
not from the builder's code: a fault of the writer must not be a fault of the test too.
"""
import asyncio
import copy
import json
import struct
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

def with_kb(cases, *needing):
    """``cases`` for ``parametrize``, those in ``needing`` with the KB marker: a build that
    writes a parameter looks its name up in the KB."""
    assert set(needing) <= set(cases), set(needing) - set(cases)
    return [pytest.param(c, marks=pytest.mark.requires_kb) if c in needing else c for c in cases]


BOTH = pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])


# ---------------------------------------------------------------------------
# The files
# ---------------------------------------------------------------------------
def cells(path) -> list:
    """The rows of a ``.table`` file as TouchDesigner lays them out: ``1\\n*``, then
    four-byte numbers with the high byte first (1, rows, columns, 0), then for each cell
    its kind (2), its length and its bytes. Checked on 70 saved tables; the builder's own
    files end in three more zero bytes, which are not read."""
    raw = Path(path).read_bytes()
    assert raw[:3] == b"1\n*", raw[:8]
    one, rows, cols, zero = struct.unpack(">4I", raw[3:19])
    assert (one, zero) == (1, 0), raw[:24]
    at, out = 19, []
    for _row in range(rows):
        out.append([])
        for _col in range(cols):
            kind, length = struct.unpack(">2I", raw[at:at + 8])
            assert kind == 2, (at, kind)
            out[-1].append(raw[at + 8:at + 8 + length].decode("utf-8"))
            at += 8 + length
    assert len(raw) - at in (0, 3), (len(raw), at)
    return out


def text_of(path) -> str:
    """The text of a DAT's ``.text`` file: ``2\\n*``, five four-byte numbers, the length
    and the bytes."""
    raw = Path(path).read_bytes()
    assert raw[:3] == b"2\n*", raw[:8]
    (length,) = struct.unpack(">I", raw[23:27])
    assert len(raw) == 27 + length, (len(raw), length)
    return raw[27:].decode("utf-8")


def parm(path) -> dict:
    """{parameter: the rest of its line} of a ``.parm`` file."""
    lines = Path(path).read_text(encoding="utf-8").split("\n")
    return {line.split(" ", 1)[0]: line.split(" ", 1)[1] for line in lines if " " in line}


def inputs(path) -> dict:
    """{input: the operator wired to it} of a ``.n`` file."""
    lines = Path(path).read_text(encoding="utf-8").split("\n")
    if "inputs" not in lines:
        return {}
    at = lines.index("inputs") + 2                 # "inputs", "{", the rows, "}"
    rows = lines[at:lines.index("}", at)]
    return {int(row.split("\t")[0]): row.split("\t")[1].strip() for row in rows}


def tree_of(top) -> dict:
    """{path below ``top``: the operator's token} of every operator in a built folder."""
    top = Path(top)
    return {path.relative_to(top).as_posix()[:-2]:
            path.read_text(encoding="utf-8").split("\n")[0]
            for path in top.rglob("*.n")}


def files_in(folder) -> dict:
    """{path below ``folder``: its bytes} of every file."""
    folder = Path(folder)
    return {path.relative_to(folder).as_posix(): path.read_bytes()
            for path in folder.rglob("*") if path.is_file()}


def tsv(path) -> list:
    """The rows of a tab-separated file, as any reader of one reads it."""
    lines = Path(path).read_bytes().decode("utf-8").splitlines()
    return [line.split("\t") for line in lines]


def shown(top, dat, folder=None):
    """What a DAT of a built folder shows: its text, or its rows. A linked one shows the
    file its ``file`` parameter names, below the output folder ``folder``."""
    node = Path(top) / f"{dat}.n"
    table = "table" in node.read_text(encoding="utf-8").split("\n")[0].lower()
    lines = node.with_suffix(".parm")
    link = parm(lines).get("file") if lines.is_file() else None
    if link is not None:
        path = Path(folder) / link.split(" ", 1)[1].strip().strip('"')
        return tsv(path) if table else path.read_bytes().decode("utf-8")
    return cells(node.with_suffix(".table")) if table else text_of(node.with_suffix(".text"))


# ---------------------------------------------------------------------------
# Many designs in one: a call of a tool reads the KB anew, so the tests put what they can
# into one design
# ---------------------------------------------------------------------------
_NAMED = ("name", "path", "parent", "from", "to", "src", "operator")
_NAMES_A_DAT = ("callbacks", "pixel_shader", "pixeldat")     # when it is one name, not a text


def prefixed(value, prefix, key=None):
    """``value``, a design or a part of one, with ``prefix`` before the name of every
    operator in it. The names of the helper DATs come out right too: ``<name>_pixel``."""
    if isinstance(value, dict):
        return {(prefix + k if key == "table_data" else k):
                copy.deepcopy(v) if k == "custom_pars" else prefixed(v, prefix, k)
                for k, v in value.items()}
    if isinstance(value, list) and key != "table_data":
        return [prefixed(v, prefix, "name" if key == "inputs" and isinstance(v, str) else None)
                for v in value]
    if isinstance(value, str) and (key in _NAMED or key in _NAMES_A_DAT and value.isidentifier()):
        return "/".join(step if step in ("", "..", "project1") else prefix + step
                        for step in value.split("/"))
    return copy.deepcopy(value)


def joined(designs: dict) -> dict:
    """One design of many: ``{prefix: design}``. The other keys of a design
    (``standalone``) must be the same in all of them."""
    out = {"operators": []}
    for prefix, design in designs.items():
        for key, value in design.items():
            value = prefixed(value, prefix, key)
            if isinstance(value, list):
                out.setdefault(key, []).extend(value)
            elif isinstance(value, dict):
                out.setdefault(key, {}).update(value)
            else:
                assert out.setdefault(key, value) == value, key
    return out


# ---------------------------------------------------------------------------
# The two builders, without the KB
# ---------------------------------------------------------------------------
def builder(folder, tox):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def packed(_name):
        """No built file, but the files it links: a build puts them in place once it is
        packed (ticket 208)."""
        b._guard().commit(b._linked_files)
    if tox:
        b = ToxBuilder(str(folder), verbose=False)
        b._collapse_tox = packed
    else:
        b = ToeBuilderBridge(str(folder), verbose=False)
        b._collapse = packed
    return b


def run(folder, design, tox):
    """(the folder the top level is written in, the builder) of a build that did not
    stop."""
    b = builder(folder, tox)
    design = copy.deepcopy(design)
    b.build_tox(design, "p") if tox else b.build_from_design(design, "p")
    return b.project_dir / ("p" if tox else "project1"), b


def refusal(folder, design, tox) -> str:
    """The sentence a builder refuses ``design`` with. Nothing is written before it."""
    with pytest.raises(ValueError) as stop:
        run(folder, design, tox)
    left = [p.name for p in Path(folder).rglob("*") if p.is_file()]
    assert left == [], left
    said = str(stop.value)
    assert "fault is the builder's" not in said, said
    return said


# ---------------------------------------------------------------------------
# The two tools
# ---------------------------------------------------------------------------
def validate(server, design, **more) -> dict:
    """td_validate's answer."""
    return json.loads(asyncio.run(server.call_tool("td_validate", {
        "network": copy.deepcopy(design), **copy.deepcopy(more)}))[0].text)


def said_by(verdict) -> list:
    """The sentences td_validate refuses a design with."""
    return [e["message"] for e in verdict.get("errors") or []] or (
        [verdict["error"]] if verdict.get("error") else [])


def build(server, folder, design, mode, route="network_design", **more) -> dict:
    """td_build_project's answer; a placeholder stands for the collapsed file."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def placeholder(ext):
        def collapse(self, name):
            path = Path(self.output_dir) / f"{name}.{ext}"
            path.write_bytes(b"placeholder for a collapsed file " * 4)
            self._guard().commit(self._linked_files)
            return path
        return collapse

    keep = ToxBuilder._collapse_tox, ToeBuilderBridge._collapse
    ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = placeholder("tox"), placeholder("toe")
    try:
        return json.loads(asyncio.run(server.call_tool("td_build_project", {
            route: copy.deepcopy(design), "project_name": "p", "output_dir": str(folder),
            "mode": mode, **copy.deepcopy(more)}))[0].text)
    finally:
        ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = keep


def built(server, folder, design) -> dict:
    """{mode: the folder its top level is written in} for a design td_validate calls valid
    and td_build_project builds, in both modes."""
    verdict = validate(server, design)
    assert verdict.get("valid") is True, said_by(verdict)
    tops = {}
    for mode in ("toe", "tox"):
        answer = build(server, Path(folder) / mode, design, mode)
        assert answer["status"] == "SUCCESS", answer
        tops[mode] = Path(folder) / mode / f"p.{mode}.dir" / ("p" if mode == "tox" else "project1")
    return tops


def refused(server, folder, design) -> str:
    """What td_build_project refuses ``design`` with, the same in both modes and before it
    writes a file; each sentence of it is one of td_validate's."""
    verdict = validate(server, design)
    assert verdict.get("valid") is not True, verdict
    messages = {}
    for mode in ("toe", "tox"):
        answer = build(server, Path(folder) / mode, design, mode)
        assert answer["status"] == "ERROR", answer
        messages[mode] = answer["message"]
        left = [p.name for p in (Path(folder) / mode).rglob("*") if p.is_file()]
        assert left == [], left
    assert messages["toe"] == messages["tox"]
    message = messages["toe"]
    assert "fault is the builder's" not in message, message
    rest = message
    for sentence in said_by(verdict):
        rest = rest.replace(sentence, "")
    assert not rest.strip(), (rest, said_by(verdict))
    return message
