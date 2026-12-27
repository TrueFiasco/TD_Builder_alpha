"""
TOE Builder Bridge

Converts TD Designer's JSON output to actual TOE files.
Uses the file-driven pattern from build_teardrop.py.
Uses ground truth for parameter validation.
"""

import importlib
import importlib.util
import math
import os
import posixpath
import re
import sys
import json
from pathlib import Path
from typing import Dict, List, Any, Optional
import yaml
import logging

from .param_name_resolver import (resolve_param_name, resolve_menu_value, kb_lists_parameter,
                                  kb_parameter_default)
from .output_guard import OutputGuard
from . import packing, working_folder

logger = logging.getLogger(__name__)

# Paths -- resolved via the canonical repo-root paths module (honors the
# TD_BUILDER_ROOT relocation knob). paths is importable here because
# param_name_resolver (imported above) self-bootstraps it onto sys.path.
from paths import (resolve_td_tool, td_tool_missing_error, KB_OPERATORS,
                   KB_PALETTE_COMPONENTS, KB_DOCKED_DATS, REPO_ROOT)
EXPERTISE_DIR = REPO_ROOT / "Agents" / "expertise"

# KB path for the docked-DAT specs (companion to operators.json, PR-reviewable).
DOCKED_DATS_PATH = KB_DOCKED_DATS


# Ticket 100: the `.build` file of every built .toe and .tox, written by both builders from
# this one place. It is old on purpose. The number must be no newer than any TouchDesigner
# that opens the file, and the builder cannot know which that will be. Measured 23 December
# 2026: TouchDesigner 2025.33070 opens a file that says 2025.33550 only after a dialog,
#   title "File load version conflict",
#   text  "Loading a file saved in Build: 2025.33550 into Build: 2025.33070 / Loading files
#          into a build that is older than they were saved in may cause compatibility
#          issues. Proceed with load?", buttons OK and Cancel,
# that holds the load until someone answers it; a script's loadTox() of such a .tox stops
# inside the call on the same dialog (TouchDesigner-drawn, with the file's path). 2025.31760
# is what every built file has said since the builder was written, older than every build
# this project has run (2025.32460 onwards), and it has never raised the dialog. It is NOT
# the KB's build and does not follow it. Before it is ever raised, measure:
#   1. in every build older than the new number: does a built .toe open, and a built .tox
#      load by script, without that dialog? (a newer number means dropping those builds);
#   2. in the newest build, with .tox files that differ in the `build` line only: which
#      parameters a design leaves out start elsewhere under each number;
#   3. what WRITTEN_WHEN_LEFT_OUT and NOT_KEPT_FROM_FILE must then hold: written, does
#      each read the written value, and does the oldest build warn on the line?
TD_BUILD_WRITTEN = "099.2025.31760"


def build_file_text() -> str:
    """The text of the `.build` file ("099.2025.31760" -> `version 099`, `build 2025.31760`)."""
    version, build = TD_BUILD_WRITTEN.split(".", 1)
    return (f"version {version}\nbuild {build}\ntime Fri Dec 20 10:00:00 2025\n"
            "osname Windows\nosversion 10\n")


# Ticket 100: TouchDesigner fills a parameter a file leaves out the way the build named in
# the file's `.build` did. Under 2025.31760, TouchDesigner 2025.33550 starts 12 parameters
# of 8 operators at another value than the declared default (ticket 92, 590 operators;
# nothing else differs on the 16 tried with each number). This list writes 9 of them, with
# the declared default of 2025.33550, whenever a design leaves them out; a design that sets
# one wins. A small tracked list of its own (operator, parameter, value, since), not KB
# data: it must work on KB 0.2.2 too, which has no starting values.
# - since None: the parameter exists in every build run here. Measured: written, it reads
#   the declared default in 2025.33550, and 2025.33070 reads it the same with no warning.
# - since a build: the parameter is new in that build. It is written only when the KB in use
#   lists it on that operator, since such a KB describes a build that has it; with no KB,
#   or KB 0.2.2 (2025.33070), there is no line and no warning. Measured: written, it reads
#   the declared default in 2025.33550, and 2025.33070 warns on the node ("Skipping
#   unrecognized parameter"), the price of a KB newer than the TouchDesigner in use.
# The other 3 of the 12 cannot be written: see NOT_KEPT_FROM_FILE.
WRITTEN_WHEN_LEFT_OUT = {
    "DAT:webserver": (("minprotocol", "tls12", None),),
    "CHOP:lag": (("snap", "on", None),),
    "POP:extrude": (("axis", "z", None),),
    "POP:sopto": (("polygons", "fiveandmoretoclosedlinestrip", None),),
    "POP:alembicin": (("indexunit", "seconds", None), ("loadtype", "nextframe", None),
                      ("sampleratemode", "filefps", None)),
    "POP:sphere": (("legacyorient", "off", "2025.33550"),),
    "POP:pointfilein": (("splatformat", "auto", "2025.33550"),),
}

# Ticket 100: parameters TouchDesigner does not keep from a built file. Under the older
# number of `.build`, 2025.33550 sets them to 0 after loading, whatever the file says
# (measured: 0.5 written, 0 read; the same file numbered 2025.33550 read 0.5). Declared
# default -1. A design that sets one gets a warning in the build's answer; the line is
# written as given.
NOT_KEPT_FROM_FILE = {
    "POP:texturemap": ("outsidenearfaru", "outsidenearfarv", "outsidenearfarw"),
}


def _codes_set(lines: list) -> set:
    return {ln.split(" ", 1)[0] for ln in lines if ln and ln != "?"}


def _left_out_lines(td_type: str, lines: list) -> list:
    """The .parm lines of WRITTEN_WHEN_LEFT_OUT for `td_type` that `lines` does not set."""
    given = _codes_set(lines)
    return [_parm_line(code, 0, value)
            for code, value, since in WRITTEN_WHEN_LEFT_OUT.get(td_type, ())
            if code not in given and (since is None or kb_lists_parameter(td_type, code))]


def _not_kept_warning(name: str, td_type: str, lines: list) -> Optional[str]:
    """One warning when the design sets a parameter of NOT_KEPT_FROM_FILE, else None."""
    codes = [c for c in NOT_KEPT_FROM_FILE.get(td_type, ()) if c in _codes_set(lines)]
    if not codes:
        return None
    them = "it" if len(codes) == 1 else "them"
    return (f"'{name}': TouchDesigner will not keep {', '.join(codes)} from this file: the "
            f"file names an older build ({TD_BUILD_WRITTEN.split('.', 1)[1]}), and "
            f"TouchDesigner 2025.33550 then sets {them} to 0 after loading. Set {them} after "
            f"loading (update_td_node_parameters, or a live script).")


# Pre-built component registry (KB/palette_components.json): per-item reference +
# interface metadata for the `palette` field. The builder writes a PLACEHOLDER COMP
# (enableexternaltox/externaltox/subcompname) that loads the component from the user's
# own TD install / palette / project when the file opens -- no Derivative content is
# embedded or redistributed. The interface metadata (inner in/out op names + families)
# is what lets wires to/from the placeholder survive external loading: TD re-binds
# compinputs .network entries and 'name/out1' path-form input refs by INNER op name
# (verified live 2025.32820; sibling-name refs to a not-yet-loaded COMP are dropped).
_PALETTE_COMPONENTS_CACHE = None
_PALETTE_COMPONENTS_CACHE_KEY = None


def _registry_file_sig(path) -> tuple:
    """(path, mtime_ns, size) — or (path, None, None) when absent/unreadable."""
    try:
        st = Path(path).stat()
        return (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(path), None, None)


def _component_registry():
    """The engine's core.component_registry — the merge, entry check and connector
    resolution td_validate uses too, so validation and build read one registry the same
    way. Loaded by file path when a foreign 'core' package shadows it (same reason as
    _import_manifest_module)."""
    global _COMPONENT_REGISTRY_MODULE
    if _COMPONENT_REGISTRY_MODULE is None:
        try:
            from core import component_registry as cr
            if not hasattr(cr, "merge_registries"):
                raise ImportError("foreign core package")
        except Exception:
            import importlib.util
            p = Path(__file__).resolve().parents[3] / "engine" / "core" / "component_registry.py"
            spec = importlib.util.spec_from_file_location("td_builder_component_registry", str(p))
            cr = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cr)
        _COMPONENT_REGISTRY_MODULE = cr
    return _COMPONENT_REGISTRY_MODULE


_COMPONENT_REGISTRY_MODULE = None


def _valid_user_component(spec) -> bool:
    """Shape-check ONE registry component so a malformed hand-edit is skipped at MERGE
    time instead of crashing resolution (loader contract: a user registry must never
    fail a build). See core.component_registry.entry_problem: inputs/outputs must be
    lists of objects with a whole-number index ("1" reads as 1), harvest an object."""
    return _component_registry().entry_problem(spec) is None


def _load_palette_components() -> dict:
    """Load the component registry: shipped KB/palette_components.json merged with the
    USER registry (paths.user_components_path(), default ~/.td_builder/, override via
    TD_BUILDER_USER_DIR) — the ONE loader seam. User entries win per component name.
    The merge itself is core.component_registry.read_registry, shared with td_validate.

    The cache is keyed on (path, mtime_ns, size) of BOTH files, so a registration made
    while the MCP server is running (register_user_component.py, an external process)
    is visible on the very next build — no restart. The merge builds a FRESH dict per
    (re)load; the shipped spec is never mutated in place. A malformed user file warns
    and falls back to shipped-only, and a damaged entry is skipped with a warning and
    recorded under "skipped" (a user registry must never fail a build).

    Tests may still inject a registry by assigning _PALETTE_COMPONENTS_CACHE directly:
    an injected cache is returned as long as the underlying files haven't changed
    since the key was computed (or no key exists yet)."""
    global _PALETTE_COMPONENTS_CACHE, _PALETTE_COMPONENTS_CACHE_KEY
    from paths import user_components_path
    user_path = user_components_path()
    key = (_registry_file_sig(KB_PALETTE_COMPONENTS), _registry_file_sig(user_path))
    if _PALETTE_COMPONENTS_CACHE is not None and (
            _PALETTE_COMPONENTS_CACHE_KEY is None or _PALETTE_COMPONENTS_CACHE_KEY == key):
        return _PALETTE_COMPONENTS_CACHE

    merged = _component_registry().read_registry(KB_PALETTE_COMPONENTS, user_path)
    _PALETTE_COMPONENTS_CACHE = merged
    _PALETTE_COMPONENTS_CACHE_KEY = key
    return merged


def _unknown_palette_error(component_name: str, op_name: str = None) -> ValueError:
    """The unknown-component error, with the nearest registered names (shared text with
    td_validate)."""
    return ValueError(_component_registry().unknown_component_message(
        component_name, _load_palette_components(), op_name))


# BUG-3: build-time interface manifests for external_tox components. The manifest logic
# lives in MCP/engine/core/component_manifest.py (shared with the server's expand tool);
# it is imported lazily because this module must keep importing in sys.path-minimal
# contexts (tests/unit adds only repo root + server_core) and the manifest is only needed
# when a design actually wires an external .tox.
_EXTERNAL_MANIFEST_CACHE = {}


ENGINE_CORE_ALIAS = "td_builder_core"


def _import_engine_core(name: str, probe: str):
    """Import engine ``core.<name>`` (checked by its attribute ``probe``); fall back to
    loading it by absolute file path — a foreign 'core' package already on sys.path
    would shadow a path insert (sys.path-minimal contexts).

    The fallback loads the engine's ``core`` folder as a package under a name of its own
    (``td_builder_core``) and imports the module from it. So a core module that needs
    another one (node_layout asks for wires and op_types) keeps its relative import, and
    gets the same module the builder holds, not a second copy with its own caches."""
    try:
        mod = importlib.import_module(f"core.{name}")
        if hasattr(mod, probe):
            return mod
    except Exception:
        pass
    if ENGINE_CORE_ALIAS not in sys.modules:
        folder = Path(__file__).resolve().parents[3] / "engine" / "core"
        spec = importlib.util.spec_from_file_location(
            ENGINE_CORE_ALIAS, str(folder / "__init__.py"),
            submodule_search_locations=[str(folder)])
        pkg = importlib.util.module_from_spec(spec)
        sys.modules[ENGINE_CORE_ALIAS] = pkg
        try:
            spec.loader.exec_module(pkg)
        except BaseException:
            sys.modules.pop(ENGINE_CORE_ALIAS, None)
            raise
    return importlib.import_module(f"{ENGINE_CORE_ALIAS}.{name}")


def _import_manifest_module():
    """engine core.component_manifest, imported when a design wires an external .tox."""
    return _import_engine_core("component_manifest", "manifest_from_tox")


# The rules the builder shares with td_validate, each one module of MCP/engine/core:
# How a design is read (core/design.py: the children of a node, its merged parameters,
# the "parent" form; td_validate reads it through the same module), GLSL uniforms, custom
# parameters, how wires are read, the item lists of a POP / Layer Mix TOP, every placement
# number (tile sizes, automatic layout, docked DATs) and how many inputs each operator
# type takes.
_DESIGN = _import_engine_core("design", "read")
_GLSL_UNIFORMS = _import_engine_core("glsl_uniforms", "check_uniforms")
_CUSTOM_PARS = _import_engine_core("custom_pars", "check_custom_pars")
_WIRES = _import_engine_core("wires", "design_wire_problems")
_ITEM_LISTS = _import_engine_core("item_lists", "take")
_LAYOUT = _import_engine_core("node_layout", "auto_positions")
# What a build of a design has to write, and the check that it did (ticket 78).
_PARTS = _import_engine_core("design_parts", "settle")
# Which shader DATs a build leaves out (ticket 337).
_STAGES = _import_engine_core("unused_stages", "left_out")
# How a text stands in a saved file: its quotes, backslashes and foreign letters (ticket 260).
_TEXT = _import_engine_core("parm_text", "written")
# The components TouchDesigner fills and a build leaves empty (ticket 249).
_BUILT_EMPTY = _import_engine_core("built_empty", "findings")
# The names TouchDesigner takes for an operator (ticket 209).
_OP_NAMES = _import_engine_core("op_names", "legal_name")
# The names a project can have, which is the name of its file (ticket 271).
_PROJECT_NAME = _import_engine_core("project_name", "problem")
# Where a new operator starts on a parameter the design leaves out (ticket 101).
_STARTS = _import_engine_core("starting_values", "write")
# The flags a new operator has on, and the ones a design gives (ticket 212).
_FLAGS = _import_engine_core("operator_flags", "settled")
_DAT_FILES = _import_engine_core("dat_files", "text_given")
# The last look at the parameter lines it has written (ticket 247).
_PARM_LINES = _import_engine_core("parm_lines", "findings")
# Which parameters name a file or a folder, measured on 2025.33550 (ticket 128).
_FILES = _import_engine_core("file_parameters", "style")
# The parameter writer's steps (ticket 104): how a value is read, the name a parameter is
# written under, and which values reach the menu step. A check of a design's menu values
# reads the same three modules, so it judges what the build writes.
_VALUES = _import_engine_core("param_values", "value_and_expr")
_NAMES = _import_engine_core("param_names", "written_name")
_MENU = _import_engine_core("menu_values", "menu_step")
_OFF = _import_engine_core("switched_off", "findings")
# Menus TouchDesigner fills from the computer it runs on (ticket 325).
_MACHINE = _import_engine_core("machine_filled", "finding")
# What a design says of a component it loads with external_tox, and what is really loaded:
# td_validate asks the same module (tickets 264 and 267).
_LOADED = _import_engine_core("loaded_component", "loaded")
TILE_W, TILE_H = _LAYOUT.TILE_W, _LAYOUT.TILE_H
COMP_TILE_W, COMP_TILE_H = _LAYOUT.COMP_TILE_W, _LAYOUT.COMP_TILE_H

# DOCKED_DATS: the helper DATs each op auto-creates + docks during a live create().
# Live TD does this automatically; the offline builder didn't (F6 was a partial,
# info-only stop-gap). The full per-op spec, read from live operators, lives in the KB
# at KB/docked_dats.json; this table (the GLSL TOP only) is the
# fallback used if that file is missing. Content DATs hold their shader/script text and are
# linked to a file beside the built one too (ticket 336). Table and loader live
# in core/node_layout.py: the layout planner reads the same answer, so td_validate
# leaves room for exactly the helpers the build docks.
DOCKED_DATS = _LAYOUT.BUILT_IN_DOCKED_DATS


def _load_docked_dats() -> dict:
    """The per-op docked-DAT specs, keyed by 'FAMILY:type' (e.g. 'TOP:glsl'):
    KB/docked_dats.json (cached), or the built-in DOCKED_DATS if that file cannot be read
    (``core/node_layout.load_docked_specs``)."""
    return _LAYOUT.load_docked_specs()


_INPUT_LIMITS = _import_engine_core("input_limits", "limits_for_token")
_OP_TYPES = _import_engine_core("op_types", "resolve")


def _load_external_manifest(resolved_path: Path) -> dict:
    """manifest_from_tox with a (path, mtime_ns, size)-keyed cache — the MCP server
    process is long-lived and a rebuilt .tox at the same path must not serve a stale
    manifest. Raises ComponentManifestError (kind in {tool_missing, timeout,
    expand_failed, parse_failed}). Unit tests monkeypatch THIS function (the seam)."""
    st = resolved_path.stat()
    key = (str(resolved_path), st.st_mtime_ns, st.st_size)
    hit = _EXTERNAL_MANIFEST_CACHE.get(key)
    if hit is None:
        hit = _import_manifest_module().manifest_from_tox(resolved_path)
        _EXTERNAL_MANIFEST_CACHE[key] = hit
    return hit


# The operator token of a design node (FAMILY:type, the first line of its .n file) is
# resolved by engine core/op_types.py, which the layout planner reads too: the alias
# table, the grounded tokens of KB/operators.json and the family rules live there.
OP_TYPE_MAP = _OP_TYPES.OP_TYPE_MAP
_alnum = _OP_TYPES.alnum
_load_build_token_index = _OP_TYPES.load_build_token_index


def _warn_default_top(op_type: str, internal_name: str) -> None:
    """An ungrounded type with no family becomes TOP:* -- warn loudly (logger.warning, not
    just verbose self.log): TD imports it as a base COMP when the token is wrong."""
    logger.warning(
        "_map_op_type: '%s' not grounded and not in OP_TYPE_MAP (no family given) - "
        "defaulting to TOP:%s; pass an explicit family to avoid this", op_type, internal_name)


def load_conversion_op_expertise() -> dict:
    """Load conversion operator requirements from expertise file.

    This makes the builder self-improving - update the YAML to change behavior. Read by
    core/input_limits.py, with its built-in defaults when the file cannot be read, so
    td_validate takes a conversion operator's first wire the way the build does.
    """
    return _INPUT_LIMITS.conversion_params(reload=True)


# Load once at module init, can be reloaded by calling load_conversion_op_expertise()
CONVERSION_OP_REQUIRED_PARAMS = load_conversion_op_expertise()


# Parameter name mapping (human-readable -> TD internal)
PARAM_NAME_MAP = {
    # Noise TOP
    "amplitude": "amp",
    "exponent": "exp",
    "harmonics": "harmon",
    "roughness": "rough",
    # Level TOP
    "brightness": "bright",
    "gamma": "gamma1",
    # Blur TOP
    "filtersize": "filterwidth",
    "size": "filterwidth",
    # Displace TOP
    "displaceamplitude": "displaceweight",
    # Bloom TOP
    "strength": "bloomstrength",
    "threshold": "bloomthresh",
    # Audio Filter CHOP
    "cutofffreq": "cutoff",
    "highfreq": "cutoffhigh",
    "filtertype": "filter",
    # Particles GPU
    "maxparticles": "maxparts",
    "emitrate": "birthrate",
    # Point Render
    "rendersize": "pointsize",
    "colorr": "cr",
    "colorg": "cg",
    "colorb": "cb",
    "alpha": "ca",
    # Force GPU
    "forcetype": "type",
    # Ramp TOP
    "type": "type",
    # Composite TOP
    "operand": "operand",
    "opacity": "opacity",
    # Resolution params
    "resolution": None,  # Special handling needed
    "numchannels": "channels",
    "device": "device",
    # Feedback
    "targetop": "top",
    # Lookup
    "colorlookup": "method",
    "preset": "preset",

    # === VANTA additions ===

    # Constant CHOP - channel names and values (TD uses const0name, const0value format)
    "name0": "const0name",
    "value0": "const0value",
    "name1": "const1name",
    "value1": "const1value",
    "name2": "const2name",
    "value2": "const2value",
    "name3": "const3name",
    "value3": "const3value",

    # Particle SOP
    "birthrate": "birthrate",
    "life": "life",
    "lifedur": "lifevar",
    "inherit": "inheritvel",

    # Force SOP
    "forcex": "forcex",
    "forcey": "forcey",
    "forcez": "forcez",

    # Add SOP
    "points": "points",

    # Limit SOP
    "miny": "miny",
    "minx": "minx",
    "minz": "minz",
    "maxy": "maxy",
    "maxx": "maxx",
    "maxz": "maxz",

    # Tube SOP
    "rad": "rad1",

    # Noise CHOP
    "channels": "channelname",

    # LFO CHOP
    "freq": "freq",

    # HSV Adjust TOP
    "satmult": "satmult",
    "valmult": "valmult",
    "huemult": "huemult",
    "hueoffset": "hueoff",
    "satoffset": "satoff",
    "valoffset": "valoff",
}

# Menu value mapping (label -> internal value)
MENU_VALUE_MAP = {
    # Noise types
    "perlin noise": "perlin2d",
    "perlin": "perlin2d",
    "simplex": "simplex3d",
    "sparse convolution": "sparse",
    "sparse": "sparse",
    # Ramp types
    "radial": "radial",
    "circular": "radial",
    "linear": "linear",
    # Analyze functions
    "average": "average",
    "maximum": "maximum",
    "minimum": "minimum",
    "rms": "rmspower",
    "rms power": "rmspower",
    # Audio filter types
    "bandpass": "bandpass",
    "lowpass": "lowpass",
    "highpass": "highpass",
    # Composite operands
    "add": "add",
    "over": "over",
    "screen": "screen",
    "multiply": "multiply",
    # Blur filter types
    "gaussian": "gaussian",
    "box": "box",
    "directional": "directional",
    # Force types
    "curl noise": "curlnoise",
    "curl": "curlnoise",
    # Lookup methods
    "preset": "preset",
    "dat": "dat",
}

# NOTE: CONVERSION_OP_REQUIRED_PARAMS is loaded from expertise at module init (see top of file)


def _td_emit_token(value: Any) -> str:
    """A constant of a .parm line. ``True`` is ``on`` and ``False`` is ``off``, as
    TouchDesigner writes them (it reads ``True``/``False``/``1``/``0`` too); every other value
    is a text, written as core/parm_text.py says."""
    if isinstance(value, bool):
        return 'on' if value else 'off'
    return _TEXT.written(value)


def _parm_line(code: str, mode, value, expr=None) -> str:
    """Serialize ONE .parm body line -- the only way the bridge emits one (W2b).

    ``'{code} {mode} {value}'`` for constants, ``'{code} {mode} {value} {expr}'``
    for expression modes (the caller supplies the mode; this function never picks
    one). Both are texts, written by core/parm_text.py alone: a value is never taken for
    one that is written already, so the quotes and backslashes of a design's text are its
    own (ticket 260). One field too many or too few on a line costs more than its own
    value: TouchDesigner then drops the parameters behind it, which fall back to their
    defaults without a word (read live in 2025.32820 and 2025.33550).

    Every .parm emission site must route through here -- including the paths that
    deliberately bypass _param_lines' validation/auto-promotion (GLSL uniforms,
    externaltox, docked-DAT links): "raw" means no KB name resolution and no
    expression auto-detection, never another way of writing a text.
    """
    token = _td_emit_token(value)
    if expr is not None:
        return f"{code} {mode} {token} {_TEXT.written(expr)}"
    return f"{code} {mode} {token}"


