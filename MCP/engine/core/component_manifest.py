"""Component interface manifest — shared by the MCP server and the offline builder.

`component_manifest` moved here verbatim from mcp_server.py (BUG-3): the offline builder
(toe_builder_bridge) must manifest-parse an `external_tox` component at build time to
resolve its inner in/out op names, and importing the server module from the builder would
be circular (mcp_server imports ToeBuilderBridge). mcp_server re-exports it under its
original `_component_manifest` name.

`manifest_from_tox` is the build-time acquisition path: toeexpand a .tox (or accept an
already-expanded .dir), parse it losslessly, and return the manifest plus the inner root
type and wrapper subcompname. Failures carry a machine-readable `kind` so callers can map
them to distinct user-facing messages.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import parm_text
from .unpacking import half_expanded, unpack

# toeexpand hang-guard for the BUILD path. 120s matched the harvest offline phase across
# all 277 shipped palette items with zero timeouts; the interactive expand_toe_file tool
# keeps its own, longer budget.
EXTERNAL_MANIFEST_TIMEOUT_S = 120


class ComponentManifestError(Exception):
    """Manifest acquisition failed. `kind` is one of:
    tool_missing | timeout | expand_failed | parse_failed."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


# The mode number of a .parm line says which texts follow the constant, in this order:
# the expression, the binding, and a custom parameter's default binding. Counted on every
# saved line of the 2025.33070 and 2025.33550 palettes: the bits give the number of texts
# on all but 103 of 457,000 lines each. The reader of that count took a single quote for a
# quotation mark and split code such as 'a'+str(b); core/parm_text.py does not, and none of
# the 31,600 saved lines read with it disagrees (ticket 260).
_PARM_TEXT_BITS = (0x10, 0x200, 0x200000)
_PARM_BINDING_BIT = 0x200


def _parm_mode(td_mode) -> str:
    """The mode in use: the last two bits of the mode number, 0 to 3. Read live in 2025.33550
    (ticket 134): par.mode agreed on 40 of 40 saved parameters, ten of each mode. The names
    are the ones expand_toe_file's summary shows and the td-network-analysis skill explains;
    "reference" is an exported parameter. The one place that reads these bits."""
    return ("constant", "expression", "reference", "bind")[td_mode & 3]


def _parm_text_in_use(td_mode) -> bool:
    """Does the parameter run on a text saved after its constant? Only in expression and
    binding mode. In constant mode TouchDesigner uses the constant and only keeps the text
    (ticket 124, read live in 2025.33550), and an exported parameter runs on neither. A line
    without a mode number says nothing: the text counts, as before."""
    return td_mode is None or _parm_mode(td_mode) in ("expression", "bind")


def parameter_line(line: str):
    """``(name, mode number, constant, text)`` of one line of a .parm file, None for a line
    of another kind. Constant and text are what TouchDesigner reads, without the file's own
    quotes and backslashes (core/parm_text.py).

    ``text`` is the one of the texts after the constant that drives the parameter (ticket 90:
    joined, a bound parameter read "X X", which is no Python): the binding when it is bound,
    else the first; "" when none is saved. Where the mode number does not account for the
    fields, as with an old line whose spaces stand in no quotes, nothing is dropped: the rest
    of the line, whole."""
    found = parm_text.fields(line)
    if len(found) < 3 or not re.fullmatch(r"-?\d+", found[1][0]):
        return None
    name, mode = found[0][0], int(found[1][0])
    bits = [b for b in _PARM_TEXT_BITS if mode & b]
    if not bits:                                     # no text saved: all of it is the constant
        return name, mode, found[2][0] if len(found) == 3 else line[found[2][2]:], ""
    constant, texts = found[2][0], found[3:]
    if len(texts) != len(bits):
        return name, mode, constant, line[texts[0][2]:] if texts else ""
    bound = _parm_mode(mode) == "bind" and _PARM_BINDING_BIT in bits
    return name, mode, constant, texts[bits.index(_PARM_BINDING_BIT) if bound else 0][0]


def saved_parameter(pval):
    """``(mode, value)``: what a parameter read from a .parm file runs on, for
    expand_toe_file's summary (ticket 134): its text where _parm_text_in_use says so, as in
    register_component's record, else its constant. A text that is saved but not in use is
    left out. An exported parameter ("reference") gives its own constant; the file does not
    hold the exported value."""
    value, text, td_mode = pval.value, pval.expression, pval.td_mode
    if td_mode is None:                              # not from a .parm file
        return ("expression", text) if text else ("constant", value)
    if not _parm_text_in_use(td_mode):
        return _parm_mode(td_mode), value
    return (_parm_mode(td_mode), text) if text else ("constant", value)


