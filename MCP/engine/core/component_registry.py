"""The component registry td_validate and td_build_project both read.

Shipped ``KB/palette_components.json`` merged with the user registry
(``paths.user_components_path()``; directory overridable via ``TD_BUILDER_USER_DIR``),
user entries winning per component name. The builder
(``toe_builder_bridge._load_palette_components``) and the validator (``FormatConverter``,
``ComponentSourceValidator``) call the same functions here, so a component the build
accepts is a component validation knows, with the same In/Out ops in the same order.

Pure standard library: importable from the engine and from server_core alike (it never
imports either). ``paths`` is imported lazily, only when no explicit files are given.

A damaged entry never fails a build or a validation: it is left out of the merge and
recorded under ``"skipped"`` (name -> reason), so a design that uses it gets the clean
unknown-component error saying why. When TouchDesigner ships a component of that name, that
one is loaded and ``registry_notes`` says so; a user file nobody can read is kept under
``"unreadable"`` for the same two sentences.

An entry is a copy of what a ``.tox`` held when it was registered. ``file_stamp`` keeps what
that file was (``"file"``), and ``registry_notes`` says when it has changed or is gone.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

_CONNECTOR_KEYS = (("inputs", "in_op"), ("outputs", "out_op"))


def _file_sig(path) -> tuple:
    """(path, mtime_ns, size), or (path, None, None) when absent or unreadable."""
    try:
        st = Path(path).stat()
        return (str(path), st.st_mtime_ns, st.st_size)
    except (OSError, TypeError, ValueError):
        return (str(path), None, None)


def _as_index(value):
    """A connector index as an int: an int (not a bool), or a string of digits such as
    "1". Anything else (None, "one", 1.5, True) is None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def entry_problem(spec) -> Optional[str]:
    """Why one registry entry cannot be used, or None when it can.

    Guards what connector resolution relies on: the entry is an object; ``inputs`` and
    ``outputs`` are lists of objects, each with an integer ``index`` (a digit string such
    as "1" counts as 1); ``harvest``, when present, is an object."""
    if not isinstance(spec, dict):
        return "the entry is not an object"
    for key, op_key in _CONNECTOR_KEYS:
        items = spec.get(key)
        if items is None:
            continue
        if not isinstance(items, list) or not all(isinstance(it, dict) for it in items):
            return f"'{key}' must be a list of {{index, {op_key}, family}} objects"
        for it in items:
            if _as_index(it.get("index")) is None:
                return (f"'{key}' entry {it.get(op_key)!r} has index {it.get('index')!r}; "
                        f"each connector needs a whole-number index")
    harvest = spec.get("harvest")
    if harvest is not None and not isinstance(harvest, dict):
        return "'harvest' must be an object"
    return None


def _normalized(spec: dict) -> dict:
    """A copy of a usable entry with every connector index an int ("1" -> 1)."""
    out = dict(spec)
    for key, _ in _CONNECTOR_KEYS:
        if isinstance(spec.get(key), list):
            out[key] = [dict(it, index=_as_index(it.get("index"))) for it in spec[key]]
    return out


def merge_registries(shipped: Any, user: Any = None) -> Dict[str, Any]:
    """Merge a shipped and a user registry document (parsed JSON). Returns a FRESH dict
    (the inputs are never mutated) with ``components`` (user wins per name) and
    ``skipped`` (name -> reason for every entry left out)."""
    merged: Dict[str, Any] = dict(shipped) if isinstance(shipped, dict) else {}
    components: Dict[str, Any] = {}
    skipped: Dict[str, str] = {}
    for doc, origin in ((shipped, "shipped"), (user, "user")):
        comps = doc.get("components") if isinstance(doc, dict) else None
        if not isinstance(comps, dict):
            continue
        for name, spec in comps.items():
            problem = entry_problem(spec)
            if problem:
                skipped[name] = f"its {origin} registry entry is damaged: {problem}"
                logger.warning("component registry: skipping %s entry %r (%s)",
                               origin, name, problem)
                continue
            components[name] = _normalized(spec)
            skipped.pop(name, None)
    merged["components"] = components
    merged["skipped"] = skipped
    return merged


def _read_json(path) -> Any:
    with open(path, "r", encoding="utf-8-sig") as f:    # an editor may put a mark first
        return json.load(f)