def _short_list(names, most: int = 6) -> str:
    """"a, b, c"; past ``most`` names "and N more"."""
    names = list(names)
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _last_of_each(lines: list) -> list:
    """The .parm lines with only the last one of each parameter; every "?" stays."""
    last = {line.split(" ", 1)[0]: i for i, line in enumerate(lines)}
    return [line for i, line in enumerate(lines)
            if line == "?" or last[line.split(" ", 1)[0]] == i]


def _twice_warning(name: str, code: str, dropped: list, kept) -> str:
    """The warning for a parameter the builder sets itself (a uniform, a link) and the
    design gives as well: what stands in the lines, shown as texts. What a design gives
    twice: core/menu_values.given_twice."""
    shown = [(" ".join(text for text, *_where in _TEXT.fields(v)) or '""')[:40]
             for v in [*dropped, kept]]
    return (f"'{name}': the parameter {code} is given more than once ({', '.join(shown)}); "
            f"only the last, {shown[-1]}, was written.")


def _component_files(td_type: str, lines: list) -> list:
    """The component files a node with these .parm lines loads when the built file is opened
    (ticket 271): constants, for what an expression gives is not known here. None under
    `externaltox` where `enableexternaltox` is off, which is on when nothing is said; an
    expression may switch it on. An Engine COMP's own `file` has no such switch."""
    said = {}
    for line in lines:
        if line != "?":
            code, mode, value = [text for text, *_where in _TEXT.fields(line)][:3]
            said[code] = value if mode == "0" else None
    codes = ["file"] if td_type == "COMP:engine" else []
    switch = said.get("enableexternaltox")
    if switch is None or not _LOADED.reads_as_off(switch):
        codes.append("externaltox")
    found = [_FILES.named("File", said.get(code)) for code in codes]
    return [path for path, _absolute in filter(None, found)]


def _py_str_literal(s: str) -> str:
    """A single-quoted Python string literal for `s`, safe to embed in a TD parameter
    EXPRESSION (G6).

    The externaltox expression for user/derivative sources is
    `app.userPaletteFolder + '<seg>'`; a raw f-string breaks on an apostrophe in the
    path ("/my's/comp.tox" -> unbalanced quotes -> TD load error). Only the Python layer
    is done here: _parm_line writes the whole expression as the file needs it."""
    return "'" + str(s).replace("\\", "\\\\").replace("'", "\\'") + "'"


# Auto-promotion of plain-string params to mode-49 expressions: whether a plain text is
# written as an expression. The rule (a TD global at the start of a token; a file path
# such as externaltox never) is core/param_values.py's since ticket 104.
_is_expression = _VALUES.is_expression


# Where shader/script text goes. Owner ruling, ticket 336 (2026-12-26), which corrects how
# ticket 72 read "Embed by default": the text is embedded AND linked. In EVERY build (.toe
# and .tox) it lives inside the DAT (its .text/.table in the archive), so the built file
# opens alone. The DAT is linked to a file as well (`file`, a relative path, and `syncfile`),
# which TouchDesigner takes in place of the text inside wherever it is there; design-level
# "standalone": true leaves that out. What a design without the key gets is one constant,
# core/design.LINKED_BY_DEFAULT. TD resolves a relative `file` against the folder of the
# OPEN project. Never an absolute path from either (ticket 17, still in force).
# The three link parameters of a DAT (file, syncfile, loadonstart) and the rule that
# takes them out of its parameters are in core/param_names.py (take_file_link).

# Which design fields carry the text of an op's docked DAT, by the DAT's role
# (core/design_parts.py, which td_validate reads too).
_ROLE_FIELDS = _PARTS.ROLE_FIELDS
# Every key of an operator or container that the builder reads, plus the ones a design
# may carry as remarks or that td_convert writes. Anything else is named in a warning,
# so a misspelled key is never dropped without a word.
_NODE_KEYS = frozenset((
    "name", "type", "family", "path", "parent", "position", "tile", "viewport", "flags",
    "parameters", "params", "expressions", "uniforms", "inputs",
    "operators", "children", "containers", "connections", "network",
    "palette", "external_tox", "externaltox", "embed_tox", "palette_runtime",
    "customPars", "custom_pars", "customPages",
    "content", "text", "textContent", "script", "rows", "data", "tableData", "file", "sync",
    "keep_helpers",
    "shader_dat", "python_class", "build_token", "td", "extra_files",
    "id", "role", "purpose", "reason", "comment", "comments", "note", "notes",
    "description", "label", "why")) | frozenset(f for fs in _ROLE_FIELDS.values() for f in fs)
# The files are written as UTF-8 without a byte order mark. A DAT that has the Default
# Read Encoding menu is told so: left to a guess, or on the cp1252 many projects carry, a
# non-ASCII character is garbled on load and, with sync on, written back garbled.
_DATS_WITH_READ_ENCODING = frozenset((
    "DAT:text", "DAT:table", "DAT:filein", "DAT:execute", "DAT:chopexec", "DAT:datexec",
    "DAT:opexec", "DAT:panelexec", "DAT:parexec", "DAT:pargroupexec"))

_truthy = _DESIGN.truthy     # a design toggle as true or false


def _checked_relative_file(op_name: str, path, output_dir: Path) -> str:
    """The design's DAT `file` path with forward slashes, or a ValueError that names the
    operator and the path. The rule is core/dat_files.relative_file's; here comes what only
    the disk shows: a link in the output folder that leads out of it, and a folder of the
    file's name."""
    rel, wrong = _DAT_FILES.relative_file(op_name, path)
    root = Path(output_dir).resolve()
    if not wrong and root not in (root / rel).resolve().parents:
        wrong = _DAT_FILES.refused(op_name, path, "it lands outside the output folder")
    if not wrong and (root / rel).is_dir():
        wrong = _DAT_FILES.refused(op_name, path, "there is a folder of that name")
    if wrong:
        raise ValueError(wrong)
    return rel


