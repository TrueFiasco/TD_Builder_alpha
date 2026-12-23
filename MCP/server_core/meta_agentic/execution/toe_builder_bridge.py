"""
TOE Builder Bridge

Converts TD Designer's JSON output to actual TOE files.
Uses the file-driven pattern from build_teardrop.py.
Uses ground truth for parameter validation.
"""

import difflib
import importlib
import importlib.util
import math
import subprocess
import re
import json
from pathlib import Path
from typing import Dict, List, Any, Optional
import yaml
import logging

from .param_name_resolver import resolve_param_name, resolve_menu_value
from .output_guard import OutputGuard
from . import working_folder

logger = logging.getLogger(__name__)

# Paths -- resolved via the canonical repo-root paths module (honors the
# TD_BUILDER_ROOT relocation knob). paths is importable here because
# param_name_resolver (imported above) self-bootstraps it onto sys.path.
from paths import (resolve_td_tool, td_tool_missing_error, KB_OPERATORS,
                   KB_PALETTE_COMPONENTS, KB_DOCKED_DATS, REPO_ROOT)
EXPERTISE_DIR = REPO_ROOT / "Agents" / "expertise"

# DOCKED_DATS: the helper DATs each op auto-creates + docks during a live create().
# Live TD does this automatically; the offline builder didn't (F6 was a partial,
# info-only stop-gap). The full per-op spec (all 73 docked ops, captured from a live
# census) now lives in the KB at KB/docked_dats.json and is loaded by
# _load_docked_dats(); this dict is only the fallback used if that file is missing.
# Content DATs embed their shader/script text by default (ticket 72); with
# "standalone": false they are file-backed (file + syncfile + loadonstart) and the
# text lives on disk beside the built file.
#   suffix/dat  : the docked op, named <host><suffix> to match TD
#   host_param  : host parameter that points at the child (host.pixeldat = child)
#   child_param : child parameter that points back at the host (info.op = host)
#   file_*/extension/stub : file-backing for content DATs; file_dir None = fileless
DOCKED_DATS = {
    "TOP:glsl": [
        {"suffix": "_pixel", "dat": "text", "host_param": "pixeldat",
         "file_dir": "shaders", "file_ext": "glsl", "extension": "frag", "flags": "viewer 1",
         "content": "pixel",
         "stub": "out vec4 fragColor;\nvoid main()\n{\n\tfragColor = vec4(0.0, 0.0, 0.0, 1.0);\n}\n"},
        {"suffix": "_info", "dat": "info", "child_param": "op",
         "file_dir": None, "flags": "viewer 1"},
        {"suffix": "_compute", "dat": "text", "host_param": "computedat",
         "file_dir": "shaders", "file_ext": "glsl", "extension": "comp",
         "flags": "viewer 1 showDocked off", "content": "compute",
         "stub": "layout (local_size_x = 8, local_size_y = 8) in;\nvoid main()\n{\n}\n"},
    ],
}

# KB path for the docked-DAT specs (companion to operators.json, PR-reviewable).
DOCKED_DATS_PATH = KB_DOCKED_DATS
_DOCKED_DATS_CACHE = None


def _load_docked_dats() -> dict:
    """Load the per-op docked-DAT specs from KB/docked_dats.json (cached), mirroring
    param_name_resolver._load_kb(). Keyed by 'FAMILY:type' (e.g. 'TOP:glsl'). Falls
    back to the built-in DOCKED_DATS (TOP:glsl only) if the KB file is missing."""
    global _DOCKED_DATS_CACHE
    if _DOCKED_DATS_CACHE is None:
        try:
            with open(DOCKED_DATS_PATH, "r", encoding="utf-8") as f:
                _DOCKED_DATS_CACHE = json.load(f)
        except Exception as e:
            logger.warning("docked_dats.json not loaded (%s); using built-in fallback", e)
            _DOCKED_DATS_CACHE = DOCKED_DATS
    return _DOCKED_DATS_CACHE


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


def _import_engine_core(name: str, probe: str):
    """Import engine ``core.<name>`` (checked by its attribute ``probe``); fall back to
    loading it by absolute file path — a foreign 'core' package already on sys.path
    would shadow a path insert (sys.path-minimal contexts)."""
    try:
        mod = importlib.import_module(f"core.{name}")
        if hasattr(mod, probe):
            return mod
    except Exception:
        pass
    p = Path(__file__).resolve().parents[3] / "engine" / "core" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"td_builder_{name}", str(p))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _import_manifest_module():
    """engine core.component_manifest, imported when a design wires an external .tox."""
    return _import_engine_core("component_manifest", "manifest_from_tox")


# The rules the builder shares with td_validate, each one module of MCP/engine/core:
# GLSL uniforms, custom parameters, how wires are read, the item lists of a POP / Layer
# Mix TOP, every placement number (tile sizes, automatic layout, docked DATs) and how
# many inputs each operator type takes.
_GLSL_UNIFORMS = _import_engine_core("glsl_uniforms", "check_uniforms")
_CUSTOM_PARS = _import_engine_core("custom_pars", "check_custom_pars")
_WIRES = _import_engine_core("wires", "design_wire_problems")
_ITEM_LISTS = _import_engine_core("item_lists", "take")
_LAYOUT = _import_engine_core("node_layout", "auto_positions")
TILE_W, TILE_H = _LAYOUT.TILE_W, _LAYOUT.TILE_H
COMP_TILE_W, COMP_TILE_H = _LAYOUT.COMP_TILE_W, _LAYOUT.COMP_TILE_H
_INPUT_LIMITS = _import_engine_core("input_limits", "limits_for_token")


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


# Build-token grounding index (the SOURCE fix): KB/operators.json carries the live-real
# `.n` token per op as `build_token` (added by the re-grounding step from operator_ground_truth).
# We index (FAMILY, alnum-alias) -> build_token so _map_op_type can return the live-faithful
# token instead of the wiki-display-derived one. Empty when operators.json predates re-grounding
# (no build_token field) -> grounding is a no-op and the builder falls back to its old logic
# (fully backward-compatible).
_BUILD_TOKEN_INDEX = None


def _alnum(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _load_build_token_index() -> dict:
    global _BUILD_TOKEN_INDEX
    if _BUILD_TOKEN_INDEX is None:
        _BUILD_TOKEN_INDEX = {}
        try:
            with open(KB_OPERATORS, "r", encoding="utf-8") as f:
                data = json.load(f)
            for o in data.get("operators", []):
                bt = o.get("build_token")
                fam = o.get("family")
                name = o.get("name")
                if not bt or not fam or not name or ":" not in bt:
                    continue
                aliases = set()
                base = name[: -len(fam)].strip() if name.endswith(fam) else name
                aliases.add(_alnum(base))                       # display-derived token
                aliases.add(_alnum(bt.split(":", 1)[1]))        # the build token's own type
                tdc = o.get("python_class") or ""
                if tdc.endswith("_Class"):
                    cls_base = tdc[: -len("_Class")]
                    # strip the family only as a trailing suffix; a global replace would
                    # mangle any class name containing the family string mid-word
                    if cls_base.endswith(fam):
                        cls_base = cls_base[: -len(fam)]
                    aliases.add(_alnum(cls_base))               # td_create base
                for a in aliases:
                    if not a:
                        continue
                    key = (fam.upper(), a)
                    prev = _BUILD_TOKEN_INDEX.setdefault(key, bt)   # first-wins
                    if prev != bt:
                        logger.warning(
                            "build_token alias collision: %s -> %s kept, %s (from %r) ignored"
                            " — check python_class grounding in operators.json",
                            key, prev, bt, name)
        except Exception as e:
            logger.error("build_token index not loaded (%s); grounded build tokens DISABLED"
                         " — builder falls back to legacy OP_TYPE_MAP tokens", e)
            _BUILD_TOKEN_INDEX = {}
        if not _BUILD_TOKEN_INDEX:
            logger.error("build_token index is EMPTY (operators.json missing build_token"
                         " fields?); grounded build tokens DISABLED — builder falls back"
                         " to legacy OP_TYPE_MAP tokens")
    return _BUILD_TOKEN_INDEX


def load_conversion_op_expertise() -> dict:
    """Load conversion operator requirements from expertise file.

    This makes the builder self-improving - update the YAML to change behavior.
    """
    expertise_file = EXPERTISE_DIR / "td_network_building.yaml"
    conversion_ops = {}

    try:
        if expertise_file.exists():
            with open(expertise_file, 'r', encoding='utf-8') as f:
                expertise = yaml.safe_load(f)

            # Find the conversion operator params rule
            for rule in expertise.get("build_rules", []):
                if "conversion_operator_params" in rule:
                    for op_name, op_info in rule["conversion_operator_params"].items():
                        td_type = op_info.get("td_type", "")
                        required = op_info.get("required_param", "")
                        desc = op_info.get("description", "")
                        if td_type and required:
                            conversion_ops[td_type] = {
                                "required": required,
                                "description": desc
                            }
                    break
    except Exception as e:
        logger.warning(f"Could not load expertise: {e}, using defaults")

    # Fallback defaults if expertise not loaded
    if not conversion_ops:
        conversion_ops = {
            "CHOP:sopto": {"required": "sop", "description": "SOP operator path to convert"},
            "CHOP:topto": {"required": "top", "description": "TOP operator path to convert"},
            "CHOP:datto": {"required": "dat", "description": "DAT operator path to convert"},
            "TOP:chopto": {"required": "chop", "description": "CHOP operator path to convert"},
            "SOP:chopto": {"required": "chop", "description": "CHOP operator path to convert"},
            "DAT:chopto": {"required": "chop", "description": "CHOP operator path to convert"},
            "DAT:sopto": {"required": "sop", "description": "SOP operator path to convert"},
        }

    return conversion_ops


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

# Operator type mapping (TD Designer type -> TouchDesigner family:type)
OP_TYPE_MAP = {
    # CHOPs - Audio operators (TD internal names are LOWERCASE)
    # CRITICAL: TD requires lowercase internal names like CHOP:audiodevin, not CHOP:audioDeviceIn
    "audiodevicein": "CHOP:audiodevin",
    "audiodeviceinchop": "CHOP:audiodevin",  # OPSnippets/wiki format
    "audioDeviceIn": "CHOP:audiodevin",
    "AudioDeviceIn": "CHOP:audiodevin",
    "audio_device_in": "CHOP:audiodevin",
    "Audio_Device_In": "CHOP:audiodevin",  # Wiki doc format
    "audiodevice": "CHOP:audiodevin",  # Common abbreviation
    "audiodevin": "CHOP:audiodevin",  # Direct TD internal name
    "audiospectrum": "CHOP:audiospect",
    "audiospect": "CHOP:audiospect",  # Direct TD internal name
    "audiofilter": "CHOP:audiofilter",
    "audiofilein": "CHOP:audiofilein",
    "audiofileout": "CHOP:audiofileout",
    "audiodeviceout": "CHOP:audiodevout",
    "audiodevout": "CHOP:audiodevout",  # Direct TD internal name
    "audiobandeq": "CHOP:audiobandeq",
    "audiodynamics": "CHOP:audiodynamics",
    "audioparaeq": "CHOP:audioparaeq",
    "audiorender": "CHOP:audiorender",
    "audiooscillator": "CHOP:audioosc",
    "audioosc": "CHOP:audioosc",  # Direct TD internal name
    "analyze": "CHOP:analyze",
    "beat": "CHOP:beat",
    "null": "CHOP:null",  # Default to CHOP, will be overridden by context
    "math": "CHOP:math",
    "lag": "CHOP:lag",
    "filter": "CHOP:filter",
    "select": "CHOP:select",
    "merge": "CHOP:merge",
    "constant_chop": "CHOP:constant",
    "noise_chop": "CHOP:noise",
    "out_chop": "CHOP:out",

    # TOPs
    "noise": "TOP:noise",
    "ramp": "TOP:ramp",
    "constant": "TOP:constant",
    "level": "TOP:level",
    "composite": "TOP:comp",  # TD internal name is "comp", not "composite"
    "feedback": "TOP:feedback",
    "blur": "TOP:blur",
    "displace": "TOP:displace",
    "lookup": "TOP:lookup",
    "hsvadjust": "TOP:hsvadj",
    "hsvAdjust": "TOP:hsvadj",
    "hsvadj": "TOP:hsvadj",  # Direct TD internal name
    "bloom": "TOP:bloom",
    "out": "TOP:out",
    "null_top": "TOP:null",
    "switch": "TOP:switch",
    "threshold": "TOP:threshold",
    "reorder": "TOP:reorder",
    "render": "TOP:render",

    # SOPs
    "sphere": "SOP:sphere",
    "grid": "SOP:grid",
    "box": "SOP:box",
    "transform": "SOP:transform",
    "noise_sop": "SOP:noise",
    "particle": "SOP:particle",
    "force": "SOP:force",
    "add": "SOP:add",
    "limit": "SOP:limit",
    "tube": "SOP:tube",
    "point": "SOP:point",
    "convert": "SOP:convert",
    "circle": "SOP:circle",
    "line": "SOP:line",
    "copy": "SOP:copy",
    "null_sop": "SOP:null",
    "out_sop": "SOP:out",

    # COMPs
    "container": "COMP:container",
    # TD's Geometry COMP OPType is "geo" (NOT "geometry"); writing COMP:geometry makes TD
    # fall back to a base COMP on import (BUG 2). Both aliases resolve to the real token.
    "geo": "COMP:geo",
    "geometry": "COMP:geo",
    "camera": "COMP:camera",
    "light": "COMP:light",
    "base": "COMP:base",

    # CHOPs (additional)
    "lfo": "CHOP:lfo",
    "midiinCHOP": "CHOP:midiin",
    "midiin": "CHOP:midiin",
    "midiIn": "CHOP:midiin",  # Common variant
    "midiinmap": "CHOP:midiinmap",
    "midiout": "CHOP:midiout",

    # Family-specific aliases for ambiguous operators (40+ operators exist in multiple families)
    # These allow explicit type selection: noise_chop, constant_chop, etc.

    # CRITICAL: null (7 families), select (7 families)
    "null_top": "TOP:null",
    "null_chop": "CHOP:null",
    "null_sop": "SOP:null",
    "null_dat": "DAT:null",
    "null_comp": "COMP:null",
    "null_mat": "MAT:null",
    "select_chop": "CHOP:select",
    "select_top": "TOP:select",
    "select_sop": "SOP:select",
    "select_dat": "DAT:select",

    # HIGH: in, out, switch (6 families each)
    "in_chop": "CHOP:in",
    "in_top": "TOP:in",
    "in_sop": "SOP:in",
    "in_dat": "DAT:in",
    "out_chop": "CHOP:out",
    "out_top": "TOP:out",
    "out_sop": "SOP:out",
    "out_dat": "DAT:out",
    "switch_chop": "CHOP:switch",
    "switch_top": "TOP:switch",
    "switch_sop": "SOP:switch",
    "switch_dat": "DAT:switch",

    # MODERATE: blend, merge, noise, transform, script, limit, text, sort, glsl
    "blend_chop": "CHOP:blend",
    "blend_top": "TOP:blend",
    "blend_mat": "MAT:blend",
    "merge_chop": "CHOP:merge",
    "merge_sop": "SOP:merge",
    "noise_chop": "CHOP:noise",
    "noise_sop": "SOP:noise",
    "noise_top": "TOP:noise",
    "transform_sop": "SOP:transform",
    "transform_chop": "CHOP:transform",
    "script_chop": "CHOP:script",
    "script_sop": "SOP:script",
    "limit_chop": "CHOP:limit",
    "limit_sop": "SOP:limit",
    "text_top": "TOP:text",
    "text_sop": "SOP:text",
    "sort_chop": "CHOP:sort",
    "sort_sop": "SOP:sort",
    "sort_dat": "DAT:sort",
    # GLSL operators - many naming variants (Bug #1 fix)
    "glsl_top": "TOP:glsl",
    "glslTOP": "TOP:glsl",  # CamelCase variant
    "glsltop": "TOP:glsl",  # lowercase variant
    "glslTop": "TOP:glsl",  # mixed case variant
    "glsl": "TOP:glsl",     # base name defaults to TOP
    "glslmulti": "TOP:glslmulti",
    "glslmultiTOP": "TOP:glslmulti",
    "glslmulti_top": "TOP:glslmulti",
    "glsl_mat": "MAT:glsl",
    "glslMAT": "MAT:glsl",  # CamelCase variant
    "glslmat": "MAT:glsl",  # lowercase variant
    "cplusplus_chop": "CHOP:cplusplus",
    "cplusplus_top": "TOP:cplusplus",
    "cplusplus_sop": "SOP:cplusplus",
    "cplusplus_dat": "DAT:cplusplus",

    # COMMON: analyze, constant, level, math, lookup, cache, feedback
    "analyze_chop": "CHOP:analyze",
    "analyze_top": "TOP:analyze",
    "constant_chop": "CHOP:constant",
    "constant_top": "TOP:constant",
    "constant_mat": "MAT:constant",
    "level_chop": "CHOP:level",
    "level_top": "TOP:level",
    "math_chop": "CHOP:math",
    "math_sop": "SOP:math",
    "lookup_chop": "CHOP:lookup",
    "lookup_top": "TOP:lookup",
    "cache_chop": "CHOP:cache",
    "cache_top": "TOP:cache",
    "cache_sop": "SOP:cache",
    "feedback_chop": "CHOP:feedback",
    "feedback_top": "TOP:feedback",
    "copy_sop": "SOP:copy",
    "copy_dat": "DAT:copy",
    "delete_chop": "CHOP:delete",
    "delete_sop": "SOP:delete",
    "trail_chop": "CHOP:trail",
    "trail_sop": "SOP:trail",
    "convert_chop": "CHOP:convert",
    "convert_sop": "SOP:convert",
    "circle_sop": "SOP:circle",
    "circle_top": "TOP:circle",
    "line_chop": "CHOP:line",
    "line_sop": "SOP:line",
    "line_mat": "MAT:line",
    "clip_chop": "CHOP:clip",
    "clip_sop": "SOP:clip",
    "clip_top": "TOP:clip",
    "attribute_chop": "CHOP:attribute",
    "attribute_sop": "SOP:attribute",
    "reorder_chop": "CHOP:reorder",
    "reorder_top": "TOP:reorder",
    "force_sop": "SOP:force",

    # 2 FAMILIES but commonly confused
    # Composite TOP - TD internal name is "comp" (BUG-011 fix)
    "composite_top": "TOP:comp",
    "compositeTOP": "TOP:comp",
    "compTOP": "TOP:comp",
    "comp_top": "TOP:comp",
    "cross_chop": "CHOP:cross",
    "cross_sop": "SOP:cross",
    "function_chop": "CHOP:function",
    "grid_sop": "SOP:grid",
    "grid_top": "TOP:grid",
    "pattern_chop": "CHOP:pattern",
    "pattern_top": "TOP:pattern",
    "render_top": "TOP:render",
    "render_pass": "TOP:renderPass",
    "slope_chop": "CHOP:slope",
    "slope_sop": "SOP:slope",
    "sphere_sop": "SOP:sphere",

    # TOPs (additional)
    "resolution": "TOP:resolution",

    # DATs
    "text": "DAT:text",
    "table": "DAT:table",
    "script": "DAT:script",
    # DAT aliases for invented/alternate names
    "tabledatcreate": "DAT:table",
    "tabledat": "DAT:table",
    "createtable": "DAT:table",
    "textdat": "DAT:text",
    "scriptdat": "DAT:script",

    # Conversion operators (family-to-family)
    # DAT to CHOP
    "datto": "CHOP:datto",
    "dattochop": "CHOP:datto",
    # SOP to CHOP
    "sopto": "CHOP:sopto",
    "soptochop": "CHOP:sopto",
    # TOP to CHOP
    "topto": "CHOP:topto",
    "toptochop": "CHOP:topto",
    # CHOP to TOP
    "chopto": "TOP:chopto",
    "choptotop": "TOP:chopto",
    # CHOP to SOP
    "choptosop": "SOP:chopto",
    # CHOP to DAT
    "choptodat": "DAT:chopto",
    # SOP to DAT
    "soptodat": "DAT:sopto",

    # Particles (GPU)
    "particlesgpu": "COMP:particlesGpu",
    "forcegpu": "TOP:forceGpu",
    "pointrender": "TOP:pointRender",
}

# NOTE: CONVERSION_OP_REQUIRED_PARAMS is loaded from expertise at module init (see top of file)


def _td_quote_token(token: str) -> str:
    """Quote a .parm value/expression token the way TouchDesigner does.

    TD's .parm parser is whitespace-delimited, so any value or expression that
    contains a space must be wrapped in double quotes. Two failures result from an
    unquoted space, verified live against TD 2025.32820:
      1. self-truncation -- ``[3, 2, 7][me.chanIndex]`` becomes ``[3,`` ("'[' was
         never closed"); ``tx ty tz`` becomes ``tx``;
      2. parser DESYNC -- the leftover tokens (``2, 7]...`` / ``ty tz``) knock the
         line parser out of sync, so the *following* params in the same .parm are
         dropped and silently revert to their defaults. This is what actually
         inverted ``specifypos``/``closed`` in the knot session -- they sit right
         after an unquoted ``chanscope 0 tx ty tz`` line.
    Tokens that are already quoted are returned untouched so we never double-quote
    a pre-quoted value. Verified against TD's own output:
    ``numcycles 49 3 "[3, 2, 7][me.chanIndex]"`` and ``chanscope 0 "tx ty tz"``.
    """
    s = str(token)
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return s  # already quoted
    if s == '' or any(ch.isspace() for ch in s):
        return '"' + s.replace('"', '\\"') + '"'
    return s


def _td_emit_token(value: Any) -> str:
    """Normalize a constant .parm value token to TouchDesigner's on-disk form.

    Python booleans become TD's canonical toggle literals (``True`` -> ``on``,
    ``False`` -> ``off``) to match what TD itself writes. (TD's loader also
    accepts ``True``/``False``/``1``/``0`` for toggles, so this is output hygiene,
    not a correctness fix -- the real corruption is unquoted whitespace, see
    :func:`_td_quote_token`.) All other values are whitespace-quoted.
    """
    if isinstance(value, bool):
        return 'on' if value else 'off'
    return _td_quote_token(str(value))


def _parm_line(code: str, mode, value, expr=None) -> str:
    """Serialize ONE .parm body line -- the only way the bridge emits one (W2b).

    ``'{code} {mode} {token}'`` for constants, ``'{code} {mode} {token} {expr}'``
    for expression modes (the caller supplies the mode; this function never picks
    one). The constant token goes through :func:`_td_emit_token` (bool -> on/off,
    whitespace/empty -> double-quoted, pre-quoted untouched) and the expression
    through :func:`_td_quote_token`, so no value can truncate itself or desync the
    whitespace-delimited .parm parser (see _td_quote_token for the failure mode).
    Every .parm emission site must route through here -- including the paths that
    deliberately bypass _param_lines' validation/auto-promotion (GLSL uniforms,
    externaltox, docked-DAT links): "raw" means no KB name resolution and no
    expression auto-detection, never unquoted serialization.
    """
    token = _td_emit_token(value)
    if expr is not None:
        return f"{code} {mode} {token} {_td_quote_token(str(expr))}"
    return f"{code} {mode} {token}"


def _py_str_literal(s: str) -> str:
    """A single-quoted Python string literal for `s`, safe to embed in a TD parameter
    EXPRESSION that _parm_line then double-quotes for the .parm line (G6).

    The externaltox expression for user/derivative sources is
    `app.userPaletteFolder + '<seg>'`; a raw f-string breaks on an apostrophe in the
    path ("/my's/comp.tox" -> unbalanced quotes -> TD load error). _td_quote_token
    wraps the whole expression in double quotes and escapes only `"`, so the inner
    literal must stay single-quoted and escape backslash + single quote for the Python
    layer. For an apostrophe-free path this is byte-identical to the old `'/{seg}'`
    form, so pinned tests are unaffected."""
    return "'" + str(s).replace("\\", "\\\\").replace("'", "\\'") + "'"


# Auto-promotion of plain-string params to mode-49 expressions. The old check was a
# loose substring list ('ext.', 'me.', 'op(', ...) that corrupted constant file paths:
# 'C:/components/text.tox' contains 'ext.', 'Tools/theme.tox' contains 'me.' -- both
# were silently emitted as Python expressions and the external tox never loaded. The
# lookbehind excludes identifier, filename and path characters (the ``\\`` covers
# ``C:\`` paths -- load-bearing, do not simplify away), so a TD global only counts
# when it starts a token: 'me.time.frame' promotes, 'theme.tox' does not.
_EXPR_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_./\\:])"
    r"(?:(?:op|parent|chop)\s*\(|(?:me|parent|mod|ext|iop|ipar|tdu|absTime)\.)"
)

