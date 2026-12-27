"""
Parameter Name Resolver for TouchDesigner Builder.

This module resolves user-friendly parameter names to TD internal names
using the KB data as source of truth.

The name step itself (the alias table, the KB-derived name map, resolve_param_name)
lives in the engine since ticket 104: MCP/engine/core/param_names.py, where a check of
a design reads it too. This module keeps its public names and asks the engine. The
menu value map and resolve_menu_value are still here.

Author: TERRY (Tool Manager)
Date: 2024-12-23
Purpose: Fix BUG-001 by auto-generating correct param mappings from KB
"""

import re
from pathlib import Path
from typing import Any, Optional, Dict

# Path to KB data.
#
# Resolution is delegated to the repo-level paths module — single source of
# truth for the alpha → enriched → legacy fallback chain. See paths.py at the
# repo root. The schemas across all three candidates are identical at the
# top level ({metadata, operators, classes, concepts, errors}), so a switch
# among them is path-only — no adapter needed.
import sys as _sys
# This module self-bootstraps `paths` onto sys.path so it stays importable even
# when loaded before MCP/bootstrap.py runs (e.g. a direct pytest of this module,
# or any future import-order change). It must derive the root with a literal
# parents[] walk here -- `paths` isn't importable yet (chicken-and-egg), so we
# cannot `from paths import REPO_ROOT` for the value. Depth is 4 hops:
# execution/ -> meta_agentic/ -> server_core/ -> MCP/ -> repo root.
_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_REPO_ROOT))
from paths import kb_operators_path as _kb_operators_path  # noqa: E402

KB_PATH = _kb_operators_path()

# Cache for loaded KB data
_kb_cache: Optional[Dict] = None


def _load_kb() -> Dict:
    """Load the knowledge base data: the one parsed copy the name step reads too
    (core/param_names.load_kb)."""
    global _kb_cache
    if _kb_cache is None:
        _kb_cache = _engine_names().load_kb(KB_PATH)
    return _kb_cache


# Ticket 100: the parameters the KB in use lists per operator, keyed by build token, each
# with its declared default (ticket 128 reads the default).
_pars_by_token: Dict[str, Dict[str, Any]] = {}
_pars_from: Optional[Dict] = None


def _kb_pars(build_token: str) -> Dict[str, Any]:
    """{code: declared default} of the operator whose `build_token` is `build_token`
    ("POP:sphere") in the KB in use, the KB the names are resolved with; empty when the
    KB does not know it or no KB can be read."""
    global _pars_by_token, _pars_from
    try:
        kb = _load_kb()
    except (OSError, ValueError):
        return {}
    if _pars_from is not kb:
        _pars_by_token = {
            o["build_token"]: {p["code"]: p.get("default")
                               for p in o.get("parameters", []) or [] if p.get("code")}
            for o in kb.get("operators", []) or [] if o.get("build_token")}
        _pars_from = kb
    return _pars_by_token.get(build_token, {})


def kb_lists_parameter(build_token: str, code: str) -> bool:
    """True when the KB in use lists parameter `code` on the operator whose `build_token`
    is `build_token`. False when no KB can be read."""
    return code in _kb_pars(build_token)


def kb_parameter_default(build_token: str, code: str) -> Any:
    """The declared default the KB in use gives parameter `code` of that operator, or
    None when it lists none or no KB can be read."""
    return _kb_pars(build_token).get(code)


def _get_operator_short_name(op_name: str) -> str:
    """Get short operator name (e.g., 'LFO CHOP' -> 'lfo')."""
    name = re.sub(r'\s*(CHOP|TOP|SOP|DAT|COMP|MAT|POP)$', '', op_name, flags=re.IGNORECASE)
    return name.lower().replace(' ', '_').replace('-', '_')


# ============================================================================
# THE NAME STEP
# The alias table (USER_FRIENDLY_ALIASES), the KB-derived name map and
# resolve_param_name live in the engine: MCP/engine/core/param_names.py (ticket
# 104). The names below are the ones this module always had; each asks the engine.
# ============================================================================

_engine_modules: Dict[str, Any] = {}


def _engine_names():
    """The engine's core/param_names.py."""
    return engine_module("param_names", "resolve_param_name")