class ToeBuilderBridge:
    """Bridge between TD Designer JSON and TOE file generation."""

    def __init__(self, output_dir: Path, verbose: bool = True):
        self.output_dir = Path(output_dir)
        self.verbose = verbose
        self.toc_entries = []
        self.project_dir = None
        # target_op -> [source_ops], both by their path below the project ("x/a/t"), so two
        # operators of one name on two levels never share a wire (ticket 173).
        self.connections = {}
        # target_op -> one {"input", "label"} per entry of self.connections[target_op]:
        # the input number the wire asked for (None = next free input).
        self.wire_info = {}
        self._parent_wires = set()     # (key, source) of the wires from component to component
        self._design_exprs = {}  # id(operator) -> {param: expression}, see _sort_expressions
        # Path below the project of a palette / external_tox component ->
        # {"inputs": [...], "outputs": [...], "path": ...}; and the same entries by node.
        self.palette_io_map = {}
        self._loaded_io = {}
        self.container_io_map = {}  # BUG-C FIX: Maps container_name -> {"outputs": [...]} for regular containers
        self.external_components = []  # Round-4 #1: external-tox refs, for the build-log summary
        self.build_warnings = []  # A5: loud non-fatal drops, surfaced in the tool envelope
        # Ticket 17: every tile this build wrote, {scope: {name: (x, y, w, h, docked_to)}},
        # read back from the .n text in _write_file; overlaps become an advisory warning.
        self._placed = {}
        # Where each node with no position goes ({scope: {name: [x, y]}}) and the path the
        # top level is written in; set by _plan_layout.
        self._auto, self._auto_root = {}, None
        # "lfo1: wavetype 'sine' written as 'sin'" -- parameters stored under another
        # name or value than the design gave; a dict as an ordered set. See adjusted().
        self._adjusted = {}
        # Components the design defines itself (containers with children). Primed by
        # _prepass_design_comps; see _write_design_comp_network for the wiring policy.
        self.design_comp_io = {}       # id(container dict) -> interface entry
        self.design_comp_by_rel = {}   # path below the project -> entry (source resolution)
        self._design_comp_at = {}      # written container path -> entry
        self._op_families = {}         # path below the project -> family (_source_family)
        # Every declared wire, as the (target key, source) pair the connection map holds,
        # and the ones actually written. A declared wire that never lands fails the build
        # (_raise_on_unwritten_wires), so a SUCCESS receipt counts only wires in the file.
        self._declared_wires = set()
        self._written_wires = set()
        self._wire_entries = {}        # a declared wire -> where the caller wrote it
        self._docked: dict = {}       # path below the project of each helper DAT -> its host
        self._repeated: set = set()   # conversion operators whose wire is a source they name
        self._inputs_at = _WIRES.inputs_at(None)    # ... for a top-level node's `inputs`
        self._place_root = "project1"
        self.wires_written = 0         # wire rows written (.n inputs lines + compinputs rows)
        self.starting_values = 0       # starting values written for left-out parameters
        self._wires_normalized = False # set once _prepass_design_comps rebuilt self.connections
        # Every build embeds the text of its DATs; these say which DATs it links to files too
        # (core/design.linked). Each build entry point sets them from the design.
        self._links_from(None)
        self._reset_file_tracking()
        self._unfinished = None        # the folder of a build that is not yet in place
        self._turn = None              # this build's turn (working_folder.take_turn)
        # The built file's name ("<project>.toe"/".tox"): keys this build's entries in the
        # output folder's record of what the builder wrote (output_guard.OutputGuard).
        self._artifact = None
        self._as_tox = False    # a .tox is built: a path in it begins beside the project

    def log(self, msg: str):
        if self.verbose:
            print(msg)
        logger.info(msg)

    def _guard(self, artifact: str = None) -> OutputGuard:
        """The output folder as this build sees it, one for the whole build: it holds the
        files the build links until the built file exists. Replacing a file the builder did
        not last write, or one another project links, keeps a Backup/ copy first and says so
        in build_warnings."""
        if self._output is None:
            self._output = OutputGuard(self.output_dir, artifact or self._artifact or "(unnamed)",
                                       self._warn, self.log)
        return self._output

    def files_not_written(self) -> list:
        """The files a linked build that made no file has not written (ticket 208): what
        was in the output folder is as it was."""
        return sorted(self._guard().planned())

    def _file_name(self, project_name, network: dict, otherwise: str) -> str:
        """The name of the built file: the caller's, else the design's "project", else
        `otherwise`. One that is more than a name is refused in the words the tool uses
        (core/project_name.py, ticket 271)."""
        name = (_PROJECT_NAME.given(project_name) or _PROJECT_NAME.given(network.get("project"))
                or otherwise)
        refused = _PROJECT_NAME.problem(name)
        if refused:
            raise ValueError(refused)
        return name

    def _fresh_working_folder(self, artifact: str) -> Path:
        """The empty folder this build writes into ("clock.toe" -> clock.toe.new). It becomes
        clock.toe.dir when the design has passed every check (_put_in_place); what is there
        stays till then. A build of the same name at work in this process ends first
        (ticket 271)."""
        self._turn, made = working_folder.take_turn(self.output_dir,
                                                    artifact.rpartition(".")[0])
        if artifact.casefold() in {file.casefold() for file in made}:
            self._warn(f"Another build of '{artifact}' into this folder ran at the same time. "
                       f"This one came after it and replaced the file it made: give each its "
                       f"own project_name to keep both.")
        self._unfinished = working_folder.fresh(self.output_dir, artifact)
        return self._unfinished

    def _put_in_place(self):
        """Every part of the design is written and checked, and until here nothing of the
        output folder has changed. Now the unpacked project and the list of its components
        take the place of what is there; what is not the builder's own is kept under Backup/
        (output_guard.py, ticket 271). A build without a component removes the list an earlier
        one left (ticket 269)."""
        self._raise_if_it_loads_itself()
        guard = self._guard()
        refused = guard.refused(self._dat_links)
        if refused:
            raise ValueError(" ".join(refused))
        self.project_dir = guard.put_project(self.project_dir, self._toc)
        self._unfinished = None
        self.project_written = True
        if self._summary is not None:
            rel, text = self._summary
            guard.write(rel, text.replace("\n", os.linesep).encode("utf-8"))
            self.log(f"  Wrote component summary: {rel} "
                     f"({len(self.external_components)} components)")
        else:
            self._drop_component_summary()

    def _build_over(self, made):
        """The build has ended, with the file `made` or without one."""
        turn, self._turn = self._turn, None
        try:
            if self._unfinished is not None:
                working_folder.discard(self._unfinished)
                self._unfinished = None
        finally:
            if turn is not None:
                working_folder.end_turn(turn, self._artifact if made else None)

    def _warn(self, w: str):
        """Record (and log) a loud non-fatal finding for the build-result `warnings`."""
        self.build_warnings.append(w)
        self.log(f"    WARNING: {w}")

    def adjusted(self, most: int = 20) -> list:
        """The build result's `adjusted` lines: what was written differently from what
        the design asked for, so a caller can compare. Empty for most builds."""
        lines = list(self._adjusted)
        more = len(lines) - most
        return lines[:most] + ([f"... and {more} more"] if more > 0 else [])

    def _parameters(self, op: dict) -> dict:
        """The parameters an operator or container asks for, as a copy: `parameters`, or
        `params` (td_convert's and td_validate's spelling), with its own `expressions`
        ({"sx": "op('null1')['scale']"}) and the ones listed elsewhere in the design
        (_sort_expressions) merged in. The one merge every reader of a design uses
        (core/design.py)."""
        return _DESIGN.merged_params(op, self._design_exprs.get(id(op)))

    # One parameter value of a design -> (value, expression or None, may be promoted);
    # an object that is no value fails the build. core/param_values.py (ticket 104).
    _value_and_expr = staticmethod(_VALUES.value_and_expr)

    def _say_name(self, owner: str, given, written: str):
        """One `adjusted` line: the design's name for a parameter was read as `written`."""
        self._adjusted[f"{owner}: {given} written as {written}"] = True

    def _write_parm(self, path: str, lines: list, name: str, td_type: str = ""):
        """Write a node's .parm file (`lines` from "?" to "?") with one line for each
        parameter, however many of the builder's steps gave it one (ticket 156): an empty
        link and the helper DAT docked for it, or a uniform and the parameter that holds it.
        The last line stays (the builder's own links come last); a value of the design that
        goes with another line is named in a warning."""
        given = {}
        for line in lines:
            if line != "?":
                given.setdefault(line.split(" ", 1)[0], []).append(line.split(" ", 2)[2])
        for code, values in given.items():
            dropped = [v for v in values[:-1] if v not in ('""', values[-1])]
            if dropped:
                self._warn(_twice_warning(name, code, dropped, values[-1]))
        lines = _last_of_each(lines)
        self._loaded += [(name, tox) for tox in _component_files(td_type, lines)]
        self._write_file(path, "\n".join(lines) + "\n")

    def _writer_params(self, op: dict, worked_out: dict, own=None, linked=None) -> dict:
        """The dictionary the parameter writer (_param_lines) gets for ``op``:
        core/design_parts.writer_params, the one working-out a check of a design's menu
        values reads too (ticket 104). ``own`` is what this build added at write time (a
        conversion operator's source from its first wire), ``linked`` the link parameters
        it pointed at docked DATs.

        ``worked_out`` is what this build's own steps left of the parameters. It is
        written only by a direct call that settled no design (a test calling
        _write_operator), where there is no node to ask about."""
        parts = getattr(self, "_parts", None)
        node = parts.design.node_of(op) if parts is not None else None
        if node is None:
            return worked_out
        return _PARTS.writer_params(node, parts, own=own, linked=linked)

    def _warn_unread_keys(self, nodes):
        """Name every key of an operator or container the builder does not read. The field
        that carries the text of a helper DAT ("keys" of a Ramp TOP) is read on an operator
        that has this helper; a "network" that is no object is read on none."""
        parts = getattr(self, "_parts", None)
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            of = parts.design.node_of(node) if parts is not None else None
            known = _NODE_KEYS | _PARTS.helper_fields(of, _load_docked_dats())
            unread = [k for k in node if isinstance(k, str) and not k.startswith("_") and
                      (k not in known or
                       k == "network" and node[k] and not isinstance(node[k], dict))]
            if unread:
                shown = []
                for k in unread[:8]:
                    near = "customPars" if "custom" in k.lower() else _DESIGN.near_key(k, known)
                    near = None if near == k else near
                    shown.append(f"'{k}'" + (f" (did you mean '{near}'?)" if near else ""))
                self._warn(f"'{node.get('name')}': the builder does not read "
                           f"{', '.join(shown)}, so it had no effect.")
            ops, _, nested = _DESIGN.children(node)
            self._warn_unread_keys(list(ops) + list(nested))

    def _plan_layout(self, network: dict, root: str):
        """Where every node with no position goes (core/node_layout.py, ticket 19): the
        same places td_validate predicts. ``root`` is the path the top level is written
        in."""
        try:    # an expression listed apart can set the parameter a docked DAT stands for
            listed = _DESIGN.listed_expressions(network, self._listed_roots())[0]
        except Exception:  # noqa: BLE001 -- _sort_expressions names what is wrong
            listed = {}
        parts = getattr(self, "_parts", None)       # it knows which DATs are left out
        self._auto = _LAYOUT.auto_positions(network, _load_docked_dats(),
                                            _LAYOUT.builder_type, root, listed,
                                            parts.design if parts is not None else None)
        self._auto_root = root

    def _auto_default(self, node: dict, parent_path: str, name, fallback) -> list:
        """The planned place of a node with no position, or ``fallback`` when the plan did
        not see it (a direct call that skipped ``_plan_layout``)."""
        root = self._auto_root
        if root is None:
            return list(fallback)
        scope = parent_path[len(root) + 1:] if parent_path.startswith(root + "/") else (
            "" if parent_path == root else None)
        got = self._auto.get(scope, {}).get(str(name))
        return list(got) if got is not None else list(fallback)

    def _position(self, op: dict, default) -> list:
        """[x, y] of an operator. A design may write [x, y], {"x", "y"}, or the
        {"tile": [x, y, ...]} that td_convert gives. Where a node sits never fails a
        build: anything else takes the default place, with a warning."""
        got, readable = _LAYOUT.read_position(op, default)
        if readable:
            return got
        self._warn(_LAYOUT.position_problem(op.get("name"), op.get("position"), default))
        return list(default)

    def _warn_palette_param_drop(self, component_name: str, op_name: str, dropped: dict):
        """A5 — record (and log) that parameter values on a palette reference are
        NOT applied. Pre-Palette-v2 behavior silently discarded them while the
        registration chunk text told the assistant to set them: green build,
        wrong output. Loud, non-fatal; surfaced via the build-result envelope."""
        w = _component_registry().palette_param_drop_message(component_name, op_name, dropped)
        self.build_warnings.append(w)
        self.log(f"    WARNING: {w}")

    @working_folder.in_its_turn
    def build_from_design(self, design: dict, project_name: str = None) -> Optional[Path]:
        """
        Convert TD Designer's network_design JSON to TOE file.

        Args:
            design: The network_design dict from TD Designer output
            project_name: Override project name (default: from design)

        Returns:
            Path to generated .toe file, or None if failed
        """
        self.log("\n" + "=" * 60)
        self.log("Building TOE from TD Designer output")
        self.log("=" * 60)

        # Extract design data
        network = self._design_itself(design)
        project_name = self._file_name(project_name, network, "untitled")
        self._links_from(network)
        self._reset_file_tracking()
        self._artifact = f"{project_name}.toe"
        # Ticket 78: one node for a component the design describes twice, and a stop,
        # before any file is written, on a part of the design no build would write.
        network = self._settle(network, as_tox=False, root="project1")

        # Setup directories
        working_folder.make_output_folder(self.output_dir)
        self.project_dir = self._fresh_working_folder(self._artifact)
        self.toc_entries = []

        # Build connection map
        self._build_connection_map(network.get("connections", []))

        # BUG-3: prime component interfaces before ANY op writes (design order is
        # arbitrary; a consumer may be written before its palette/external_tox comp).
        self._prepass_component_io(network)

        # =================================================================
        # BUG-012 FIX: Extract table_data map for Table DAT operators
        # table_data is specified at design level, needs merging into operators
        # =================================================================
        self.table_data_map = network.get("table_data", {})

        # 1. Write system files
        self._write_system_files()

        # 2. Write project container
        self._write_project_container(network)

        # 2b. Write the /perform Window COMP every TD project ships
        self._write_perform_window()

        self._placed = {}
        self._plan_layout(network, "project1")

        # 3. Write containers and operators
        containers = network.get("containers", [])
        for container in containers:
            self._write_container(container, "project1")

        # 3b. Write flat operators (directly under project1, no container)
        flat_operators = network.get("operators", [])
        if flat_operators:
            self.log(f"[3b/5] Writing {len(flat_operators)} flat operators...")
            for idx, op in enumerate(flat_operators):
                self._write_operator(op, "project1", idx)

        # 3c. Nodes that would sit on top of each other: advice, never a failure.
        self._advise_overlaps()
        # 3d. Ticket 72: name files an earlier linked build left that this one ignores.
        self._report_unused_files()

        # 4. Write TOC
        toc_path = self._write_toc(project_name)

        # 4b. External-tox component summary (build log)
        self._write_component_summary(project_name)
        self._put_in_place()

        # 5. Collapse to TOE
        toe_path = self._collapse(project_name)

        if toe_path:
            self.log("\n" + "=" * 60)
            self.log(f"[SUCCESS] Created: {toe_path}")
            self.log(f"         Size: {toe_path.stat().st_size} bytes")
            self.log("=" * 60)

        return toe_path

    def _write_component_summary(self, project_name: str):
        """Compose a per-project build-log summary of the external-tox components a build
        references (Round-4 #1) — `<project>.components.md` in the output dir. Each entry is
        a reusable, file-backed component; this makes the project self-documenting and is the
        place a component manifest (inputs/outputs/params) is surfaced (extended in #1b).
        Ticket 269: its heading names the built file, since a .toe and a .tox of one name
        share the list, and a build without such a component removes the one it left."""
        # Every operator is written: from here on the files are read (ticket 178).
        working_folder.open_ahead(self.project_dir, self.toc_entries)
        # Ticket 101, the one call for both builders: a parameter the design leaves out
        # starts where a new operator starts, when the KB in use says where.
        self.starting_values = _STARTS.write(getattr(self, "_parts", None), self.project_dir,
                                             _parm_line)
        # Both builders (.toe here, .tox in ToxBuilder.build_tox) call this right after the
        # last operator is written and before collapsing, so it is the one place every
        # declared wire, and every operator and text of the design (ticket 78), can be
        # checked against what was written. An operator that is missing is named before
        # the wires it takes with it.
        self._raise_on_lost_parts()
        self._raise_on_unwritten_wires()
        self._say_what_is_given_twice()
        self._say_which_extension_is_lost()
        self._say_what_is_in_a_files_form()
        self._say_what_is_left_empty()
        self._say_what_is_unchecked()
        self._say_which_size_is_lost()
        self._say_what_is_switched_off()
        self._say_what_the_computer_fills()
        self._say_what_a_parameter_loads()
        self._say_what_the_flags_do()
        self._say_which_texts_are_not_expressions()
        self._say_what_the_dat_files_do()
        comps = getattr(self, "external_components", None)
        # The last one: it leaves out what another check has said (ticket 247).
        self._say_which_lines_are_lost()
        if not comps:
            return                          # an earlier build's list goes in _put_in_place
        lines = [f"# {self._artifact} — external components ({len(comps)})", ""]
        for c in comps:
            lines.append(f"- **{c['name']}** (`{c['td_type']}`) -> `{c['tox']}`  _(at `{c['path']}`)_")
        self._summary = f"{project_name}.components.md", "\n".join(lines) + "\n"

    def _drop_component_summary(self):
        """Remove the list of components an earlier build of this file left, now that it
        loads none (ticket 269). A list of the other kind of file (.toe, .tox) stays, and
        so does a text with a line no builder writes."""
        project_name = self._artifact.rpartition(".")[0]
        path = self.output_dir / f"{project_name}.components.md"
        try:
            heading, *rest = path.read_text(encoding="utf-8").splitlines()
        except (OSError, ValueError):       # none there, or not a text of the builder's
            return
        # An older builder's heading names the project without its kind.
        ours = any(re.fullmatch(re.escape(f"# {of} — external components (") + r"\d+\)", heading)
                   for of in (self._artifact, project_name))
        if ours and all(not line or line.startswith("- **") for line in rest):
            try:
                path.unlink()
            except OSError as e:
                self._warn(f"'{path.name}' in the output folder lists the components of an "
                           f"earlier build and could not be removed ({e.strerror or e}): "
                           f"{self._artifact} loads none.")

    def _build_connection_map(self, connections: list):
        """Build a map of target -> [sources] from connections list.

        BUG-B FIX: Also stores normalized palette paths.
        If dst is 'audioAnalysis/in1', also store under 'audioAnalysis'
        so palette embedding can find connections to palette inputs.
        """
        self.connections = {}
        for conn in connections:
            if not isinstance(conn, dict):
                continue  # refused by the pre-pass, which rebuilds this map from every wire
            src = conn.get("from", "")
            dst = conn.get("to", "")
            if dst and src:
                if dst not in self.connections:
                    self.connections[dst] = []
                self.connections[dst].append(src)

                # BUG-B FIX: Normalize palette input paths
                # If dst contains /in followed by number or end, also store under base name
                # e.g., "audioAnalysis/in1" -> also store under "audioAnalysis"
                import re
                match = re.match(r'^(.+)/in\d*$', dst)
                if match:
                    base_name = match.group(1)
                    if base_name not in self.connections:
                        self.connections[base_name] = []
                    if src not in self.connections[base_name]:
                        self.connections[base_name].append(src)

    def _sort_expressions(self, network: dict):
        """Hand every expression listed apart from its operator to that operator.

        The list may stand at design level or on a container. An entry is what the
        designer expert writes, {"operator": "viz/level1", "param": "opacity",
        "expression": "..."}, or {"parameter": "viz/level1/opacity", "expression": "..."}.
        _parameters merges them like the operator's own `expressions`. An entry that
        names no operator of the design is a warning. Read by core/design.py; the top
        level may be called project1 or by the name of the file being built."""
        self._design_exprs, unread = _DESIGN.listed_expressions(network, self._listed_roots())
        for sentence in unread:
            self._warn(sentence)

    def _listed_roots(self) -> tuple:
        """The names a listed expression may call the top level: project1, the name of the
        file being built, or the one its component has in a .tox (core/op_names.py)."""
        name = (self._artifact or "").rpartition(".")[0]
        return ("project1", name, _OP_NAMES.legal_name(name))

    def _write_system_files(self):
        """Write root-level system files for a `.toe` project (Round-4 #8 — make `.toe`
        first-class).

        Ground-truthed against a real TD-saved `.toe`: `.start` is plain `cookrate`/`realtime`
        lines (NOT a `?`-delimited .parm block, which the bridge used to write), and a
        `.application` (desk/pane/winplacement) layout is REQUIRED — without it the project
        opens with no network editor. The displayed pane targets `/project1` (the bridge nests
        the build under a `project1` container)."""
        self.log("\n[1/5] Writing system files...")

        self._write_file(".build", build_file_text())  # ticket 100: one fixed number, see TD_BUILD_WRITTEN
        self._write_file(".start", "cookrate 60\nrealtime on\n")
        self._write_file(".grps", "-2\n0\n")
        self._write_file(".root", "end\n")
        self._write_file(".parm", "?\n?\n")
        self._write_file(".application",
                         "\n#Desk..\n# layout \ndesk -c * \ndesk -n pane1 *\n\n"
                         "#pane1\ndesk -p /project1 pane1\ndesk -t neteditor pane1\ndesk -k 0 pane1\n"
                         "neteditor -c 0 -e 1 -G 0.75 -o 0 -r 1 -P 0.8 -s 0 -w 0 -x 0 -t 1 -d 1 -g 0 -p pane1\n\n"
                         "winplacement ontop=0 mode=auto posx=0 posy=0 sizex=1280 sizey=720 "
                         "enable=1 perform.path=/perform perform.start=0\n")

        self.log("  Created 6 system files")

    def _write_project_container(self, network: dict):
        """Create main project container."""
        self.log("\n[2/5] Creating project container...")

        resolution = network.get("resolution", [1920, 1080])

        self._write_file("project1.n",
                         f"COMP:container\n{_LAYOUT.tile_line(*_LAYOUT.PROJECT_TILE)}\n"
                         "flags =  parlanguage 0\nend\n")
        self._write_file("project1.parm",
                         "?\n" + _parm_line("w", 0, resolution[0]) + "\n"
                         + _parm_line("h", 0, resolution[1]) + "\n?\n")
        # .panel shares the .parm line grammar; same emitter.
        self._write_file("project1.panel",
                         "?\n" + _parm_line("screenw", 0, resolution[0]) + "\n"
                         + _parm_line("screenh", 0, resolution[1]) + "\n?\n")

        (self.project_dir / "project1").mkdir(exist_ok=True)
        self.log("  Created project container")

    def _write_perform_window(self):
        """Write the /perform Window COMP at the project root (ground-truthed from a TD
        save+expand). Every TD project ships one; its `winop` points at the project root
        (project1) so the Performance window displays the build. Without it a built .toe
        opens with no perform window."""
        self._write_file("perform.n",
                         f"COMP:window\n{_LAYOUT.tile_line(*_LAYOUT.PERFORM_TILE)}\n"
                         "flags =  viewer 1 parlanguage 0\ncolor 0.67 0.67 0.67 \nend\n")
        self._write_file("perform.parm",
                         "?\n" + _parm_line("winop", 0, "project1") + "\n"
                         + _parm_line("justifyh", 0, "center") + "\n"
                         + _parm_line("justifyv", 0, "center") + "\n?\n")
        (self.project_dir / "perform").mkdir(exist_ok=True)
        self.log("  Created /perform window COMP")

    def _flags_tokens(self, node: dict, td_type: str) -> str:
        """The TD `.n` `flags` tokens of a design's node, written with the token `td_type`:
        the flags a new operator of that type has on, with the ones the design gives in their
        place (core/operator_flags.py, ticket 212: a Geometry COMP starts with render,
        display and pickable on). Returned trailing-space-terminated so a call site writes
        `flags =  {tokens}parlanguage 0`, which is `flags =  parlanguage 0` when none is on.

        Ground-truthed from a real TD 2025.32820 save (NewProject.toe expanded via toeexpand):
        node flags serialize as `<name> on` EXCEPT `viewer`, which is numeric `viewer 1`
        (e.g. real geo1.n: `flags =  picked on current on render on display on parlanguage 0`;
        a default viewer op: `flags =  viewer 1 parlanguage 0`). Emit order follows TD's observed
        order (current, viewer, render, display, ...); `parlanguage 0` stays the trailing token at
        the call site. `bypass`/`lock` were not present in that sample and use the boolean `on`
        convention shared by every other boolean flag (they are not exercised by the release path).
        """
        return "".join(f"{word} " for word in _FLAGS.tokens(td_type, node.get("flags")))

    @staticmethod
    def _tile_line(op: dict, td_type: str, position: list, w: int, h: int) -> str:
        """The ``tile`` line of a node of the design. ``w`` and ``h`` are the size of its
        tile, but for an Annotate COMP that gives its own (core/node_layout.py, ticket 282)."""
        return _LAYOUT.tile_line(*position, *_LAYOUT.tile_size(op, td_type, (w, h)))

    def _write_container(self, container: dict, parent_path: str):
        """Write a container and its operators."""
        name = container.get("name", "container")
        if container.get("external_tox") or container.get("externaltox"):
            # Ticket 97: the component that file is, like an operator that names one. It
            # was written as an empty Container COMP that named no file.
            self._write_operator(container, parent_path, 0, name)
            return
        position = self._position(container, self._auto_default(
            container, parent_path, name, _LAYOUT.CONTAINER_HOME))

        # Support flat, nested, and children formats:
        # Flat: {"operators": [...], "connections": [...]}
        # Nested: {"network": {"operators": [...], "connections": [...]}}
        # Children: {"children": [...]} - alternative operator specification
        # The one child rule (core/design.py): "operators", else "network", else "children".
        operators, container_connections, nested_containers = _DESIGN.children(container)

        container_path = f"{parent_path}/{name}"

        # Palette / pre-built component reference: the container IS a registered
        # component -> write the external-tox placeholder instead (raises on unknown).
        palette_name = container.get("palette")
        if palette_name:
            # A5 fail-loud: same drop as the operator-level palette branch
            dropped = self._parameters(container)
            if dropped:
                self._warn_palette_param_drop(palette_name, name, dropped)
            if _CUSTOM_PARS.has_custom_pars(container):
                self._warn(_CUSTOM_PARS.no_effect_message(name, f"palette '{palette_name}'"))
            self.log(f"  Palette component '{palette_name}' as '{name}'")
            self._embed_palette_v2(palette_name, name, parent_path, position)
            return

        # BUG 2: honour the container's type/family (e.g. type:"geometry",family:"COMP")
        # instead of always writing a generic COMP:container, and apply its `parameters`
        # (instancing/instanceop/instancetx.../material) the same way operators do. Falls
        # back to COMP:container when no type is given (legacy copy-paste containers).
        td_type = self._map_op_type(container.get("type", "container"),
                                    parent_path, container.get("family"))

        self.log(f"  Creating container: {name} ({td_type}, {len(operators)} operators)")

        # Write container .n file (honor the container's render/display/... flags — BUG-2)
        self._write_file(f"{container_path}.n", f"""{td_type}
{self._tile_line(container, td_type, position, COMP_TILE_W, COMP_TILE_H)}
flags =  {self._flags_tokens(container, td_type)}parlanguage 0
{self._parent_rows(parent_path, name)}end
""")

        # Write container .parm file (apply the container's own parameters via the shared loop)
        # Custom parameters (.cparm) and their values are split off first (BUG-K).
        custom, container_params, custom_lines = self._custom_pars(
            container, name, td_type, self._parameters(container), container_path)
        parm_lines = ["?"]
        parm_lines += self._param_lines(self._writer_params(container, container_params),
                                        td_type, container.get("type", "container"),
                                        container_path, parent_path, name)
        parm_lines += custom_lines
        parm_lines.append("?")
        self._write_parm(f"{container_path}.parm", parm_lines, name, td_type)
        if custom:
            self._write_custom_parameters(container_path, *custom)

        # Create container directory
        (self.project_dir / container_path).mkdir(parents=True, exist_ok=True)

        # Process container-internal connections (copy-paste friendly)
        # Expand local names to full paths and add to global connection map
        # Both builders settle every wire up front (_prepass_design_comps rebuilds the
        # connection map from each wire's one spelling); this registration is only for
        # a direct call that skipped the pre-pass.
        if getattr(self, "_wires_normalized", False):
            container_connections_to_add = []
        else:
            container_connections_to_add = container_connections
        scope = self._scope_of(container_path)
        for conn in container_connections_to_add:
            src = conn.get("from", "")
            dst = conn.get("to", "")
            if src and dst:
                # Expand to full path if not already qualified
                if "/" not in src:
                    src = f"{scope}/{src}"
                if "/" not in dst:
                    dst = f"{scope}/{dst}"
                # Add to connection map
                if dst not in self.connections:
                    self.connections[dst] = []
                if src not in self.connections[dst]:
                    self.connections[dst].append(src)

        if container_connections:
            self.log(f"    Added {len(container_connections)} container connections")

        # This container's interface (In/Out ops) was primed by _prepass_design_comps —
        # out-op resolution (BUG-C) no longer depends on design order. Registering the
        # written path lets _write_operator recognise this container's In ops.
        entry = self.design_comp_io.get(id(container))
        if entry is not None:
            self._design_comp_at[container_path] = entry

        for idx, op in enumerate(operators):
            self._write_operator(op, container_path, idx)

        # BUG-J FIX: Recursively process nested containers
        for nested in nested_containers:
            self._write_container(nested, container_path)

        # Wires INTO this container: TD-native compinputs block in <name>.network.
        if entry is not None:
            self._write_design_comp_network(entry, parent_path)

    def _param_lines(self, params, td_type, op_type, full_path, container_path, name) -> list:
        """Build the .parm body lines (between the leading/trailing '?') from a builder
        `parameters` dict: ground-truth validation + name resolution, vector/indexed
        expansion, expression detection and the expression-map overlay. Shared by
        _write_operator and _write_container so COMP containers apply their `parameters`
        (instancing/instanceop/instancetx.../material) the same way operators do (BUG 2).

        Which way each parameter goes (a list form, a name that is no parameter, the name
        it is written under, whether it runs on an expression) is decided by the walk in
        core/menu_values.py, which a check of a design's menu values walks too (ticket
        104). What is written for each is decided here."""
        owner = self._in_design(full_path)
        lines = []
        # What the loaded file's saved values replace is named by _say_what_is_loaded.
        lost = set(_LOADED.lost_values(params)) if op_type == _LOADED.LOADED else ()

        # resolve_param_name is looked up here, at call time: the KB-derived resolver
        # (param_name_resolver, which asks core/param_names.py).
        for entry in _MENU.entries(params, td_type, op_type, name, resolve=resolve_param_name):
            param_name, param_value = entry.given, entry.value
            if entry.kind == _MENU.BLOCKS or (
                    entry.kind in (_MENU.RESOLUTION, _MENU.VECTOR) and entry.written
                    and str(entry.written) != str(param_name)
                    and not _MENU.as_the_table_wrote(param_name, entry.names[:len(
                        param_value) if isinstance(param_value, (list, tuple)) else None],
                        td_type)):
                # a list under a label, and a list of blocks (ticket 254); not where the
                # old table wrote the same fields (translate: tx, ty, tz), as on main
                self._adjusted[f"{name}: {param_name} written as "
                               f"{_short_list(entry.names)}"] = True
            if entry.kind == _MENU.BLOCKS:
                # a list of blocks: its fields are the entries that follow (ticket 254)
                continue
            # Handle resolution specially
            if entry.kind == _MENU.RESOLUTION:
                for i, comp_name in enumerate(entry.names):
                    value, expr, auto = self._value_and_expr(name, comp_name, param_value[i])
                    if not expr and auto and isinstance(value, str):    # as in t (ticket 259)
                        expr = _MENU.text_expression(value, td_type, comp_name)
                        value = 0 if expr else value
                    lines.append(_parm_line(comp_name, 49, value, expr) if expr
                                 else _parm_line(comp_name, 0, value))
                continue

            # Handle vector parameter expansion: t, r, s, p, pivot -> tx/ty/tz, rx/ry/rz, etc.
            if entry.kind == _MENU.VECTOR:
                for i, comp_name in enumerate(entry.names):
                    if i < len(param_value):
                        comp_value, expr, auto = self._value_and_expr(
                            name, comp_name, param_value[i])
                        # Check if component value is an expression
                        text = (_MENU.text_expression(comp_value, td_type, comp_name)
                                if not expr and auto and isinstance(comp_value, str) else None)
                        if expr:
                            lines.append(_parm_line(comp_name, 49, comp_value, expr))
                        elif text is not None:
                            lines.append(_parm_line(comp_name, 49, 0, text))
                        elif _VALUES.is_raw(param_value[i]) or isinstance(comp_value, str):
                            # a text of a vector is no menu word: as given (ticket 259)
                            lines.append(_parm_line(comp_name, 0, comp_value))
                        else:
                            td_value = self._format_param_value(comp_value)
                            lines.append(_parm_line(comp_name, 0, td_value))
                continue

            # Handle indexed params like fromrange: [0, 1] -> fromrange1: 0, fromrange2: 1
            if entry.kind == _MENU.INDEXED:
                base_name = entry.names[0]
                for i, val in enumerate(param_value):
                    indexed_name = f"{base_name}{i+1}"
                    raw = _VALUES.is_raw(val)
                    val, expr, auto = self._value_and_expr(name, indexed_name, val)
                    text = (_MENU.text_expression(val, td_type, indexed_name)
                            if not expr and auto and isinstance(val, str) else None)
                    if expr:
                        lines.append(_parm_line(indexed_name, 49, val, expr))
                    elif text is not None:
                        lines.append(_parm_line(indexed_name, 49, 0, text))
                    elif raw or isinstance(val, str):
                        # a text of a numbered list is no menu word: as given (ticket 259)
                        lines.append(_parm_line(indexed_name, 0, val))
                    else:
                        td_value = self._format_param_value(val)
                        lines.append(_parm_line(indexed_name, 0, td_value))
                continue

            if entry.kind == _MENU.TWICE:       # named by _say_what_is_given_twice
                continue

            if entry.kind in (_MENU.NO_PLACE, _MENU.NO_LABEL):
                # A value under a name that stands for several parameters, where it has no
                # one meaning for them (core/param_groups.py, ticket 248), under a word or a
                # label that leads to no one parameter for it (core/param_names.py, tickets
                # 261 and 273), or under a name with a space that is no label, which no
                # parameter of TouchDesigner has: left out, in the
                # words td_validate uses, by the place below the root (``c/n1``): the path
                # this build writes it at, without the root in front.
                self._warn(_MENU.left_out_sentence(full_path.split("/", 1)[-1], td_type, entry))
                continue

            if entry.kind == _MENU.PARTS:
                # A name that stands for several parameters (core/param_groups.py, ticket
                # 248): the one value is written to each of them.
                for part in entry.names:
                    td_value = (param_value if entry.raw
                                else resolve_menu_value(part, param_value))
                    if entry.expression:
                        lines.append(_parm_line(part, 49, td_value, entry.expression))
                        self._note_expression(owner, td_type, part)
                    else:
                        lines.append(_parm_line(part, 0, td_value))
                        self._note_named_file(owner, td_type, part, td_value)
                revalued = (not entry.expression and not isinstance(param_value, bool)
                            and str(td_value).lower() != str(param_value).lower())
                self._adjusted[
                    f"{name}: {param_name} written as {', '.join(entry.names)}"
                    + (f" with value {str(param_value)[:40]!r} written as "
                       f"{str(td_value)[:40]!r}" if revalued else "")] = True
                continue

            if param_name in lost and isinstance(param_value, (list, tuple)):
                continue    # named already, and no one line of the file says a list

            # The name the parameter is written under (BUG-001: the KB-derived resolver,
            # then the sibling rule) and the expression it runs on, given or detected.
            td_param_name = entry.written

            # Resolve the value to TD's serialized form (menu label -> internal value,
            # bool -> on/off). The former ground_truth.py param-schema validation layer was
            # INERT since birth (it pointed at a never-shipped corpus and every lookup
            # fail-soft returned "invalid", so this menu-resolve branch always ran); it was
            # quarantined in W3a. Name resolution is done above by resolve_param_name against
            # the shipped KB — the single source of truth. See quarantine/README.md.
            # {"raw": X} is written as it is and never gets there (ticket 105).
            td_value = (param_value if entry.kind == _MENU.RAW
                        else resolve_menu_value(td_param_name, param_value))

            expression = entry.expression
            if expression:
                # Mode 49 = Python expression (mode 17 is for CHOP expressions).
                lines.append(_parm_line(td_param_name, 49, td_value, expression))
                self._note_expression(owner, td_type, td_param_name)
            else:
                # Mode 0 = constant
                lines.append(_parm_line(td_param_name, 0, td_value))
                self._note_named_file(owner, td_type, td_param_name, td_value)
            listed = (_MENU.list_left_as_text(name, param_name, td_type, td_param_name, td_value)
                      if isinstance(param_value, (list, tuple)) and not expression else None)
            if listed:      # None where both tools say list_for_one (ticket 253)
                self._warn(listed)
            # another name, or the parameter's own in another letter case (ticket 156); the
            # fields of a list of blocks are named with the list (above)
            renamed = str(td_param_name) != str(param_name) and not entry.whole
            revalued = (not expression and not isinstance(param_value, bool)
                        and str(td_value).lower() != str(param_value).lower())
            if renamed or revalued:
                self._adjusted[
                    f"{name}: {param_name}"
                    + (f" written as {td_param_name}" if renamed else "")
                    + (f"{' with' if renamed else ''} value {str(param_value)[:40]!r} "
                       f"written as {str(td_value)[:40]!r}" if revalued else "")] = True

        return _last_of_each(lines)     # a list (t) and one of its components (tx)

    def _write_operator(self, op: dict, container_path: str, idx: int, default_name=None):
        """Write a single operator."""
        name = op.get("name", default_name or f"op{idx}")
        op_type = op.get("type", "null")
        op_family = op.get("family")  # Extract explicit family field
        position = self._position(op, self._auto_default(
            op, container_path, name, _LAYOUT.row_position(idx)))

        # =================================================================
        # BUG-002 FIX PART 2: Detect COMP operators with children
        # If operator is a container type (container, panel, geo, base, etc.)
        # AND has children/operators, delegate to _write_container
        # =================================================================
        if self._is_comp_with_children(op):
            self.log(f"    Detected COMP with children: {name} - delegating to _write_container")
            self._write_container(op, container_path)
            return

        # =================================================================
        # OPERATOR-LEVEL EXPRESSIONS - Merge into params with expression mode
        # Supports: {"expressions": {"sx": "op('null1')['scale']", ...}}
        # =================================================================
        params = self._parameters(op)  # a copy: the design is never written to

        # =================================================================
        # PALETTE / PRE-BUILT COMPONENT REFERENCE
        # Usage: {"name": "audio", "palette": "audioAnalysis"}
        # Writes an external-tox placeholder from KB/palette_components.json; raises
        # on unknown names. (The legacy embed_tox / palette_runtime fields are gone --
        # reference unregistered .tox files with 'external_tox' instead.)
        # =================================================================
        palette_component = op.get("palette")
        if palette_component:
            # A5 fail-loud: parameter values (incl. merged expressions) never
            # reach a palette placeholder — it loads the component's .tox at
            # open time with its SAVED defaults. Silently accepting them made
            # a green build produce wrong output.
            if params:
                self._warn_palette_param_drop(palette_component, name, params)
            if _GLSL_UNIFORMS.has_uniforms(op.get("uniforms")):
                self._warn(_GLSL_UNIFORMS.no_effect_message(name, f"palette '{palette_component}'"))
            if _CUSTOM_PARS.has_custom_pars(op):
                self._warn(_CUSTOM_PARS.no_effect_message(name, f"palette '{palette_component}'"))
            self._embed_palette_v2(palette_component, name, container_path, position)
            return

        # =================================================================
        # STANDARD OPERATOR BUILDING
        # =================================================================

        # Map to TouchDesigner type (pass explicit family if provided)
        td_type = self._map_op_type(op_type, container_path, op_family)

        # Round-4 #1 — external-tox component reference. The op points at an external .tox
        # file instead of embedding it: write a COMP whose externaltox/enableexternaltox
        # params load that file's contents on open (a compartmentalised, reusable, file-backed
        # component). Defaults to a base COMP unless the design gives an explicit COMP type.
        # Recorded for the per-project build-log component summary.
        # The path is emitted RAW (mode 0, quoted), NOT through _param_lines: its expression
        # auto-detection false-positives on substrings like 'ext.' in 'text.tox' and would
        # silently promote a constant file path to a broken mode-49 expression.
        external_raw_lines = []
        external_tox = op.get("external_tox") or op.get("externaltox")
        if external_tox:
            if not (op_family and op_family.upper() == "COMP"):
                td_type = "COMP:base"
            tox_ref = _LOADED.path_of(op)
            external_raw_lines.append(_parm_line("externaltox", 0, tox_ref))
            # On, unless the design says itself whether the file is loaded (ticket 267).
            if not _LOADED.gives(params, "enableexternaltox"):
                external_raw_lines.append(_parm_line("enableexternaltox", 0, "on"))
            # subcompname loads a wrapper .tox's inner comp directly (palette-proven
            # mechanism); emitted RAW like externaltox — never through _param_lines
            # expression auto-detection.
            part = _LOADED.take_part(params)
            if part is not None:
                external_raw_lines.append(
                    _parm_line("subcompname", 49, "", part[1]) if part[1] else
                    _parm_line("subcompname", 0, str(part[0])))
            # Its other values keep the names the design gives them: they are the loaded
            # component's own, not the placeholder's (ticket 264).
            op_type = _LOADED.LOADED
            comp_path = f"{container_path}/{name}".replace("project1/", "")
            self.external_components.append(
                {"name": name, "path": comp_path, "tox": tox_ref, "td_type": td_type,
                 "source": "project", "file": tox_ref})
            # Contents load from the .tox at runtime; create an empty dir to load into.
            (self.project_dir / f"{container_path}/{name}").mkdir(parents=True, exist_ok=True)
            # BUG-3: interface entry primed by _prepass_component_io; record the real path.
            entry = self._loaded_entry(container_path, name)
            if entry is not None:
                entry["path"] = f"{container_path}/{name}"

        # Ticket 17: a DAT's `file` (op field or parameters["file"]) is checked and taken
        # out of the normal param flow; below its text is embedded, and its link written
        # unless the design is "standalone": true.
        file_link = (self._take_file_link(op, params, name, td_type)
                     if td_type.startswith("DAT:") else None)

        # Warn if conversion operator is missing required source parameter
        if td_type in CONVERSION_OP_REQUIRED_PARAMS:
            req_info = CONVERSION_OP_REQUIRED_PARAMS[td_type]
            req_param = req_info["required"]
            param_keys_lower = [p.lower() for p in params.keys()]
            if req_param not in params and req_param.lower() not in param_keys_lower:
                self.log(f"    [WARNING] {name} ({td_type}) missing required '{req_param}' parameter")
                self.log(f"              Hint: Add \"{req_param}\": \"<source_operator_name>\" to parameters")

        # Check for GLSL TOP with uniforms - use special parm builder
        # BUG 4: a GLSL POP's `uniforms` must also become Vectors-page uniforms. Unlike the
        # GLSL TOP (which uses the _build_glsl_parm early-return path), a glslPOP keeps its
        # normal parm flow (outputattrs / Create-Attributes / computedat wiring) and we
        # append the uniform lines into it below. GLSL POP + GLSL Advanced POP carry the
        # Vectors page. Which ops, and which `uniforms` shapes, are decided by the rule set
        # td_validate shares (engine/core/glsl_uniforms.py): a malformed value fails the
        # build with td_validate's message instead of being dropped or zeroed.
        uniform_host = _GLSL_UNIFORMS.uniform_host(td_type)
        is_glsl_top = uniform_host == "TOP"
        is_glsl_pop = uniform_host == "POP"
        glsl_uniforms = []
        parts = getattr(self, "_parts", None)
        node = parts.design.node_of(op) if parts is not None else None
        # what a name in the place of a number names: for the advice of a refusal
        look = (_GLSL_UNIFORMS.operators_near(node, parts.design)
                if uniform_host and node is not None else None)
        if uniform_host:
            glsl_uniforms, problems = _GLSL_UNIFORMS.check_uniforms(
                op.get("uniforms"), name, uniform_host, look)
            if problems:
                raise ValueError(" ".join(problems))
        elif _GLSL_UNIFORMS.has_uniforms(op.get("uniforms")):
            self._warn(_GLSL_UNIFORMS.no_effect_message(name, td_type))

        # Custom parameters (.cparm) and their values in `parameters`: checked by the rule
        # set td_validate shares; values leave `params` and are written below.
        custom, params, custom_lines = self._custom_pars(op, name, td_type, params,
                                                         f"{container_path}/{name}")
        list_cparm, params, list_lines = self._item_list(name, td_type, params)

        # Live create() auto-docks an op's helper DATs (GLSL shader/info DATs, callback
        # script DATs, table DATs, ...); the offline builder must replicate it. Driven by
        # the docked_dats KB (KB/docked_dats.json) for ANY op with a spec -- the builder
        # creates + docks + file-links the children and wires the host's link params
        # (callbacks/pixeldat/dat/...) to them; experts only author the content. Wiring is
        # collected here and written into the host .parm below via _parm_line, bypassing
        # param validation (see docked_wiring).
        docked_wiring = {}
        docked_specs = _load_docked_dats().get(td_type)
        if docked_specs:
            docked_wiring = self._write_docked_dats(name, container_path, position, td_type, op)
            # docked_wiring (host_param -> child DAT name) is handed to _build_glsl_parm
            # explicitly below; it must NOT be written back into `op["parameters"]`.
            # `op` is the CALLER's design dict — persisting the docked children there makes
            # a REUSED design lose them on a second build (the _write_docked_dats skip at
            # `(op.get("parameters") or {}).get(host_param)` fires the 2nd time). See the
            # double-build regression test.
        elif _LAYOUT.info_fallback(td_type):
            self._write_docked_info_dat(name, container_path, position)  # defensive: glsl needs an info DAT

        # Get inputs from connection map
        full_path = f"{container_path}/{name}"
        input_key = self._wire_key(container_path, name)
        inputs = list(self.connections.get(input_key) or [])
        # The input number each wire asked for (None = next free input), in step with
        # `inputs`; a direct call that skipped the pre-pass has none.
        infos = list(self.wire_info.get(input_key, []))
        if len(infos) != len(inputs):
            infos = [{"input": None, "label": _WIRES.label(s, name)} for s in inputs]

        # A wire into a component the design defines comes from OUTSIDE the component,
        # so it is not its In op's own input: TD stores it as a compinputs row in
        # <comp>.network (_write_design_comp_network). Written here, a path like
        # 'A/out1' resolves inside the component and TD drops it on open — the silent
        # drop a long real-world build had to hand-patch. A wire from a sibling INSIDE
        # the component (a local fallback source; TD's own saves have them) stays.
        design_owner = self._design_comp_at.get(container_path)
        if design_owner is not None and name in design_owner["in_names"]:
            into_comp = {w["pair"] for w in design_owner["inbound"]}
            kept = [(s, i) for s, i in zip(inputs, infos) if (input_key, s) not in into_comp]
            inputs, infos = [s for s, _ in kept], [i for _, i in kept]

        # BUG-3: an external-tox placeholder's own .n must carry NO inputs block — TD
        # silently drops sibling-name inputs on a COMP whose connectors don't exist until
        # its external tox loads (palette parity). Its in-wires serialize instead as the
        # TD-native compinputs block in <name>.network, written after the .parm below.
        if external_tox:
            inputs, infos = [], []

        # Which input each wire goes to: the number it gives, else the next free one in
        # the order given (a design without numbers: 0, 1, 2 ...). TD keeps
        # gaps: a .n may hold only "1\t<source>".
        placed, problem = _WIRES.place(input_key,
                                       [dict(inf, i=i) for i, inf in enumerate(infos)])
        if problem:
            raise ValueError(problem)

        for src in inputs:
            self._written_wires.add((input_key, src))
        self.wires_written += len(inputs)

        # Resolve palette sources to internal output operators
        if inputs:
            inputs = [self._wire_source(src, name, (input_key, src)) for src in inputs]
        rows = [(slot, inputs[w["i"]]) for slot, w in placed]

        # =================================================================
        # BUG-013 FIX: Auto-populate conversion operator params from wire inputs
        # Conversion operators (sopToCHOP, chopToTOP, etc.) need explicit source
        # parameter. If wired but param not set, auto-populate from first input, by the
        # path the operator sees that source by (core/wires.py; ticket 168). An empty
        # value is not set, and only a wire from the family the operator reads is a
        # source: rules of core/param_values.py and core/wires.py (ticket 174). One from
        # what another source parameter names is that source (ticket 286).
        # =================================================================
        # What this build adds to the parameters at write time, which no reading of the
        # design alone gives: handed to core/design_parts.writer_params (_writer_params).
        own_params = {}
        if td_type in CONVERSION_OP_REQUIRED_PARAMS and inputs:
            req_info = CONVERSION_OP_REQUIRED_PARAMS[td_type]
            req_param = req_info["required"]

            if (_VALUES.is_empty(_DESIGN.value_of(params, req_param))
                    and _WIRES.sets_source(self._source_family(rows[0][1]), td_type)
                    and id(op) not in self._repeated):
                for key in [k for k in params if str(k).lower() == req_param.lower()]:
                    del params[key]     # empty: the wire's source takes its place
                source_name = _WIRES.seen_from(rows[0][1],
                                                self._scope_of(container_path))
                # REGRESSION FIX: Wrap in op('...') for expression mode (mode 49)
                # Conversion operator params (dat, sop, pointsdat) need expression syntax
                params[req_param] = own_params[req_param] = f"op('{source_name}')"
                self.log(f"    Auto-populated {name}.{req_param} = op('{source_name}') from wire input")

        # =================================================================
        # BUG FIX: sopToCHOP default to Position-only sampling
        # Unless attribscope is already set, default to "P" (position only)
        # This prevents unwanted normal/UV channels from being generated
        # =================================================================
        if td_type == "CHOP:sopto":
            if not {"attribscope", "attscope"} & set(_NAMES.codes_given(params, td_type).values()):
                params["attribscope"] = "P"
                self.log(f"    Auto-set {name}.attribscope = P (position-only default)")

        # Builder-convenience: a GLSL POP imported with outputattrs='' leaves P undeclared
        # and fails to compile. Default outputattrs='P' when the design omits it (mirrors the
        # sopToCHOP attribscope default above); an explicit value is preserved. Which
        # parameter that is on which GLSL POP: core/design_parts.output_attrs_default.
        output = _PARTS.output_attrs_default(td_type, _NAMES.codes_given(params, td_type))
        if output:
            params[output] = "P"
            self.log(f"    Auto-set {name}.{output} = P (GLSL POP default)")

        # A GLSL TOP with nothing but a compute shader runs it (ticket 276).
        if node is not None and _PARTS.compute_alone(node, parts.design):
            params["mode"] = "compute"
            self._adjusted[f"{name}: mode left out, written as compute: the design gives a "
                           f"compute shader and no pixel shader"] = True

        # A TOP's size without its menu: the menu goes with it (ticket 214).
        params = _MENU.with_size_menu(params, td_type)

        # The uniforms and the parameters beside them are one set (ticket 272): which block
        # each takes, and what is written where both give a value, is decided there.
        uniform_lines = []
        if glsl_uniforms:
            settled = _GLSL_UNIFORMS.settle(glsl_uniforms, params, td_type, op_type, name, look)
            if settled.problems:
                raise ValueError(" ".join(settled.problems))
            params = settled.params
            for given, written in settled.adjusted:
                self._say_name(name, given, ", ".join(written))
            for lost in settled.lost:
                self._warn(lost)
            uniform_lines = [_parm_line(code, 49, value, expr) if expr
                             else _parm_line(code, 0, value)
                             for code, value, expr in settled.lines]

        # Build .n file content (honor the operator's render/display/... flags — BUG-2)
        n_content = f"""{td_type}
{self._tile_line(op, td_type, position, TILE_W, TILE_H)}
flags =  {self._flags_tokens(op, td_type)}parlanguage 0
"""

        if rows:
            scope = self._scope_of(container_path)
            n_content += "inputs\n{\n"
            for i, src in rows:
                n_content += f"{i}\t{_WIRES.seen_from(src, scope)}\n"
            n_content += "}\n"

        n_content += "end\n"

        self._write_file(f"{full_path}.n", n_content)

        # GLSL TOP with uniforms: Use special parm builder. Pass docked_wiring so the
        # host's docked-DAT links (e.g. pixeldat -> <op>_pixel) land in its .parm without
        # mutating the caller's design dict.
        if is_glsl_top and glsl_uniforms:
            self._build_glsl_parm(op, full_path, docked_wiring, uniform_lines,
                                  params, td_type, container_path, own_params)
            return  # Skip regular parm generation

        # Build .parm file content using ground truth validation. The per-param loop is
        # shared with containers via _param_lines() so a geometry/base COMP applies its
        # `parameters` the same way an operator does (BUG 2).
        parm_lines = ["?"]
        codes = _NAMES.codes_given(params, td_type)
        parm_lines += self._param_lines(
            self._writer_params(op, {k: v for k, v in params.items()
                                     if codes[k] not in docked_wiring},
                                own=own_params, linked=sorted(docked_wiring)),
            td_type, op_type, full_path, container_path, name)
        parm_lines += custom_lines + list_lines

        # Wire host -> its docked children (callbacks/pixeldat/computedat/dat/...). Raw =
        # bypasses param validation (builder-owned links, not authored params) to match
        # TD's serialization (e.g. `dat 0 ramp1_keys`); serialization itself stays
        # quoting-aware via _parm_line.
        for hp, child in docked_wiring.items():
            parm_lines.append(_parm_line(hp, 0, child))

        # Ticket 17: the DAT's file text, and in a linked build its relative link.
        # The fields are read in core/design_parts.py, where td_validate reads them too.
        table_data = getattr(self, "table_data_map", {})
        is_table = _PARTS.holds_rows(op, td_type, table_data, name)
        # Ticket 270: a DAT that keeps its script in a callbacks DAT has none of its own in
        # "content", "text" or "textContent" (_write_docked_dats wrote it there).
        script, rows_given = _PARTS.dat_script(
            op, _PARTS.script_in_callbacks(td_type, _load_docked_dats()))[1] or "", None
        if is_table:                  # its rows, in whichever place the design gives them
            script, rows_given = "", next(
                (v for _, v in _PARTS.table_places(op, table_data, name)), None)
        given = self._given(op)       # the text of the operator that links this DAT
        if given is not None:
            if is_table:
                rows_given = given
            else:
                script = given
            of = self._parts.defaulted.get(id(op))
            if of is not None:
                self._adjusted[f"{name}: given without text, so it holds the default text "
                               f"of the helper DAT of '{of}'"] = True
        if file_link:
            held = self._apply_file_link(op, name, file_link, script or rows_given,
                                         parm_lines, td_type)
            if is_table:
                rows_given = held
            elif isinstance(held, str):
                script = held

        # external-tox reference lines (raw, see the external_tox block above).
        parm_lines.extend(external_raw_lines)

        # BUG 4: GLSL POP Vectors-page uniforms (vec{N}name / vec{N}type / vec{N}value{x..}).
        # (`vec{N}type` declares the uniform on a GLSL POP; a GLSL TOP has no such field.)
        parm_lines.extend(uniform_lines)

        # Ticket 100: the parameters of WRITTEN_WHEN_LEFT_OUT a design leaves out get their
        # declared default written; one a design sets that TouchDesigner will not keep from
        # this file (NOT_KEPT_FROM_FILE) gets a warning.
        not_kept = _not_kept_warning(name, td_type, parm_lines)
        if not_kept:
            self._warn(not_kept)
        parm_lines.extend(_left_out_lines(td_type, parm_lines))

        parm_lines.append("?")
        self._write_parm(f"{full_path}.parm", parm_lines, name, td_type)

        # BUG-3: wires INTO an external-tox comp -> TD-native compinputs block in
        # <name>.network (same machinery as palette placeholders; policy inside).
        if external_tox:
            self._write_palette_network_file(name, container_path)

        # The text of a DAT in its .text file, the rows of a table in its .table file.
        if script and isinstance(script, str) and "DAT" in td_type:
            self._write_binary_text(f"{full_path}.text", script)
        if rows_given:
            self._write_binary_table(f"{full_path}.table", rows_given)

        # BUG-003 FIX: custom parameters live in a .cparm beside the COMP's .parm
        if custom:
            self._write_custom_parameters(full_path, *custom)
        if list_cparm:
            self._write_file(f"{full_path}.cparm", list_cparm)

    def _item_list(self, name, td_type, params):
        """The points of a Line/Point/Primitive POP and the layers of a Layer Mix TOP:
        -> (.cparm text or None, the other parameters, .parm lines). The rules are
        engine/core/item_lists.py's, which td_validate shares."""
        # a field may be given by its label ("Position"), like any other parameter
        # (core/param_names.item_list_names, which core/design_parts.writer_params asks too)
        params, twice = _NAMES.item_list_names(td_type, params, resolve_param_name)
        if twice:
            raise ValueError(_ITEM_LISTS.same_field(name, *twice))
        cparm, rest, values, errors, warnings = _ITEM_LISTS.take(td_type, params, name)
        if errors:
            raise ValueError(" ".join(errors))
        for w in warnings:
            self._warn(w)
        for given in params:
            if _ITEM_LISTS.is_item(td_type, given) and given != given.lower():
                self._say_name(name, given, given.lower())
        lines = []
        for code, value in values:
            value, expr, promote = self._value_and_expr(name, code, value)
            if not expr and promote and isinstance(value, str):
                # the rule of any plain text, asked of the item's own field (ticket 259)
                expression = _MENU.text_expression(
                    value, td_type, code, number=_ITEM_LISTS.takes_number(td_type, params, code))
                if expression is not None:
                    value, expr = 0, expression
            if isinstance(value, bool):
                value = "on" if value else "off"
            lines.append(_parm_line(code, 67108977, value, expr) if expr
                         else _parm_line(code, 67108928, value))
        return cparm, rest, lines

    def _links_from(self, network):
        """Which DATs this build links to files beside the built one, from the design."""
        network = network if isinstance(network, dict) else {}
        self._link_named = _DESIGN.linked(network, "named")
        self._link_helpers = _DESIGN.linked(network, "helper")
        self.standalone = _DESIGN.standalone(network)

    def _reset_file_tracking(self):
        """Start one build's record of the files it links or finds (ticket 72)."""
        self._output = None            # this build's OutputGuard, made when first asked for
        # The list of the unpacked project's files and of the components it loads (name, text),
        # which _put_in_place writes; and whether it has: the project is there, packed or not.
        self._toc, self._summary, self.project_written = b"", None, False
        self._stages_left_out = []     # the paths of the shader DATs left out (ticket 337)
        self._linked_files = []        # relative paths a linked build links (files_needed)
        self._without_sync = []        # of those DATs, the ones not synced: (path, file, whether
                                       # it is loaded on opening)
        # The DATs with nothing inside although their file is there: no UTF-8, (path, file).
        self._only_in_file = []
        # Files on disk this build could have linked and did not use, and the ones a warning
        # already names (_report_unused_files leaves those out).
        self._unused_files = []
        self._files_spoken_for = set()
        # Ticket 237: the DATs whose text the design leaves to a file, (path, token, file,
        # whether TouchDesigner is told to read it as UTF-8), and those that came out empty,
        # (path, file). And the texts the design gives a file, by its file_key: a DAT that
        # names the same file and has no text gets that one.
        self._left_to_a_file = []
        self._texts_for_files = {}
        self._file_texts = {}          # the texts of such files, by path (_text_of_file)
        self._came_out_empty = []
        # Ticket 128: what the design's own constants name in a parameter of style File
        # or Folder, {path: (style, not relative, [the operator and parameter, ...])}.
        self._named_files = {}
        # Ticket 271: (operator, path) of each component file the built file loads.
        self._loaded = []
        # Ticket 295: (the path of the DAT, the file it links).
        self._dat_links = []
        # Ticket 269: each such parameter that runs on an expression, as "operator parameter".
        self._not_looked_at = []

    @staticmethod
    def _in_design(full_path: str) -> str:
        """An operator's path in the design ("deck/movie1"): the written path without its
        root, which files_needed names an operator by (ticket 269)."""
        return full_path.split("/", 1)[-1]

    def _note_named_file(self, name: str, td_type: str, code: str, value, style=None):
        """Ticket 128: record a constant the design gives a File or Folder parameter of the
        operator at `name`, its path in the design (_in_design).
        Called with the design's own values only: an expression, a parameter the design
        leaves out (and so ticket 101's starting values) and the lines the builder writes
        itself (a DAT's file link, an external_tox) never come here. A built-in
        parameter's style is the measured list's, and its declared default (the KB's) is
        not a file of the design; a custom parameter passes the style it was declared
        with."""
        default = None
        address = style is None and _FILES.is_address(code)
        if style is None:
            style = _FILES.style(td_type, code)
            default = kb_parameter_default(td_type, code) if style else None
        found = _FILES.named(style, value, default, address)
        if found is None:
            return
        path, absolute = found
        owners = self._named_files.setdefault(path, (style, absolute, []))[2]
        if f"{name} {code}" not in owners:
            owners.append(f"{name} {code}")

    def _note_expression(self, name: str, td_type: str, code: str, style=None):
        """Ticket 269: record a File or Folder parameter that runs on an expression, of the
        operator at `name` (_in_design). What it names is known only when it runs, so the
        answer says that nobody looked. A custom parameter passes the style it was declared
        with."""
        if style or _FILES.style(td_type, code):
            self._not_looked_at.append(f"{name} {code}")

    def _component_files(self) -> dict:
        """Ticket 269: the component files the built file loads from somewhere else than
        TouchDesigner's own palette, {how it finds them: [path, ...]}. A component the user
        registered is loaded by its path like an `external_tox`, or from the palette folder
        of the user who opens the file."""
        found = {"relative": set(), "not relative": set(), "user": set(), "web": set()}
        for c in self.external_components:
            if c["source"] == "user":
                found["user"].add(c["file"])
            elif c["source"] == "project" and _FILES.on_the_web(c["file"]):
                found["web"].add(c["file"])
            elif c["source"] == "project":
                named = _FILES.named("File", c["file"])
                if named is not None:
                    found["not relative" if named[1] else "relative"].add(named[0])
        return {how: sorted(paths) for how, paths in found.items() if paths}

    def files_needed(self) -> str:
        """Ticket 72, for the build answer: what goes with the built file. Ticket 336: the
        files its DATs are linked to, which it opens without, and follows where they are
        there; "standalone": true links none.
        Ticket 128: and every file or folder a parameter of the design names (Movie File
        In TOP `file`, Folder DAT `rootfolder`), a path that is not relative apart; one
        that ticket 72 already lists is not named twice. Ticket 237: and the file a DAT should
        have had its text from, when it came out empty. Ticket 269:
        a component of the user's own registry is named too, each component file with its
        place, and a file parameter on an expression is said not to be looked at."""
        art = self._artifact or "the built file"
        guard = self._guard()
        linked = sorted({rel for rel in self._linked_files if guard.has(rel)})
        loose = list(self._without_sync)
        synced = len(self._linked_files) > len(loose)
        comps = self._component_files()
        listed = set(linked) | {p for paths in comps.values() for p in paths}
        named = {p: e for p, e in sorted(self._named_files.items()) if p not in listed}
        empty = self._came_out_empty
        unread = list(dict.fromkeys(self._not_looked_at))
        if not linked and not comps and not named and not empty and not unread:
            return (f"none: {art} is self-contained as far as its plain values say (shader, "
                    f"script and table text embedded, no file linked)")
        where = (f"beside {art}" if art.endswith(".toe")
                 else f"beside the .toe that loads {art}")
        by = {"relative": f"by relative path, {where}",
              "not relative": "by a path that is not relative, which a copy of the project on "
                              "another machine does not find (copy them into the project "
                              "folder and name them by relative path)",
              "user": "from the user's palette folder, where another machine needs them as "
                      "well",
              "web": "from a web address, which the machine that opens it must reach"}
        parts = []
        if linked:
            folders = sorted({p.split("/")[0] + "/" if "/" in p else p for p in linked})
            parts.append(f"{', '.join(repr(f) for f in folders)} {where}, holding the "
                         f"{len(linked)} file(s) it links by relative path: {', '.join(linked)}"
                         + ("" if art.endswith(".toe") else " (copy that there from the output folder "
                                                         "before you load it)"))
            named_so = sorted({rel for _dat, rel in self._dat_links} & set(linked))
            if named_so and not art.endswith(".toe"):
                parts.append(f"the design names {', '.join(repr(rel) for rel in named_so)} itself: "
                             f"every component that names the same path has that one file there")
            if synced:
                alone = sorted({dat for dat, _file in self._only_in_file}
                               - {dat for dat, _file, _loads in loose})
                parts.append(
                    f"{art} opens without them too, on the text inside it"
                    + (f" (not {', '.join(alone)}, whose text is in the file alone)"
                       if alone else "")
                    + ", and such a DAT then shows the warning \"File not found for sync\"")
                # (a folder that came later was followed by 1 to 9 of 11 DATs, read in 2025.33550)
                parts.append("a file that is there before it is opened or loaded is followed, and "
                             "wins over the text inside, also when it is older or empty; one that "
                             "comes later is followed for certain only after the project is saved "
                             "and opened again")
        for dat, file, loads in loose:          # read in 2025.33550
            parts.append(
                f"'{dat}' is linked without sync"
                + (f" and loads '{file}' once, on opening, in place of what it holds; where that "
                   f"file is missing it shows the error \"File not found\"" if loads else
                   f": it opens with the text in the project, also where '{file}' is there"))
        for how, paths in comps.items():
            parts.append(f"the component file(s) it loads {by[how]}: {', '.join(paths)}")
        for absolute, how in ((False, by["relative"]), (True, by["not relative"])):
            items = [(f"the folder '{p}'" if style == "Folder" else f"'{p}'")
                     + f" ({', '.join(owners)})"
                     for p, (style, absl, owners) in named.items() if absl is absolute]
            if items:
                parts.append(f"the {len(items)} file(s) and folder(s) its parameters name "
                             f"{how}: {', '.join(items)}")
        if empty:
            parts.append(f"the text of {len(empty)} DAT(s) that came out empty: "
                         + ", ".join(f"'{file}' ({dat})" for dat, file in empty)
                         + ", to be put in the output folder before the next build")
        if unread:
            if not parts:
                # never "none" in front: the builder expert's page leaves such a line out
                parts.append("no file named by a plain value")
            parts.append(f"{', '.join(unread)} "
                         + ("runs on an expression and was not looked at, so it may need a file"
                            if len(unread) == 1 else
                            "run on an expression and were not looked at, so they may need files")
                         + f" {where}")
        return "; ".join(parts)

    def _report_unused_files(self):
        """Ticket 72: a build over an earlier linked build's files says which of them it no
        longer uses, and leaves them in place. The files are the ones this design would link
        in a linked build, plus any the output folder's record says an earlier build of this
        same file wrote (an operator renamed since, a .tox whose files had the short names
        before ticket 336); a file a warning already names is left out, and so is one that
        another built file in the folder links (ticket 208)."""
        guard = self._guard()
        found = list(self._unused_files)
        found += [rel for rel in guard.recorded()
                  if rel != self._artifact and (self.output_dir / rel).is_file()]
        links = {_PARTS.file_key(rel) for rel in self._linked_files}
        unused = sorted({r for r in found if r not in self._files_spoken_for
                         and _PARTS.file_key(r) not in links
                         and not guard.linked_by(r, same_project=True)})
        if not unused:
            return
        folders = sorted({r.split("/")[0] + "/" if "/" in r else r for r in unused})
        is_, it = ("is", "it") if len(unused) == 1 else ("are", "them")
        if not self.standalone:
            self._warn(f"{', '.join(unused)} in the output folder, left by an earlier build of "
                       f"{self._artifact or 'the built file'}, {is_} no longer used: this one "
                       f"does not link {it}, so editing {it} changes nothing. Left in place, not "
                       f"deleted.")
            return
        self._warn(f"{', '.join(repr(f) for f in folders)} in the output folder "
                   f"{'is' if len(folders) == 1 else 'are'} no longer used: "
                   f"{self._artifact or 'the built file'} embeds its shader, script and "
                   f"table text, so {', '.join(unused)} (left by an earlier linked build) "
                   f"{is_} not read and editing {it} changes nothing. Left in place, not "
                   f"deleted; build with \"standalone\": false to link its texts to files again.")

    def _take_file_link(self, op: dict, params: dict, name: str, td_type: str):
        """Ticket 17: pull a DAT's file link out of the design -- the op fields
        `file` + `sync`, or the parameters route `file`/`syncfile`/`loadonstart` --
        and check the path. Returns {"path", "sync"} or None. The link params are
        removed from `params` (a local copy) so _param_lines never emits them; the
        caller writes them itself (linked build) or drops them (standalone). Which
        parameters are taken, and when they are put back, is core/param_names.py's rule
        (take_file_link), which core/design_parts.writer_params asks too. Ticket 154: only
        a DAT that holds its own text in `file` has a link; any other keeps `file` as a
        parameter, and its operator field `file` becomes that parameter."""
        taken = _NAMES.take_file_link(params, op.get("file"), td_type)
        if taken is None:
            return None  # nothing to link (or an expression form)
        path = _NAMES.text_file(taken, op.get("file"), td_type)
        rel = _checked_relative_file(name, path, self.output_dir)
        sync = op.get("sync")
        return {"path": rel, "sync": None if sync in (None, "") else _truthy(sync),
                "given": {k: v for k, v in taken.items() if k != "file" and v not in (None, "")}}

    def _link_switches(self, name: str, link: dict, only_source: bool) -> tuple:
        """(the lines `syncfile` and `loadonstart` of a linked DAT, whether it is synced, whether
        it is loaded on opening; one that runs on an expression counts as on.) Each is written as the
        design gives it (ticket 265). Left out, `syncfile` is on, unless the design says
        `"sync": false`: a linked DAT is a synced one (owner ruling, ticket 336).
        `loadonstart` gets no line beside it: it changes nothing there, and is a red error
        once someone switches Sync off and the file is gone (read on 2025.33550). Without
        Sync, a DAT that has its text from nowhere else (``only_source``) loads its file: with
        neither switch on TouchDesigner does not take it (ticket 287)."""
        lines, sync, on = [], bool(link["sync"]), False
        for code in ("syncfile", "loadonstart"):
            left_out = (link["sync"] is not False if code == "syncfile"
                        else only_source and not sync)
            value, expr, promote = self._value_and_expr(name, code,
                                                        link["given"].get(code, left_out))
            if promote and isinstance(value, str) and _is_expression(value):
                value, expr = 0, value
            on = bool(expr) or _truthy(value) or (code == "syncfile" and sync)
            sync = sync or (code == "syncfile" and on)
            if expr:
                lines.append(_parm_line(code, 49, 0, expr))
            elif on or code in link["given"]:
                lines.append(_parm_line(code, 0, on))
        return lines, sync, on

    def _text_of_file(self, name: str, rel: str) -> str:
        """The text of the file ``rel`` in the output folder for the DAT ``name`` of a build
        that does not link it, read once, or a refusal. (Bytes to text with no newline
        translation: line ends and tabs survive as they are.)"""
        if rel not in self._file_texts:
            try:
                self._file_texts[rel] = _DAT_FILES.text_in((self.output_dir / rel).read_bytes())
            except OSError as e:
                raise ValueError(f"operator '{name}': the file '{rel}' in the output folder "
                                 f"could not be read ({e.strerror or e}).") from e
            except UnicodeDecodeError as e:
                raise ValueError(f"operator '{name}': the file '{rel}' in the output folder "
                                 f"{_DAT_FILES.not_utf8(e)}. Save it as UTF-8, or put its text "
                                 f"in the design.") from e
        return self._file_texts[rel]

    def _look_at_the_dat_files(self, parts):
        """Refuse what only the output folder shows of the files the DATs of the design name,
        before anything is written: one no build can use, and in a build that links none one
        whose text cannot be taken (ticket 265)."""
        for node, token, file, given in _DAT_FILES.files_named(parts):
            rel = _checked_relative_file(node.name, file, self.output_dir)
            if given is not None:
                self._texts_for_files[_PARTS.file_key(rel)] = \
                    _DAT_FILES.file_text(token, rel, given)
            elif not self._link_named and (self.output_dir / rel).is_file():
                self._text_of_file(node.name, rel)

    def _text_left_to(self, name: str, rel: str, td_type: str):
        """What the DAT ``name`` holds of the file ``rel`` when the design gives it none: the
        text or the rows, or None. A linked build takes the text another DAT of the design
        gives that file; it leaves a file that is no UTF-8 to TouchDesigner, with nothing
        inside the DAT (``_say_what_the_dat_files_do`` has the sentence)."""
        if not self._link_named:
            if not (self.output_dir / rel).is_file():
                return None
            text = self._text_of_file(name, rel)
        elif _PARTS.file_key(rel) in self._texts_for_files:
            text = self._texts_for_files[_PARTS.file_key(rel)]
        elif not self._guard().has(rel):
            return None
        else:
            text, wrong = _DAT_FILES.linked_file_text(self._bytes_of_file(name, rel))
            if wrong:
                self._only_in_file.append((name, rel))
                return None
        return _DAT_FILES.held_text(td_type, rel, text)

    def _bytes_of_file(self, name: str, rel: str) -> bytes:
        """The bytes of the file ``rel`` as it will be: what this build holds for it, else what
        is in the output folder; or a refusal."""
        try:
            return self._guard().held(rel) or (self.output_dir / rel).read_bytes()
        except OSError as e:
            raise ValueError(f"operator '{name}': the file '{rel}' in the output folder "
                             f"could not be read ({e.strerror or e}).") from e

    def _apply_file_link(self, op: dict, name: str, link: dict, held, parm_lines: list,
                         td_type: str = ""):
        """Ticket 17: carry out a DAT's file link. ``held`` is the text or the rows the
        design gives the DAT, if any; returns what to embed in it: a text, or the rows of a
        table whose file says how they are cut (core/dat_files.rows_in).

        Every build embeds the design's text or, failing that, the one of the file; a DAT that
        gets none either way is named when the build ends (_say_what_the_dat_files_do, ticket
        237). A linked build also writes `file` and the switches (_link_switches) into the
        .parm, and holds the design's text for the output folder (output_guard: it goes there
        once the built file exists). A file the design gives no text for is left as it is, and
        none is made: TouchDesigner takes an empty file too, over the text inside (ticket 336).
        "standalone": true links nothing and writes no file."""
        rel = link["path"]
        table, text = td_type == "DAT:table", held or None
        if table and isinstance(text, str) and _DAT_FILES.is_csv(rel):
            held = _DAT_FILES.rows_beside(rel, text)
        node = self._parts.design.node_of(op) if getattr(self, "_parts", None) else None
        path = node.rel_path if node else name
        if text is None:
            as_utf8 = all(line.split()[-1] == "utf8" for line in parm_lines
                          if line.startswith("defaultreadencoding "))
            self._left_to_a_file.append((path, td_type, rel, as_utf8))
            held = self._text_left_to(path, rel, td_type)
        if not self._link_named:
            self._files_spoken_for.add(rel)   # dat_files.not_linked names it
            return held
        parm_lines.append(_parm_line("file", 0, rel))
        lines, sync, loads = self._link_switches(name, link, only_source=text is None)
        parm_lines.extend(lines)
        if not sync:
            self._without_sync.append((path, rel, loads))
        if td_type in _DATS_WITH_READ_ENCODING and \
                not any(ln.startswith("defaultreadencoding ") for ln in parm_lines):
            parm_lines.append(_parm_line("defaultreadencoding", 0, "utf8"))
        # The design's text wins, but a file changed since the builder wrote it, or one
        # another project links, is kept as a Backup/ copy first (output_guard), and the
        # build's warnings say where.
        if text is not None:
            self._guard().plan(rel, _DAT_FILES.file_text(td_type, rel, text).encode("utf-8"))
        else:
            self.log(f"    {name}: {rel} left as it is (design gives no text)")
        self._dat_links.append((path, rel))
        self._linked_files.append(rel)
        return held

    def _write_docked_dats(self, host_name, container_path, position, td_type, op):
        """Create + dock the helper DATs a live create() makes for this op, per the
        docked_dats KB spec (KB/docked_dats.json). Generalizes the original GLSL-only F6:
          - text DATs  (shaders/scripts): text embedded, language spec-driven (glsl/python/text)
          - table DATs (data):            rows embedded, no language
          - info DATs:                    fileless, child.op -> host
          - other:                        fileless, child_param -> host, and the values
                                          TouchDesigner makes it with (the spec's "params"):
                                          the DMX Map DAT of a DMX Out POP, the Info CHOP
                                          of an Engine COMP
        What a helper is written as is core/node_layout.helper_token (ticket 280).
        Content/table DATs hold their text and are linked to a file (file + syncfile) that
        holds the same, unless the design is "standalone": true (ticket 336). The
        author-provided content (the expert's shader/script) goes to the matching role; every
        other child gets the spec's default stub. Returns {host_param: child} for the caller
        to wire the host's link params (written raw into the host .parm).
        """
        specs = _load_docked_dats().get(td_type, [])
        wiring = {}
        if not specs:
            return wiring
        # A compute-only GLSL op (e.g. glslPOP) may author its shader under the generic
        # `shader`/`content` field; allow that fallback for the compute role ONLY when this
        # op has no separate pixel DAT, so a GLSL TOP's pixel shader is never duplicated
        # into its compute DAT (BUG 3).
        has_pixel = any(s.get("role") == "pixel" for s in specs)
        # Which helpers are docked, and under which name: the rule the layout planner
        # reads too (core/node_layout.py). A helper is <host><suffix>. A design that
        # sets a helper's link param (pixeldat -> a hand-authored Text DAT) gets none
        # for that role -- unless it also carries the text (pixel_shader beside
        # pixeldat, ticket 78): the text belongs in the DAT the link names, so the
        # helper is docked under that name and holds it. Where the design has a DAT of
        # that name itself, that DAT takes the text (_given) and none is docked.
        parts = getattr(self, "_parts", None)
        beside = parts.beside(op) if parts is not None else None
        docked = dict(_LAYOUT.docked_children(
            op, host_name, td_type, _load_docked_dats(), self._design_exprs.get(id(op)),
            beside, anywhere=parts.names() if parts is not None else None,
            tree=parts.design if parts is not None else None))
        given = self._parameters(op)
        codes = _NAMES.codes_given(given, td_type)      # a link may be set by its label too
        unused = _STAGES.left_out(op, host_name, td_type, specs, given, codes, beside,
                                  parts.design) if parts is not None else {}
        shown = _STAGES.flags(op, host_name, td_type, specs, given, codes, beside)
        for i, spec in enumerate(specs):
            hp = spec.get("host_param")
            set_to = _DESIGN.value_of(given, hp, codes) if hp else None
            child = docked.get(i)
            if i in unused:         # a stage the operator does not run (ticket 337)
                wiring[hp] = ""
                host = parts.design.node_of(op).rel_path
                self._stages_left_out.append(f"{host[:len(host) - len(host_name)]}{unused[i]}")
                self._leave_helper_file(unused[i], _PARTS.linked_name(spec, unused[i]), spec,
                                        host_name, own=False, made=False)
                continue
            if child is None:
                own = host_name + spec["suffix"]
                if hp and not set_to and beside is not None and own in beside:
                    # The design's own DAT of the helper's name holds this operator's
                    # text: link the operator to it, whichever of the two is listed first.
                    wiring[hp] = own
                    self.log(f"    [docking] {host_name}: the design's '{own}' holds its "
                             f"{spec.get('role') or 'helper'} text; linking {hp}")
                else:
                    self.log(f"    [docking] {host_name}: design sets {hp}={set_to}; "
                             f"skipping auto-dock of {spec['suffix']}")
                continue
            child_rel = f"{container_path}/{child}"
            # The design's own node of the helper's name, wherever it stands in the list:
            # a DAT is the helper and is linked, anything else is not (tickets 160, 167).
            # A helper that holds no text (the Info CHOP of an Engine COMP, the DMX Map
            # DAT of a DMX Out POP) is only an operator of its own kind. No helper is
            # written then, not even one the design's node would replace: its .text, or
            # in a linked build its file, would stay behind.
            helper = _LAYOUT.helper_token(spec)
            own = parts.token_beside(op, child) if parts is not None else None
            no_dat = parts.no_dat_beside(
                op, child, helper if _LAYOUT.own_kind_only(spec) else "") \
                if own is not None else None
            if no_dat:
                self._warn_no_helper(host_name, child, no_dat, spec)
                continue
            if own is not None or (self.project_dir / f"{child_rel}.n").exists():
                if hp and not set_to:
                    wiring[hp] = child
                continue
            ix, iy = _LAYOUT.docked_position(position, _LAYOUT.dock_row(docked, beside)[i])
            flags = shown[i]        # (the DAT of a stage that runs is not hidden)
            dat = spec["dat"]
            if helper == "DAT:info":
                n = (f"DAT:info\ntile {ix} {iy} {TILE_W} {TILE_H}\nflags =  {flags} parlanguage 0\n"
                     f"color 0.67 0.67 0.67 \ndock {host_name}\nend\n")
                parm = ("?\n" + _parm_line("op", 0, host_name) + "\n"
                        + _parm_line("language", 0, "text") + "\n?\n")
            elif dat in ("text", "table"):
                authored = self._authored_for_role(
                    op, spec.get("role", ""), allow_generic=not has_pixel,
                    in_callbacks=_PARTS.script_in_callbacks(td_type, _load_docked_dats()))
                if not authored and parts is not None:      # another operator's, for this DAT
                    authored = parts.text_in(child_rel, dat)
                n = (f"DAT:{dat}\ntile {ix} {iy} {TILE_W} {TILE_H}\nflags =  {flags} parlanguage 0\n"
                     f"color 0.67 0.67 0.67 \ndock {host_name}\nend\n")
                # Its file in a linked build: the usual name, or one of its own where that
                # one holds another text, of this design (ticket 97) or of another project
                # in the folder (ticket 208, output_guard).
                rel = (parts.linked_as.get((id(op), spec.get("suffix", "")))
                       if parts is not None else None) or _PARTS.linked_name(spec, child)
                body = authored or spec.get("stub", "")
                parm = "?\n"
                own = _PARTS.own_text(spec, authored)
                if own and self._link_helpers:
                    # Design-authored content is the source of truth. Replacing a file the
                    # builder did not last write keeps a Backup/ copy first (output_guard) and
                    # the build's warnings say where. Relative path (ticket 17): TD resolves it
                    # against the open project's folder. _parm_line still quotes it if the name
                    # carries a space.
                    self._guard().plan(rel, _PARTS.linked_bytes(body, dat == "table", rel))
                    self._linked_files.append(rel)
                    parm += (_parm_line("file", 0, rel) + "\n"
                             + _parm_line("syncfile", 0, "on") + "\n"
                             + _parm_line("defaultreadencoding", 0, "utf8") + "\n")
                else:
                    self._leave_helper_file(child, rel, spec, host_name, own)
                if body and dat == "text":
                    self._write_binary_text(f"{child_rel}.text", body)
                elif body:
                    self._write_binary_table(f"{child_rel}.table", body)
                if dat == "text":
                    parm += _parm_line("language", 0, spec.get("language") or "text") + "\n"
                    if spec.get("extension"):
                        parm += _parm_line("extension", 0, spec["extension"]) + "\n"
                parm += "?\n"
            else:
                # A helper that holds no text and is no Info DAT (the DMX Map DAT of a DMX
                # Out POP, the Info CHOP of an Engine COMP): fileless, it names its
                # operator and starts with the values TouchDesigner makes it with.
                n = (f"{helper}\ntile {ix} {iy} {TILE_W} {TILE_H}\nflags =  {flags} parlanguage 0\n"
                     f"color 0.67 0.67 0.67 \ndock {host_name}\nend\n")
                parm = "?\n"
                if spec.get("child_param"):
                    parm += _parm_line(spec["child_param"], 0, host_name) + "\n"
                for code, value in (spec.get("params") or {}).items():
                    parm += _parm_line(code, 0, value) + "\n"
                parm += "?\n"
            self._write_file(f"{child_rel}.n", n)
            self._write_file(f"{child_rel}.parm", parm)
            if hp and not set_to:      # a link the design sets is written as its own line
                wiring[hp] = child
        self.log(f"    [docking] {host_name}: {[s['suffix'] for s in specs]}")
        return wiring

    def left_out(self) -> str:
        """For the build answer: the shader DATs this build left out, and how to get one
        (core/unused_stages.py), or ""."""
        return _STAGES.left_out_sentence(self._stages_left_out) if self._stages_left_out else ""

    def _leave_helper_file(self, child: str, rel: str, spec: dict, host_name: str, own: bool,
                           made: bool = True):
        """``rel``, the file the helper DAT ``child`` would have, is not linked. It is NOT read
        for a text: the builder picked its name, and it may belong to an unrelated earlier build
        of an operator with the same name. One that is there is named: as no longer used
        (``_report_unused_files``), or, when no build wrote what it holds and the design gives
        the DAT no text of its own (``own``), as a possible edit by hand that is not used.
        ``made``: the build makes the DAT."""
        found = self.output_dir / rel
        if not found.is_file():
            return
        self._unused_files.append(rel)
        guard = self._guard()
        if own or guard.linked_by(rel, same_project=True):
            return
        try:
            data = found.read_bytes()
            text = data.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            text = None
        if text is not None and (guard.wrote(rel, data) or
                                 text and not _PARTS.own_text(spec, text)):
            return
        self._warn(f"'{child}': found '{rel}' in the output folder (hand-edited?) and did NOT "
                   f"use it: the design gives '{child}' no text of its own, so "
                   + ("it holds its default text" if made else
                      f"the build makes no '{child}'") + f". If that file is meant for it, give its text as "
                   f"\"{_PARTS.named_field(spec.get('role'))}\" of '{host_name}'.")
        self._files_spoken_for.add(rel)

    def _authored_for_role(self, op: dict, role: str, allow_generic: bool = False,
                           in_callbacks: bool = False):
        """Return the author-provided content for a docked child's role (the shader/script
        the expert wrote in the design), or None to fall back to the spec's default stub.
        The design may name it by role or a common alias (e.g. role 'pixel' <- op['shader']).

        allow_generic: when True the compute role ALSO accepts the generic `shader`/
        `content`/`text` fields. This is the GLSL-POP case (BUG 3) -- a compute-only op
        whose shader the experts author under `shader`/`content` (the TOP `pixel` role
        already accepts `shader`). It is gated off for ops that also have a separate pixel
        DAT (a GLSL TOP) so a TOP's pixel `shader` is never duplicated into its compute
        DAT -- the caller passes allow_generic=not has_pixel (see _write_docked_dats).

        in_callbacks: the operator is a DAT that keeps its script in this callbacks DAT
        (core/design_parts.script_in_callbacks, ticket 270): `content`, `text` and
        `textContent` are read for it as well."""
        return _PARTS.docked_text(op, role, allow_generic, in_callbacks)[1]

    def _warn_no_helper(self, host_name: str, child: str, taken: str, spec: dict):
        """Say that an operator has no helper DAT because its name is taken (ticket 167)."""
        hp, dat = spec.get("host_param"), spec["dat"]
        kind = {"DAT:text": "Text DAT", "DAT:table": "Table DAT", "DAT:info": "Info DAT",
                "CHOP:info": "Info CHOP", "DAT:dmxmap": "DMX Map DAT"}.get(
                    _LAYOUT.helper_token(spec), f"helper of type {dat}")
        what = f"{kind} for \"{hp}\"" if hp else kind
        self._warn(
            f"'{host_name}' has no {what}: the build names it '{child}', and the design "
            f"gives that name to a {taken}. Give that one another name and the build "
            f"makes the helper"
            + (f", or set \"{hp}\" to a DAT of your own." if hp else "."))

    def _write_docked_info_dat(self, host_name: str, container_path: str, host_position: list):
        """Emit a docked Info DAT for a GLSL op (F6).

        TouchDesigner auto-creates a docked Info DAT (plus the shader DATs) whenever
        a GLSL TOP/POP/MAT is made via create(). The offline builder serializes the
        .tox directly and never calls create(), so it omitted the Info DAT -- the one
        place GLSL compile errors surface. This writes the same docked Info DAT the UI
        would: a `.n` carrying `dock <host>` and a `.parm` carrying `op 0 <host>`, with
        the host referenced by relative sibling name (matches TD's own serialization).
        """
        if not hasattr(self, "_auto_info_hosts"):
            self._auto_info_hosts = set()
        key = f"{container_path}/{host_name}"
        if key in self._auto_info_hosts:
            return
        info_rel = f"{container_path}/{host_name}_info"
        # Don't clobber an Info DAT the design already provided for this op.
        if (self.project_dir / f"{info_rel}.n").exists():
            return
        self._auto_info_hosts.add(key)
        ix, iy = _LAYOUT.docked_position(host_position, _LAYOUT.INFO_FALLBACK_SLOT)
        n_content = (
            "DAT:info\n"
            f"tile {ix} {iy} {TILE_W} {TILE_H}\n"
            "flags =  viewer 1 parlanguage 0\n"
            "color 0.67 0.67 0.67 \n"
            f"dock {host_name}\n"
            "end\n"
        )
        parm_content = ("?\n" + _parm_line("op", 0, host_name) + "\n"
                        + _parm_line("language", 0, "text") + "\n?\n")
        self._write_file(f"{info_rel}.n", n_content)
        self._write_file(f"{info_rel}.parm", parm_content)
        self.log(f"    [F6] Auto-added docked Info DAT '{host_name}_info' -> {host_name}")

    def _build_glsl_parm(self, op: dict, full_path: str, docked_wiring: dict,
                         uniform_lines: list, params: dict, td_type: str,
                         container_path: str, own_params: dict = None):
        """Build .parm file for GLSL TOP with uniforms.

        GLSL TOP uniforms use special format in .parm files (Bug #8 fix):
        - vec{N}name: Uniform name (mode 0)
        - vec{N}valuex/y/z/w: 4 components for vec4

        Mode values:
        - 0 = constant
        - 32 = default/reference value (seen in TD examples)
        - 49 = Python expression

        Example from TD OPSnippets (glslTOP.tox.dir/glslTOP/glsl4.parm):
            vec0name 0 iResolution
            vec0valuex 32 1
            vec0valuey 32 1.5
            vec0valuez 32 0
            vec0valuew 32 0
            vec2name 0 iGlobalTime
            vec2valuex 49 1 absTime.seconds/100

        ``uniform_lines`` are those lines, as glsl_uniforms.settle works them out: all four
        components of each uniform, 0 where it gives none, and none a parameter gives.
        """
        lines = ["?"]
        # Local view only — never mutate the caller's design dict. docked_wiring carries the
        # builder-owned docked-DAT links (host_param -> child), which _write_docked_dats only
        # emits for children the design didn't already provide, so a plain merge is safe.
        docked_wiring = docked_wiring or {}
        codes = _NAMES.codes_given(params, td_type)
        params = {k: v for k, v in params.items() if codes[k] not in docked_wiring}
        params.update(docked_wiring)
        codes.update({k: k for k in docked_wiring})

        # Shader DAT reference (pixeldat or shader_dat)
        shader_dat = (_DESIGN.value_of(params, "pixeldat", codes)
                      or _DESIGN.value_of(params, "shader_dat") or op.get("shader_dat"))
        for given in params:
            if codes[given] == "pixeldat" and given != "pixeldat":
                self._say_name(op.get("name", ""), given, "pixeldat")
        if shader_dat:
            value, expr, promote = self._value_and_expr(op.get("name"), "pixeldat", shader_dat)
            if not expr and promote and isinstance(value, str) \
                    and _is_expression(value, "pixeldat"):
                value, expr = 0, value      # as in every other parameter (ticket 268)
            lines.append(_parm_line("pixeldat", 49, value, expr) if expr
                         else _parm_line("pixeldat", 0, value))

        # Other parameters, written the way every operator's are: expressions, vectors and
        # names included.
        wired = set(docked_wiring) | {"pixeldat", "shader_dat"}
        if docked_wiring.get("pixeldat") == "":
            lines.append(_parm_line("pixeldat", 0, ""))         # left out (ticket 337)
        lines += self._param_lines(
            self._writer_params(op, {k: v for k, v in params.items() if codes[k] not in wired},
                                own=own_params, linked=sorted(docked_wiring)),
            td_type, op.get("type", "glsl"), full_path, container_path, op.get("name", ""))
        for pname in wired - {"pixeldat", "shader_dat"}:
            lines.append(_parm_line(pname, 0, params[pname]))

        lines += uniform_lines
        lines.append("?")
        self._write_parm(f"{full_path}.parm", lines, op.get("name", ""), td_type)

    # =========================================================================
    # PALETTE / PRE-BUILT COMPONENT REFERENCE (v2 -- external-tox placeholder)
    # =========================================================================

    def _prepass_component_io(self, network: dict):
        """BUG-3: prime palette_io_map for every palette/external_tox component BEFORE
        any operator is written. Op writing is sequential over design order, so a
        consumer listed before its component would otherwise resolve against an empty
        map (latent for palette, the actual wire drop for external_tox). No file writes
        here; wiring policy is enforced at the consumption points
        (_resolve_palette_source / _write_palette_network_file). Each entry is kept by the
        component's path below the project, which is how a settled wire names it: two
        components of one name on two levels are two entries, and a plain operator of a
        component's name is none (G3/G4)."""
        self.palette_io_map, self._loaded_io = {}, {}
        try:    # a listed expression can name the component inside the file, too
            listed = _DESIGN.listed_expressions(network, self._listed_roots())[0]
        except Exception:  # noqa: BLE001 -- _sort_expressions names what is wrong
            listed = {}

        def walk(ops, containers, scope=None):
            for node in list(ops or []) + list(containers or []):
                if not isinstance(node, dict):
                    continue
                yield node, scope
                if any(node is c for c in containers or []) or self._is_comp_with_children(node):
                    inner_ops, _, inner_containers = _DESIGN.children(node)
                    yield from walk(inner_ops, inner_containers,
                                    self._scoped(scope, [node.get("name", "container")]))

        for op, scope in walk(network.get("operators", []), network.get("containers", [])):
            name = op.get("name", "container")      # an operator without one is refused before
            if not name:
                continue
            palette_component = op.get("palette")
            if palette_component:
                entry = self._palette_io_entry(palette_component, name)
                for note in _component_registry().registry_notes(
                        palette_component, name, _load_palette_components()):
                    self._warn(note)
            elif _LOADED.path_of(op):
                entry = self._external_io_entry(
                    name, _DESIGN.merged_params(op, listed.get(id(op))), _LOADED.path_of(op))
                entry.update(node=op, rel_path=self._scoped(scope, [name]))
            else:
                continue
            self.palette_io_map[self._scoped(scope, [name])] = entry
            self._loaded_io[id(op)] = entry

        self._prepass_design_comps(network)

    # =========================================================================
    # COMPONENTS THE DESIGN DEFINES ITSELF (containers with children)
    # =========================================================================

    def _is_comp_with_children(self, op) -> bool:
        """BUG-002: a COMP operator listing its own children is written as a container
        (_write_container), unless it is an external_tox placeholder. The rule td_validate
        shares (core/design.py)."""
        return _DESIGN.is_comp_with_children(op)

    def _prepass_design_comps(self, network: dict):
        """Prime the interface of every component the design defines itself, BEFORE any
        operator is written, then sort every declared wire.

        Interface: the component's In and Out ops (name + family), from the same type
        resolution _write_operator uses, in TD's connector order. A bare source
        `"from": "A"` resolves through it (_resolve_palette_source), whatever the design
        order.

        Wires: every declared connection is recorded as the (target key, source) pair
        the connection map holds, so _raise_on_unwritten_wires can prove each one was
        written. A wire whose target is a component of the scope it is declared in
        (`"to": "B"` or `"to": "B/<In op>"`, source outside B) is a wire INTO that
        component; it is queued on B's entry for _write_design_comp_network. A wire
        that would reach inside a component any other way fails here, loudly: TD only
        joins operators that share a parent."""
        self.design_comp_io = {}
        self.design_comp_by_rel = {}
        self._design_comp_at = {}
        self._op_families = {}
        self._declared_wires = set()
        self._written_wires = set()
        self._wire_entries = {}
        self.wires_written = 0
        self.container_io_map = {}
        self.wire_info = {}
        # Every wire is read by the rules td_validate shares: a wire that cannot be read,
        # two wires on one input or an input a component does not have stops the build
        # with td_validate's words, before anything is written.
        try:    # read here already: a parameter an expression list sets counts in the check
            listed = _DESIGN.listed_expressions(network, self._listed_roots())[0]
        except Exception:  # noqa: BLE001 -- _sort_expressions below names what is wrong
            listed = {}
        missing, misfits = [], []   # ends that name no operator, wires between two families
        unchecked = []              # components a parameter fills, with a wire out of them
        counted = []    # numbers that reach another In op than listed there (ticket 277)
        self._reached = set()     # the design's objects with a wire on their first input
        self._repeated = set()    # ... whose wire is a source they name already (ticket 286)
        joined = []     # the parent wires between two components (ticket 231)
        empty = []      # each DAT to SOP that has a table and holds nothing (ticket 286)
        self._docked = _LAYOUT.docked_paths(network)
        problems = _WIRES.design_wire_problems(
            network, self._component_inputs, self._input_limits, listed=listed,
            missing=missing, docked_specs=_load_docked_dats(), written_at=self._inputs_at,
            docked=self._docked, misfits=misfits, reached=self._reached,
            unchecked=unchecked, joined=joined, counted=counted,
            repeated=self._repeated, empty=empty)
        self._parent_wires = {j["pair"] for j in joined}
        problems += [_WIRES.with_place(
            m["sentence"], f"/{self._place_root}/{m['entry']}" if m["nested"] else m["entry"],
            m.get("end")) for m in missing + misfits]
        problems += [_WIRES.with_place(
            self._loaded_io[id(u["node"])]["unavailable_message"],
            f"/{self._place_root}/{u['wire']['entry']}" if u["wire"]["nested"]
            else u["wire"]["entry"], u["wire"]["end"])
            for u in unchecked if u["node"] is not None
            and self._loaded_io[id(u["node"])]["part"].no_wires]
        if problems:
            more = f" ({len(problems) - 3} more wire problem(s))" if len(problems) > 3 else ""
            raise ValueError(" ".join(problems[:3]) + more)
        self._say_what_is_loaded(network, listed, {
            id(u["node"]): u["labels"] for u in unchecked if u["node"] is not None})
        for sentence in [found["sentence"] for found in unchecked if found["node"] is None] \
                + empty:
            self._warn(sentence)
        for j in joined:
            if j["sentence"]:       # it may have been meant for data, or nobody checked it
                self._warn(_WIRES.with_place(j["sentence"], (
                    f"/{self._place_root}/{j['entry']}" if j["nested"] else j["entry"]), "to"))
        for found in counted:
            self._warn(found["sentence"])
        top_ops = network.get("operators", []) or []
        self._warn_unread_keys(list(top_ops) + list(network.get("containers", []) or []))
        self._sort_expressions(network)
        top = self._design_tree(None, top_ops, network.get("containers", []) or [])
        top_names = self._scope_names(top_ops, network.get("containers", []) or [])
        # The connection map is rebuilt here from each wire's one settled spelling, so
        # the wire the builder writes and the wire it declared are the same pair.
        self.connections = {}
        carriers = list(top_ops) + list(network.get("containers", []) or [])
        self._sort_scope_wires(None, network.get("connections", []) or [], top, top_names,
                               carriers)
        self._wires_normalized = True

    def _say_what_is_loaded(self, network: dict, listed: dict, wires: dict):
        """For each component the design loads with external_tox, in the words of
        core/loaded_component.py: the values that have no effect (td_validate says it too),
        and why its file could not be read, with the wires written without a check
        (``wires``: id of the node -> their labels)."""
        for entry in self._loaded_io.values():
            op = entry.get("node")
            if op is None:              # a palette component: _prepass_component_io
                continue
            given = _DESIGN.merged_params(op, listed.get(id(op)))
            off = _LOADED.link_off(given)
            said = _LOADED.said_of(entry["rel_path"], entry["tox"],
                                   _LOADED.lost_values(given, op), off,
                                   _LOADED.undeclared(given, op),
                                   self._artifact if off and self._is_the_built_file(entry["tox"])
                                   else "")
            if said:
                self._warn(said)
            part, labels = entry["part"], wires.get(id(op)) or []
            if part.said and (labels or not (part.wired_only or off)):
                self._warn(_LOADED.written_unchecked(part.said, labels))

    def _input_limits(self, node: dict, scope_name=None):
        """(OPType, minimum, maximum inputs, source parameter set from the first wire or
        None) of an ordinary operator, for the shared wire check: the token this builder
        writes for it (_map_op_type), taken to its OPType by core.input_limits; None when
        that type is not known there (never judged). A conversion operator's first wire
        sets its source parameter (BUG-013, CONVERSION_OP_REQUIRED_PARAMS)."""
        if self._is_comp_with_children(node):
            return None
        return _INPUT_LIMITS.limits_for_node(node, scope_name)

    def _component_inputs(self, node: dict):
        """(In op names in connector order, index authority, tox, Out op names) of a palette or
        external_tox node, for the shared wire check; None when not known here (an
        unknown palette name fails on its own, an unreadable .tox when it is wired)."""
        if node.get("palette"):
            try:
                e = self._palette_io_entry(node["palette"])
            except ValueError:
                return None
        else:
            e = self._loaded_io.get(id(node))
            if e is None or e.get("origin") != "external_tox" or e.get("inputs") is None:
                return None
        return ([d["name"] for d in e["inputs"]], bool(e["index_authority"]), e["tox"],
                [d["name"] for d in e["outputs"]],
                *({d["name"]: d["family"] for d in e[side]} for side in ("inputs", "outputs")))

    def _scope_of(self, container_path: str) -> str:
        """The path below the project of a written container, "" for the project itself."""
        root = self._auto_root or container_path.split("/", 1)[0]
        return container_path[len(root) + 1:]

    def _wire_key(self, container_path: str, name: str) -> str:
        """What the connection map calls an operator written in ``container_path``: its path
        below the project."""
        return self._scoped(self._scope_of(container_path), [name])

    def _source_family(self, source: str) -> str:
        """The family of the operator a settled source names, "" when it is not known: of a
        component, the family of the Out op the wire takes."""
        comp, _, inner = source.rpartition("/")
        entry = self.palette_io_map.get(comp) or self.design_comp_by_rel.get(comp) or {}
        for out in entry.get("outputs") or []:
            if out["name"] == inner:
                return out.get("family") or ""
        return self._op_families.get(source, "")

    def _loaded_entry(self, container_path: str, name: str) -> Optional[dict]:
        """The interface entry of the palette / external_tox component written there."""
        return self.palette_io_map.get(self._wire_key(container_path, name))

    def _design_tree(self, scope, ops, containers) -> dict:
        """name -> interface entry for the design-defined components directly inside a
        scope (recursively filled). Palette/external placeholders are not included.
        ``scope`` is the scope's path below the project, None at the top level."""
        children = {}
        for o in ops:
            if isinstance(o, dict) and o.get("name"):
                self._op_families.setdefault(self._scoped(scope, [o["name"]]), _WIRES.family_of(
                    o, scope.rsplit("/", 1)[-1] if scope else None))
        candidates = [c for c in containers if isinstance(c, dict)]
        candidates += [o for o in ops if self._is_comp_with_children(o)]
        for c in candidates:
            if _WIRES.is_reference(c):
                continue
            name = c.get("name", "container")
            c_ops, c_conns, c_nested = _DESIGN.children(c)
            # Its In and Out ops in TD's connector order (the connectorder parameter of
            # the merged set, then the name): the reading td_validate shares.
            ins, outs = ([{"name": e["name"], "family": e["family"]} for e in found]
                         for found in _DESIGN.connectors(c, self._design_exprs))
            rel = self._scoped(scope, [name])
            entry = {
                "name": name, "rel_path": rel,
                "inputs": ins, "outputs": outs,
                "in_names": [d["name"] for d in ins],
                "out_names": [d["name"] for d in outs],
                "inbound": [], "connections": c_conns,
                "carriers": list(c_ops) + list(c_nested),
                "names": self._scope_names(c_ops, c_nested),
            }
            entry["children"] = self._design_tree(rel, c_ops, c_nested)
            self.design_comp_io[id(c)] = entry
            self.design_comp_by_rel[rel] = entry
            if outs:  # BUG-C shape, kept for callers that read it
                self.container_io_map[name] = {"outputs": outs}
            children[name] = entry
        return children

    def _scope_names(self, ops, containers) -> dict:
        """name -> 'comp' | 'filled' | 'plain' for the operators directly inside one scope.
        'comp' is anything with an inside of its own (design containers, palette and
        external_tox components); 'filled' a component one of its parameters fills
        (core/wires.py ``filled_by``); everything else is an ordinary operator."""
        names = {}
        for o in ops or []:
            if isinstance(o, dict) and o.get("name"):
                comp = (self._is_comp_with_children(o) or o.get("palette")
                        or o.get("external_tox") or o.get("externaltox"))
                names[o["name"]] = "comp" if comp else "filled" if _WIRES.filled_by(
                    o, self._design_exprs.get(id(o))) else "plain"
        for c in containers or []:
            if isinstance(c, dict):
                names[c.get("name", "container")] = "comp"
        return names

    def _names_an_operator(self, name: str, names: dict) -> bool:
        """True when `name` is an operator of the scope, or a helper DAT the builder docks
        onto one: the rule td_validate shares (core/wires.py)."""
        return _WIRES.names_an_operator(name, names, _load_docked_dats())

    def _sort_scope_wires(self, scope_name, conns, children: dict, names: dict,
                          carriers=(), path=""):
        """Settle each wire declared in one scope (its connections, then its operators'
        own `inputs`) to one spelling, record it, add it to the connection map with the
        input number it asks for, and queue the ones INTO a component. Each keeps its
        ``"entry"``: where the caller wrote it (core/wires.py), for a refusal to name.
        ``path`` is the scope's path from the root, "" at the top."""
        wires = []
        lists = f"{path}.connections" if path else "connections"
        for i, conn in enumerate(conns):
            w, problem = _WIRES.read_wire(conn, f"connections[{i}]")
            if problem:
                raise ValueError(problem)
            wires.append(dict(w, entry=(None if path else self._inputs_at(conn))
                              or f"{lists}[{i}]"))
        for o in carriers or ():
            if isinstance(o, dict):
                # only a "containers" entry comes here without a name (_design_tree)
                name = o.get("name", "container")
                got, problems = _WIRES.read_op_inputs(o, f"operator '{name}'", name)
                if problems:
                    raise ValueError(problems[0])
                wires.extend(dict(w, entry=self._inputs_at(o, w["at"]) or (
                    f"{path}/{name}.inputs[{w['at']}]" if path else None)) for w in got)
        for w in wires:
            key, key_src, number = self._settle_wire(scope_name, children, names, w["from"],
                                                     w["to"], w["input"], w["label"], w["entry"])
            if key is None:
                continue
            self._declared_wires.add((key, key_src))
            self._wire_entries.setdefault((key, key_src), w["entry"])
            bucket = self.connections.setdefault(key, [])
            info = self.wire_info.setdefault(key, [])
            # Top-level duplicates are kept (and written twice); container-local ones are
            # de-duplicated (a duplicate is the same source AND input).
            if scope_name is None or not any(
                    s == key_src and inf["input"] == number for s, inf in zip(bucket, info)):
                bucket.append(key_src)
                info.append({"input": number, "label": w["label"]})
        for entry in children.values():
            self._sort_scope_wires(entry["rel_path"], entry["connections"], entry["children"],
                                   entry["names"], entry.get("carriers"),
                                   f"{path or '/' + self._place_root}/{entry['name']}")

    def _settle_wire(self, scope_name, children, names, src, dst, number=None, lbl=None,
                     entry=None):
        """One wire -> (connection-map key, source, input number) in the builder's single
        spelling. A number into a component becomes the In op it names (number None);
        'op/in2' on an ordinary operator becomes input 1. The spelling:
        both ends by their path below the project (ticket 173: the name of the container
        above alone is shared by a/t and x/a/t). ``scope_name`` is that path of the scope
        the wire is declared in, None at the top.

        Accepted spellings: a leading '/', 'project1/' or the scope's own name; a wire
        declared outside the container both its ends sit in; 'op/in1' as a target and
        'op/out1' as a source on an ORDINARY operator (it has one set of connectors).
        A source that names no operator, or a wire that reaches inside a component
        other than through its In / Out ops, fails loudly. Wires INTO a design-defined
        component are queued for its .network."""
        s = [p for p in src.split("/") if p]
        d = [p for p in dst.split("/") if p]
        lbl = lbl or _WIRES.label(src, dst)
        if not s or not d:
            return None, None, None
        s, d = (_WIRES.below_root(_WIRES.own_level(parts, scope_name), names, scope_name)
                for parts in (s, d))
        # A wire whose two ends sit inside the same component belongs to that scope.
        node, scope = children, scope_name
        while len(s) > 1 and len(d) > 1 and s[0] == d[0] and s[0] in node:
            scope, names = node[s[0]]["rel_path"], node[s[0]]["names"]
            node = node[s[0]]["children"]
            s, d = _WIRES.own_level(s[1:], scope), _WIRES.own_level(d[1:], scope)

        pair = (self._scoped(scope, d), self._scoped(scope, s))
        if pair in self._parent_wires:      # from component to component (ticket 231)
            return pair + (number,)

        # A source that keeps its ".." feeds a conversion operator's source parameter: the
        # shared rules refused every other one.
        if s[0] != ".." and self._scoped(scope, s[:1]) not in self._docked \
                and not self._names_an_operator(s[0], names):
            raise ValueError(_WIRES.with_place(_WIRES.no_such_operator(
                _WIRES.label(src, dst), "from", s[0], scope, names or ()), entry, "from"))
        if names.get(s[0]) == "plain" and len(s) == 2 and _WIRES.out_suffix(s[1]):
            s = s[:1]  # 'noise1/out1' on an ordinary operator is 'noise1'

        # The refusals below are the shared wire rules' (core/wires.py), which say them
        # before anything is written; kept for a wire that arrives another way.
        here = _WIRES.label(src, dst)
        src_comp = node.get(s[0])
        if src_comp is not None and len(s) > 1 and (len(s) > 2 or s[1] not in src_comp["out_names"]):
            raise ValueError(_WIRES.not_an_out_op(here, s[0], src_comp["out_names"]))
        # The Out op and the In op of a loaded component, before a file is written and
        # whatever stands at the other end.
        if s[0] != "..":
            for end, check in (
                    ("from", lambda: self._check_explicit_component_output(
                        self._scoped(scope, s), d[0])),
                    ("to", lambda: number is None and self._check_explicit_component_input(
                        self._scoped(scope, d), self._scoped(scope, s)))):
                try:
                    check()
                except ValueError as e:
                    raise ValueError(_WIRES.with_place(str(e), entry, end)) from e

        comp = node.get(d[0])
        if comp is not None and s[0] == d[0] and len(s) == 1:
            raise ValueError(_WIRES.into_itself(here, d[0]))
        if comp is None or s[0] == d[0]:
            # An ordinary wire between siblings; _write_operator writes it.
            if names.get(d[0]) in ("plain", "filled") and len(d) == 2:
                is_in, suffix_n, problem = _WIRES.in_suffix(d[1])
                if is_in:  # 'level1/in2' on an ordinary operator is 'level1', input 1
                    if problem:
                        raise ValueError(f"Connection {lbl}: {problem}")
                    if suffix_n is not None and number is not None and suffix_n != number:
                        raise ValueError(_WIRES.suffix_conflict(lbl, d[1], suffix_n, number))
                    number = suffix_n if suffix_n is not None else number
                    d = d[:1]
            elif names.get(d[0]) == "comp" and number is not None:
                d = [d[0], self._placeholder_input(scope, d, number, lbl)]
                number = None
            return self._scoped(scope, d), self._scoped(scope, s), number
        pair = (self._scoped(scope, d), self._scoped(scope, s))
        rest = d[1:]
        if number is not None:
            in_op, problem = _WIRES.component_input(d[0], "", comp["in_names"], True, number,
                                                    "/".join(rest) or None, lbl)
            if problem:
                raise ValueError(problem)
            rest, number = [in_op], None
        if len(rest) > 1 or (rest and rest[0] not in comp["in_names"]):
            raise ValueError(_WIRES.not_an_in_op(here, d[0], comp["in_names"]))
        comp["inbound"].append({
            "in_op": rest[0] if rest else None, "src": s, "scope": scope, "node": node,
            "pair": pair, "label": _WIRES.label(src, dst),
        })
        return pair + (None,)

    def _placeholder_input(self, scope, d, number, lbl) -> str:
        """The In op a numbered wire into a palette / external_tox component takes."""
        entry = self.palette_io_map.get(self._scoped(scope, d[:1]))
        if entry is None:
            raise ValueError(
                f"Connection {lbl} asks for input {number} of component '{d[0]}', whose In "
                f"ops are not known here. Name the In op, e.g. \"to\": \"{d[0]}/<In op>\".")
        if entry.get("inputs") is None:
            raise ValueError(entry.get("unavailable_message")
                             or f"component '{d[0]}' is wired but its interface is "
                                f"unavailable at build time.")
        in_op, problem = _WIRES.component_input(
            d[0], entry.get("tox") or "", [x["name"] for x in entry["inputs"]],
            entry.get("index_authority", True), number, "/".join(d[1:]) or None, lbl)
        if problem:
            raise ValueError(problem)
        return in_op

    @staticmethod
    def _scoped(scope, parts) -> str:
        """The connection-map spelling of a scope-relative path: the path below the project."""
        path = "/".join(str(p) for p in parts)
        return f"{scope}/{path}" if scope else path

    def _design_row_source(self, wire: dict, comp_name: str) -> str:
        """A compinputs source: relative to the component's parent; a bare component
        source resolves to its single Out op (or fails loud)."""
        s, node, scope = wire["src"], wire["node"], wire["scope"]
        if len(s) > 1:      # it can name an Out op a loaded component does not have
            try:
                self._check_explicit_component_output(self._scoped(scope, s), comp_name)
            except ValueError as e:
                raise ValueError(_WIRES.with_place(
                    str(e), self._wire_entries.get(wire["pair"]), "from")) from e
            return "/".join(s)
        sibling = node.get(s[0])
        if sibling is not None:
            return f"{s[0]}/{self._design_single_output(sibling, s[0], consumer=comp_name)}"
        qualified = f"{scope}/{s[0]}" if scope else s[0]
        resolved = self._wire_source(qualified, comp_name, wire["pair"])
        if scope and resolved.startswith(scope + "/"):
            resolved = resolved[len(scope) + 1:]
        return resolved

    def _parent_rows(self, parent_path: str, name: str) -> str:
        """The ``inputs`` block of a component with operators inside: its parent wires. Its
        wires of data stand in its .network (_write_design_comp_network)."""
        scope = self._scope_of(parent_path)
        key = self._scoped(scope, [name])
        wires = [dict(info, source=src) for src, info in zip(
            self.connections.get(key, ()), self.wire_info.get(key, ()))
            if (key, src) in self._parent_wires]
        if not wires:
            return ""
        placed, problem = _WIRES.place(key, wires)
        if problem:
            raise ValueError(problem)
        self._written_wires.update((key, w["source"]) for w in wires)
        self.wires_written += len(wires)
        return "inputs\n{\n" + "".join(
            f"{slot}\t{_WIRES.seen_from(w['source'], scope)}\n" for slot, w in placed) + "}\n"

    def _write_design_comp_network(self, entry: dict, parent_path: str):
        """Write the compinputs block for a component the design defines itself.

        Same TD-native block as palette/external_tox placeholders (_emit_compinputs), and
        the same binding rule as the external_tox fix:
          - explicit `"to": "B/in1"` binds that In op by name;
          - bare `"to": "B"` binds only a component with exactly one In op;
            otherwise fail loud listing the candidates;
          - an In op takes one wire; a component with no In ops takes none.
        The row index is the In op's connector index (TD's alphanumeric order)."""
        inbound = entry["inbound"]
        if not inbound:
            return
        name, in_names = entry["name"], entry["in_names"]
        if not in_names:
            # the shared wire rules say this before anything is written (core/wires.py);
            # kept for a wire that reaches the component another way
            raise ValueError(_WIRES.no_in_ops(name, inbound[0]['label']))
        assign = {n: [] for n in in_names}
        bare = []
        for w in inbound:
            (assign[w["in_op"]] if w["in_op"] else bare).append(w)
        if bare:
            if len(in_names) == 1 and len(bare) == 1 and not assign[in_names[0]]:
                assign[in_names[0]].append(bare[0])
            else:  # the shared wire rules say this first (core/wires.py)
                raise ValueError(_WIRES.which_in_op(name, in_names, bare[0]['label'],
                                                    wires=len(inbound)))
        for n, wires in assign.items():
            if len(wires) > 1:
                raise ValueError(_WIRES.two_wires(name, f"In op '{n}'", wires))
        families = {d["name"]: d["family"] for d in entry["inputs"]}
        rows = []
        for idx, n in enumerate(in_names):
            for w in assign[n]:
                rows.append((idx, self._design_row_source(w, name), n, families[n]))
                self._written_wires.add(w["pair"])
        self._emit_compinputs(f"{parent_path}/{name}", rows)

    def _design_itself(self, design):
        """The design out of its ``{"network_design": {...}}`` wrapper. A wrapper no build
        would read whole (ticket 151: a design part beside it, a key no tool reads, an
        object that lists nothing to build) stops the build here, before a file is
        written, with td_validate's sentence (core/design.py). A key nothing reads beside
        operators is named in a warning (ticket 164)."""
        problems = _DESIGN.wrapper_problems(design)
        if problems:
            raise ValueError(" ".join(problems))
        for note in _DESIGN.unread_notes(design):
            self._warn(note)
        return _DESIGN.network_of(design)

    def _settle(self, network, as_tox: bool, root: str):
        """The design both builders write from (ticket 78): a component described twice
        (an operator and a ``containers`` entry of its name) is one node, and every text
        has the DAT it is written in (core/design_parts.py, which td_validate shares).
        A part no build would write stops the build here, with td_validate's sentence.
        The design passed in is not written to."""
        self._parts, self._as_tox = None, as_tox
        if not isinstance(network, dict):
            return network
        meta = network.get("meta")
        self._place_root = str((meta if isinstance(meta, dict) else {}).get("root_comp")
                               or "project1")     # the root td_validate names a path from
        parts = _PARTS.settle(network, as_tox=as_tox, root=root,
                              roots=self._listed_roots(), specs=_load_docked_dats(),
                              place=self._guard().place, toe=not as_tox)
        if parts.problems:
            raise ValueError(" ".join(parts.problems))
        # Custom parameters no build can write, on any operator (ticket 258): td_validate's
        # sentences, before a file is written.
        refused = [said for severity, said in _CUSTOM_PARS.findings_in(parts.design)
                   if severity == "error"]
        if refused:
            raise ValueError(" ".join(refused))
        self._inputs_at = _WIRES.inputs_at(network, parts.design.copies)
        for sentence in parts.remarks:
            self._warn(sentence)
        # a table given as null (ticket 215), a list with values left over (ticket 242)
        for note in parts.notes + parts.left_over:
            self._warn(note)
        # a text where a DAT is named (ticket 270), one that may be lost (ticket 296)
        for note in parts.link_texts + parts.unread_texts:
            self._warn(note)
        self._look_at_the_dat_files(parts)
        self._parts = parts
        # Ticket 219: a parameter whose text finds no operator of the file (td_validate's
        # warning too); the build goes ahead.
        for w in parts.warnings:
            self._warn(w)
        # Ticket 278: an operator of a type TouchDesigner deprecated (td_validate's warning
        # too); the build goes ahead.
        for w in parts.retired:
            self._warn(w)
        return parts.design.network

    def _given(self, op: dict):
        """The text (or the rows) of the operator that links this DAT, when the DAT
        carries none of its own: it is written here (core/design_parts.py)."""
        parts = getattr(self, "_parts", None)
        return parts.given.get(id(op)) if parts is not None else None

    def _say_what_is_given_twice(self):
        """A warning for each parameter the design gives more than once, in td_validate's
        words (core/menu_values.py, ticket 211)."""
        parts = getattr(self, "_parts", None)
        for said in _MENU.given_twice(parts.design, resolve=resolve_param_name) if parts else []:
            self._warn(said)

    def _say_which_extension_is_lost(self):
        """A warning for each component's extension the design asks for as an expression, in
        td_validate's words (core/menu_values.py, ticket 246)."""
        parts = getattr(self, "_parts", None)
        for said in _MENU.extension_findings(parts, resolve=resolve_param_name) if parts else []:
            self._warn(said)

    def _say_what_is_in_a_files_form(self):
        """One warning that names the values that stand as a .parm file has them, in
        td_validate's words (core/menu_values.py, ticket 260)."""
        parts = getattr(self, "_parts", None)
        said = parts and _MENU.in_a_files_form(parts.design)
        if said:
            self._warn(said)

    def _say_what_is_left_empty(self):
        """A warning for the Button, Slider, Field, Table, Animation and Time COMPs that list
        nothing inside, in td_validate's words (core/built_empty.py, ticket 249)."""
        parts = getattr(self, "_parts", None)
        for sentence in _BUILT_EMPTY.findings(parts.design) if parts is not None else []:
            self._warn(sentence)

    def _say_what_is_unchecked(self):
        """One warning that names every parameter the design gave as {"raw": ...}, written
        as it is with no check (ticket 105; the owner's ruling S4 of 23 December 2026)."""
        parts = getattr(self, "_parts", None)
        said = parts and _MENU.unchecked_sentence(
            _MENU.written_unchecked(parts, resolve=resolve_param_name))
        if said:
            self._warn(said)

    def _say_which_size_is_lost(self):
        """One warning for each TOP whose size TouchDesigner will not use, in td_validate's
        words (core/menu_values.py, ticket 214)."""
        parts = getattr(self, "_parts", None)
        for said in _MENU.size_findings(parts.design, self._reached) if parts else ():
            self._warn(said)

    def _say_what_is_switched_off(self):
        """One warning for the parameters of an operator that TouchDesigner has switched off,
        in td_validate's words (core/switched_off.py, ticket 220)."""
        parts = getattr(self, "_parts", None)
        for said in _OFF.findings(parts.design, self._reached,
                                  resolve=resolve_param_name) if parts else ():
            self._warn(said)

    def _say_what_the_computer_fills(self):
        """One warning that names every value for a menu TouchDesigner fills from the computer
        it runs on, in td_validate's words (core/machine_filled.py, ticket 325)."""
        parts = getattr(self, "_parts", None)
        said = _MACHINE.finding(parts, resolve=resolve_param_name) if parts else None
        if said:
            self._warn(said)

    def _say_what_a_parameter_loads(self):
        """One warning for each COMP that names a .tox in its own parameter ``externaltox`` and
        gives values the file's saved ones replace, in td_validate's words
        (core/loaded_component.py, ticket 264)."""
        parts = getattr(self, "_parts", None)
        for _path, said in _LOADED.said_by_parameter(parts.design) if parts else ():
            self._warn(said)

    def _say_what_the_flags_do(self):
        """A warning for every Geometry COMP with nothing in it to draw, and one for flags
        that have no effect, in td_validate's words (core/operator_flags.py, ticket 212)."""
        parts = getattr(self, "_parts", None)
        for _code, sentence in _FLAGS.findings(parts.design) if parts is not None else []:
            self._warn(sentence)

    def _say_which_texts_are_not_expressions(self):
        """A warning for each plain text written as a text although it holds a word of an
        expression or is given for a number, and for each expression written without the "="
        in front of it, in td_validate's words (core/menu_values.py, ticket 259)."""
        parts = getattr(self, "_parts", None)
        for said in _MENU.text_findings(parts, resolve=resolve_param_name) if parts else []:
            self._warn(said)

    def _say_what_the_dat_files_do(self):
        """A warning for every DAT that comes out empty for want of the file the design names
        for it, for a table TouchDesigner would not read from its file, and for every "file"
        that nothing reads, the last in td_validate's words (core/dat_files.py, tickets 237
        and 265)."""
        for dat, td_type, rel, as_utf8 in self._left_to_a_file:
            there = (self.output_dir / rel).is_file()
            # (in a linked build another DAT of the design may give the file its text)
            data = self._guard().held(rel, b"") if self._link_named else b""
            try:
                data = data or ((self.output_dir / rel).read_bytes() if there else b"")
            except OSError:             # only a linked build comes here: it leaves the file be
                continue
            text, wrong = _DAT_FILES.linked_file_text(data)     # (another build refuses it)
            if wrong and as_utf8 and not _DAT_FILES.is_own_dat(rel, text):
                self._warn(_DAT_FILES.not_utf8_message(dat, td_type, rel, wrong))
                continue
            if not _DAT_FILES.holds_nothing(td_type, text):
                if there and not self._guard().held(rel):       # no other DAT gives that text
                    self._warn(_DAT_FILES.taken_message(dat, td_type, rel))
                fault = td_type == "DAT:table" and _DAT_FILES.table_fault(
                    dat, rel, text, self._link_named)
                if fault:
                    self._warn(fault)
                continue
            self._came_out_empty.append((dat, rel))
            self._warn(_DAT_FILES.empty_message(dat, td_type, rel, there,
                                                self._artifact or "the built file",
                                                linked=self._link_named))
        parts = getattr(self, "_parts", None)
        for sentence in ((*_DAT_FILES.not_linked(parts), *_DAT_FILES.not_read(parts), *_DAT_FILES.by_expression(parts),
                          *_DAT_FILES.table_faults(parts)) if parts is not None else ()):
            self._warn(sentence)

    def _raise_on_lost_parts(self):
        """The build's own check (ticket 78), after the last file is written and before
        the answer: every operator of the design is in the working folder with its
        type, and every text the design carries is in its DAT. Anything missing fails
        the build and is named; no file is collapsed from a folder that lost a part."""
        parts = getattr(self, "_parts", None)
        if parts is None:           # a direct call that skipped the build's entry point
            return
        lost = _PARTS.missing(parts, self.project_dir, self._guard().planned())
        if lost:
            raise ValueError(_PARTS.lost_parts_message(lost, self._artifact or ""))

    def _raise_on_unwritten_wires(self):
        """Fail the build when a declared wire is not in the file. Such a wire used to
        vanish while the receipt still counted it."""
        missing = sorted(self._declared_wires - self._written_wires)
        if not missing:
            return
        shown = ", ".join(
            f"'{s}' -> '{d}'" + (f" ({_WIRES.place_of(entry, 'to')})" if entry else "")
            for d, s in missing[:10] for entry in [self._wire_entries.get((d, s))])
        more = f" (and {len(missing) - 10} more)" if len(missing) > 10 else ""
        raise ValueError(
            f"Build stopped: {len(missing)} declared connection(s) could not be written and "
            f"would be missing from the file: {shown}{more}. Each target must name an "
            f"operator in the design. A wire joins operators that share a parent: it "
            f"enters a component through one of its In ops (\"to\": \"<comp>/<In op>\", "
            f"declared beside the component) and leaves through an Out op "
            f"(\"from\": \"<comp>/<Out op>\").")

    def _say_which_lines_are_lost(self):
        """A warning for each parameter line TouchDesigner cannot use, read out of the files
        just written, whichever step wrote it (core/parm_lines.py, ticket 247). What another
        check has said by then is left out, so this one is asked last."""
        try:
            lost = _PARM_LINES.findings(getattr(self, "_parts", None), self.project_dir,
                                        said_already=self.build_warnings,
                                        resolve=resolve_param_name)
        except Exception:  # noqa: BLE001 -- advice must never stop a build
            logger.exception("The look at the finished parameter lines stopped (ticket 247)")
            return
        for said in lost:
            self._warn(said)

    def _palette_io_entry(self, component_name: str, op_name: str = None) -> dict:
        """Registry-backed io_map entry for a `palette` reference (raises the unknown-name
        ValueError). index_authority: shipped registry entries are live-harvested, so their
        index order is connector truth and a bare wire may bind index 0; entries stamped
        harvest.method "offline_manifest" (user registrations) are NAME authority only and
        get the strict single-connector policy. An absent stamp defaults to index trust
        (pre-stamp registries + test fixtures keep their pinned behavior)."""
        registry = _load_palette_components().get("components", {})
        spec = registry.get(component_name)
        if spec is None:
            raise _unknown_palette_error(component_name, op_name)
        io = _component_registry().connectors(spec)  # shared with td_validate
        offline_only = not io["index_authority"]
        return {
            "inputs": io["inputs"],
            "outputs": io["outputs"],
            "path": None,  # accurate container path recorded at op-write time
            "index_authority": not offline_only,
            "origin": "user_registry" if offline_only else "palette",
            "tox": str(spec.get("tox_path", f"{component_name}.tox")).replace("\\", "/"),
            "unavailable_message": None,
        }

    def _is_the_built_file(self, tox: str) -> bool:
        """Whether a component that names ``tox`` names the file this build writes."""
        return (working_folder.one_file(self.output_dir / tox)
                == working_folder.one_file(self.output_dir / self._artifact))

    def _raise_if_it_loads_itself(self):
        """Ticket 271: a component that loads the file it is built into is refused. The new
        file would load itself, and the component it was to load would be gone."""
        for name, tox in self._loaded:
            if self._is_the_built_file(tox):
                raise ValueError(
                    f"'{name}' loads '{tox}', which is the file this build writes: the new "
                    f"{self._artifact} would load itself, and the component it is to load "
                    f"would be gone. Give the build another project_name.")

    def _resolve_external_tox_path(self, tox_ref: str):
        """Locate the referenced .tox at build time. Absolute paths stand alone; relative
        paths anchor to output_dir ONLY (TD resolves them against the project folder at
        load, and the project lands in output_dir — a CWD fallback would make builds
        machine-state-dependent). Returns (resolved_path_or_None, tried_paths)."""
        p = Path(tox_ref)
        tried = [p] if p.is_absolute() else [self.output_dir / tox_ref]
        for cand in tried:
            try:
                if cand.is_file():
                    return cand, tried
            except OSError:
                pass
        return None, tried

    def _external_io_entry(self, name: str, params: dict, tox_ref: str) -> dict:
        """Manifest-backed io_map entry for an external_tox reference (BUG-3).

        What is known of the component TouchDesigner loads, and the sentences for when
        nothing is, are core/loaded_component.py's (tickets 264 and 267). A file that is
        missing or cannot be read primes an UNUSABLE entry (inputs/outputs None); the
        consumption points raise its message only when the comp is wired in a way that
        needs them, and the answer's warnings say it otherwise, so an unwired placeholder
        keeps building (pinned behavior). The offline manifest name-sorts — it is a NAME
        authority only, so index_authority is always False and a bare wire binds only a
        single-connector comp."""
        resolved, tried = self._resolve_external_tox_path(tox_ref)
        if resolved is None:
            part = _LOADED.not_found(name, tried, self._artifact, self._as_tox)
        else:
            try:
                read = _load_external_manifest(resolved)
            except Exception as e:  # noqa: BLE001 -- whatever stops the reading is said
                part = _LOADED.unreadable(name, tox_ref, getattr(e, "kind", "expand_failed"), e)
            else:
                part = _LOADED.loaded(name, tox_ref, read, _LOADED.take_part(dict(params)))
        if part.said:
            logger.warning("%s", part.said)
        return {
            "inputs": part.inputs,
            "outputs": part.outputs,
            "path": None,
            "index_authority": False,
            "origin": "external_tox",
            "tox": tox_ref,
            "unavailable_message": part.refusal,
            "part": part,
        }

    def _embed_palette_v2(self, component_name: str, target_name: str, container_path: str, position: list) -> bool:
        """Write a placeholder COMP that loads a registered pre-built component.

        The placeholder carries enableexternaltox + externaltox + subcompname, so the
        component's contents load from the USER'S OWN TD install / palette / project
        when the file opens (nothing is embedded -- no redistribution). subcompname
        loads the inner comp of Derivative's metadata-wrapper .tox directly and TD
        retypes the node; the KB inner_type keeps the offline .n token truthful.

        Wiring survives external loading ONLY in TD's native serialization (verified
        live, TD 2025.32820):
          - wires INTO the comp   -> compinputs block in <comp>.network, re-bound by
                                     INNER in-op name (_write_palette_network_file);
          - wires OUT of the comp -> consumers reference '<comp>/<inner out-op>' in
                                     their .n inputs (_resolve_palette_source via
                                     palette_io_map).
        A plain sibling-name wire to the placeholder is silently DROPPED by TD (its
        connectors don't exist until the external tox loads), so the placeholder .n
        carries NO inputs block.

        The externaltox value is emitted RAW (never through _param_lines expression
        auto-detection, which false-positives on paths like 'text.tox'): derivative and
        user sources are parameter EXPRESSIONS off app.samplesFolder /
        app.userPaletteFolder (portable across installs and OneDrive-redirected
        Documents folders); project sources are project-relative constants.

        Raises ValueError when the component is not in KB/palette_components.json --
        a silently-empty placeholder would be a wrong-output trap.
        """
        registry = _load_palette_components().get("components", {})
        spec = registry.get(component_name)
        if spec is None:
            raise _unknown_palette_error(component_name, target_name)

        source = spec.get("source", "derivative")
        tox_path = str(spec.get("tox_path", f"{component_name}.tox")).replace("\\", "/")
        inner_type = spec.get("inner_type") or "COMP:base"
        full_path = f"{container_path}/{target_name}"

        self.log(f"    Palette '{component_name}' -> placeholder '{target_name}' "
                 f"({inner_type}, source={source})")

        # Placeholder .n: inner-type token, NO inputs block (see docstring).
        self._write_file(f"{full_path}.n",
                         f"{inner_type}\ntile {position[0]} {position[1]} {TILE_W} {TILE_H}\n"
                         f"flags =  parlanguage 0\nend\n")

        # Placeholder .parm: raw = bypasses _param_lines auto-detection; serialization
        # via _parm_line (quoting-aware).
        parm_lines = ["?"]
        if source == "user":
            expr = f"app.userPaletteFolder + {_py_str_literal('/' + tox_path)}"
            parm_lines.append(_parm_line("externaltox", 49, "", expr))
        elif source == "project":
            parm_lines.append(_parm_line("externaltox", 0, tox_path))
        else:  # derivative (default)
            expr = f"app.samplesFolder + {_py_str_literal('/Palette/' + tox_path)}"
            parm_lines.append(_parm_line("externaltox", 49, "", expr))
        parm_lines.append(_parm_line("enableexternaltox", 0, "on"))
        if spec.get("wrapper") and spec.get("subcompname"):
            parm_lines.append(_parm_line("subcompname", 0, str(spec["subcompname"])))
        parm_lines.append("?")
        self._write_parm(f"{full_path}.parm", parm_lines, target_name, inner_type)

        # Contents load from the external .tox at open; create the empty dir to load into.
        (self.project_dir / full_path).mkdir(parents=True, exist_ok=True)

        # Interface metadata -> palette_io_map, so downstream consumers resolve
        # 'name' -> 'name/<out op>' and the compinputs .network block can be written.
        # Normally primed by _prepass_component_io (a consumer may be written first);
        # rebuilt here as a safety net for direct calls.
        entry = self._loaded_entry(container_path, target_name)
        if entry is None:
            entry = self._palette_io_entry(component_name)
            self.palette_io_map[self._wire_key(container_path, target_name)] = entry
        entry["path"] = full_path

        # Wires INTO the placeholder: TD-native compinputs block in <comp>.network.
        self._write_palette_network_file(target_name, container_path)

        # Build-log component summary (same record the external_tox path keeps).
        self.external_components.append({
            "name": target_name,
            "path": full_path.replace("project1/", ""),
            "tox": f"palette:{component_name} ({source}: {tox_path})",
            "td_type": inner_type,
            "source": source, "file": tox_path,
        })
        return True

    def _write_palette_network_file(self, comp_name: str, container_path: str):
        """Write the TD-native compinputs block routing in-wires to a component's INNER
        in ops (`<comp>.network`); TD re-binds each row by inner in-op NAME + family
        after the external tox loads. In-op names + families come from the comp's
        palette_io_map entry (registry or build-time manifest).

        Wire assignment (BUG-3 policy):
          - explicit `"to": "<comp>/<inOp>"` claims that named in-op (custom names
            included — the connection-map regex only normalizes in\\d*); an unknown
            inner name fails loud (it can never bind);
          - bare `"to": "<comp>"`: index-authority entries (live-harvested registry)
            fill unclaimed in-ops positionally in connector-index order — byte-identical
            to the legacy positional mapping; name-authority entries (external_tox
            manifests, offline user registrations) bind only a single-in-op comp,
            otherwise fail loud listing the candidates;
          - wired but interface unavailable (missing/unreadable .tox, unresolved
            wrapper) fails loud with the stored reason; a wired comp with zero in ops
            fails loud (the legacy silent drop is exactly the BUG-3 class);
          - sources are themselves resolved (comp -> comp/<out op>) — a comp is never
            a data source in a compinputs row either.

        Format (live-verified, byte shape pinned in tests):
        ```
        1
        compinputs
        {
        0 	external_source_op
        	in1
        	TOP
        }
        end
        ```
        """
        entry = self._loaded_entry(container_path, comp_name)
        if entry is None:
            return
        full_path = f"{container_path}/{comp_name}"
        key = self._wire_key(container_path, comp_name)

        # The wires, each with the connection-map key it came from (to name its place and
        # to mark it written). '<key>/<In op>' names an In op, '<key>' names none.
        wires = [{"in_op": dst[len(key) + 1:], "source": s, "key": dst}
                 for dst, srcs in self.connections.items() if dst.startswith(key + "/")
                 for s in srcs]
        wires += [{"in_op": None, "source": s, "key": key}
                  for s in self.connections.get(key) or ()]
        if not wires:
            return  # nothing wired in

        tox = entry.get("tox") or ""
        if entry.get("outputs") is None:  # manifest unavailable / wrapper unresolved
            raise ValueError(entry.get("unavailable_message")
                             or f"component '{comp_name}' is wired but its interface is "
                                f"unavailable at build time.")
        in_ops = entry.get("inputs") or []
        in_names = [d["name"] for d in in_ops]

        def refuse(sentence, wire):
            raise ValueError(_WIRES.with_place(
                sentence, self._wire_entries.get((wire["key"], wire["source"])), "to"))

        # Which In op each wire takes, and one wire written twice is one: core/wires.py.
        for w in wires:
            w["family"] = self._source_family(w["source"])
        bound, refused = _WIRES.into_loaded(comp_name, tox, in_names,
                                            entry.get("index_authority", True), wires,
                                            self._to_write(key),
                                            {d["name"]: d["family"] for d in in_ops})
        for _kind, sentence, wire, _in_op in refused:
            refuse(sentence, wire)
        for n, ws in bound.items():
            if len(ws) > 1:
                raise ValueError(_WIRES.two_wires(
                    comp_name, f"In op '{n}'",
                    [{"label": _WIRES.label(w["source"], w["key"] if w["in_op"] else comp_name)}
                     for w in ws], loaded=True))
        self._written_wires.update((w["key"], w["source"]) for w in wires)
        rows = []
        for d in in_ops:
            for w in bound[d["name"]]:
                # compinputs sources are relative to the comp's parent, like .n inputs
                resolved = _WIRES.seen_from(
                    self._wire_source(w["source"], comp_name, (w["key"], w["source"])),
                    self._scope_of(container_path))
                rows.append((len(rows), resolved, d["name"], d["family"]))
        self._emit_compinputs(full_path, rows)

    def _emit_compinputs(self, comp_full_path: str, rows: list):
        """Write `<comp>.network` holding TD's compinputs block — one row per wired In
        op: (index, source relative to the comp's parent, inner In op name, family).
        Shared by palette / external_tox placeholders and design-defined components;
        the byte shape matches TouchDesigner's own save (pinned in tests)."""
        if not rows:
            return
        lines = ["1", "compinputs", "{"]
        for idx, src, in_name, family in rows:
            lines.append(f"{idx} \t{src}")
            lines.append(f"\t{in_name}")
            lines.append(f"\t{family}")
        lines.extend(["}", "end"])
        self._write_file(f"{comp_full_path}.network", "\n".join(lines) + "\n")
        self.wires_written += len(rows)
        self.log(f"    Wrote .network file with {len(rows)} external connection(s)")

    def _wire_source(self, source: str, consumer: str, wire: tuple) -> str:
        """``_resolve_palette_source`` for the declared ``wire`` (its key and source): a
        refusal names where the caller wrote it, the place td_validate gives. A parent wire
        comes from the component itself."""
        if wire in self._parent_wires:
            return source
        try:
            return self._resolve_palette_source(source, consumer=consumer)
        except ValueError as e:
            raise ValueError(_WIRES.with_place(str(e), self._wire_entries.get(wire),
                                               "from")) from e

    def _resolve_palette_source(self, source: str, consumer: str = None) -> str:
        """Resolve a palette/external/container COMP source to its inner out op.

        A component is never itself a data source — what it OUTPUTS lives on an inner
        out op, so a bare comp name in a source position can never bind (TD drops it
        at load). Resolution policy (BUG-3, evidence-driven):
          - index-authority entries (live-harvested registry): outputs[0] IS live
            connector 0 — legacy behavior, byte-compatible;
          - name-authority entries (build-time external_tox manifests, offline user
            registrations): auto-resolve ONLY a single out op — the offline manifest
            name-sorts, so outputs[0] of a multi-out comp would silently mis-wire;
            multiple candidates fail loud listing them;
          - zero out ops, or a wired comp whose interface is unavailable (missing/
            unreadable .tox, unresolved wrapper): fail loud;
          - explicit '<comp>/<op>' paths pass through verbatim, once <op> is known to be
            one of the component's Out ops (_check_explicit_component_output).
        ``source`` is a path below the project, and so are the keys of both maps: a plain
        op of a component's name on another level is never rewritten (G3/G4).
        """
        # A conversion operator's source above it, "a/../shape": looked up where it is, and
        # named the way the operator sees it.
        at = posixpath.normpath(source) if ".." in source.split("/") else source
        entry = self.palette_io_map.get(at)
        if entry is not None:
            outputs = entry.get("outputs")
            if outputs is None:  # manifest unavailable / wrapper unresolved
                raise ValueError(entry.get("unavailable_message")
                                 or f"component '{source}' is wired but its interface is "
                                    f"unavailable at build time.")
            out_op, problem = _WIRES.out_of_loaded(
                source, entry.get("tox") or "", [d["name"] for d in outputs],
                entry.get("index_authority", True), None, consumer, self._to_write(source))
            if problem:
                raise ValueError(problem)
            self.log(f"    Resolved component source: {source} -> {source}/{out_op}")
            return f"{source}/{out_op}"

        # BUG-C: components the design defines itself. Their Out ops are known from the
        # design (primed before any op is written), but connector order is TD's
        # alphanumeric sort of the Out op names, so a bare source binds only a
        # single-output component — the same rule as the external_tox fix.
        design = self.design_comp_by_rel.get(at)
        if design is not None:
            return f"{source}/{self._design_single_output(design, source, consumer)}"

        self._check_explicit_component_output(at, consumer)
        return source

    @staticmethod
    def _to_write(source: str) -> str:
        """A settled source as advice for the design: with the name of its container only,
        which a wire listed in that container may give too (_settle_wire)."""
        return "/".join(source.split("/")[-2:])

    def _check_explicit_component_output(self, source: str, consumer: str = None):
        """What follows a palette or external component's name must be one of its Out ops:
        TouchDesigner drops any other wire at load, so the build would succeed and the
        connection be missing. Only a component with a known interface is judged. Where its
        name ends is the rule td_validate shares (core/wires.py ``loaded_end``). A path
        deeper into an external .tox was judged by the shared rules already: what is left of
        those sets a conversion operator's source parameter."""
        comp, inner = _WIRES.loaded_end(source, self.palette_io_map)
        entry = self.palette_io_map.get(comp)
        if not inner or entry.get("outputs") is None or (
                "/" in inner and entry.get("origin") == "external_tox"):
            return
        problem = _WIRES.out_of_loaded(
            comp, entry.get("tox") or "", [d["name"] for d in entry["outputs"]],
            entry.get("index_authority", True), inner, consumer, self._to_write(comp))[1]
        if problem:
            raise ValueError(problem)

    def _check_explicit_component_input(self, target: str, source: str):
        """... and what follows it in a wire's target one of its In ops, by the rule its
        wires are bound with (core/wires.py ``into_loaded``)."""
        comp, inner = _WIRES.loaded_end(target, self.palette_io_map)
        entry = self.palette_io_map.get(comp)
        if not inner or entry.get("inputs") is None:
            return
        wire = {"in_op": inner, "source": source, "family": self._source_family(source)}
        for _kind, sentence, _wire, _in_op in _WIRES.into_loaded(
                comp, entry.get("tox") or "", [d["name"] for d in entry["inputs"]],
                entry.get("index_authority", True), [wire], self._to_write(comp),
                {d["name"]: d["family"] for d in entry["inputs"]})[1]:
            raise ValueError(sentence)

    def _design_single_output(self, entry: dict, source: str, consumer: str = None) -> str:
        """The one Out op a bare reference to a design-defined component binds to, or a
        loud ValueError naming the candidates."""
        names = entry["out_names"]
        if len(names) == 1:
            self.log(f"    Resolved container source: {source} -> {source}/{names[0]}")
            return names[0]
        # the shared wire rules say these two first (core/wires.py)
        if not names:
            raise ValueError(_WIRES.no_out_ops(consumer, source))
        raise ValueError(_WIRES.which_out_op(consumer, source, names))

    def _custom_pars(self, op: dict, name: str, td_type: str, params: dict, full_path: str):
        """Check an operator's custom parameters (customPars / custom_pars / customPages)
        with the rules td_validate shares (engine/core/custom_pars.py) and split their
        values out of `params` (a local copy). Returns (custom, params, value_lines):
        custom = (pars, pages) for _write_custom_parameters, or None. A malformed
        definition or value fails the build with td_validate's message; custom
        parameters on an operator that is not a COMP are a warning (no effect), and the
        values given for them are left out."""
        taken = _CUSTOM_PARS.take(op, params, name, td_type)
        if taken.problems:
            raise ValueError(" ".join(taken.problems))
        for w in taken.warnings:
            self._warn(w)
        for given, written in taken.renamed:
            self._say_name(name, given, written)
        if not taken.pars:
            return None, taken.rest, []
        pars, pages, entries, rest = taken.pars, taken.pages, taken.entries, taken.rest
        lines = [_parm_line(code, mode, value, expr) for code, mode, value, expr in entries]
        # Ticket 128: a custom parameter declared with style file or folder names a file
        # with the value the design gives it, else with the default the design declares;
        # an expression names none known before it runs (_note_expression).
        owner = self._in_design(full_path)
        for p in pars:
            style = {"file": "File", "folder": "Folder"}.get(p["style"])
            if style is None:
                continue
            given = [(value, expr) for code, _mode, value, expr in entries if code == p["name"]]
            value, expr = given[0] if given else (p["defaults"][0][1], None)
            if expr is None:
                self._note_named_file(owner, td_type, p["name"], value, style)
            else:
                self._note_expression(owner, td_type, p["name"], style)
        return (pars, pages), rest, lines

    def _write_custom_parameters(self, comp_path: str, pars: list, pages: list):
        """Write a COMP's .cparm (custom parameter definitions) in TouchDesigner's own
        layout -- see engine/core/custom_pars.py for the format and its evidence."""
        self._write_file(f"{comp_path}.cparm", _CUSTOM_PARS.cparm_text(pars, pages))
        self.log(f"    Created custom parameters: {len(pars)} on {len(pages)} page(s)")

    # The alias tables of the operator-token rule (engine core/op_types.py).
    INTERNAL_NAME_MAP = _OP_TYPES.INTERNAL_NAME_MAP
    AMBIGUOUS_OPERATORS = _OP_TYPES.AMBIGUOUS_OPERATORS

    def map_op_type(self, op_type: str, family: str = None) -> str:
        """Public, stable API: resolve a design ``(type, family)`` to the ``FAMILY:type``
        token the builder writes as the first line of an operator's ``.n`` file.

        This is the builder's authoritative op-token mapping — first the shipped
        ``KB/operators.json`` ``build_token`` grounding index (live-real tokens), then a
        legacy display-derived heuristic fallback for ungrounded ops. Pass the explicit
        ``family`` (``CHOP``/``TOP``/``SOP``/``DAT``/``COMP``/``MAT``/``POP``); a colon-form
        ``op_type`` (``"CHOP:noise"``) is returned normalized. Tools and the build gate must
        use THIS method — the private ``_map_op_type`` also does container-name family
        inference, which is a builder-internal heuristic, not part of the public contract.
        """
        return self._map_op_type(op_type, "", family)

    def _map_op_type(self, op_type: str, container_path: str, explicit_family: str = None) -> str:
        """Resolve a TD Designer type to the TouchDesigner ``FAMILY:type`` token written
        to the op's ``.n`` file: engine ``core/op_types.resolve``, the rule td_validate's
        layout reads too (the grounded KB token first, then the alias table and the
        family rules)."""
        return _OP_TYPES.resolve(op_type, container_path, explicit_family,
                                 log=self.log, on_default=_warn_default_top)

    def _grounded_build_token(self, op_type: str, explicit_family: str = None):
        """The live-real build token for (family, op_type), or None when not grounded."""
        return _OP_TYPES.grounded_token(op_type, explicit_family)

    def _map_op_type_raw(self, op_type: str, container_path: str, explicit_family: str = None) -> str:
        """The rules below the grounded token (alias table, family rules)."""
        return _OP_TYPES.resolve_raw(op_type, container_path, explicit_family,
                                     log=self.log, on_default=_warn_default_top)

    def _format_param_value(self, value: Any) -> str:
        """Format parameter value for .parm file."""
        if isinstance(value, bool):
            return "on" if value else "off"
        elif isinstance(value, (list, tuple)):
            return " ".join(str(v) for v in value)
        elif isinstance(value, str):
            # Handle boolean-like strings
            if value.lower() in ["on", "off", "true", "false"]:
                return value.lower()
            # Map menu labels to internal values
            normalized = value.lower().strip()
            if normalized in MENU_VALUE_MAP:
                return MENU_VALUE_MAP[normalized]
            # Return lowercase for menu values (most TD menus use lowercase)
            return normalized
        else:
            return str(value)

    def _write_bytes(self, rel_path: str, data: bytes):
        """Write one file of the working folder and add it to the TOC. A component's folder
        is made with the component, so nearly every file finds its folder; one that does
        not makes it. (Asking for the folder before every file was half of all the disk
        calls of a build: ticket 178.)"""
        file_path = self.project_dir / rel_path
        try:
            file_path.write_bytes(data)
        except FileNotFoundError:
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_bytes(data)
        self.toc_entries.append(rel_path)

    def _write_file(self, rel_path: str, content: str):
        """Write a file and add to TOC."""
        self._write_bytes(rel_path, content.encode('utf-8'))
        if rel_path.endswith(".n"):
            self._note_tile(rel_path, content)

    def _note_tile(self, rel_path: str, content: str):
        """Remember the tile a node file puts its node on (ticket 17). The root's own
        nodes (project1, perform, a .tox's root COMP) are not inside any network."""
        parts = rel_path[:-2].split("/")
        if len(parts) < 2:
            return
        tile = _LAYOUT.tile_from_node_file(content)
        if tile is not None:
            self._placed.setdefault("/".join(parts[1:-1]), {})[parts[-1]] = tile

    def _advise_overlaps(self):
        """Ticket 17: name the nodes this build put on top of each other, docked DATs
        included. A warning in the build answer only; it never stops the build."""
        for w in _LAYOUT.overlap_advisories(self._placed):
            self._warn(w)

    def _write_binary_table(self, rel_path: str, rows):
        """Write a binary .table file for Table DAT in TD's native format. ``rows`` is what
        the design gives, a list or text (core/design_parts.table_rows).

        Read back from 70 tables TouchDesigner saved: "1\\n*", then numbers of four bytes
        with the high byte first: 1, rows, columns, 0, and for each cell 2 (text), the
        length and the bytes. (Ticket 97: the numbers were written low byte first and the
        length as one byte, with three zero bytes after each text. That is the same file
        while every number is below 256; a longer cell was a Python error, and more rows
        or columns a table of another size.) The three zero bytes at the end are the
        builder's own and stay: TouchDesigner reads such a file.
        """
        import struct

        rows = _PARTS.table_rows(rows) or [[""]]
        columns = max(len(row) for row in rows)
        data = bytearray(b"1\n*" + struct.pack(">4I", 1, len(rows), columns, 0))
        for row in rows:
            for cell in row + [""] * (columns - len(row)):
                cell = cell.encode("utf-8")
                data += struct.pack(">2I", 2, len(cell)) + cell
        self._write_bytes(rel_path, bytes(data) + b"\x00\x00\x00")

    def _write_binary_text(self, rel_path: str, content: str):
        """Write a binary .text file for Text DAT in TD's native format.

        Format discovered from working TD files:
        - Header: "2\\n*" (bytes: 0x32 0x0A 0x2A)
        - Metadata: 5 x 4-byte big-endian integers [1, 1, 1, 1, 2]
        - Content length: 4-byte big-endian integer
        - Content: UTF-8 encoded text

        This is essential for GLSL shaders to load correctly in glslTOP.
        """
        import struct

        content_bytes = content.encode('utf-8')

        # Build binary data
        header = b"2\n*"
        metadata = struct.pack('>5I', 1, 1, 1, 1, 2)
        length_bytes = struct.pack('>I', len(content_bytes))

        self._write_bytes(rel_path, header + metadata + length_bytes + content_bytes)
        self.log(f"    Wrote binary .text file: {rel_path} ({len(content_bytes)} bytes)")

    def _write_toc(self, project_name: str) -> Path:
        """Compose the TOC file with correct ordering (_put_in_place writes it)."""
        self.log("\n[4/5] Writing TOC...")

        def toc_sort_key(filepath):
            ext_priority = {'.n': 0, '.cparm': 1, '.parm': 2, '.panel': 3, '.network': 4}
            parts = filepath.rsplit('.', 1)
            if len(parts) == 2:
                ext = '.' + parts[1]
                base = parts[0]
            else:
                ext = ''
                base = filepath
            priority = ext_priority.get(ext, 5)
            depth = filepath.count('/') + filepath.count('\\')
            return (depth, base, priority, filepath)

        sorted_entries = sorted(self.toc_entries, key=toc_sort_key)
        toc_content = '\n'.join(sorted_entries) + '\n'

        toc_path = self.output_dir / f"{project_name}.toe.toc"
        self._toc = toc_content.encode("utf-8")

        self.log(f"  Created TOC with {len(sorted_entries)} entries")
        return toc_path

    def _collapse(self, project_name: str) -> Optional[Path]:
        """Collapse to TOE file using toecollapse.exe."""
        self.log("\n[5/5] Collapsing to TOE...")

        toe_path = self.output_dir / f"{project_name}.toe"

        # Resolve the tool BEFORE touching the previous .toe: no TouchDesigner, no change.
        toecollapse = resolve_td_tool("toecollapse")
        if toecollapse is None:
            self.log(f"[ERROR] {td_tool_missing_error('toecollapse')}")
            return None

        return self._pack(toe_path, lambda: self._run_toecollapse(
            toecollapse, project_name, toe_path))

    def _pack(self, path: Path, collapse) -> Optional[Path]:
        """Make the built file with `collapse`, then put the files it links in place: all of
        it or none (ticket 208). The previous built file is set aside (kept under Backup/ if
        it was opened and saved since the builder wrote it) and put back if the build ends
        here in any other way than with a finished file: no file from the collapse, an error
        out of it, a linked file that cannot be written."""
        guard = self._guard(path.name)
        done = None
        try:
            token = guard.set_aside(path.name)
            try:
                made = collapse()
                if made:
                    guard.commit(self._linked_files)
                    done = made
            finally:
                if done:
                    guard.settle(token, path.name)
                else:
                    guard.restore(token, path.name)
        except Exception as e:
            e.files_not_written = self.files_not_written()      # for the answer (design_build)
            raise
        return done

    def _run_toecollapse(self, toecollapse, project_name: str, toe_path: Path) -> Optional[Path]:
        """Pack and check the .toe: None when toecollapse failed; a file that lacks an entry
        of its .toc is removed and raises packing.PackedFileIncomplete."""
        return packing.pack(toecollapse, self.output_dir / f"{project_name}.toe.toc",
                            self.log, self._warn)