# File-path params are never auto-promoted, even for values that START with a TD
# global token ('ext.assets/x.tox', 'me.tox'). Explicit {"expr": ...} remains the
# escape hatch for expression-driven paths (e.g. app.samplesFolder-relative loads).
_NEVER_EXPR_PARAMS = {"externaltox"}


def _is_expression(value: str, *param_names: str) -> bool:
    """True when a plain string param value should auto-promote to a mode-49 expression."""
    if any(n.lower() in _NEVER_EXPR_PARAMS for n in param_names):
        return False
    return bool(_EXPR_TOKEN_RE.search(value))


# Where shader/script text goes. Owner ruling, ticket 72 (2026-12-23, "Embed by
# default"), replacing ticket 17's rule that a .toe links its files: EVERY build is
# STANDALONE by default (.toe and .tox alike) -- the text lives inside the DAT (its
# .text/.table in the archive) and nothing is linked on disk, so the built file is the
# whole project. Design-level "standalone": false links each file RELATIVELY with
# syncfile + loadonstart instead; TD resolves a relative `file` against the folder of
# the OPEN project. Never an absolute path from either (ticket 17, still in force).
_DAT_FILE_LINK_PARAMS = ("file", "syncfile", "loadonstart")

# Which design fields carry the text of an op's docked DAT, by the DAT's role.
_ROLE_FIELDS = {
    "pixel":     ["shader", "pixel", "pixelshader", "pixel_shader", "fragment", "frag",
                  "content", "text"],
    "compute":   ["compute", "computeshader", "compute_shader"],
    "vertex":    ["vertex", "vertexshader", "vertex_shader", "vert"],
    "callbacks": ["callbacks", "script", "callback"],
    "rules":     ["rules"],
}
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
    "shader_dat", "python_class", "build_token", "td", "extra_files",
    "id", "role", "purpose", "reason", "comment", "comments", "note", "notes",
    "description", "label", "why")) | frozenset(f for fs in _ROLE_FIELDS.values() for f in fs)
# The files are written as UTF-8 without a byte order mark. A DAT that has the Default
# Read Encoding menu is told so: left to a guess, or on the cp1252 many projects carry, a
# non-ASCII character is garbled on load and, with sync on, written back garbled.
_DATS_WITH_READ_ENCODING = frozenset((
    "DAT:text", "DAT:table", "DAT:filein", "DAT:execute", "DAT:chopexec", "DAT:datexec",
    "DAT:opexec", "DAT:panelexec", "DAT:parexec", "DAT:pargroupexec"))
_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def _truthy(value) -> bool:
    """A design toggle as a bool: True/1/'on'/'true'/'1' -> True."""
    if isinstance(value, str):
        return value.strip().lower() in ("on", "true", "1", "yes")
    return bool(value)


def _checked_relative_file(op_name: str, path, output_dir: Path) -> str:
    """The design's DAT `file` path, backslashes normalised to '/', or a ValueError that
    names the operator and the path. Refused: absolute (incl. //server and \\\\server
    UNC), a drive letter, any '..' segment, anything that lands outside the output
    folder. Refused, never clamped: a silently rewritten path links the wrong file."""
    raw = str(path)
    rel = raw.replace("\\", "/")
    why = None
    if rel.startswith("/"):
        why = "it is absolute"
    elif _DRIVE_RE.match(rel):
        why = "it names a drive"
    elif ".." in rel.split("/"):
        why = "it contains '..'"
    else:
        root = Path(output_dir).resolve()
        target = (root / rel).resolve()
        if target == root or root not in target.parents:
            why = "it lands outside the output folder"
    if why:
        raise ValueError(
            f"operator '{op_name}': file path '{raw}' refused ({why}). Give a path "
            f"relative to the output folder with forward slashes, e.g. 'shaders/{op_name}.glsl'.")
    return rel


def _table_text(rows) -> str:
    """Table rows (list of lists) as the tab-separated text a Table DAT file holds."""
    return "".join("\t".join(str(c) for c in row) + "\n" for row in rows)