def engine_module(name: str, probe: str):
    """The engine's core/<name>.py, known by its attribute ``probe``: the module the builder
    already holds (toe_builder_bridge._import_engine_core), else found the way the builder
    finds an engine module -- as ``core.<name>``, or by file path under the package name
    ``td_builder_core`` when no engine ``core`` is importable. For the modules the builder
    imports itself: this one and output_guard.py."""
    if name not in _engine_modules:
        import importlib
        import importlib.util
        mod = None
        for package in ("core", "td_builder_core"):
            held = _sys.modules.get(f"{package}.{name}")
            if held is not None and hasattr(held, probe):
                mod = held
                break
        if mod is None:
            try:
                mod = importlib.import_module(f"core.{name}")
                if not hasattr(mod, probe):
                    mod = None
            except Exception:  # noqa: BLE001 -- no engine on the path, or a foreign 'core'
                mod = None
        if mod is None:
            alias = "td_builder_core"
            if alias not in _sys.modules:
                folder = Path(__file__).resolve().parents[3] / "engine" / "core"
                spec = importlib.util.spec_from_file_location(
                    alias, str(folder / "__init__.py"),
                    submodule_search_locations=[str(folder)])
                pkg = importlib.util.module_from_spec(spec)
                _sys.modules[alias] = pkg
                try:
                    spec.loader.exec_module(pkg)
                except BaseException:
                    _sys.modules.pop(alias, None)
                    raise
            mod = importlib.import_module(f"{alias}.{name}")
        _engine_modules[name] = mod
    return _engine_modules[name]


def __getattr__(name):
    """USER_FRIENDLY_ALIASES: the engine's table, under the name it always had here."""
    if name == "USER_FRIENDLY_ALIASES":
        return _engine_names().USER_FRIENDLY_ALIASES
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def resolve_param_name(op_type: str, op_family: str, user_param: str) -> str:
    """
    Resolve a user-provided parameter name to TD internal name, as given where it leads to
    none or to several (the engine's core/param_names.lead).

    Args:
        op_type: Operator type (e.g., "lfo", "level", "noise")
        op_family: Operator family (e.g., "CHOP", "TOP", "SOP")
        user_param: User-provided parameter name

    Returns:
        TD internal parameter name

    Examples:
        >>> resolve_param_name("lfo", "CHOP", "freq")
        'frequency'
        >>> resolve_param_name("level", "TOP", "brightness")
        'brightness1'
        >>> resolve_param_name("noise", "TOP", "amplitude")
        'amp'
    """
    return _engine_names().resolve_param_name(op_type, op_family, user_param)


# The engine's name step asked with this function knows its own (param_names.name_step).
resolve_param_name.asks_the_engine = True


def get_all_aliases(op_type: str, op_family: str) -> Dict[str, str]:
    """
    Get all parameter aliases for an operator.

    Returns combined dict of user-friendly aliases and KB-derived mappings.
    """
    return _engine_names().get_all_aliases(op_type, op_family)


# ============================================================================
# MENU VALUE MAPPINGS
# For menu/enum parameters, TD expects string values not integers
# ============================================================================

MENU_VALUE_MAP = {
    # Composite operand - ONLY string aliases, integers pass through directly to TD
    # TD menu order: 0=add, 1=atop, 2=average, ... (integers work as-is)
    # BUG-005 FIX: Removed incorrect integer mappings that corrupted values
    # Each value is a word of the menu, on all eight TOPs with an "operand", and no word of
    # the menu becomes another one (ticket 320; the KB has no "mult", "diff", "max", "min").
    "operand": {
        # String aliases only - integers pass through
        "add": "add",
        "over": "over",
        "screen": "screen",
        "multiply": "multiply",
        "mult": "multiply",
        "subtract": "subtract",
        "difference": "difference",
        "diff": "difference",
        "atop": "atop",
        "inside": "inside",
        "outside": "outside",
        "max": "maximum",
        "min": "minimum",
        "average": "average",
        "xor": "xor",
        "under": "under",
        "softlight": "softlight",
        "soft_light": "softlight",
    },

    # LFO wavetype
    "wavetype": {
        0: "sin",
        1: "triangle",
        2: "square",
        3: "ramp",
        4: "pulse",
        "sin": "sin",
        "sine": "sin",
        "triangle": "triangle",
        "square": "square",
        "ramp": "ramp",
        "pulse": "pulse",
    },

    # Noise type
    "type": {
        "perlin": "perlin2d",
        "simplex": "simplex3d",
        "sparse": "sparse",
        "random": "random",
        "hermite": "hermite",
        "perlin2d": "perlin2d",
        "simplex3d": "simplex3d",
    },

    # Math CHOP combine
    "combine": {
        0: "off",
        1: "add",
        2: "subtract",
        3: "multiply",
        4: "divide",
        5: "average",
        6: "maximum",
        7: "minimum",
        "off": "off",
        "add": "add",
        "average": "average",
        "multiply": "multiply",
    },
}