def read_registry(shipped_path, user_path=None) -> Dict[str, Any]:
    """Read and merge the two registry files. An absent or unreadable shipped file gives
    an empty registry; an absent user file is the normal fresh-install case; a damaged
    user file is ignored with a warning (the shipped registry still works)."""
    try:
        shipped = _read_json(shipped_path)
    except Exception as e:  # noqa: BLE001 - a registry must never fail a build
        logger.warning("palette_components.json not loaded (%s); palette field disabled", e)
        shipped = {"components": {}}
    user, unreadable = None, None
    if user_path is not None and _file_sig(user_path)[1] is not None:
        try:
            user = _read_json(user_path)
            if not isinstance(user.get("components") if isinstance(user, dict) else None, dict):
                raise ValueError('missing/invalid top-level "components" object')
        except Exception as e:  # noqa: BLE001
            logger.warning("user component registry %s not loaded (%s); using shipped "
                           "registry only", user_path, e)
            user, unreadable = None, f"{user_path}: {e}"
    merged = merge_registries(shipped, user)
    if unreadable:
        merged["unreadable"] = unreadable
    if user:
        overrides = sorted(set(user["components"]) & set((shipped or {}).get("components") or {}))
        if overrides:
            logger.info("user registry overrides %d shipped component(s): %s",
                        len(overrides), overrides)
    return merged


def default_paths():
    """(shipped registry file, user registry file) from the repo-root ``paths`` module,
    resolved at call time so TD_BUILDER_USER_DIR changes are honoured."""
    from paths import KB_PALETTE_COMPONENTS, user_components_path  # lazy: see module doc
    return KB_PALETTE_COMPONENTS, user_components_path()


_CACHE: Dict[tuple, Dict[str, Any]] = {}


def load_registry(shipped_path=None, user_path=None) -> Dict[str, Any]:
    """The merged registry, cached on (path, mtime_ns, size) of both files: a component
    registered while the server runs is seen on the next call, with no restart. With no
    arguments the files come from ``paths`` (shipped KB + the user's registry)."""
    if shipped_path is None:
        try:
            shipped_path, default_user = default_paths()
        except ImportError:
            return {"components": {}, "skipped": {}}
        if user_path is None:
            user_path = default_user
    key = (_file_sig(shipped_path), _file_sig(user_path) if user_path is not None else None)
    hit = _CACHE.get(key)
    if hit is None:
        hit = read_registry(shipped_path, user_path)
        _CACHE.clear()  # one live registry at a time; old keys are stale
        _CACHE[key] = hit
    return hit


def connectors(spec: dict) -> Dict[str, Any]:
    """A registered component's In and Out ops, each ``{"name", "family"}`` in connector
    index order, and whether that order is connector truth (``index_authority``).

    Live-harvested entries (shipped) are index truth, so a bare wire may bind connector
    0; entries stamped ``harvest.method == "offline_manifest"`` (user registrations) are
    name authority only, so a bare wire binds only a single-connector component. An
    absent stamp counts as index truth."""
    def side(key, op_key):
        items = sorted(spec.get(key) or [], key=lambda it: _as_index(it.get("index")) or 0)
        return [{"name": it.get(op_key), "family": it.get("family", "") or ""} for it in items]

    method = (spec.get("harvest") or {}).get("method", "")
    return {
        "inputs": side("inputs", "in_op"),
        "outputs": side("outputs", "out_op"),
        "index_authority": method != "offline_manifest",
    }


def nearest_names(name: str, known, n: int = 5) -> List[str]:
    """Up to ``n`` registered names closest to ``name`` (case-insensitive)."""
    known = list(known)
    by_lower: Dict[str, str] = {}
    for k in known:
        by_lower.setdefault(str(k).lower(), k)
    hits = difflib.get_close_matches(str(name).lower(), list(by_lower), n=n, cutoff=0.5)
    found = [by_lower[h] for h in hits]
    low = str(name).lower()
    for k in sorted(known, key=lambda s: str(s).lower()):  # substring fallback
        if len(found) >= n:
            break
        if low and k not in found and (low in str(k).lower() or str(k).lower() in low):
            found.append(k)
    return found[:n]