class ToeBuilderBridge:
    """Bridge between TD Designer JSON and TOE file generation."""

    def __init__(self, output_dir: Path, verbose: bool = True):
        self.output_dir = Path(output_dir)
        self.verbose = verbose
        self.toc_entries = []
        self.project_dir = None
        self.connections = {}  # target_op -> [source_ops]
        # target_op -> one {"input", "label"} per entry of self.connections[target_op]:
        # the input number the wire asked for (None = next free input).
        self.wire_info = {}
        self._design_exprs = {}  # id(operator) -> {param: expression}, see _sort_expressions
        self.palette_io_map = {}  # Maps palette_name -> {"inputs": [...], "outputs": [...], "path": ...}
        self.container_io_map = {}  # BUG-C FIX: Maps container_name -> {"outputs": [...]} for regular containers
        self.external_components = []  # Round-4 #1: external-tox refs, for the build-log summary
        self.build_warnings = []  # A5: loud non-fatal drops, surfaced in the tool envelope
        # Ticket 17: every tile this build wrote, {scope: {name: (x, y, w, h, docked_to)}},
        # read back from the .n text in _write_file; overlaps become an advisory warning.
        self._placed = {}
        # Where each node with no position goes ({scope: {name: [x, y]}}) and the path the
        # top level is written in; set by _plan_layout.
        self._auto, self._auto_root = {}, None
        # "comp1: operand 'multiply' written as 'mult'" -- parameters stored under another
        # name or value than the design gave; a dict as an ordered set. See adjusted().
        self._adjusted = {}
        # Components the design defines itself (containers with children). Primed by
        # _prepass_design_comps; see _write_design_comp_network for the wiring policy.
        self.design_comp_io = {}       # id(container dict) -> interface entry
        self.design_comp_by_rel = {}   # '<name>' / '<parent>/<name>' -> entry (source resolution)
        self._design_comp_at = {}      # written container path -> entry
        # Every declared wire, as the (target key, source) pair the connection map holds,
        # and the ones actually written. A declared wire that never lands fails the build
        # (_raise_on_unwritten_wires), so a SUCCESS receipt counts only wires in the file.
        self._declared_wires = set()
        self._written_wires = set()
        self.wires_written = 0         # wire rows written (.n inputs lines + compinputs rows)
        self._wires_normalized = False # set once _prepass_design_comps rebuilt self.connections
        # Standalone = embed DAT text, link nothing; else link files relatively. Each build
        # entry point sets it from the design: default True for .toe and .tox (ticket 72).
        self.standalone = True
        self._reset_file_tracking()
        # The built file's name ("<project>.toe"/".tox"): keys this build's entries in the
        # output folder's record of what the builder wrote (output_guard.OutputGuard).
        self._artifact = None

    def log(self, msg: str):
        if self.verbose:
            print(msg)
        logger.info(msg)

    def _guard(self, artifact: str = None) -> OutputGuard:
        """The output folder as this build sees it: replacing a file the builder did not
        last write keeps a Backup/ copy first and says so in build_warnings."""
        return OutputGuard(self.output_dir, artifact or self._artifact or "(unnamed)",
                           self._warn, self.log)

    def _fresh_working_folder(self, artifact: str) -> Path:
        """The empty working folder `<artifact>.dir` this build writes into ("clock.toe" ->
        clock.toe.dir). The previous build's folder and `<artifact>.toc` are removed first;
        one that stays refused (a sync tool holding it) stops the build with a message that
        names it (working_folder.WorkingFolderLocked), before anything else is written."""
        folder = self.output_dir / f"{artifact}.dir"
        working_folder.clear(folder, artifact)
        working_folder.clear(self.output_dir / f"{artifact}.toc", artifact)
        folder.mkdir(parents=True)
        return folder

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
        (_sort_expressions) merged in."""
        out = {}
        listed = self._design_exprs.get(id(op))
        for key in ("params", "parameters", "expressions", "listed"):
            got = listed if key == "listed" else op.get(key)
            if not got or (key == "expressions" and isinstance(got, (list, tuple))):
                continue      # a list was read by _sort_expressions
            if not isinstance(got, dict):
                raise ValueError(
                    f"'{op.get('name')}': \"{key}\" must be an object of parameter names, e.g. "
                    + ('{"tx": "absTime.seconds"}' if key == "expressions" else '{"period": 2}')
                    + f"; got {type(got).__name__}.")
            if key not in ("expressions", "listed"):
                out.update(got)
                continue
            for pname, expr in got.items():
                old = out.get(pname, 0)
                # an existing constant value is kept beside the expression
                out[pname] = (dict(old, expr=expr) if isinstance(old, dict)
                              else {"expr": expr, "value": old})
        return out

    @staticmethod
    def _value_and_expr(owner, pname, v) -> tuple:
        """One parameter value of a design -> (value, expression or None, may be promoted).
        A value is written plainly, as {"expr": ...} / {"expression": ...}, or the way
        td_convert gives it ({"value": ..., "mode": "constant"|"expression"}). Any other
        object would land in the file as its own Python text, so it fails the build."""
        if not isinstance(v, dict):
            return v, None, True
        mode, value = str(v.get("mode") or "").lower(), v.get("value")
        expr = v.get("expr") or v.get("expression")
        if not expr and mode in ("expression", "expr") and isinstance(value, str):
            expr, value = value, 0
        if expr:
            return (0 if value is None else value), expr, False
        if value is None or isinstance(value, dict):
            raise ValueError(
                f"'{owner}': parameter '{pname}' is {str(v)[:80]}. Write the value itself, "
                f"or {{\"expr\": \"absTime.seconds\"}} for an expression; give each "
                f"component of a vector its own parameter or write a list.")
        return value, None, mode != "constant"

    def _warn_unread_keys(self, nodes, known=None):
        """Name every key of an operator or container the builder does not read."""
        if known is None:
            known = set(_NODE_KEYS)
            for specs in _load_docked_dats().values():
                known.update(s["content"] for s in specs if isinstance(s.get("content"), str))
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            unread = [k for k in node if isinstance(k, str) and k not in known
                      and not k.startswith("_")]
            if unread:
                shown = []
                for k in unread[:8]:
                    near = difflib.get_close_matches(k.replace("_", "").lower(),
                                                     [n.lower() for n in known], 1, 0.7)
                    near = next((n for n in sorted(known) if near and n.lower() == near[0]), None)
                    if "custom" in k.lower():
                        near = "customPars"
                    shown.append(f"'{k}'" + (f" (did you mean '{near}'?)" if near else ""))
                self._warn(f"'{node.get('name')}': the builder does not read "
                           f"{', '.join(shown)}, so it had no effect.")
            ops, _, nested = _WIRES.scope_parts(node)
            self._warn_unread_keys(list(ops) + list(nested), known)

    def _plan_layout(self, network: dict, root: str):
        """Where every node with no position goes (core/node_layout.py, ticket 19): the
        same places td_validate predicts. ``root`` is the path the top level is written in."""
        self._auto = _LAYOUT.auto_positions(network, _LAYOUT.load_docked_specs())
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
        pos = op.get("position")
        self._warn(f"'{op.get('name')}': position {str(pos)[:60]!r} is not [x, y], so the node "
                   f"was placed at {list(default)}. Write \"position\": [0, 0].")
        return list(default)

    def _warn_palette_param_drop(self, component_name: str, op_name: str, dropped: dict):
        """A5 — record (and log) that parameter values on a palette reference are
        NOT applied. Pre-Palette-v2 behavior silently discarded them while the
        registration chunk text told the assistant to set them: green build,
        wrong output. Loud, non-fatal; surfaced via the build-result envelope."""
        w = _component_registry().palette_param_drop_message(component_name, op_name, dropped)
        self.build_warnings.append(w)
        self.log(f"    WARNING: {w}")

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
        network = design.get("network_design", design)
        project_name = project_name or network.get("project", "untitled")
        # Ticket 72 (owner ruling 2026-12-23, "Embed by default"): a .toe embeds its DAT
        # text like a .tox, so the project is one file; "standalone": false links the
        # files relatively instead.
        self.standalone = _truthy(network.get("standalone", True))
        self._reset_file_tracking()
        self._artifact = f"{project_name}.toe"

        # Setup directories
        self.output_dir.mkdir(parents=True, exist_ok=True)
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

        # 5. Collapse to TOE
        toe_path = self._collapse(project_name)

        if toe_path:
            self.log("\n" + "=" * 60)
            self.log(f"[SUCCESS] Created: {toe_path}")
            self.log(f"         Size: {toe_path.stat().st_size} bytes")
            self.log("=" * 60)

        return toe_path

    def _write_component_summary(self, project_name: str):
        """Write a per-project build-log summary of the external-tox components a build
        references (Round-4 #1) — `<project>.components.md` in the output dir. Each entry is
        a reusable, file-backed component; this makes the project self-documenting and is the
        place a component manifest (inputs/outputs/params) is surfaced (extended in #1b)."""
        # Both builders (.toe here, .tox in ToxBuilder.build_tox) call this right after the
        # last operator is written and before collapsing, so it is the one place every
        # declared wire can be checked against what was written.
        self._raise_on_unwritten_wires()
        comps = getattr(self, "external_components", None)
        if not comps:
            return
        lines = [f"# {project_name} — external components ({len(comps)})", ""]
        for c in comps:
            lines.append(f"- **{c['name']}** (`{c['td_type']}`) -> `{c['tox']}`  _(at `{c['path']}`)_")
        summary_path = self.output_dir / f"{project_name}.components.md"
        summary_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.log(f"  Wrote component summary: {summary_path.name} ({len(comps)} components)")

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
        names no operator of the design is a warning."""
        self._design_exprs, at, lists = {}, {}, [("", network.get("expressions"))]
        by_parent = {}         # name -> its operators in the flat `"parent": "geo1"` form
        roots = ("project1", (self._artifact or "").rpartition(".")[0])

        def walk(nodes, scope):
            for n in nodes or []:
                if not isinstance(n, dict) or not n.get("name"):
                    continue
                parent = str(n.get("parent") or "").strip("/") if not scope else ""
                path = "/".join(p for p in (scope, parent, str(n["name"]).strip("/")) if p)
                at[path] = n
                if parent:
                    by_parent.setdefault(str(n["name"]), []).append(n)
                if isinstance(n.get("expressions"), (list, tuple)):
                    lists.append((path, n["expressions"]))
                ops, _, nested = _WIRES.scope_parts(n)
                walk(list(ops) + list(nested), path)

        walk(list(network.get("operators") or []) + list(network.get("containers") or []), "")

        def find(scope, path):
            segs = [p for p in str(path).split("/") if p]
            whole = "/".join(segs)
            if scope and f"{scope}/{whole}" in at:
                return at[f"{scope}/{whole}"]
            # the full path, with or without the project's own root in front; a list on a
            # container speaks of that container only
            for full in (whole, "/".join(segs[1:]) if segs and segs[0] in roots else ""):
                if full in at and (not scope or f"{full}/".startswith(f"{scope}/")):
                    return at[full]
            flat = by_parent.get(whole, []) if not scope else []
            return flat[0] if len(flat) == 1 else None

        for scope, entries in lists:
            if isinstance(entries, dict):      # design level {"viz/level1/opacity": "..."}
                entries = [{"parameter": k, "expression": v} for k, v in entries.items()]
            for e in entries or []:
                node = par = expr = None
                if isinstance(e, dict):
                    expr = e.get("expression") or e.get("expr")
                    par, path = e.get("param") or e.get("parameter"), e.get("operator") or e.get("op")
                    if isinstance(par, str) and not path:
                        path, par = par.rpartition("/")[::2]
                    node = find(scope, path) if path else at.get(scope)
                if node is None or not isinstance(par, str) or not par or not isinstance(expr, str):
                    self._warn(
                        f"expression {str(e)[:160]} had no effect: "
                        + ("no operator of the design has that path."
                           if isinstance(e, dict) and par and isinstance(expr, str) else
                           "it cannot be read.")
                        + ' Write {"operator": "viz/level1", "param": "opacity", "expression": "..."}.')
                    continue
                self._design_exprs.setdefault(id(node), {})[par] = expr

    def _write_system_files(self):
        """Write root-level system files for a `.toe` project (Round-4 #8 — make `.toe`
        first-class).

        Ground-truthed against a real TD-saved `.toe`: `.start` is plain `cookrate`/`realtime`
        lines (NOT a `?`-delimited .parm block, which the bridge used to write), and a
        `.application` (desk/pane/winplacement) layout is REQUIRED — without it the project
        opens with no network editor. The displayed pane targets `/project1` (the bridge nests
        the build under a `project1` container)."""
        self.log("\n[1/5] Writing system files...")

        self._write_file(".build", "version 099\nbuild 2025.31760\ntime Fri Dec 20 10:00:00 2025\nosname Windows\nosversion 10\n")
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

        self._write_file("project1.n", """COMP:container
tile 0 0 500 400
flags =  parlanguage 0
end
""")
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
                         "COMP:window\ntile -200 40 160 130\n"
                         "flags =  viewer 1 parlanguage 0\ncolor 0.67 0.67 0.67 \nend\n")
        self._write_file("perform.parm",
                         "?\n" + _parm_line("winop", 0, "project1") + "\n"
                         + _parm_line("justifyh", 0, "center") + "\n"
                         + _parm_line("justifyv", 0, "center") + "\n?\n")
        (self.project_dir / "perform").mkdir(exist_ok=True)
        self.log("  Created /perform window COMP")

    def _flags_tokens(self, flags: dict) -> str:
        """A design operator/container `flags` dict -> the TD `.n` `flags` tokens, returned
        trailing-space-terminated so a call site writes `flags =  {tokens}parlanguage 0` and
        collapses to the historical `flags =  parlanguage 0` byte-for-byte when no flags are set.

        Ground-truthed from a real TD 2025.32820 save (NewProject.toe expanded via toeexpand):
        node flags serialize as `<name> on` EXCEPT `viewer`, which is numeric `viewer 1`
        (e.g. real geo1.n: `flags =  picked on current on render on display on parlanguage 0`;
        a default viewer op: `flags =  viewer 1 parlanguage 0`). Emit order follows TD's observed
        order (current, viewer, render, display, ...); `parlanguage 0` stays the trailing token at
        the call site. `bypass`/`lock` were not present in that sample and use the boolean `on`
        convention shared by every other boolean flag (they are not exercised by the release path).
        """
        if not flags:
            return ""
        parts = []
        for key in ("current", "viewer", "render", "display", "bypass", "lock"):
            if flags.get(key):
                parts.append(f"{key} 1" if key == "viewer" else f"{key} on")
        return (" ".join(parts) + " ") if parts else ""

    def _write_container(self, container: dict, parent_path: str):
        """Write a container and its operators."""
        name = container.get("name", "container")
        position = self._position(container, self._auto_default(
            container, parent_path, name, _LAYOUT.CONTAINER_HOME))

        # Support flat, nested, and children formats:
        # Flat: {"operators": [...], "connections": [...]}
        # Nested: {"network": {"operators": [...], "connections": [...]}}
        # Children: {"children": [...]} - alternative operator specification
        network = container.get("network", {})
        # BUG-002 FIX: Also check for "children" field as alternative to "operators"
        operators = (container.get("operators", []) or
                     network.get("operators", []) or
                     container.get("children", []))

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
tile {position[0]} {position[1]} {COMP_TILE_W} {COMP_TILE_H}
flags =  {self._flags_tokens(container.get("flags", {}) or {})}parlanguage 0
end
""")

        # Write container .parm file (apply the container's own parameters via the shared loop)
        # Custom parameters (.cparm) and their values are split off first (BUG-K).
        custom, container_params, custom_lines = self._custom_pars(
            container, name, td_type, self._parameters(container))
        parm_lines = ["?"]
        parm_lines += self._param_lines(container_params, td_type, container.get("type", "container"),
                                        container_path, parent_path, name)
        parm_lines += custom_lines
        parm_lines.append("?")
        self._write_file(f"{container_path}.parm", "\n".join(parm_lines) + "\n")
        if custom:
            self._write_custom_parameters(container_path, *custom)

        # Create container directory
        (self.project_dir / container_path).mkdir(parents=True, exist_ok=True)

        # Process container-internal connections (copy-paste friendly)
        # Expand local names to full paths and add to global connection map
        # Support both flat and nested network format
        container_connections = container.get("connections", []) or network.get("connections", [])
        # Both builders settle every wire up front (_prepass_design_comps rebuilds the
        # connection map from each wire's one spelling); this registration is only for
        # a direct call that skipped the pre-pass.
        if getattr(self, "_wires_normalized", False):
            container_connections_to_add = []
        else:
            container_connections_to_add = container_connections
        for conn in container_connections_to_add:
            src = conn.get("from", "")
            dst = conn.get("to", "")
            if src and dst:
                # Expand to full path if not already qualified
                if "/" not in src:
                    src = f"{name}/{src}"
                if "/" not in dst:
                    dst = f"{name}/{dst}"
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
        nested_containers = container.get("containers", []) or network.get("containers", [])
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
        (instancing/instanceop/instancetx.../material) the same way operators do (BUG 2)."""
        lines = []

        # Sibling-collision guard: the set of codes the design fed verbatim. A fed code
        # whose KB alias remaps it onto ANOTHER fed sibling (e.g. Group POP `group` ->
        # `grname`, which is also fed) is a spurious remap — emitting both writes the same
        # .parm line twice and TD's last-wins parse silently zeroes the real value. When
        # that happens we keep the code as-is (identity). Normal single-form aliasing
        # (only the display name fed, not the real code) is untouched.
        fed_codes_lower = {str(k).lower() for k in params}

        for param_name, param_value in params.items():
            param_value, inline_expression, promote = self._value_and_expr(
                name, param_name, param_value)
            # Handle resolution specially
            if param_name.lower() == "resolution" and isinstance(param_value, (list, tuple)):
                lines.append(_parm_line("resolutionw", 0, param_value[0]))
                lines.append(_parm_line("resolutionh", 0, param_value[1]))
                continue

            # Handle vector parameter expansion: t, r, s, p, pivot → tx/ty/tz, rx/ry/rz, etc.
            vector_params = {
                # 3-component vectors (XYZ)
                't': ['tx', 'ty', 'tz'],
                'r': ['rx', 'ry', 'rz'],
                's': ['sx', 'sy', 'sz'],
                'p': ['px', 'py', 'pz'],
                'pivot': ['pivotx', 'pivoty', 'pivotz'],
                # NOTE: 'scale' intentionally NOT expanded -- on many ops (Camera COMP,
                # Transform COMP, ...) `scale` is a SCALAR "Uniform Scale" param; mapping it
                # to sx/sy/sz clobbered/dropped it (gate finding). Use 's' for a 3-vector.
                'translate': ['tx', 'ty', 'tz'],
                'rotate': ['rx', 'ry', 'rz'],
                'center': ['centerx', 'centery', 'centerz'],
                'size': ['sizex', 'sizey', 'sizez'],
                # 4-component vectors (RGBA)
                'color': ['colorr', 'colorg', 'colorb', 'colora'],
                'rgb': ['colorr', 'colorg', 'colorb'],
                'rgba': ['colorr', 'colorg', 'colorb', 'colora'],
                'bgcolor': ['bgcolorr', 'bgcolorg', 'bgcolorb', 'bgcolora'],
                # 2-component vectors (UV, WH)
                'uv': ['u', 'v'],
                'offset': ['offsetx', 'offsety'],
            }
            # Indexed params: fromrange, torange, const, fills → fromrange1/2, torange1/2, etc.
            indexed_params = {
                'fromrange': 'fromrange',
                'torange': 'torange',
                'const': 'const',
                'fills': 'fills',
            }
            if param_name.lower() in vector_params and isinstance(param_value, (list, tuple)) and len(param_value) > 1:
                component_names = vector_params[param_name.lower()]
                for i, comp_name in enumerate(component_names):
                    if i < len(param_value):
                        comp_value, expr, auto = self._value_and_expr(
                            name, comp_name, param_value[i])
                        # Check if component value is an expression
                        if expr:
                            lines.append(_parm_line(comp_name, 49, comp_value, expr))
                        elif auto and isinstance(comp_value, str) and _is_expression(comp_value):
                            lines.append(_parm_line(comp_name, 49, 0, comp_value))
                        else:
                            td_value = self._format_param_value(comp_value)
                            lines.append(_parm_line(comp_name, 0, td_value))
                continue

            # Handle indexed params like fromrange: [0, 1] → fromrange1: 0, fromrange2: 1
            if param_name.lower() in indexed_params and isinstance(param_value, (list, tuple)):
                base_name = indexed_params[param_name.lower()]
                for i, val in enumerate(param_value):
                    indexed_name = f"{base_name}{i+1}"
                    val, expr, auto = self._value_and_expr(name, indexed_name, val)
                    if expr:
                        lines.append(_parm_line(indexed_name, 49, val, expr))
                    elif auto and isinstance(val, str) and _is_expression(val):
                        lines.append(_parm_line(indexed_name, 49, 0, val))
                    else:
                        td_value = self._format_param_value(val)
                        lines.append(_parm_line(indexed_name, 0, td_value))
                continue

            # Extract family from TD type (e.g., "CHOP:analyze" -> "CHOP")
            family = td_type.split(":")[0] if ":" in td_type else None

            # BUG-001 FIX: Use KB-derived param name resolver
            # Correctly maps user-friendly names to TD internal names
            op_type_short = op_type.split(':')[-1] if ':' in op_type else op_type
            td_param_name = resolve_param_name(op_type_short, family or "", param_name)

            # Sibling-collision guard (see fed_codes_lower above): if the resolver remapped
            # this code onto a DIFFERENT code the design also fed verbatim, honor the code
            # as given rather than duplicate the sibling's .parm line.
            if (td_param_name != param_name
                    and str(td_param_name).lower() in fed_codes_lower
                    and str(td_param_name).lower() != str(param_name).lower()):
                td_param_name = param_name

            if re.search(r"\s", str(td_param_name)):
                # no parameter of TouchDesigner has a space in its name: the line would be junk
                self._warn(f"'{name}': no parameter with the label '{param_name}' was found, so "
                           f"it was left out. Use the parameter's own name "
                           f"(get_operator_info lists them).")
                continue

            # {"expr": "...", "value": ...} was taken apart above (_value_and_expr).
            if promote and isinstance(param_value, str):
                # Auto-detect expression strings containing TD Python patterns; both
                # the raw and resolved names are checked against _NEVER_EXPR_PARAMS
                # so constant file paths (externaltox) are never promoted.
                if _is_expression(param_value, param_name, td_param_name):
                    inline_expression = param_value
                    param_value = 0  # Default value for expression parameters

            # Resolve the value to TD's serialized form (menu label -> internal value,
            # bool -> on/off). The former ground_truth.py param-schema validation layer was
            # INERT since birth (it pointed at a never-shipped corpus and every lookup
            # fail-soft returned "invalid", so this menu-resolve branch always ran); it was
            # quarantined in W3a. Name resolution is done above by resolve_param_name against
            # the shipped KB — the single source of truth. See quarantine/README.md.
            td_value = resolve_menu_value(td_param_name, param_value)

            expression = inline_expression
            if expression:
                # Mode 49 = Python expression (mode 17 is for CHOP expressions).
                lines.append(_parm_line(td_param_name, 49, td_value, expression))
            else:
                # Mode 0 = constant
                lines.append(_parm_line(td_param_name, 0, td_value))
            if isinstance(param_value, (list, tuple)) and not expression:
                self._warn(f"'{name}': '{param_name}' was given a list, which the builder cannot "
                           f"split for this parameter; it was written as the text "
                           f"{str(td_value)[:60]!r}. Set each component by its own name.")
            renamed = str(td_param_name).lower() != str(param_name).lower()
            revalued = (not expression and not isinstance(param_value, bool)
                        and str(td_value).lower() != str(param_value).lower())
            if renamed or revalued:
                self._adjusted[
                    f"{name}: {param_name}"
                    + (f" written as {td_param_name}" if renamed else "")
                    + (f"{' with' if renamed else ''} value {str(param_value)[:40]!r} "
                       f"written as {str(td_value)[:40]!r}" if revalued else "")] = True

        return lines

    def _write_operator(self, op: dict, container_path: str, idx: int):
        """Write a single operator."""
        name = op.get("name", f"op{idx}")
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
            tox_ref = str(external_tox).replace("\\", "/")
            external_raw_lines.append(_parm_line("externaltox", 0, tox_ref))
            external_raw_lines.append(_parm_line("enableexternaltox", 0, "on"))
            # subcompname loads a wrapper .tox's inner comp directly (palette-proven
            # mechanism); emitted RAW like externaltox — never through _param_lines
            # expression auto-detection.
            for pkey in list(params.keys()):
                if pkey.lower() == "subcompname":
                    external_raw_lines.append(
                        _parm_line("subcompname", 0, str(params.pop(pkey))))
                    break
            comp_path = f"{container_path}/{name}".replace("project1/", "")
            self.external_components.append(
                {"name": name, "path": comp_path, "tox": tox_ref, "td_type": td_type})
            # Contents load from the .tox at runtime; create an empty dir to load into.
            (self.project_dir / f"{container_path}/{name}").mkdir(parents=True, exist_ok=True)
            # BUG-3: interface entry primed by _prepass_component_io; record the real path.
            if name in self.palette_io_map:
                self.palette_io_map[name]["path"] = f"{container_path}/{name}"

        # Ticket 17: a DAT's `file` (op field or parameters["file"]) is checked and taken
        # out of the normal param flow; its text is embedded (standalone, the default) or
        # it is linked relatively ("standalone": false) below.
        file_link = self._take_file_link(op, params, name) if td_type.startswith("DAT:") else None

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
        if uniform_host:
            glsl_uniforms, problems = _GLSL_UNIFORMS.check_uniforms(op.get("uniforms"), name)
            if problems:
                raise ValueError(" ".join(problems))
        elif _GLSL_UNIFORMS.has_uniforms(op.get("uniforms")):
            self._warn(_GLSL_UNIFORMS.no_effect_message(name, td_type))

        # Custom parameters (.cparm) and their values in `parameters`: checked by the rule
        # set td_validate shares; values leave `params` and are written below.
        custom, params, custom_lines = self._custom_pars(op, name, td_type, params)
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
        elif "glsl" in td_type.lower():
            self._write_docked_info_dat(name, container_path, position)  # defensive: glsl needs an info DAT

        # Get inputs from connection map
        full_path = f"{container_path}/{name}"
        # Try multiple path formats for connection lookup
        short_path = full_path.replace("project1/", "")

        # =================================================================
        # BUG-011 FIX: Container-relative path lookup
        # Connections stored as "container_name/op_name" (e.g., "test_container/math1")
        # But lookup uses full path (e.g., "project/test_container/math1")
        # Add container-relative path to lookup chain
        # =================================================================
        container_name = container_path.split("/")[-1] if "/" in container_path else container_path
        container_relative = f"{container_name}/{name}"

        inputs = []
        input_key = None
        for key in (full_path, short_path,
                    container_relative,  # BUG-011 FIX
                    name):               # Also try just the operator name
            if self.connections.get(key):
                inputs = list(self.connections[key])
                input_key = key
                break
        # The input number each wire asked for (None = next free input), in step with
        # `inputs`; a direct call that skipped the pre-pass has none.
        infos = list(self.wire_info.get(input_key, [])) if input_key else []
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
        placed, problem = _WIRES.place(input_key or name,
                                       [dict(inf, i=i) for i, inf in enumerate(infos)])
        if problem:
            raise ValueError(problem)

        for src in inputs:
            self._written_wires.add((input_key, src))
        self.wires_written += len(inputs)

        # Resolve palette sources to internal output operators
        if inputs:
            inputs = [self._resolve_palette_source(src, consumer=name) for src in inputs]
        rows = [(slot, inputs[w["i"]]) for slot, w in placed]

        # =================================================================
        # BUG-013 FIX: Auto-populate conversion operator params from wire inputs
        # Conversion operators (sopToCHOP, chopToTOP, etc.) need explicit source
        # parameter. If wired but param not set, auto-populate from first input.
        # =================================================================
        if td_type in CONVERSION_OP_REQUIRED_PARAMS and inputs:
            req_info = CONVERSION_OP_REQUIRED_PARAMS[td_type]
            req_param = req_info["required"]
            param_keys_lower = [p.lower() for p in params.keys()]

            if req_param not in params and req_param.lower() not in param_keys_lower:
                # Extract source operator name from the first input
                source_path = rows[0][1]
                source_name = source_path.split("/")[-1] if "/" in source_path else source_path
                # REGRESSION FIX: Wrap in op('...') for expression mode (mode 49)
                # Conversion operator params (dat, sop, chop, top) need expression syntax
                params[req_param] = f"op('{source_name}')"
                self.log(f"    Auto-populated {name}.{req_param} = op('{source_name}') from wire input")

        # =================================================================
        # BUG FIX: sopToCHOP default to Position-only sampling
        # Unless attribscope is already set, default to "P" (position only)
        # This prevents unwanted normal/UV channels from being generated
        # =================================================================
        if td_type == "CHOP:sopto":
            if "attribscope" not in params and "attscope" not in params:
                params["attribscope"] = "P"
                self.log(f"    Auto-set {name}.attribscope = P (position-only default)")

        # Builder-convenience: a GLSL POP imported with outputattrs='' leaves P undeclared
        # and fails to compile. Default outputattrs='P' when the design omits it (mirrors the
        # sopToCHOP attribscope default above); an explicit value is preserved.
        if is_glsl_pop and "outputattrs" not in params:
            params["outputattrs"] = "P"
            self.log(f"    Auto-set {name}.outputattrs = P (GLSL POP default)")

        # Build .n file content (honor the operator's render/display/... flags — BUG-2)
        n_content = f"""{td_type}
tile {position[0]} {position[1]} {TILE_W} {TILE_H}
flags =  {self._flags_tokens(op.get("flags", {}) or {})}parlanguage 0
"""

        if rows:
            n_content += "inputs\n{\n"
            for i, src in rows:
                # Convert connection path to relative within container
                # container_path is like "project1/two_chops"
                # src from YAML is like "two_chops/noise1" or "julia1/out1"
                
                # Get container name without project1 prefix
                container_name = container_path.split("/")[-1] if "/" in container_path else container_path
                
                if src.startswith(container_name + "/"):
                    # Same container - strip container prefix
                    src_name = src[len(container_name) + 1:]
                elif "/" in src:
                    # Nested reference (e.g., "julia1/out1") - keep as-is
                    src_name = src
                else:
                    # Simple operator name
                    src_name = src
                n_content += f"{i}\t{src_name}\n"
            n_content += "}\n"

        n_content += "end\n"

        self._write_file(f"{full_path}.n", n_content)

        # GLSL TOP with uniforms: Use special parm builder. Pass docked_wiring so the
        # host's docked-DAT links (e.g. pixeldat -> <op>_pixel) land in its .parm without
        # mutating the caller's design dict.
        if is_glsl_top and glsl_uniforms:
            self._build_glsl_parm(op, full_path, docked_wiring, glsl_uniforms,
                                  params, td_type, container_path)
            return  # Skip regular parm generation

        # Build .parm file content using ground truth validation. The per-param loop is
        # shared with containers via _param_lines() so a geometry/base COMP applies its
        # `parameters` the same way an operator does (BUG 2).
        parm_lines = ["?"]
        parm_lines += self._param_lines(params, td_type, op_type, full_path, container_path, name)
        parm_lines += custom_lines + list_lines

        # Wire host -> its docked children (callbacks/pixeldat/computedat/dat/...). Raw =
        # bypasses param validation (builder-owned links, not authored params) to match
        # TD's serialization (e.g. `dat 0 ramp1_keys`); serialization itself stays
        # quoting-aware via _parm_line.
        for hp, child in docked_wiring.items():
            parm_lines.append(_parm_line(hp, 0, child))

        # Ticket 17: the DAT's file text, and in a linked build its relative link.
        script = op.get("script", "") or op.get("text", "") or op.get("textContent", "") or op.get("content", "") or ""
        if file_link:
            script = self._apply_file_link(op, name, file_link, script, parm_lines, td_type)

        # external-tox reference lines (raw, see the external_tox block above).
        parm_lines.extend(external_raw_lines)

        # BUG 4: GLSL POP Vectors-page uniforms (vec{N}name / vec{N}type / vec{N}value{x..}).
        if is_glsl_pop and glsl_uniforms:
            parm_lines.extend(self._glsl_pop_uniform_lines(glsl_uniforms))

        parm_lines.append("?")
        self._write_file(f"{full_path}.parm", "\n".join(parm_lines) + "\n")

        # BUG-3: wires INTO an external-tox comp -> TD-native compinputs block in
        # <name>.network (same machinery as palette placeholders; policy inside).
        if external_tox:
            self._write_palette_network_file(name, container_path)

        # Write .text file for DATs with script/text content
        # Accept multiple field names: script, text, textContent, content (read above)
        if script and isinstance(script, str) and "DAT" in td_type:
            # Table DAT uses binary .table file format
            if "table" in td_type.lower():
                # Parse TSV text into rows
                rows = []
                for line in script.strip().split('\n'):
                    rows.append(line.split('\t'))
                self._write_binary_table(f"{full_path}.table", rows)
            else:
                # Use binary format for .text files (required for GLSL shaders)
                self._write_binary_text(f"{full_path}.text", script)

        # Write .table file for Table DATs with content (2D array)
        # Accept multiple field names: content, rows, data, tableData
        # BUG-012 FIX: Also check design-level table_data_map
        content = (op.get("content") or op.get("rows") or op.get("data") or 
                   op.get("tableData") or 
                   getattr(self, 'table_data_map', {}).get(name, []))
        if content and "DAT" in td_type and isinstance(content, list):
            self._write_binary_table(f"{full_path}.table", content)

        # BUG-003 FIX: custom parameters live in a .cparm beside the COMP's .parm
        if custom:
            self._write_custom_parameters(full_path, *custom)
        if list_cparm:
            self._write_file(f"{full_path}.cparm", list_cparm)

    def _item_list(self, name, td_type, params):
        """The points of a Line/Point/Primitive POP and the layers of a Layer Mix TOP:
        -> (.cparm text or None, the other parameters, .parm lines). The rules are
        engine/core/item_lists.py's, which td_validate shares."""
        if _ITEM_LISTS.is_item(td_type, "pt" if td_type.startswith("POP:") else "lay"):
            # a field may be given by its label ("Position"), like any other parameter
            fam, _, kind = td_type.partition(":")
            found = {c: resolve_param_name(kind, fam, c) for c in params
                     if isinstance(c, str) and re.search(r"[A-Z /]", c)
                     and not _ITEM_LISTS.is_item(td_type, c)}
            found = {c: code for c, code in found.items() if _ITEM_LISTS.is_item(td_type, code)}
            for c, code in found.items():
                if code in params:
                    raise ValueError(f"'{name}': '{c}' and '{code}' are the same parameter; "
                                     f"give it once.")
            params = {found.get(c, c): v for c, v in params.items()}
        cparm, rest, values, errors, warnings = _ITEM_LISTS.take(td_type, params, name)
        if errors:
            raise ValueError(" ".join(errors))
        for w in warnings:
            self._warn(w)
        lines = []
        for code, value in values:
            value, expr, promote = self._value_and_expr(name, code, value)
            if not expr and promote and isinstance(value, str) and _is_expression(value, code):
                value, expr = 0, value
            if isinstance(value, bool):
                value = "on" if value else "off"
            lines.append(_parm_line(code, 67108977, value, expr) if expr
                         else _parm_line(code, 67108928, value))
        return cparm, rest, lines

    def _reset_file_tracking(self):
        """Start one build's record of the files it links or finds (ticket 72)."""
        self._linked_files = []        # relative paths a linked build links (files_needed)
        # Standalone builds: files on disk this build could have linked and did not use,
        # and the ones a warning already names (_report_unused_files leaves those out).
        self._unused_files = []
        self._files_spoken_for = set()

    def files_needed(self) -> str:
        """Ticket 72, for the build answer: what must travel with the built file. A
        standalone build (the default) needs nothing beyond component files the design
        loads by path; a linked build ("standalone": false) lists every file it links."""
        art = self._artifact or "the built file"
        linked = sorted(set(self._linked_files))
        comps = sorted({str(c.get("tox")) for c in self.external_components
                        if not str(c.get("tox", "")).startswith("palette:")})
        if not linked and not comps:
            return (f"none: {art} is self-contained (shader, script and table text "
                    f"embedded, no file linked)")
        parts = []
        if linked:
            folders = sorted({p.split("/")[0] + "/" if "/" in p else p for p in linked})
            where = (f"beside {art}" if art.endswith(".toe")
                     else f"beside the .toe that loads {art}")
            parts.append(f"{', '.join(repr(f) for f in folders)} {where}, holding the "
                         f"{len(linked)} file(s) it links by relative path: {', '.join(linked)}")
        if comps:
            parts.append(f"the component file(s) it loads by path: {', '.join(comps)}")
        return "; ".join(parts)

    def _report_unused_files(self):
        """Ticket 72: a standalone build over an earlier linked build's files says that it
        no longer uses them, and leaves them in place. The files are the ones this design
        would link, plus any the output folder's record says an earlier build of this same
        file wrote (an operator renamed since); a file a warning already names is left out."""
        if not self.standalone:
            return
        found = list(self._unused_files)
        found += [rel for rel in self._guard().recorded()
                  if rel != self._artifact and (self.output_dir / rel).is_file()]
        unused = sorted({r for r in found if r not in self._files_spoken_for})
        if not unused:
            return
        folders = sorted({r.split("/")[0] + "/" if "/" in r else r for r in unused})
        is_, it = ("is", "it") if len(unused) == 1 else ("are", "them")
        self._warn(f"{', '.join(repr(f) for f in folders)} in the output folder "
                   f"{'is' if len(folders) == 1 else 'are'} no longer used: "
                   f"{self._artifact or 'the built file'} embeds its shader, script and "
                   f"table text, so {', '.join(unused)} (left by an earlier linked build) "
                   f"{is_} not read and editing {it} changes nothing. Left in place, not "
                   f"deleted; build with \"standalone\": false to link {it} again.")

    def _take_file_link(self, op: dict, params: dict, name: str):
        """Ticket 17: pull a DAT's file link out of the design -- the op fields
        `file` + `sync`, or the parameters route `file`/`syncfile`/`loadonstart` --
        and check the path. Returns {"path", "sync"} or None. The link params are
        removed from `params` (a local copy) so _param_lines never emits them; the
        caller writes them itself (linked build) or drops them (standalone)."""
        taken = {}
        for key in list(params):
            if str(key).lower() in _DAT_FILE_LINK_PARAMS:
                taken[str(key).lower()] = params.pop(key)
        path = op.get("file") or taken.get("file")
        if not path or not isinstance(path, str):
            params.update(taken)  # nothing to link (or an expression form): unchanged
            return None
        rel = _checked_relative_file(name, path, self.output_dir)
        sync = _truthy(op.get("sync")) or _truthy(taken.get("syncfile", False))
        return {"path": rel, "sync": sync}

    def _apply_file_link(self, op: dict, name: str, link: dict, script, parm_lines: list,
                         td_type: str = ""):
        """Ticket 17: carry out a DAT's file link. Returns the text to embed in the DAT.

        Linked build ("standalone": false): write `file` (+ `syncfile on`/`loadonstart
        on` when synced) into the .parm and the file under the output folder -- the
        design's text when it has some, else an existing file is kept untouched, else an
        empty file is created.
        Standalone build (the default, ticket 72): nothing is linked or written; the
        design's text (or, failing that, the existing file's) is embedded in the DAT, and
        build_warnings says so."""
        rel = link["path"]
        fpath = self.output_dir / rel
        rows = op.get("content") or op.get("rows") or op.get("data") or op.get("tableData")
        if isinstance(script, str) and script:
            text = script
        elif isinstance(rows, list) and rows:
            text = _table_text(rows)
        else:
            text = None
        if self.standalone:
            if text is None and fpath.is_file():
                # bytes -> str with no newline translation: CRLF/tabs survive as-is
                script = fpath.read_bytes().decode("utf-8")
            self._files_spoken_for.add(rel)   # this warning names it already
            w = (f"'{name}': text embedded in {self._artifact or 'the built file'} "
                 f"(standalone build); file '{rel}' is not linked. Pass \"standalone\": "
                 f"false to link it by relative path.")
            self.build_warnings.append(w)
            self.log(f"    {w}")
            return script
        parm_lines.append(_parm_line("file", 0, rel))
        if link["sync"]:
            parm_lines.append(_parm_line("syncfile", 0, "on"))
            parm_lines.append(_parm_line("loadonstart", 0, "on"))
        if td_type in _DATS_WITH_READ_ENCODING and \
                not any(ln.startswith("defaultreadencoding ") for ln in parm_lines):
            parm_lines.append(_parm_line("defaultreadencoding", 0, "utf8"))
        # The design's text wins, but a file changed since the builder wrote it is kept
        # as a Backup/ copy first (output_guard), and the build's warnings say where.
        if text is not None:
            self._guard().write(rel, text.encode("utf-8"))
        elif fpath.exists():
            self.log(f"    {name}: keeping existing {rel} (design gives no text)")
        else:
            self._guard().write(rel, b"")
        self._linked_files.append(rel)
        return script

    def _write_docked_dats(self, host_name, container_path, position, td_type, op):
        """Create + dock the helper DATs a live create() makes for this op, per the
        docked_dats KB spec (KB/docked_dats.json). Generalizes the original GLSL-only F6:
          - text DATs  (shaders/scripts): text embedded, language spec-driven (glsl/python/text)
          - table DATs (data):            rows embedded, no language
          - info DATs:                    fileless, child.op -> host
          - other (e.g. dmxmap):          fileless, child_param -> host (best-effort)
        Content/table DATs embed their text (the default, ticket 72); with "standalone":
        false they are file-backed (file + syncfile + loadonstart) and edited on disk. The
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
        family = td_type.split(":")[0] if ":" in td_type else "DAT"
        for i, spec in enumerate(specs):
            child = host_name + spec["suffix"]
            child_rel = f"{container_path}/{child}"
            if (self.project_dir / f"{child_rel}.n").exists():
                continue  # don't clobber a DAT the design already provided
            # Respect design-provided wiring: if the design already set this child's link
            # param (e.g. pixeldat -> a hand-authored Text DAT), don't auto-dock a competing
            # child for that role -- otherwise the host .parm gets two `pixeldat` lines and
            # TD's last-wins leaves the host pointing at our stub. (The shader-field path
            # doesn't set the link param, so it still auto-docks normally.)
            hp = spec.get("host_param")
            set_to = self._parameters(op).get(hp) if hp else None
            if set_to:
                self.log(f"    [docking] {host_name}: design sets {hp}={set_to}; "
                         f"skipping auto-dock of {spec['suffix']}")
                continue
            ix, iy = _LAYOUT.docked_position(position, i)
            flags = spec.get("flags", "viewer 1")
            dat = spec["dat"]
            if dat == "info":
                n = (f"DAT:info\ntile {ix} {iy} {TILE_W} {TILE_H}\nflags =  {flags} parlanguage 0\n"
                     f"color 0.67 0.67 0.67 \ndock {host_name}\nend\n")
                parm = ("?\n" + _parm_line("op", 0, host_name) + "\n"
                        + _parm_line("language", 0, "text") + "\n?\n")
            elif dat in ("text", "table"):
                authored = self._authored_for_role(op, spec.get("role", ""), allow_generic=not has_pixel)
                n = (f"DAT:{dat}\ntile {ix} {iy} {TILE_W} {TILE_H}\nflags =  {flags} parlanguage 0\n"
                     f"color 0.67 0.67 0.67 \ndock {host_name}\nend\n")
                if self.standalone:
                    # A standalone build (the default, ticket 72) carries its text inside
                    # the DAT, nothing linked. An on-disk file is NOT read here: the builder
                    # picked this file name, and in a shared output folder it may belong to
                    # an unrelated earlier build of an op with the same name.
                    body = authored or spec.get("stub", "")
                    rel = f"{spec['file_dir']}/{child}.{spec['file_ext']}"
                    found = self.output_dir / rel
                    if found.is_file():
                        self._unused_files.append(rel)
                    if not authored and found.is_file():
                        try:
                            edited = found.read_bytes().decode("utf-8") != spec.get("stub", "")
                        except (OSError, UnicodeDecodeError):
                            edited = True
                        if edited:
                            w = (f"'{child}': found '{rel}' in the output folder (hand-edited?) and "
                                 f"did NOT use it -- this standalone build embeds the stub. "
                                 f"Put the text in the design (e.g. `{host_name}`'s "
                                 f"`{spec.get('role') or 'shader'}` field), or build with "
                                 f"\"standalone\": false to link the file.")
                            self.build_warnings.append(w)
                            self.log(f"    WARNING: {w}")
                            self._files_spoken_for.add(rel)
                    if body and dat == "text":
                        self._write_binary_text(f"{child_rel}.text", body)
                    elif body:
                        rows = body if isinstance(body, list) else [
                            r.split("\t") for r in str(body).rstrip("\n").split("\n")]
                        self._write_binary_table(f"{child_rel}.table", rows)
                    parm = "?\n"
                else:
                    rel = f"{spec['file_dir']}/{child}.{spec['file_ext']}"
                    fpath = self.output_dir / rel
                    # Design-authored content is the source of truth. When the design carries
                    # none, an existing on-disk file is syncfile-authored work (a hand-edited
                    # shader/script from a prior build) -- preserve it, never re-stub it.
                    # Replacing a file the builder did not last write keeps a Backup/ copy
                    # first (output_guard) and the build's warnings say where.
                    if authored:
                        self._guard().write(rel, authored.encode("utf-8"))
                    elif fpath.exists():
                        self.log(f"    [docking] {host_name}: keeping existing {fpath.name} "
                                 f"(design authors no {spec.get('role') or dat} content; not re-stubbing)")
                    else:
                        self._guard().write(rel, spec.get("stub", "").encode("utf-8"))
                    # Relative path (ticket 17): TD resolves it against the open project's
                    # folder. _parm_line still quotes it if the name carries a space.
                    self._linked_files.append(rel)
                    parm = ("?\n" + _parm_line("file", 0, rel) + "\n"
                            + _parm_line("syncfile", 0, "on") + "\n"
                            + _parm_line("loadonstart", 0, "on") + "\n"
                            + _parm_line("defaultreadencoding", 0, "utf8") + "\n")
                if dat == "text":
                    parm += _parm_line("language", 0, spec.get("language") or "text") + "\n"
                    if spec.get("extension"):
                        parm += _parm_line("extension", 0, spec["extension"]) + "\n"
                parm += "?\n"
            else:
                # special docked op (e.g. dmxmap): fileless, child points back at host
                n = (f"{family}:{dat}\ntile {ix} {iy} {TILE_W} {TILE_H}\nflags =  {flags} parlanguage 0\n"
                     f"color 0.67 0.67 0.67 \ndock {host_name}\nend\n")
                parm = "?\n"
                if spec.get("child_param"):
                    parm += _parm_line(spec["child_param"], 0, host_name) + "\n"
                parm += "?\n"
                self.log(f"    [docking] note: special docked type '{dat}' on {host_name} "
                         f"({child}) written best-effort -- verify")
            self._write_file(f"{child_rel}.n", n)
            self._write_file(f"{child_rel}.parm", parm)
            if spec.get("host_param"):
                wiring[spec["host_param"]] = child
        self.log(f"    [docking] {host_name}: {[s['suffix'] for s in specs]}")
        return wiring

    def _authored_for_role(self, op: dict, role: str, allow_generic: bool = False):
        """Return the author-provided content for a docked child's role (the shader/script
        the expert wrote in the design), or None to fall back to the spec's default stub.
        The design may name it by role or a common alias (e.g. role 'pixel' <- op['shader']).

        allow_generic: when True the compute role ALSO accepts the generic `shader`/
        `content`/`text` fields. This is the GLSL-POP case (BUG 3) -- a compute-only op
        whose shader the experts author under `shader`/`content` (the TOP `pixel` role
        already accepts `shader`). It is gated off for ops that also have a separate pixel
        DAT (a GLSL TOP) so a TOP's pixel `shader` is never duplicated into its compute
        DAT -- the caller passes allow_generic=not has_pixel (see _write_docked_dats)."""
        fields = list(_ROLE_FIELDS.get(role, [role]))
        if allow_generic and role == "compute":
            fields += ["shader", "content", "text"]
        for field in fields:
            val = op.get(field)
            if val:
                return val
        return None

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
                         uniforms: list, params: dict, td_type: str, container_path: str):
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
        """
        lines = ["?"]
        # Local view only — never mutate the caller's design dict. docked_wiring carries the
        # builder-owned docked-DAT links (host_param -> child), which _write_docked_dats only
        # emits for children the design didn't already provide, so a plain merge is safe.
        params = dict(params)
        if docked_wiring:
            params.update(docked_wiring)
        # `uniforms` arrives checked and normalised by glsl_uniforms.check_uniforms (both
        # the dict and the list form; a malformed value already failed the build):
        # [{"name", "values", "exprs", "type"}], one value/expression per component.

        self.log(f"    Building GLSL parm with {len(uniforms)} uniforms")

        # Shader DAT reference (pixeldat or shader_dat)
        shader_dat = params.get("pixeldat") or params.get("shader_dat") or op.get("shader_dat")
        if shader_dat:
            value, expr, _ = self._value_and_expr(op.get("name"), "pixeldat", shader_dat)
            lines.append(_parm_line("pixeldat", 49, value, expr) if expr
                         else _parm_line("pixeldat", 0, value))

        # Other parameters, written the way every operator's are: expressions, vectors and
        # names included.
        wired = set(docked_wiring or {}) | {"pixeldat", "shader_dat"}
        lines += self._param_lines({k: v for k, v in params.items() if k not in wired}, td_type,
                                   op.get("type", "glsl"), full_path, container_path,
                                   op.get("name", ""))
        for pname in wired - {"pixeldat", "shader_dat"}:
            lines.append(_parm_line(pname, 0, params[pname]))

        # Process uniforms array -> vec#name, vec#valuex/y/z/w format
        for idx, uni in enumerate(uniforms):
            # Uniform name: vec{N}name
            lines.append(_parm_line(f"vec{idx}name", 0, uni["name"]))

            # Value components: vec{N}valuex, vec{N}valuey, vec{N}valuez, vec{N}valuew
            # (all four written; components the uniform does not give are 0)
            for i, comp in enumerate(['x', 'y', 'z', 'w']):
                v = uni["values"][i] if i < len(uni["values"]) else 0
                comp_expr = uni["exprs"][i] if i < len(uni["exprs"]) else None

                if comp_expr:
                    # Mode 49 = Python expression (quoted -- a spaced expression
                    # otherwise truncates AND desyncs every following param).
                    lines.append(_parm_line(f"vec{idx}value{comp}", 49, v, comp_expr))
                else:
                    # Mode 0 = constant (TD sometimes uses 32 for reference values)
                    lines.append(_parm_line(f"vec{idx}value{comp}", 0, v))

        lines.append("?")
        self._write_file(f"{full_path}.parm", "\n".join(lines) + "\n")

    def _glsl_pop_uniform_lines(self, uniforms) -> list:
        """Build GLSL POP Vectors-page uniform .parm lines (BUG 4).

        Takes the list glsl_uniforms.check_uniforms returns for the design's `uniforms`
        (dict form ``{name: value}`` or list form ``[{"name","value"[, "type","expr"]}]``,
        already checked). Emits, per uniform N:
            vec{N}name 0 <name>
            vec{N}type 0 <float|vec2|vec3|vec4>     # inferred from #components unless given
            vec{N}value{x,y,z,w} <mode> <value> [expr]
        `vec{N}type` is required on a GLSL POP to declare the uniform (the GLSL TOP path in
        _build_glsl_parm omits it). Returns the lines (no leading/trailing `?`)."""
        type_by_n = {1: "float", 2: "vec2", 3: "vec3", 4: "vec4"}
        suffixes = ["x", "y", "z", "w"]
        lines = []
        for idx, uni in enumerate(uniforms):
            comps = uni["values"]
            utype = uni["type"] or type_by_n[len(comps)]

            lines.append(_parm_line(f"vec{idx}name", 0, uni["name"]))
            lines.append(_parm_line(f"vec{idx}type", 0, utype))
            for i, comp in enumerate(comps):
                # Per-component expression (mode 49 = Python expression, else mode 0 =
                # constant); check_uniforms already mapped str/list/dict `expr` by component.
                comp_expr = uni["exprs"][i]
                if comp_expr:
                    lines.append(_parm_line(f"vec{idx}value{suffixes[i]}", 49, comp, comp_expr))
                else:
                    lines.append(_parm_line(f"vec{idx}value{suffixes[i]}", 0, comp))
        return lines

    # =========================================================================
    # PALETTE / PRE-BUILT COMPONENT REFERENCE (v2 -- external-tox placeholder)
    # =========================================================================

    def _prepass_component_io(self, network: dict):
        """BUG-3: prime palette_io_map for every palette/external_tox component BEFORE
        any operator is written. Op writing is sequential over design order, so a
        consumer listed before its component would otherwise resolve against an empty
        map (latent for palette, the actual wire drop for external_tox). No file writes
        here; wiring policy is enforced at the consumption points
        (_resolve_palette_source / _write_palette_network_file), which run after the
        relevant connections are registered — container-local connections only enter
        self.connections during _write_container."""
        def walk(ops, containers, parent=None):
            for o in ops or []:
                yield o, parent
            for c in containers or []:
                yield c, parent  # container-level palette reference (dict shape compatible)
                inner = c.get("network", {}) or {}
                yield from walk(
                    c.get("operators") or inner.get("operators") or c.get("children") or [],
                    c.get("containers") or inner.get("containers") or [],
                    c.get("name"))

        for op, parent in walk(network.get("operators", []), network.get("containers", [])):
            if not isinstance(op, dict):
                continue
            name = op.get("name")
            if not name or name in self.palette_io_map:
                continue  # bare-name keying: first definition wins (documented limitation)
            palette_component = op.get("palette")
            external_tox = op.get("external_tox") or op.get("externaltox")
            if palette_component:
                entry = self._palette_io_entry(palette_component)
            elif external_tox:
                entry = self._external_io_entry(name, op, external_tox)
            else:
                continue
            # rel_path = how a sibling wire to this comp is expanded by _write_container
            # ('<immediate container>/<name>'), or the bare name at top level. The
            # container-qualified source fallback in _resolve_palette_source matches on
            # this exact string so a plain op whose basename collides with a registered
            # comp is NOT silently rewritten to '<container>/<comp>/out1' (G3/G4).
            entry["rel_path"] = f"{parent}/{name}" if parent else name
            self.palette_io_map[name] = entry

        self._prepass_design_comps(network)

    # =========================================================================
    # COMPONENTS THE DESIGN DEFINES ITSELF (containers with children)
    # =========================================================================

    def _is_comp_with_children(self, op) -> bool:
        """BUG-002: a COMP operator listing its own children is written as a container
        (_write_container), unless it is an external_tox placeholder. The rule td_validate
        shares (core/wires.py)."""
        return _WIRES.is_comp_with_children(op)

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
        self._declared_wires = set()
        self._written_wires = set()
        self.wires_written = 0
        self.container_io_map = {}
        self.wire_info = {}
        # Every wire is read by the rules td_validate shares: a wire that cannot be read,
        # two wires on one input or an input a component does not have stops the build
        # with td_validate's words, before anything is written.
        problems = _WIRES.design_wire_problems(network, self._component_inputs,
                                               self._input_limits)
        if problems:
            more = f" ({len(problems) - 3} more wire problem(s))" if len(problems) > 3 else ""
            raise ValueError(" ".join(problems[:3]) + more)
        top_ops = network.get("operators", []) or []
        self._warn_unread_keys(list(top_ops) + list(network.get("containers", []) or []))
        self._sort_expressions(network)
        top = self._design_tree(None, top_ops, network.get("containers", []) or [])
        top_names = self._scope_names(top_ops, network.get("containers", []) or [])
        # ToxBuilder's `"parent"` field form: the named parents are containers too.
        for o in top_ops:
            if isinstance(o, dict) and o.get("parent"):
                top_names[str(o["parent"]).strip("/").split("/")[-1]] = "comp"
        # The connection map is rebuilt here from each wire's one settled spelling, so
        # the wire the builder writes and the wire it declared are the same pair.
        self.connections = {}
        carriers = list(top_ops) + list(network.get("containers", []) or [])
        self._sort_scope_wires(None, network.get("connections", []) or [], top, top_names,
                               carriers)
        self._wires_normalized = True

    def _input_limits(self, node: dict, scope_name=None):
        """(OPType, minimum, maximum inputs, source parameter set from the first wire or
        None) of an ordinary operator, for the shared wire check: the token this builder
        writes for it (_map_op_type), taken to its OPType by core.input_limits; None when
        that type is not known there (never judged). A conversion operator's first wire
        sets its source parameter (BUG-013, CONVERSION_OP_REQUIRED_PARAMS)."""
        if self._is_comp_with_children(node):
            return None
        token = self._map_op_type(str(node.get("type", "null")), scope_name or "",
                                  node.get("family"))
        got = _INPUT_LIMITS.limits_for_token(token)
        if not got:
            return None
        return got + ((CONVERSION_OP_REQUIRED_PARAMS.get(token) or {}).get("required"),)

    def _component_inputs(self, node: dict):
        """(In op names in connector order, index authority, tox) of a palette or
        external_tox node, for the shared wire check; None when not known here (an
        unknown palette name fails on its own, an unreadable .tox when it is wired)."""
        if node.get("palette"):
            try:
                e = self._palette_io_entry(node["palette"])
            except ValueError:
                return None
            return [d["name"] for d in e["inputs"]], e["index_authority"], e["tox"]
        e = self.palette_io_map.get(node.get("name"))
        if e is not None and e.get("origin") == "external_tox" and e.get("inputs") is not None:
            return [d["name"] for d in e["inputs"]], False, e["tox"]
        return None

    def _design_tree(self, scope_name, ops, containers) -> dict:
        """name -> interface entry for the design-defined components directly inside a
        scope (recursively filled). Palette/external placeholders are not included."""
        children = {}
        candidates = [c for c in containers if isinstance(c, dict)]
        candidates += [o for o in ops if self._is_comp_with_children(o)]
        for c in candidates:
            if c.get("palette"):
                continue
            name = c.get("name", "container")
            c_ops, c_conns, c_nested = _WIRES.scope_parts(c)
            ins, outs = [], []
            for idx, o in enumerate(c_ops):
                if (not isinstance(o, dict) or self._is_comp_with_children(o)
                        or o.get("palette") or o.get("external_tox") or o.get("externaltox")):
                    continue
                token = self._map_op_type(str(o.get("type", "null")), name, o.get("family"))
                family, _, base = token.partition(":")
                io = {"name": o.get("name", f"op{idx}"), "family": family}
                if base == "in":
                    ins.append((io, o))
                elif base == "out":
                    outs.append((io, o))
            # TD's connector order: the connectorder parameter, then the name (natural).
            ins = [io for io, o in sorted(ins, key=lambda p: _WIRES.connector_key(
                dict(p[1], name=p[0]["name"])))]
            outs = [io for io, o in sorted(outs, key=lambda p: _WIRES.connector_key(
                dict(p[1], name=p[0]["name"])))]
            rel = f"{scope_name}/{name}" if scope_name else name
            entry = {
                "name": name, "rel_path": rel,
                "inputs": ins, "outputs": outs,
                "in_names": [d["name"] for d in ins],
                "out_names": [d["name"] for d in outs],
                "inbound": [], "connections": c_conns,
                "carriers": list(c_ops) + list(c_nested),
                "names": self._scope_names(c_ops, c_nested),
            }
            entry["children"] = self._design_tree(name, c_ops, c_nested)
            self.design_comp_io[id(c)] = entry
            prior = self.design_comp_by_rel.get(rel)
            if prior is None:
                self.design_comp_by_rel[rel] = entry
            else:
                paths = prior.get("ambiguous") or [prior["rel_path"]]
                self.design_comp_by_rel[rel] = {"ambiguous": paths + [rel], "out_names": []}
            if outs:  # BUG-C shape, kept for callers that read it
                self.container_io_map[name] = {"outputs": outs}
            children[name] = entry
        return children

    def _scope_names(self, ops, containers) -> dict:
        """name -> 'comp' | 'plain' for the operators directly inside one scope. 'comp'
        is anything with an inside of its own (design containers, palette and
        external_tox components); everything else is an ordinary operator."""
        names = {}
        for o in ops or []:
            if isinstance(o, dict) and o.get("name"):
                comp = (self._is_comp_with_children(o) or o.get("palette")
                        or o.get("external_tox") or o.get("externaltox"))
                names[o["name"]] = "comp" if comp else "plain"
        for c in containers or []:
            if isinstance(c, dict):
                names[c.get("name", "container")] = "comp"
        return names

    def _names_an_operator(self, name: str, names: dict) -> bool:
        """True when `name` is an operator of the scope, or a helper DAT the builder docks
        onto one (`<host><suffix>`, e.g. glsl1_pixel)."""
        if name in names:
            return True
        suffixes = {"_info"}
        for specs in (_load_docked_dats() or {}).values():
            for spec in specs or []:
                if isinstance(spec, dict) and spec.get("suffix"):
                    suffixes.add(spec["suffix"])
        return any(name == host + sfx for host in names for sfx in suffixes)

    _OUT_SUFFIX = re.compile(r"out(?:put)?\d*")

    def _sort_scope_wires(self, scope_name, conns, children: dict, names: dict,
                          carriers=()):
        """Settle each wire declared in one scope (its connections, then its operators'
        own `inputs`) to one spelling, record it, add it to the connection map with the
        input number it asks for, and queue the ones INTO a component."""
        wires = []
        for i, conn in enumerate(conns):
            w, problem = _WIRES.read_wire(conn, f"connections[{i}]")
            if problem:
                raise ValueError(problem)
            wires.append(w)
        for o in carriers or ():
            if isinstance(o, dict):
                got, problems = _WIRES.read_op_inputs(o, f"operator '{o.get('name')}'")
                if problems:
                    raise ValueError(problems[0])
                wires.extend(got)
        for w in wires:
            key, key_src, number = self._settle_wire(scope_name, children, names, w["from"],
                                                     w["to"], w["input"], w["label"])
            if key is None:
                continue
            self._declared_wires.add((key, key_src))
            bucket = self.connections.setdefault(key, [])
            info = self.wire_info.setdefault(key, [])
            # Top-level duplicates are kept (and written twice); container-local ones are
            # de-duplicated (a duplicate is the same source AND input).
            if scope_name is None or not any(
                    s == key_src and inf["input"] == number for s, inf in zip(bucket, info)):
                bucket.append(key_src)
                info.append({"input": number, "label": w["label"]})
        for entry in children.values():
            self._sort_scope_wires(entry["name"], entry["connections"], entry["children"],
                                   entry["names"], entry.get("carriers"))

    def _settle_wire(self, scope_name, children, names, src, dst, number=None, lbl=None):
        """One wire -> (connection-map key, source, input number) in the builder's single
        spelling. A number into a component becomes the In op it names (number None);
        'op/in2' on an ordinary operator becomes input 1. The spelling:
        both ends relative to the scope the wire really lives in, written
        '<immediate container>/<path>' inside a container and '<path>' at the top.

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
        if s[0] == "..":  # parent-relative source: written as given, never checked
            return (self._scoped(scope_name, d), src, number)
        root = "project1" if scope_name is None else scope_name
        for parts in (s, d):
            if len(parts) > 1 and parts[0] == root and root not in names:
                del parts[0]
        # A wire whose two ends sit inside the same component belongs to that scope.
        node, scope = children, scope_name
        while len(s) > 1 and len(d) > 1 and s[0] == d[0] and s[0] in node:
            scope, names = s[0], node[s[0]]["names"]
            node = node[s[0]]["children"]
            s, d = s[1:], d[1:]

        if not self._names_an_operator(s[0], names):
            where = f"inside '{scope}'" if scope else "at the top level"
            raise ValueError(
                f"Connection '{src}' -> '{dst}': the source '{s[0]}' names no operator "
                f"{where}, so TouchDesigner would drop the wire. Operators there: "
                f"{sorted(names) if names else 'none'}.")
        if names.get(s[0]) == "plain" and len(s) == 2 and self._OUT_SUFFIX.fullmatch(s[1]):
            s = s[:1]  # 'noise1/out1' on an ordinary operator is 'noise1'

        src_comp = node.get(s[0])
        if src_comp is not None and len(s) > 1 and (len(s) > 2 or s[1] not in src_comp["out_names"]):
            raise ValueError(
                f"Connection '{src}' -> '{dst}' takes its source from inside component "
                f"'{s[0]}', but a wire leaves a component only through one of its Out ops. "
                f"'{s[0]}' Out ops: {src_comp['out_names']}. Use \"from\": "
                f"\"{s[0]}/<Out op>\", adding an Out op inside '{s[0]}' if needed.")

        comp = node.get(d[0])
        if comp is not None and s[0] == d[0] and len(s) == 1:
            raise ValueError(
                f"Connection '{src}' -> '{dst}' wires component '{d[0]}' into itself.")
        if comp is None or s[0] == d[0]:
            # An ordinary wire between siblings; _write_operator writes it.
            if names.get(d[0]) == "plain" and len(d) == 2:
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
                                                    rest[0] if rest else None, lbl)
            if problem:
                raise ValueError(problem)
            rest, number = [in_op], None
        if len(rest) > 1 or (rest and rest[0] not in comp["in_names"]):
            ins = comp["in_names"]
            raise ValueError(
                f"Connection '{src}' -> '{dst}' reaches inside component '{d[0]}', but a "
                f"wire enters a component only through one of its In ops. '{d[0]}' In ops: "
                f"{ins if ins else 'none — add an In op inside it'}. Use \"to\": "
                f"\"{d[0]}/{ins[0] if ins else '<In op>'}\".")
        comp["inbound"].append({
            "in_op": rest[0] if rest else None, "src": s, "scope": scope, "node": node,
            "pair": pair, "label": _WIRES.label(src, dst),
        })
        return pair + (None,)

    def _placeholder_input(self, scope, d, number, lbl) -> str:
        """The In op a numbered wire into a palette / external_tox component takes."""
        entry = self.palette_io_map.get(d[0])
        if entry is None or entry.get("rel_path") != self._scoped(scope, d[:1]):
            raise ValueError(
                f"Connection {lbl} asks for input {number} of component '{d[0]}', but the "
                f"builder cannot tell which component that is (another component in the "
                f"design has the same name). Give the components distinct names, or name "
                f"the In op, e.g. \"to\": \"{d[0]}/<In op>\".")
        if entry.get("inputs") is None:
            raise ValueError(entry.get("unavailable_message")
                             or f"component '{d[0]}' is wired but its interface is "
                                f"unavailable at build time.")
        in_op, problem = _WIRES.component_input(
            d[0], entry.get("tox") or "", [x["name"] for x in entry["inputs"]],
            entry.get("index_authority", True), number, d[1] if len(d) == 2 else None, lbl)
        if problem:
            raise ValueError(problem)
        return in_op

    @staticmethod
    def _scoped(scope, parts) -> str:
        """The connection-map spelling of a scope-relative path."""
        path = "/".join(parts)
        return f"{scope}/{path}" if scope else path

    def _design_row_source(self, wire: dict, comp_name: str) -> str:
        """A compinputs source: relative to the component's parent; a bare component
        source resolves to its single Out op (or fails loud)."""
        s, node, scope = wire["src"], wire["node"], wire["scope"]
        if len(s) > 1:
            return "/".join(s)
        sibling = node.get(s[0])
        if sibling is not None:
            return f"{s[0]}/{self._design_single_output(sibling, s[0], consumer=comp_name)}"
        qualified = f"{scope}/{s[0]}" if scope else s[0]
        resolved = self._resolve_palette_source(qualified, consumer=comp_name)
        if scope and resolved.startswith(scope + "/"):
            resolved = resolved[len(scope) + 1:]
        return resolved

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
            raise ValueError(
                f"Cannot wire {inbound[0]['label']} into component '{name}': '{name}' "
                f"contains no In operators, so it has no inputs. Add an In op inside "
                f"'{name}' and wire to it.")
        assign = {n: [] for n in in_names}
        bare = []
        for w in inbound:
            (assign[w["in_op"]] if w["in_op"] else bare).append(w)
        if bare:
            if len(in_names) == 1 and len(bare) == 1 and not assign[in_names[0]]:
                assign[in_names[0]].append(bare[0])
            else:
                raise ValueError(
                    f"Cannot wire {bare[0]['label']} into component '{name}': '{name}' has "
                    f"{len(in_names)} In ops: {in_names}. Name the target explicitly, e.g. "
                    f"\"to\": \"{name}/{in_names[0]}\".")
        for n, wires in assign.items():
            if len(wires) > 1:
                raise ValueError(
                    f"In op '{name}/{n}' is wired {len(wires)} times "
                    f"({', '.join(w['label'] for w in wires)}); a component input takes "
                    f"one wire.")
        families = {d["name"]: d["family"] for d in entry["inputs"]}
        rows = []
        for idx, n in enumerate(in_names):
            for w in assign[n]:
                rows.append((idx, self._design_row_source(w, name), n, families[n]))
                self._written_wires.add(w["pair"])
        self._emit_compinputs(f"{parent_path}/{name}", rows)

    def _raise_on_unwritten_wires(self):
        """Fail the build when a declared wire is not in the file. Such a wire used to
        vanish while the receipt still counted it."""
        missing = sorted(self._declared_wires - self._written_wires)
        if not missing:
            return
        shown = ", ".join(f"'{s}' -> '{d}'" for d, s in missing[:10])
        more = f" (and {len(missing) - 10} more)" if len(missing) > 10 else ""
        raise ValueError(
            f"Build stopped: {len(missing)} declared connection(s) could not be written and "
            f"would be missing from the file: {shown}{more}. Each target must name an "
            f"operator in the design. A wire joins operators that share a parent: it "
            f"enters a component through one of its In ops (\"to\": \"<comp>/<In op>\", "
            f"declared beside the component) and leaves through an Out op "
            f"(\"from\": \"<comp>/<Out op>\").")

    def _palette_io_entry(self, component_name: str) -> dict:
        """Registry-backed io_map entry for a `palette` reference (raises the unknown-name
        ValueError). index_authority: shipped registry entries are live-harvested, so their
        index order is connector truth and a bare wire may bind index 0; entries stamped
        harvest.method "offline_manifest" (user registrations) are NAME authority only and
        get the strict single-connector policy. An absent stamp defaults to index trust
        (pre-stamp registries + test fixtures keep their pinned behavior)."""
        registry = _load_palette_components().get("components", {})
        spec = registry.get(component_name)
        if spec is None:
            raise _unknown_palette_error(component_name)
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

    def _external_io_entry(self, name: str, op: dict, external_tox) -> dict:
        """Manifest-backed io_map entry for an external_tox reference (BUG-3).

        Best-effort: a missing/unreadable manifest (or an unresolvable wrapper) primes an
        UNUSABLE entry (inputs/outputs None) carrying the composed failure message; the
        consumption points raise it only when the comp is actually wired, so an unwired
        placeholder keeps building exactly as before (pinned behavior). The offline
        manifest name-sorts — it is a NAME authority only, so index_authority is always
        False and a bare wire binds only a single-connector comp."""
        tox_ref = str(external_tox).replace("\\", "/")
        entry = {
            "inputs": None,
            "outputs": None,
            "path": None,
            "index_authority": False,
            "origin": "external_tox",
            "tox": tox_ref,
            "unavailable_message": None,
        }
        resolved, tried = self._resolve_external_tox_path(tox_ref)
        if resolved is None:
            entry["unavailable_message"] = (
                f"external_tox component '{name}' is wired but its .tox was not found "
                f"(tried {', '.join(repr(str(t)) for t in tried)}). The builder needs the file "
                f"at build time to resolve the component's inner in/out ops — a component is "
                f"never itself a data source. Fix the path, or wire only explicit out-op paths "
                f"('{name}/<outOp>') with no inputs into '{name}'.")
        else:
            try:
                res = _load_external_manifest(resolved)
            except Exception as e:
                kind = getattr(e, "kind", "expand_failed")
                if kind == "tool_missing":
                    entry["unavailable_message"] = (
                        f"external_tox component '{name}' is wired but its interface cannot be "
                        f"read: {e} Alternatively wire only explicit out-op paths "
                        f"('{name}/<outOp>') with no inputs into '{name}'.")
                elif kind == "timeout":
                    entry["unavailable_message"] = (
                        f"external_tox component '{name}': {e}. The file may be very large or "
                        f"damaged; expand it once manually (expand_toe_file) to inspect it.")
                else:
                    entry["unavailable_message"] = (
                        f"external_tox component '{name}': '{tox_ref}' could not be read ({e}). "
                        f"Re-save the .tox from TouchDesigner, or wire only explicit out-op "
                        f"paths with no inputs.")
            else:
                man = res.get("manifest") or {}
                has_subcomp = any(k.lower() == "subcompname"
                                  for k in self._parameters(op))
                if man.get("wrapper") and not has_subcomp:
                    inner = (res.get("subcompname")
                             or (man.get("interface_path") or "").split("/")[-1])
                    entry["unavailable_message"] = (
                        f"'{name}' references a wrapper-style .tox ({tox_ref}; interface at "
                        f"'{man.get('interface_path')}'): its in/out ops are not direct children "
                        f"of the loaded root, so wires cannot bind. Set \"parameters\": "
                        f"{{\"subcompname\": \"{inner}\"}} on '{name}' so TouchDesigner loads "
                        f"the inner component directly, or register the component in the user "
                        f"registry (registration records its subcompname, and the \"palette\" "
                        f"field then emits it automatically; a raw external_tox reference still "
                        f"needs the explicit parameter).")
                else:
                    entry["inputs"] = [
                        {"name": d["name"], "family": (d.get("op_type") or "").split(":")[0]}
                        for d in man.get("inputs", [])]
                    entry["outputs"] = [
                        {"name": d["name"], "family": (d.get("op_type") or "").split(":")[0]}
                        for d in man.get("outputs", [])]
        if entry["unavailable_message"]:
            logger.warning("%s; building the placeholder unwired.", entry["unavailable_message"])
        return entry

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
        self._write_file(f"{full_path}.parm", "\n".join(parm_lines) + "\n")

        # Contents load from the external .tox at open; create the empty dir to load into.
        (self.project_dir / full_path).mkdir(parents=True, exist_ok=True)

        # Interface metadata -> palette_io_map, so downstream consumers resolve
        # 'name' -> 'name/<out op>' and the compinputs .network block can be written.
        # Normally primed by _prepass_component_io (a consumer may be written first);
        # rebuilt here as a safety net for direct calls.
        entry = self.palette_io_map.get(target_name) or self._palette_io_entry(component_name)
        entry["path"] = full_path
        # Normally the pre-pass stamps rel_path (container-aware); a direct _embed call
        # (no pre-pass) defaults to the top-level bare name so the collision guard has a
        # value to match against.
        entry.setdefault("rel_path", target_name)
        self.palette_io_map[target_name] = entry

        # Wires INTO the placeholder: TD-native compinputs block in <comp>.network.
        self._write_palette_network_file(target_name, container_path)

        # Build-log component summary (same record the external_tox path keeps).
        self.external_components.append({
            "name": target_name,
            "path": full_path.replace("project1/", ""),
            "tox": f"palette:{component_name} ({source}: {tox_path})",
            "td_type": inner_type,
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
        entry = self.palette_io_map.get(comp_name)
        if entry is None:
            return
        full_path = f"{container_path}/{comp_name}"
        short_path = full_path.replace("project1/", "")
        container_name = container_path.split("/")[-1] if "/" in container_path else container_path
        keys = []
        for k in (comp_name, short_path, full_path, f"{container_name}/{comp_name}"):
            if k not in keys:
                keys.append(k)

        # Explicit inner-name targets: '<key>/<suffix>' dsts. origin remembers which
        # connection-map key each source came from, to mark the wire written.
        explicit = {}
        origin = {}
        for k in keys:
            prefix = k + "/"
            for dst, srcs in self.connections.items():
                if dst.startswith(prefix):
                    suffix = dst[len(prefix):]
                    bucket = explicit.setdefault(suffix, [])
                    for s in srcs:
                        origin.setdefault((suffix, s), dst)
                        if s not in bucket:
                            bucket.append(s)

        bare = []
        bare_key = None
        for k in keys:
            got = self.connections.get(k)
            if got:
                bare = list(got)
                bare_key = k
                break
        # The connection map double-stores '<comp>/inN' sources under the base key
        # (BUG-B); a source wired both ways keeps its explicit binding.
        claimed = {s for srcs in explicit.values() for s in srcs}
        bare = [s for s in bare if s not in claimed]

        if not explicit and not bare:
            return  # nothing wired in

        tox = entry.get("tox") or ""
        if entry.get("outputs") is None:  # manifest unavailable / wrapper unresolved
            raise ValueError(entry.get("unavailable_message")
                             or f"component '{comp_name}' is wired but its interface is "
                                f"unavailable at build time.")
        in_ops = entry.get("inputs") or []
        in_names = [d["name"] for d in in_ops]
        if not in_ops:
            src0 = (bare or [s for ss in explicit.values() for s in ss])[0]
            raise ValueError(
                f"Cannot wire '{src0}' into component '{comp_name}': '{comp_name}' ({tox}) "
                f"contains no in operators; it accepts no wired inputs.")
        for suffix in explicit:
            if suffix not in in_names:
                raise ValueError(
                    f"Connection targets '{comp_name}/{suffix}', but '{comp_name}' ({tox}) "
                    f"has no in op named '{suffix}'. Its in ops: {in_names}.")

        assign = {n: list(explicit.get(n, [])) for n in in_names}
        if bare:
            if entry.get("index_authority", True):
                unclaimed = [n for n in in_names if not assign[n]]
                # G1: index-authority comps used to positionally fill and SILENTLY drop
                # the overflow (self.log only) while name-authority comps fail loud for
                # the identical over-wire — a silent drop the fix exists to kill. Fail
                # loud symmetrically; correctly-counted wires keep the byte-identical fill.
                if len(bare) > len(unclaimed):
                    raise ValueError(
                        f"Cannot wire {len(bare)} bare input(s) into component "
                        f"'{comp_name}': '{comp_name}' ({tox}) has {len(unclaimed)} "
                        f"unclaimed in op(s) {unclaimed} of {in_names}. Name each target "
                        f"explicitly, e.g. \"to\": \"{comp_name}/{(unclaimed or in_names)[0]}\".")
                for n, s in zip(unclaimed, bare):
                    assign[n].append(s)
            else:
                if len(in_ops) == 1 and len(bare) == 1 and not explicit:
                    assign[in_names[0]].append(bare[0])
                else:
                    raise ValueError(
                        f"Cannot wire '{bare[0]}' into component '{comp_name}': '{comp_name}' "
                        f"({tox}) has {len(in_ops)} in ops: {in_names}. Name the target "
                        f"explicitly, e.g. \"to\": \"{comp_name}/{in_names[0]}\".")

        for n, srcs in assign.items():
            if len(srcs) > 1:
                raise ValueError(_WIRES.two_wires(
                    comp_name, f"In op '{n}'",
                    [{"label": _WIRES.label(s, origin.get((n, s), comp_name))} for s in srcs]))
        rows = []
        for d in in_ops:
            for src in assign[d["name"]]:
                resolved = self._resolve_palette_source(src, consumer=comp_name)
                # compinputs sources are sibling-relative to the comp's parent — strip a
                # same-container prefix (mirrors the .n inputs writer normalization).
                if resolved.startswith(container_name + "/"):
                    resolved = resolved[len(container_name) + 1:]
                rows.append((len(rows), resolved, d["name"], d["family"]))
                if (d["name"], src) in origin:
                    self._written_wires.add((origin[(d["name"], src)], src))
                else:
                    self._written_wires.add((bare_key, src))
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
        Container-qualified sources ('C/comp' from container-local connection
        expansion) resolve only when the qualified path EQUALS the comp's recorded
        rel_path (stamped in the pre-pass), so a plain op whose basename collides with a
        registered comp is never mis-rewritten to '<container>/<comp>/out1' (G3/G4).

        BUG-C FIX retained: in-design containers resolve via container_io_map.
        """
        entry = self.palette_io_map.get(source)
        if entry is None and "/" in source:
            # Container-qualified source ('C/fx' from container-local expansion): resolve
            # via the comp's RECORDED location, not a bare basename match — a plain op
            # whose name collides with a registered palette/external comp must not be
            # rewritten to '<container>/<comp>/out1' (G3/G4). rel_path is stamped in the
            # pre-pass to exactly the container-expanded form, so equality is precise.
            cand = self.palette_io_map.get(source.rsplit("/", 1)[-1])
            if cand is not None and cand.get("rel_path") == source:
                entry = cand
        if entry is not None:
            who = f"'{consumer}'" if consumer else "consumer"
            tox = entry.get("tox") or ""
            outputs = entry.get("outputs")
            if outputs is None:  # manifest unavailable / wrapper unresolved
                raise ValueError(entry.get("unavailable_message")
                                 or f"component '{source}' is wired but its interface is "
                                    f"unavailable at build time.")
            if not outputs:
                raise ValueError(
                    f"Cannot wire {who} from component '{source}': a component is never "
                    f"itself a data source, and '{source}' ({tox}) contains no out "
                    f"operators. Add an Out op inside the .tox, or remove this connection.")
            if entry.get("index_authority", True) or len(outputs) == 1:
                out_op = outputs[0]['name']
                resolved = f"{source}/{out_op}"
                self.log(f"    Resolved component source: {source} -> {resolved}")
                return resolved
            names = [d["name"] for d in outputs]
            raise ValueError(
                f"Cannot wire {who} from component '{source}': a component is never itself "
                f"a data source; reference its inner out op. '{source}' ({tox}) has "
                f"{len(names)} out ops: {names}. Use an explicit source, e.g. "
                f"\"from\": \"{source}/{names[0]}\".")

        # BUG-C: components the design defines itself. Their Out ops are known from the
        # design (primed before any op is written), but connector order is TD's
        # alphanumeric sort of the Out op names, so a bare source binds only a
        # single-output component — the same rule as the external_tox fix.
        design = self.design_comp_by_rel.get(source)
        if design is not None:
            return f"{source}/{self._design_single_output(design, source, consumer)}"

        self._check_explicit_component_output(source, consumer)
        return source

    def _check_explicit_component_output(self, source: str, consumer: str = None):
        """'<comp>/<op>' must name one of the component's Out ops: TouchDesigner drops any
        other wire at load, so the build would succeed and the connection be missing. Only a
        palette/external component at exactly that path with a known interface is judged."""
        comp, _, inner = source.rpartition("/")
        entry = self.palette_io_map.get(comp.rsplit("/", 1)[-1]) if comp else None
        if entry is None or entry.get("rel_path") != comp or entry.get("outputs") is None:
            return
        names = [d["name"] for d in entry["outputs"]]
        if inner in names:
            return
        who = f"'{consumer}'" if consumer else "consumer"
        fix = (f"Use \"from\": \"{comp}/{names[0]}\"." if names
               else f"'{comp}' has no Out ops, so nothing can be wired from it.")
        raise ValueError(
            f"Cannot wire {who} from '{source}': component '{comp}' ({entry.get('tox') or ''}) "
            f"has no out op named '{inner}', so TouchDesigner would drop the wire. "
            f"Its out ops: {names}. {fix}")

    def _design_single_output(self, entry: dict, source: str, consumer: str = None) -> str:
        """The one Out op a bare reference to a design-defined component binds to, or a
        loud ValueError naming the candidates."""
        who = f"'{consumer}'" if consumer else "consumer"
        if entry.get("ambiguous"):
            raise ValueError(
                f"Cannot wire {who} from '{source}': more than one component in the design "
                f"is reachable by that name ({', '.join(entry['ambiguous'])}). Give the "
                f"components distinct names.")
        names = entry["out_names"]
        if len(names) == 1:
            self.log(f"    Resolved container source: {source} -> {source}/{names[0]}")
            return names[0]
        if not names:
            raise ValueError(
                f"Cannot wire {who} from component '{source}': a component is never itself "
                f"a data source, and '{source}' contains no Out operators. Add an Out op "
                f"inside '{source}' and wire from it, e.g. \"from\": \"{source}/out1\".")
        raise ValueError(
            f"Cannot wire {who} from component '{source}': a component is never itself a "
            f"data source; name its Out op. '{source}' has {len(names)} Out ops: {names}. "
            f"Use an explicit source, e.g. \"from\": \"{source}/{names[0]}\".")

    def _custom_pars(self, op: dict, name: str, td_type: str, params: dict):
        """Check an operator's custom parameters (customPars / custom_pars / customPages)
        with the rules td_validate shares (engine/core/custom_pars.py) and split their
        values out of `params` (a local copy). Returns (custom, params, value_lines):
        custom = (pars, pages) for _write_custom_parameters, or None. A malformed
        definition or value fails the build with td_validate's message; custom
        parameters on an operator that is not a COMP are a warning (no effect)."""
        if not _CUSTOM_PARS.has_custom_pars(op):
            return None, params, []
        pars, pages, problems = _CUSTOM_PARS.check_custom_pars(op, name)
        if problems:
            raise ValueError(" ".join(problems))
        entries, rest, problems = _CUSTOM_PARS.value_entries(pars, params, name)
        if problems:
            raise ValueError(" ".join(problems))
        if not td_type.startswith("COMP:"):
            self._warn(_CUSTOM_PARS.no_effect_message(name, td_type))
            return None, params, []
        lines = [_parm_line(code, mode, value, expr) for code, mode, value, expr in entries]
        return (pars, pages), rest, lines

    def _write_custom_parameters(self, comp_path: str, pars: list, pages: list):
        """Write a COMP's .cparm (custom parameter definitions) in TouchDesigner's own
        layout -- see engine/core/custom_pars.py for the format and its evidence."""
        self._write_file(f"{comp_path}.cparm", _CUSTOM_PARS.cparm_text(pars, pages))
        self.log(f"    Created custom parameters: {len(pars)} on {len(pages)} page(s)")

    # Internal name overrides - user name -> TD internal name (BUG-011 fix)
    # These are operators where the user-friendly name differs from TD's internal name
    INTERNAL_NAME_MAP = {
        "composite": "comp",  # Composite TOP internal name is "comp"
        "hsvadjust": "hsvadj",  # HSV Adjust TOP
        "audiospectrum": "audiospect",  # Audio Spectrum CHOP
        "audiodevicein": "audiodevin",  # Audio Device In CHOP
        "audiodeviceout": "audiodevout",  # Audio Device Out CHOP
        "audiooscillator": "audioosc",  # Audio Oscillator CHOP
        # POP operators whose TD .n token differs from the wiki/display-derived name
        # (BUG 1). Verified against a live TD save+expand of all 100 POPs: only these 7
        # differ; the rest match their basename. Without these, the builder writes e.g.
        # POP:pointgenerator and TD imports it as a base COMP (dropping numpoints).
        "pointgenerator": "pointgen",   # Point Generator POP
        "glsladvanced": "glsladv",      # GLSL Advanced POP
        "attributecombine": "attcombine",   # Attribute Combine POP
        "attributeconvert": "attconvert",   # Attribute Convert POP
        "lookupattribute": "lookupatt",     # Lookup Attribute POP
        "lookupchannel": "lookupchan",      # Lookup Channel POP
        "lookuptexture": "lookuptex",       # Lookup Texture POP
    }

    # Operators that exist in multiple families - require explicit family or alias
    # CRITICAL (7 families): null, select
    # HIGH (6 families): in, out, switch
    # MODERATE (4+ families): blend, merge, noise, transform, script, limit, text, sort, glsl
    # LOW (3 families): analyze, constant, level, math, lookup, cache, feedback, copy, delete, trail, etc.
    AMBIGUOUS_OPERATORS = {
        # Critical - exist in almost all families
        "null", "select",
        # High - 6 families
        "in", "out", "switch",
        # Moderate - 4-5 families
        "blend", "merge", "noise", "transform", "script", "limit", "text", "sort", "glsl", "cplusplus",
        # Common - 3 families
        "analyze", "constant", "level", "math", "lookup", "cache", "feedback", "copy", "delete",
        "trail", "convert", "circle", "line", "clip", "attribute", "reorder", "force",
        # 2 families but commonly confused
        "composite", "cross", "function", "grid", "pattern", "render", "slope", "sphere",
    }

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
        to the op's ``.n`` file.

        GROUNDING (the source fix): first consult the live-real ``build_token`` index
        (from the re-grounded ``operators.json``). When the op is grounded, return the
        captured live token directly -- this fixes BOTH the abbreviation mismatches
        (Camera ``COMP:camera`` -> ``COMP:cam``) and the wrong-family mismatches
        (Add ``SOP:add`` -> ``TOP:add``, where ``OP_TYPE_MAP`` used to override the
        explicit family). Falls back to the legacy derivation when the op isn't grounded
        (e.g. operators.json predates re-grounding, or a brand-new op)."""
        grounded = self._grounded_build_token(op_type, explicit_family)
        if grounded:
            self.log(f"  _map_op_type: grounded '{op_type}'/{explicit_family} -> {grounded}")
            return grounded
        return self._map_op_type_raw(op_type, container_path, explicit_family)

    def _grounded_build_token(self, op_type: str, explicit_family: str = None):
        """Look up the live-real build token for (family, op_type) in the grounding index.
        Returns None when not grounded (index empty or op absent).

        This is the BUILD-TIME half of the grounding override: it rewrites the emitted
        .n token to the captured live token per op. The validation-side half —
        engine/validation/grounding_validator.py (GroundingValidator.ground_design /
        .validate) — reads the SAME KB source (KB/operators.json build_token) so the
        builder and td_validate agree on grounding by construction."""
        idx = _load_build_token_index()
        if not idx:
            return None
        fam = (explicit_family or "").upper()
        t = op_type.split(":", 1)[1] if ":" in op_type else op_type
        if not fam and ":" in op_type:
            fam = op_type.split(":", 1)[0].upper()
        if not fam:
            return None
        key = _alnum(t)
        hit = idx.get((fam, key))
        if hit:
            return hit
        # OPType-style types carry the family as a suffix ("renameCHOP"); the
        # grounding aliases are family-stripped, so retry without it. Otherwise
        # the lookup misses and the legacy map emits an invalid .n token
        # (proven live: type "renameCHOP" imported as a baseCOMP placeholder).
        if key.endswith(fam.lower()) and len(key) > len(fam):
            return idx.get((fam, key[: -len(fam)]))
        return None

    def _map_op_type_raw(self, op_type: str, container_path: str, explicit_family: str = None) -> str:
        """Legacy wiki-display-derived resolver (INTERNAL_NAME_MAP + OP_TYPE_MAP + family
        inference). Used as the fallback when grounding has no entry for the op."""
        families = ["CHOP", "TOP", "SOP", "DAT", "COMP", "MAT", "POP"]

        self.log(f"  _map_op_type: input='{op_type}' family='{explicit_family}'")

        # Normalize input: strip whitespace and convert "Audio Device In" to "audiodevicein"
        op_type_normalized = op_type.replace(" ", "").replace("_", "").strip()

        # Already in FAMILY:type format - return as-is
        for family in families:
            if op_type.upper().startswith(f"{family}:"):
                # Already formatted, just normalize case: "chop:noise" -> "CHOP:noise"
                result = f"{family}:{op_type[len(family)+1:]}"
                self.log(f"  _map_op_type: already formatted -> {result}")
                return result

        op_lower = op_type.lower()
        op_normalized_lower = op_type_normalized.lower()

        # PRIORITY 1: Explicit family OVERRIDES OP_TYPE_MAP for ambiguous operators
        # This fixes: {"type": "noise", "family": "CHOP"} -> CHOP:noise (not TOP:noise)
        # BUG 1: also override whenever family is POP. OP_TYPE_MAP has ZERO POP entries, so
        # a POP basename that collides with a mapped SOP/TOP (box/tube/point/particle ->
        # SOP:box ...) would otherwise mis-resolve to the wrong family despite family:"POP".
        if explicit_family and (
            op_lower in self.AMBIGUOUS_OPERATORS
            or op_normalized_lower in self.AMBIGUOUS_OPERATORS
            or explicit_family.upper() == "POP"
        ):
            family_upper = explicit_family.upper()
            # BUG-011 FIX: Use internal name if different from user name
            internal_name = self.INTERNAL_NAME_MAP.get(op_lower, op_type)
            self.log(f"  Using explicit family {family_upper} for operator '{op_type}' -> {internal_name}")
            return f"{family_upper}:{internal_name}"

        # PRIORITY 2: Direct lookup in OP_TYPE_MAP
        if op_type in OP_TYPE_MAP:
            mapped = OP_TYPE_MAP[op_type]
            mapped_family = mapped.split(":")[0]
            self.log(f"  _map_op_type: found in OP_TYPE_MAP -> {mapped}")
            # Warn if ambiguous operator used without explicit family
            if op_lower in self.AMBIGUOUS_OPERATORS and not explicit_family:
                self.log(f"  [WARN] '{op_type}' exists in multiple families - defaulting to {mapped_family}")
                self.log(f"         Add 'family' field to specify: CHOP, TOP, SOP, or DAT")
            # Warn if user provided conflicting family for non-ambiguous operator
            elif explicit_family and explicit_family.upper() != mapped_family:
                self.log(f"  [WARN] '{op_type}' only exists as {mapped_family}, ignoring family='{explicit_family}'")
            return mapped

        # Try lowercase
        if op_lower in OP_TYPE_MAP:
            mapped = OP_TYPE_MAP[op_lower]
            mapped_family = mapped.split(":")[0]
            self.log(f"  _map_op_type: found lowercase in OP_TYPE_MAP -> {mapped}")
            # Warn if ambiguous operator used without explicit family
            if op_lower in self.AMBIGUOUS_OPERATORS and not explicit_family:
                self.log(f"  [WARN] '{op_type}' exists in multiple families - defaulting to {mapped_family}")
                self.log(f"         Add 'family' field to specify: CHOP, TOP, SOP, or DAT")
            # Warn if user provided conflicting family for non-ambiguous operator
            elif explicit_family and explicit_family.upper() != mapped_family:
                self.log(f"  [WARN] '{op_type}' only exists as {mapped_family}, ignoring family='{explicit_family}'")
            return mapped

        # Try normalized (spaces/underscores removed): "Audio Device In" -> "audiodevicein"
        if op_normalized_lower in OP_TYPE_MAP:
            mapped = OP_TYPE_MAP[op_normalized_lower]
            mapped_family = mapped.split(":")[0]
            self.log(f"  _map_op_type: found normalized in OP_TYPE_MAP -> {mapped}")
            return mapped

        # PRIORITY 3: Explicit family for unknown operators (not in map)
        if explicit_family:
            family_upper = explicit_family.upper()
            # BUG-011 FIX: Use internal name if different from user name
            internal_name = self.INTERNAL_NAME_MAP.get(op_lower, op_type)
            self.log(f"  Using explicit family {family_upper} for unknown operator '{op_type}' -> {internal_name}")
            return f"{family_upper}:{internal_name}"

        # Handle combined format like "noiseCHOP", "levelTOP", "mathCHOP", etc.
        # Pattern: {operatorName}{FAMILY} -> FAMILY:{operatorName}
        for family in families:
            if op_type.upper().endswith(family):
                base_type = op_type[:-len(family)]
                if base_type:
                    return f"{family}:{base_type}"
            # Also check lowercase suffix (e.g., "noiseChop")
            if op_lower.endswith(family.lower()):
                base_type = op_type[:-len(family)]
                if base_type:
                    return f"{family}:{base_type}"

        # Infer family from container name
        container_name = container_path.split("/")[-1].lower()
        # BUG-011 FIX: Always use internal name for inferred/default cases
        internal_name = self.INTERNAL_NAME_MAP.get(op_lower, op_type)

        if "audio" in container_name:
            result = f"CHOP:{internal_name}"
            self.log(f"  _map_op_type: inferred from container 'audio' -> {result}")
            return result
        elif "particle" in container_name:
            result = f"TOP:{internal_name}"
            self.log(f"  _map_op_type: inferred from container 'particle' -> {result}")
            return result
        elif any(x in container_name for x in ["visual", "core", "ray", "glitch", "composite"]):
            result = f"TOP:{internal_name}"
            self.log(f"  _map_op_type: inferred from container name -> {result}")
            return result

        # Default to TOP -- warn loudly (logger.warning, not just verbose self.log):
        # an ungrounded type with no family silently becomes TOP:* here, which TD
        # imports as a base COMP when the token is wrong (the GAPS BUG-1 symptom).
        logger.warning(
            "_map_op_type: '%s' not grounded and not in OP_TYPE_MAP (no family given) - "
            "defaulting to TOP:%s; pass an explicit family to avoid this", op_type, internal_name)
        self.log(f"  [WARN] _map_op_type: '{op_type}' NOT FOUND in OP_TYPE_MAP - defaulting to TOP:{internal_name}")
        return f"TOP:{internal_name}"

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

    def _write_file(self, rel_path: str, content: str):
        """Write a file and add to TOC."""
        file_path = self.project_dir / rel_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding='utf-8', newline='\n')
        self.toc_entries.append(rel_path)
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

    def _write_binary_table(self, rel_path: str, rows: list):
        """Write a binary .table file for Table DAT in TD's native format.

        Format discovered from working TD files:
        - Header: "1\n*" + 3 padding bytes + 4 uint32 fields (unknown1, rows, cols, unknown2)
        - Cell data: For each cell: type(4 bytes) + length(1 byte) + content + padding(3 bytes)
        """
        import struct

        file_path = self.project_dir / rel_path
        file_path.parent.mkdir(parents=True, exist_ok=True)

        # Ensure rows is 2D list
        if not rows:
            rows = [[""]]
        if not isinstance(rows[0], list):
            rows = [[str(cell) for cell in rows]]

        num_rows = len(rows)
        num_cols = max(len(row) for row in rows) if rows else 1

        # Build cell data
        cell_data = bytearray()
        for row in rows:
            for col_idx in range(num_cols):
                cell = str(row[col_idx]) if col_idx < len(row) else ""
                cell_bytes = cell.encode('utf-8')
                cell_len = len(cell_bytes)

                # Cell type (2 = string), then length byte, then string, then 3-byte padding
                cell_data.extend(struct.pack('<I', 2))  # type = 2 (string)
                cell_data.append(cell_len)  # length byte
                cell_data.extend(cell_bytes)  # string content
                # TD uses 3-byte padding after each cell content
                cell_data.extend(b'\x00\x00\x00')

        # Build header: "1\n*" + 3 padding + 4 uint32 fields
        header = bytearray()
        header.extend(b'1\n*')  # Version line with binary marker
        header.extend(b'\x00\x00\x00')  # 3 padding bytes to 4-byte align
        header.extend(struct.pack('<I', 1))  # Unknown field = 1
        header.extend(struct.pack('<I', num_rows))
        header.extend(struct.pack('<I', num_cols))
        header.extend(struct.pack('<I', 0))  # Unknown field = 0

        # Write binary file
        with open(file_path, 'wb') as f:
            f.write(header)
            f.write(cell_data)

        self.toc_entries.append(rel_path)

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

        file_path = self.project_dir / rel_path
        file_path.parent.mkdir(parents=True, exist_ok=True)

        content_bytes = content.encode('utf-8')

        # Build binary data
        header = b"2\n*"
        metadata = struct.pack('>5I', 1, 1, 1, 1, 2)
        length_bytes = struct.pack('>I', len(content_bytes))

        with open(file_path, 'wb') as f:
            f.write(header)
            f.write(metadata)
            f.write(length_bytes)
            f.write(content_bytes)

        self.toc_entries.append(rel_path)
        self.log(f"    Wrote binary .text file: {rel_path} ({len(content_bytes)} bytes)")

    def _write_toc(self, project_name: str) -> Path:
        """Write TOC file with correct ordering."""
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
        toc_path.write_text(toc_content, encoding='utf-8', newline='\n')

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

        # The previous .toe is set aside (kept under Backup/ if it was opened and saved
        # since the builder wrote it) and put back if the collapse does not produce one.
        guard = self._guard(toe_path.name)
        token = guard.set_aside(toe_path.name)
        made = None
        try:
            made = self._run_toecollapse(toecollapse, project_name, toe_path)
        finally:
            if made:
                guard.settle(token, toe_path.name)
            else:
                guard.restore(token)
        return made

    def _run_toecollapse(self, toecollapse, project_name: str, toe_path: Path) -> Optional[Path]:
        # Pass the .toc file path, not the .dir directory
        toc_path = self.output_dir / f"{project_name}.toe.toc"
        result = subprocess.run(
            [str(toecollapse), str(toc_path)],
            capture_output=True,
            text=True
        )

        # Check for subprocess errors
        if result.returncode != 0:
            self.log(f"[ERROR] toecollapse failed with return code {result.returncode}")
            if result.stderr:
                self.log(f"  stderr: {result.stderr}")
            return None

        if toe_path.exists() and toe_path.stat().st_size > 100:
            return toe_path
        else:
            self.log(f"[ERROR] Collapse failed: {result.stderr}")
            return None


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