def build_toe_from_design(
    design: dict,
    output_dir: Path,
    project_name: str = None
) -> Optional[Path]:
    """
    Convenience function to build TOE from TD Designer output.

    Args:
        design: TD Designer's network_design output (dict or YAML)
        output_dir: Directory to write output
        project_name: Optional project name override

    Returns:
        Path to generated .toe file, or None if failed
    """
    builder = ToeBuilderBridge(output_dir)
    return builder.build_from_design(design, project_name)


def build_toe_from_yaml(
    yaml_path: Path,
    output_dir: Path = None
) -> Optional[Path]:
    """
    Build TOE from TD Designer YAML output file.

    Args:
        yaml_path: Path to TD Designer YAML output
        output_dir: Output directory (default: same as yaml)

    Returns:
        Path to generated .toe file, or None if failed
    """
    with open(yaml_path, 'r') as f:
        design = yaml.safe_load(f)

    if output_dir is None:
        output_dir = yaml_path.parent

    return build_toe_from_design(design, output_dir)


# CLI for testing
if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python toe_builder_bridge.py <yaml_file> [output_dir]")
        sys.exit(1)

    yaml_path = Path(sys.argv[1])
    output_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else yaml_path.parent

    result = build_toe_from_yaml(yaml_path, output_dir)

    if result:
        print(f"\nSuccess! Created: {result}")
    else:
        print("\nBuild failed!")
        sys.exit(1)