def _engine_imports():
    """Lazy-import the engine-rooted dependencies (parsers/, paths).

    This module may be loaded by absolute file path from contexts where MCP/engine is not
    on sys.path (the builder's unit tests add only repo root + server_core). Repo root IS
    reliably importable there (the bridge does `from paths import ...`), so fall back to
    the canonical bootstrap."""
    try:
        from parsers.lossless_parser import parse_toe_lossless
        from paths import resolve_td_tool, td_tool_missing_error
    except ImportError:
        import bootstrap
        bootstrap.setup()
        from parsers.lossless_parser import parse_toe_lossless
        from paths import resolve_td_tool, td_tool_missing_error
    return parse_toe_lossless, resolve_td_tool, td_tool_missing_error


def _listed(network) -> list:
    """Every operator of a parsed file: its path, parent, name, base type, family, type and
    depth."""
    ops = []
    for op in network.operators:
        ot = op.op_type or (f"{op.family.value}:{op.type}" if getattr(op, "family", None)
                            else getattr(op, "type", "")) or ""
        path = op.path.rstrip("/")
        if not path.startswith("/"):
            path = "/" + path
        ops.append({
            "path": path,
            "parent": path.rsplit("/", 1)[0],   # "" for depth-1 ops
            "name": path.split("/")[-1],
            "base": ot.split(":")[-1].lower() if ":" in ot else ot.lower(),
            "fam": ot.split(":")[0].upper() if ":" in ot else "",
            "op_type": ot,
            "depth": path.count("/"),
        })
    return ops


def _root(network, ops):
    """The file's root COMP, or None. For a parsed .toe prefer the declared root
    (metadata.root_comp, usually project1) so utility trees like /local can't win the
    tie-break; otherwise the shallowest COMP, ties broken by most descendants."""
    comps = [o for o in ops if o["fam"] == "COMP"]
    if not comps:
        return None
    root = None
    if getattr(getattr(network, "metadata", None), "mode", None) == "toe":
        root_name = getattr(network.metadata, "root_comp", None) or "project1"
        root = next((o for o in comps if o["depth"] == 1 and o["name"] == root_name), None)
    if root is None:
        min_depth = min(o["depth"] for o in comps)
        top = [o for o in comps if o["depth"] == min_depth]
        root = max(top, key=lambda c: sum(
            1 for o in ops if o["path"].startswith(c["path"] + "/")))
    return root


def _connectors(ops, scope: str):
    """(In ops, Out ops) directly inside the component at ``scope``, by name."""
    return tuple(sorted(({"name": o["name"], "op_type": o["op_type"]} for o in ops
                         if o["parent"] == scope and o["base"] == base),
                        key=lambda x: x["name"]) for base in ("in", "out"))


def components_inside(network) -> dict:
    """``{"root": the root's name, "components": {path below the root: {"inputs",
    "outputs"}}}``: the In and Out ops of every component of a file, "" being the root's
    own. For a component that is loaded with ``subcompname``: TouchDesigner loads the one of
    that name in place of the root (ticket 267). {} when the file has no component."""
    ops = _listed(network)
    root = _root(network, ops)
    if root is None:
        return {}
    ends = {o["path"]: {"inputs": [], "outputs": []} for o in ops if o["fam"] == "COMP"}
    for o in ops:
        side = {"in": "inputs", "out": "outputs"}.get(o["base"])
        if side and o["parent"] in ends:
            ends[o["parent"]][side].append({"name": o["name"], "op_type": o["op_type"]})
    top = root["path"]
    return {"root": root["name"], "components": {
        path[len(top) + 1:]: {side: sorted(got, key=lambda x: x["name"])
                              for side, got in found.items()}
        for path, found in ends.items() if path == top or path.startswith(top + "/")}}