def palette_name(word, registry: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """The registered component ``word`` names, in its own letter case, or None. For a
    design that writes a palette name as an operator type (ticket 251): a component is
    asked for with ``"palette"``. ``registry``: ``load_registry()`` when left out."""
    try:
        comps = (load_registry() if registry is None else registry).get("components") or {}
    except Exception:  # noqa: BLE001 -- advice only: no registry, no palette name
        return None
    low = str(word or "").strip().lower()
    return next((k for k in comps if str(k).lower() == low), None) if low else None


def unknown_component_message(name: str, registry: Dict[str, Any], node: str = None) -> str:
    """The one error text for a palette name the registry does not have."""
    comps = registry.get("components") or {}
    where = f" on '{node}'" if node and node != name else ""
    near = nearest_names(name, comps)
    msg = (f"Unknown palette component '{name}'{where}: no shipped or registered component "
           f"has that name ({len(comps)} known).")
    skipped = (registry.get("skipped") or {}).get(name)
    if skipped:
        msg += f" A component of that name was left out because {skipped}; re-register it."
    elif registry.get("unreadable"):
        msg += f" {_not_readable(registry)}, so nothing registered there is known."
    if near:
        msg += f" Nearest names: {', '.join(near)}."
    msg += (" Use an exact name (case matters), register your .tox with register_component, "
            "or reference the file directly with 'external_tox'.")
    return msg


def _not_readable(registry: Dict[str, Any]) -> str:
    return f"The registry of your own components could not be read ({registry['unreadable']})"


def file_stamp(path) -> Optional[Dict[str, Any]]:
    """What the file of an entry was when it was registered: its size, its time and what is
    in it. None for a folder and for a file that cannot be read."""
    try:
        path = Path(path)
        if not path.is_file():
            return None
        return {"size": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    except (OSError, ValueError):
        return None


def _changed(path: Path, stamp) -> bool:
    """Whether the file is another one than ``stamp`` was taken from. A copy with a new time
    is the same file; an entry without a stamp (registered before there was one) says
    nothing."""
    if not isinstance(stamp, dict) or not isinstance(stamp.get("size"), int):
        return False
    now = path.stat()
    if now.st_size != stamp["size"]:
        return True
    return now.st_mtime_ns != stamp.get("mtime_ns") and bool(stamp.get("sha256")) \
        and (file_stamp(path) or stamp)["sha256"] != stamp["sha256"]


def _file_of(spec: dict) -> Optional[Path]:
    """The file an entry loads, when its place is known here: an absolute path, or one in the
    user's palette folder when it is certain which folder that is. None for a component
    TouchDesigner ships, and for a relative path, which begins at the project that is
    built."""
    source, tox = spec.get("source", "derivative"), str(spec.get("tox_path") or "")
    if source == "project" and Path(tox).is_absolute():
        return Path(tox)
    if source == "user" and tox:
        try:
            from paths import user_palette_dir_info  # lazy: see module doc
            root, doubt = user_palette_dir_info()
        except (ImportError, OSError):
            return None
        return root / tox if doubt is None and root.is_dir() else None
    return None


def registry_notes(name: str, op_name: str, registry: Dict[str, Any]) -> List[str]:
    """What both tools warn of when a design loads the registered component ``name`` as
    ``op_name``: that another one is loaded than the user registered, or that the entry is
    older than its file (ticket 267). A warning, never a refusal: the file may be put back
    before the project is opened."""
    spec = (registry.get("components") or {}).get(name)
    if spec is None:
        return []
    what, notes = f"palette '{name}' as '{op_name}'", []
    skipped = (registry.get("skipped") or {}).get(name)
    if skipped:
        notes.append(f"{what}: the component you registered under that name was left out "
                     f"because {skipped}. The one TouchDesigner ships is loaded in its "
                     f"place. Register yours again (register_component).")
    elif registry.get("unreadable") and spec.get("source", "derivative") == "derivative":
        notes.append(f"{what}: {_not_readable(registry)}. If you registered one under that "
                     f"name, it is not used: the one TouchDesigner ships is loaded in its "
                     f"place. Correct that file, or register yours again.")
    try:
        path = _file_of(spec)
        if path is None:
            return notes
        shown = str(path).replace("\\", "/")
        if not path.is_file():
            notes.append(f"{what}: its file '{shown}' is not there. TouchDesigner leaves such "
                         f"a component empty and does not say so. Put the file back before "
                         f"the project is opened, or register it again from where it is now "
                         f"(register_component).")
        elif _changed(path, spec.get("file")):
            when = (spec.get("harvest") or {}).get("date")
            notes.append(f"{what}: its file '{shown}' has changed since it was registered"
                         f"{f' ({when})' if when else ''}. Its In and Out ops are taken from "
                         f"that registration, so a wire may name one the file no longer has. "
                         f"Register it again (register_component).")
    except OSError:             # a place that cannot be asked says nothing
        pass
    return notes


def palette_param_drop_message(component_name: str, op_name: str, dropped) -> str:
    """The one warning text for parameter values given on a palette reference, which the
    builder does not apply (shared by td_validate and the build)."""
    return (f"palette '{component_name}' as '{op_name}': parameter values "
            f"{sorted(dropped)} are NOT applied by the builder — the placeholder "
            f"loads the component's .tox at open time with its saved defaults. "
            f"Set them after the build (e.g. update_td_node_parameters), by menu "
            f"TOKEN for menu parameters.")


RegistryProvider = Callable[[], Dict[str, Any]]