def resolve_menu_value(param_name: str, value) -> str:
    """
    Resolve a menu parameter value to TD internal string.

    Args:
        param_name: Parameter name (e.g., "operand", "wavetype")
        value: User-provided value (int or string)

    Returns:
        TD internal menu value string
    """
    # Python booleans -> TD's canonical toggle literals: True -> "on", False ->
    # "off". TD's loader actually accepts "on"/"off", "1"/"0" and even
    # "True"/"False" interchangeably for toggles, so this is output hygiene (match
    # what TD itself writes), NOT a correctness fix -- the real .parm corruption is
    # unquoted whitespace (core/parm_text.py), not the bool spelling. Handled
    # before the menu lookup so a bool never accidentally matches an int menu key
    # (False == 0, True == 1).
    if isinstance(value, bool):
        return "on" if value else "off"

    # (a list is no word of a menu: written as text, and the builder warns)
    if param_name not in MENU_VALUE_MAP or isinstance(value, (list, tuple)):
        return str(value)

    menu_map = MENU_VALUE_MAP[param_name]

    if value in menu_map:
        return menu_map[value]

    # Try lowercase string
    if isinstance(value, str) and value.lower() in menu_map:
        return menu_map[value.lower()]

    return str(value)


# ============================================================================
# TESTING / VALIDATION
# ============================================================================

def validate_known_issues():
    """Validate that known BUG-001 issues are fixed."""
    issues = []

    # Test LFO CHOP
    result = resolve_param_name("lfo", "CHOP", "freq")
    if result != "frequency":
        issues.append(f"LFO freq: expected 'frequency', got '{result}'")

    result = resolve_param_name("lfo", "CHOP", "type")
    if result != "wavetype":
        issues.append(f"LFO type: expected 'wavetype', got '{result}'")

    result = resolve_param_name("lfo", "CHOP", "amplitude")
    if result != "amp":
        issues.append(f"LFO amplitude: expected 'amp', got '{result}'")

    # Test Level TOP
    result = resolve_param_name("level", "TOP", "brightness")
    if result != "brightness1":
        issues.append(f"Level brightness: expected 'brightness1', got '{result}'")

    result = resolve_param_name("level", "TOP", "gamma")
    if result != "gamma1":
        issues.append(f"Level gamma: expected 'gamma1', got '{result}'")

    # Test Noise TOP
    result = resolve_param_name("noise", "TOP", "amplitude")
    if result != "amp":
        issues.append(f"Noise amplitude: expected 'amp', got '{result}'")

    result = resolve_param_name("noise", "TOP", "harmonics")
    if result != "harmon":
        issues.append(f"Noise harmonics: expected 'harmon', got '{result}'")

    return issues


if __name__ == "__main__":
    print("Validating parameter name resolution...")
    issues = validate_known_issues()

    if issues:
        print("\nISSUES FOUND:")
        for issue in issues:
            print(f"  - {issue}")
    else:
        print("\nAll validations passed!")

    # Show sample resolutions
    print("\nSample resolutions:")
    samples = [
        ("lfo", "CHOP", "freq"),
        ("lfo", "CHOP", "type"),
        ("lfo", "CHOP", "amplitude"),
        ("level", "TOP", "brightness"),
        ("level", "TOP", "gamma"),
        ("noise", "TOP", "amp"),
        ("transform", "TOP", "scale"),
        ("constant", "CHOP", "name0"),
    ]

    for op_type, family, param in samples:
        result = resolve_param_name(op_type, family, param)
        print(f"  {op_type}_{family.lower()}.{param} -> {result}")