def component_manifest(network) -> dict:
    """Extract a reusable component's interface (Round-4 #1b).

    A component .tox exposes its inputs/outputs via in/out operators. Connectors are
    matched by op-type family suffix (`:in`/`:out`) ONLY — names are reporting-only, so
    an op merely NAMED `in5` or `integrate1` is never a phantom connector. inputs/outputs
    are scoped to the DIRECT children of the interface COMP: normally the root COMP, but
    a Derivative palette wrapper (connector-less root + icon/help + same-name inner COMP)
    redirects to the inner comp — previously every nested in*/out* at any depth leaked in
    (a wrapper tox reported 14 bogus inputs). families and op/connection counts stay
    whole-network. The manifest lets an LLM wire a component referenced via `external_tox`
    without re-expanding it. Surfaced as the `manifest` field of
    expand_toe_file(mode='summary')."""
    ops, families = _listed(network), {}
    for o in ops:
        fam = o["op_type"].split(":")[0] if ":" in o["op_type"] else ""
        if fam:
            families[fam] = families.get(fam, 0) + 1

    # Interface COMP: the root COMP.
    root = _root(network, ops)

    wrapper = False
    if root is not None:
        scope = root["path"]
        direct = [o for o in ops if o["parent"] == scope]
        # Wrapper redirect ONLY when the root has no connectors of its own — a root
        # with real in/out children is the interface even if a same-name child exists.
        if not any(o["base"] in ("in", "out") for o in direct):
            inner = next((o for o in direct
                          if o["fam"] == "COMP" and o["name"] == root["name"]), None)
            if inner is not None:
                scope, wrapper = inner["path"], True
    elif ops:
        # No COMP in the list (already-scoped fragment): direct children of the
        # shallowest level are the interface candidates.
        scope = min(ops, key=lambda o: o["depth"])["parent"]
    else:
        scope = ""

    inputs, outputs = _connectors(ops, scope)
    return {
        "inputs": inputs,
        "outputs": outputs,
        "families": families,
        "operator_count": len(network.operators),
        "connection_count": len(network.connections),
        "interface_path": scope,
        "wrapper": wrapper,
        "summary": (f"{len(network.operators)} operators, {len(network.connections)} connections; "
                    f"inputs={[i['name'] for i in inputs]}, outputs={[o['name'] for o in outputs]}"
                    + (f" (wrapper: interface at {scope})" if wrapper else "")),
    }


def offline_entry(manifest: dict, inner_type: str, *, source: str, tox_path: str,
                  category: str = None, subcompname: str = None) -> dict:
    """Registry entry (KB/palette_components.json item schema) built from an OFFLINE
    manifest — shared by the palette harvest's offline phase and the user registration
    script. Indexes are enumerate()-assigned over the manifest's NAME-SORTED lists, so
    they are NOT connector order: consumers must stamp entry["harvest"]["method"]
    accordingly ("offline_manifest" -> the builder applies the strict name-authority
    wiring policy; the shipped registry's live phase overwrites with connector truth
    and stamps "offline_manifest+live")."""
    entry = {
        "source": source,
        "tox_path": tox_path,
    }
    if category is not None:
        entry["category"] = category
    entry.update({
        "wrapper": bool(manifest.get("wrapper")),
        "inner_type": inner_type or "COMP:base",
        "inputs": [{"index": n, "in_op": d["name"],
                    "family": (d.get("op_type") or "").split(":")[0]}
                   for n, d in enumerate(manifest.get("inputs", []))],
        "outputs": [{"index": n, "out_op": d["name"],
                     "family": (d.get("op_type") or "").split(":")[0]}
                    for n, d in enumerate(manifest.get("outputs", []))],
        "operator_count": manifest.get("operator_count"),
    })
    if entry["wrapper"] and subcompname:
        entry["subcompname"] = subcompname
    return entry


def manifest_from_tox(tox_path, timeout_s: int = EXTERNAL_MANIFEST_TIMEOUT_S) -> dict:
    """toeexpand + lossless-parse a .tox (or already-expanded .dir) and return
    `{"manifest": <component_manifest dict>, "inner_type": str, "subcompname": str|None,
    "contained_operators": [str], "parts": <components_inside dict or None>,
    "interface_files": {"cparm": str|None, "parm_values": {name: str},
    "parm_expressions": {name: str}}}`.

    `inner_type` is the op_type of the COMP at the manifest's interface_path (the token a
    placeholder .n would carry); `subcompname` is the wrapper's inner-comp leaf name when
    the manifest reports a wrapper, else None. Raises ComponentManifestError(kind=...) on
    every failure — callers decide whether that is fatal (wired component) or a warning.

    `contained_operators` (W7) is the sorted distinct op_type inventory scoped to the
    INTERFACE — ops strictly under interface_path, excluding the interface COMP itself —
    so wrapper icon/help plumbing never pollutes it. Computed here (the one place that
    holds both the parsed network and interface_path); `component_manifest()`'s own
    return is untouched, so expand_toe_file(mode='summary') is unaffected by
    construction.

    `interface_files` (W7 Δ7) carries the interface COMP's raw `.cparm` text (custom
    parameter DEFINITIONS live there) and its `.parm` VALUES (plain strings; non-default
    saved values live there) so the user-component engine can parse custom parameters
    without a second toeexpand. `parm_expressions` holds the expression or binding of the
    parameters that run on one; a text saved beside a constant in use is not in it.
    Multi-component/indexed .parm values are omitted (conservative).

    NOTE: the offline manifest name-sorts inputs/outputs — it is a NAME authority only,
    never a connector-index authority (index order ≠ name order on real comps)."""
    parse_toe_lossless, resolve_td_tool, td_tool_missing_error = _engine_imports()

    src = Path(tox_path)
    cleanup_dir = None
    try:
        if src.is_dir() and src.name.endswith(".dir"):
            toe_dir = src
        else:
            exe = resolve_td_tool("toeexpand")
            if not exe:
                raise ComponentManifestError("tool_missing", td_tool_missing_error("toeexpand"))
            cleanup_dir = Path(tempfile.mkdtemp(prefix="tdb_"))
            try:
                toe_dir, done = unpack(src, exe, cleanup_dir, timeout_s)
            except subprocess.TimeoutExpired:
                raise ComponentManifestError(
                    "timeout", f"toeexpand exceeded {timeout_s}s on '{src}'")
            if toe_dir is None:
                detail = (done.stderr or done.stdout or b"").decode(
                    "utf-8", errors="replace").strip()[:300]
                raise ComponentManifestError(
                    "expand_failed",
                    f"toeexpand produced no .dir output (rc={done.returncode})"
                    + (f": {detail}" if detail else ""))
            # Its In and Out ops may be in the part that is missing (ticket 252).
            lost = half_expanded(toe_dir, done.stderr, exe, src.name)
            if lost:
                raise ComponentManifestError("expand_failed", lost)

        try:
            network = parse_toe_lossless(toe_dir, registry=None, verbose=False, name=src.name)
            man = component_manifest(network)
            parts = components_inside(network) or None
        except ComponentManifestError:
            raise
        except Exception as pe:
            raise ComponentManifestError("parse_failed", str(pe))

        # Inner root type: the op_type of the COMP at interface_path (harvest logic).
        inner_type = None
        iface_op = None
        scope = (man.get("interface_path") or "").rstrip("/")
        contained = set()
        for op in network.operators:
            p = op.path.rstrip("/")
            if not p.startswith("/"):
                p = "/" + p
            if p == scope:
                inner_type = op.op_type or None
                iface_op = op
            elif scope and p.startswith(scope + "/") and op.op_type:
                contained.add(op.op_type)

        # Interface COMP extra files (W7 Δ7): raw .cparm text + flat .parm values.
        cparm_text = None
        parm_values = {}
        parm_expressions = {}
        if iface_op is not None:
            cf = (getattr(iface_op, "extra_files", None) or {}).get("cparm")
            if cf is not None and not getattr(cf, "is_binary", False):
                cparm_text = cf.content
            for pname, pval in (getattr(iface_op, "parameters", None) or {}).items():
                if isinstance(pval, str):
                    parm_values[pname] = pval
                elif hasattr(pval, "value") and isinstance(getattr(pval, "value"), str):
                    parm_values[pname] = pval.value
                    # AM4: the text after the constant is the par's expression
                    # (or bind) text. While the par runs on it, the constant is
                    # only TD's last cached value; in constant mode it is the
                    # other way round and the text is left out (ticket 124).
                    if getattr(pval, "expression", None) and \
                            _parm_text_in_use(getattr(pval, "td_mode", None)):
                        parm_expressions[pname] = pval.expression
                # indexed/dict component values: omitted (conservative)

        return {
            "manifest": man,
            "inner_type": inner_type or "COMP:base",
            "subcompname": scope.split("/")[-1] if man.get("wrapper") else None,
            "contained_operators": sorted(contained),
            "parts": parts,
            "interface_files": {"cparm": cparm_text, "parm_values": parm_values,
                                "parm_expressions": parm_expressions},
        }
    finally:
        if cleanup_dir is not None:
            shutil.rmtree(cleanup_dir, ignore_errors=True)
