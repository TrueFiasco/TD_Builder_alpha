"""Component-Source Validator - the td_validate half of the BUG-3 wiring fix.

Invariant (BUG-3, evidence-driven): *a component is never itself a data source.* What a
component OUTPUTS lives on an inner ``out`` op, so a bare component name in a connection
SOURCE position can never bind — TD drops it silently at load. The builder enforces this at
build time (``toe_builder_bridge._resolve_palette_source`` resolves a bare component to its
single inner out op, or FAILS LOUD naming the candidate inner ops). This validator is the
static, pre-build half: it catches the same misuse at ``td_validate`` and reports it with
the SAME vocabulary and candidate list, so a design gets the fix hint before a build runs.

Policy (owner-set, W3a review) — judge a BARE component SOURCE against its REAL inner outs,
and prefer advisory over blocking so a VALID, buildable design is never rejected:
  * explicit inner ref (``comp/out1``)     → clean (no finding).
  * exactly ONE unambiguous output         → informational WARNING, design stays VALID. The
                                             build auto-resolves the bare source to its single
                                             output. The warning does NOT recommend rewriting
                                             to ``comp/out1`` — td_validate's reference stage
                                             currently rejects that inner-op path (from_builder
                                             flattens it away), so that advice would break a
                                             design that already validates (deferred follow-up).
  * ZERO, or AMBIGUOUS multi-output        → ERROR (the user must name ``comp/<out>``).
  * ``external_tox`` component             → its interface lives in an external .tox the
                                             build reads (toeexpand); td_validate cannot, so
                                             its wires draw one WARNING naming what was not
                                             checked, at every depth (the builder owns that
                                             fail-loud).
"Unambiguous" multi-output = a live-harvested ``palette`` entry whose connector order IS
index-truth (``harvest.method != "offline_manifest"`` → the builder binds index 0
deterministically). An in-design container or a name-authority registration has no
connector-truth ordering, so >1 output is genuinely ambiguous → ERROR.

WHAT COUNTS AS A BARE COMPONENT SOURCE (W3a re-review): a source is bare IFF its FULL
normalized identity (``_norm_identity``) EXACTLY matches a known TOP-LEVEL component keyed by
its own full identity. Matching the last path segment alone was WRONG — it mis-read an
explicit ``comp/out1`` (or a nested ``foo/mixer``) as a bare reference to a DIFFERENT
component that happened to be named ``out1``/``mixer``, hard-blocking a valid design. Keying
by identity (never basename) also keeps two same-basename components distinct.

NOT A SOURCE OF DATA AT ALL: the parent wire of two objects or two panels (ticket 231). The
converter names those in ``parent_wires``, by the rule the build uses (core/wires.py
``parent_link``), and this stage leaves them out. It warns about one that may have been
meant for data: an In or Out op beside it stays without a wire (``no_data``).

CRITICAL (fixed in W3a review): a bare-COMP source's inner ops are only visible when the
DESIGN is present. ``FormatConverter.from_builder`` FLATTENS a container's inner ops away
before this stage runs on the shipped ``td_validate`` path, which used to make every
in-design COMP look like it had ZERO outs → false ERROR on valid designs. from_builder now
stashes each component's interface on ``Operator.custom_data['component_io']``, read by the
TDNetwork branch here, so the judgement sees the real outs.

BEYOND BARE SOURCES (palette and external_tox components; the inside of a COMP the design
defines stays the reference stage's, PR #57):
  * explicit source ``comp/<op>``  → must be one of the component's Out ops;
  * target ``comp/<op>``           → must be one of its In ops;
  * bare target ``comp``           → fills the unclaimed In ops in connector order (index
                                     truth) or binds only a single-In component (name
                                     authority) — the builder's _write_palette_network_file
                                     rule, in its words;
  * an unknown palette name        → ERROR with the nearest names (the build refuses it,
                                     wired or not);
  * parameter values on a palette  → WARNING: the builder does not apply them.
  * ... on an ``external_tox``     → WARNING: the file's saved values replace them (which ones,
                                     core/loaded_component.py; ticket 264), and the same for
                                     a COMP that names the file in its own ``externaltox``.
  * a registration older than its file, or left out → WARNING, the build's own
                                     (core/component_registry.py ``registry_notes``).
  * a COMP one of its own parameters fills (``externaltox``, ``clone``), at any depth → one
    WARNING for the wires out of it, the build's own (core/wires.py ``not_checked``).
Those hold at every depth, as in the build (ticket 217): a reference inside a component is
judged by them too, with the path the build gives it as the location
(``FormatConverter.from_builder`` keeps them as ``nested_palettes``). Its wires are judged
by the converter, at every depth, by the build's rules (core/wires.py).

REGISTRY: the merged shipped + user registry (``core.component_registry``), the same merge
the builder reads, re-read whenever either file changes — so a component registered while the
server runs is known to the next validation. Never the dev corpus. The TDNetwork path reads
the interface the converter resolved (``custom_data['component_interface']``); the
builder-dict path resolves it here. ``palette_components_path`` pins one registry file.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).parent.parent))

from core import design as _design  # noqa: E402
from core import loaded_component as _loaded  # noqa: E402
from core.component_registry import (  # noqa: E402
    connectors, load_registry, palette_param_drop_message, registry_notes,
    unknown_component_message)
from core.models import StageReport, TDNetwork, ValidationError  # noqa: E402
from core.wires import (  # noqa: E402
    below_root, connection_place, into_loaded, loaded_end, node_at, out_of_loaded,
    two_wires)

_OUT_ALNUM = "out"
_INPUT_CODES = {"no_inputs": "COMPONENT_HAS_NO_INPUTS", "unknown": "UNKNOWN_COMPONENT_INPUT",
                "too_many": "TOO_MANY_COMPONENT_INPUTS", "ambiguous": "AMBIGUOUS_COMPONENT_INPUT"}


def _alnum(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _is_out_op(op: dict) -> bool:
    """An inner op that is an Out operator (its short type is 'out', any family)."""
    t = str(op.get("type") or "")
    t = t.split(":", 1)[1] if ":" in t else t
    return _alnum(t) == _OUT_ALNUM


def _is_in_op(op: dict) -> bool:
    t = str(op.get("type") or "")
    t = t.split(":", 1)[1] if ":" in t else t
    return _alnum(t) == "in"


def _norm_identity(path, root: str) -> str:
    """See ComponentSourceValidator._norm_identity."""
    return "/".join(below_root([s for s in str(path or "").split("/") if s], (), own=root))


def _default_palette_components() -> _Path:
    """Repo-root/KB/palette_components.json via the canonical ``paths`` module (honors the
    ``TD_BUILDER_ROOT`` relocation knob). ``paths`` is imported lazily (call-time) so this
    validation module carries no import-time dependency on the repo-root module -- the repo
    root is on sys.path by the time a validator is constructed."""
    from paths import KB_PALETTE_COMPONENTS  # lazy -- see docstring
    return KB_PALETTE_COMPONENTS


class ComponentSourceValidator:
    def __init__(self, palette_components_path: _Path | None = None, component_registry=None):
        """``palette_components_path`` pins one registry file (tests); otherwise
        ``component_registry`` (a zero-argument callable returning the merged registry) or,
        by default, the shipped + user merge the builder reads."""
        if palette_components_path is not None:
            pinned = _Path(palette_components_path)
            self._registry_source = lambda: load_registry(pinned, None)
        else:
            self._registry_source = component_registry or load_registry
        self._doc_cache = None

    def _doc(self) -> dict:
        if self._doc_cache is None:
            try:
                self._doc_cache = self._registry_source() or {}
            except Exception:  # noqa: BLE001 - an unreadable registry knows nothing
                self._doc_cache = {}
        return self._doc_cache

    @property
    def _registry(self) -> dict:
        return self._doc().get("components") or {}

    # -- registry resolution (the builder's own: core.component_registry.connectors) --
    def _palette_out_info(self, component_name: str):
        """(-> out_op names, index_authority) for a registered palette component, or None
        if the name isn't registered."""
        spec = self._registry.get(component_name)
        if spec is None:
            return None
        io = connectors(spec)
        return [o["name"] for o in io["outputs"]], io["index_authority"]

    def _interface(self, desc: dict, name: str) -> dict:
        """A component descriptor resolved to its connectors (see
        FormatConverter._component_interface, which does the same for the TDNetwork path)."""
        kind = desc.get("kind")
        if kind == "palette":
            pal = desc.get("palette")
            spec = self._registry.get(pal)
            base = {"kind": "palette", "palette": pal,
                    "dropped_params": desc.get("dropped_params") or []}
            if spec is None:
                return {**base, "known": False,
                        "unknown_message": unknown_component_message(pal, self._doc(), name)}
            return {**base, "known": True, "notes": registry_notes(pal, name, self._doc()),
                    "tox": str(spec.get("tox_path") or f"{pal}.tox").replace("\\", "/"),
                    **connectors(spec)}
        if kind == "external_tox":
            return {"kind": "external_tox", "known": False, "tox": desc.get("tox") or "",
                    "link_off": bool(desc.get("link_off")),
                    "dropped_params": desc.get("dropped_params") or [],
                    "undeclared": desc.get("undeclared") or []}
        return {"kind": "comp", "known": True, "index_authority": False,
                "inputs": [{"name": n, "family": ""} for n in desc.get("in_ops") or [] if n],
                "outputs": [{"name": n, "family": ""} for n in desc.get("out_ops") or [] if n]}

    # -- input extraction --------------------------------------------------
    def _components_and_connections(self, network_json):
        """Return (components: identity -> interface, connections: [(src, dst)]), both ends
        normalized identities.

        Both the builder-dict form and a converted TDNetwork carry the FULL component
        interface: the dict form still has the inner ops inline; `from_builder` flattens them
        away, so it stashes each component's interface on `Operator.custom_data`
        (`component_io`, resolved as `component_interface`) — which is what we read here.
        Without that stash a bare-COMP source looks like it has zero out ops and this stage
        would false-reject a valid, buildable design (the builder auto-resolves it)."""
        components: dict[str, dict] = {}
        connections: list[tuple[str, str]] = []

        if isinstance(network_json, TDNetwork):
            root = (network_json.metadata.root_comp or "").strip("/")
            for op in network_json.operators:
                cd = getattr(op, "custom_data", None) or {}
                cio = cd.get("component_io")
                if not cio:
                    continue
                # key by FULL normalized IDENTITY, never basename: two same-basename comps at
                # different paths stay distinct, and an explicit inner ref can never collide
                # with a same-named component (a comp literally called 'out1').
                ident = self._norm_identity(op.path, root)
                if ident not in components:
                    components[ident] = cd.get("component_interface") or self._interface(cio, op.name)

            for c in network_json.connections:
                connections.append((self._norm_identity(c.source, root),
                                    self._norm_identity(c.target, root)))
            return components, connections

        # builder-dict form: the TOP-LEVEL operators/containers ARE the components (a nested
        # op is a component's interface, not a separate component — matches the TDNetwork
        # stash, which only carries top-level ops).
        root = str((network_json.get("metadata") or {}).get("root_comp") or "project1")
        for o in (list(network_json.get("operators") or []) + list(network_json.get("containers") or [])):
            if not isinstance(o, dict) or not o.get("name"):
                continue
            ident = self._norm_identity(o.get("path") or o["name"], root)
            if ident in components:
                continue
            if o.get("palette"):
                dropped = sorted({str(k) for key in ("parameters", "params", "expressions")
                                  if isinstance(o.get(key), dict) for k in o[key]})
                desc = {"kind": "palette", "palette": o["palette"], "dropped_params": dropped}
            elif _loaded.path_of(o):
                desc = self._loaded_desc(o)
            elif str(o.get("family") or "").upper() == "COMP":
                inner = [c for c in (o.get("operators") or o.get("children") or []) if isinstance(c, dict)]
                desc = {"kind": "comp",
                        "out_ops": [c.get("name") for c in inner if _is_out_op(c)],
                        "in_ops": [c.get("name") for c in inner if _is_in_op(c)]}
            else:
                continue
            components[ident] = self._interface(desc, o["name"])
        for c in (network_json.get("connections") or []):
            if isinstance(c, dict):
                connections.append((self._norm_identity(c.get("from") or c.get("source"), root),
                                    self._norm_identity(c.get("to") or c.get("target"), root)))
        return components, connections

    def _families(self, network_json) -> dict:
        """{identity: family} of the operators of a design, where the design says it."""
        if isinstance(network_json, TDNetwork):
            root = (network_json.metadata.root_comp or "").strip("/")
            return {self._norm_identity(op.path, root): getattr(op.family, "value", "")
                    for op in network_json.operators}
        root = str((network_json.get("metadata") or {}).get("root_comp") or "project1")
        return {self._norm_identity(o.get("path") or o["name"], root):
                str(o.get("family") or "").upper()
                for o in network_json.get("operators") or []
                if isinstance(o, dict) and o.get("name")}

    @staticmethod
    def _loaded_desc(node: dict, listed: dict | None = None) -> dict:
        """The descriptor of an ``external_tox`` node of a builder dict."""
        try:
            given = _design.merged_params(node, listed)
        except ValueError:          # a parameter key that is no object: refused elsewhere
            given = {}
        return {"kind": "external_tox", "tox": _loaded.path_of(node),
                "link_off": _loaded.link_off(given),
                "dropped_params": _loaded.lost_values(given, node),
                "undeclared": _loaded.undeclared(given, node)}

    @staticmethod
    def _loaded_by_parameter(network_json) -> list:
        """``loaded_component.said_by_parameter`` of the design: as ``from_builder`` kept it on
        a converted network, else read here; none for a dict no reader can walk."""
        if isinstance(network_json, TDNetwork):
            return getattr(network_json, "loaded_by_parameter", None) or []
        try:
            return _loaded.said_by_parameter(_design.read(network_json))
        except Exception:  # noqa: BLE001 -- the build names what is wrong with it
            return []

    def _nested_palettes(self, network_json) -> list:
        """(path, name, interface) for every reference to a component (``palette`` or
        ``external_tox``) below the top level: the ones
        ``from_builder`` kept on a converted network, else the builder dict's own, read
        the way the build reads it (core/design.py). A dict no reader can walk has none
        here; the build names what is wrong with it."""
        if isinstance(network_json, TDNetwork):
            return [(p["path"], p["name"], p["interface"])
                    for p in getattr(network_json, "nested_palettes", None) or []]
        if not isinstance(network_json, dict):
            return []
        root = str((network_json.get("metadata") or {}).get("root_comp") or "project1")
        top = {id(o) for key in ("operators", "containers")
               for o in (network_json.get(key) or []) if isinstance(network_json.get(key), list)}
        try:
            found = []
            for node in _design.read(network_json, root=root).in_design_order():
                raw = node.raw
                if id(node.given) in top or not isinstance(raw, dict):
                    continue
                if _loaded.path_of(raw) and not raw.get("palette"):
                    found.append(("/" + node.path, node.name, dict(self._interface(
                        self._loaded_desc(raw, node.listed), node.name),
                        rel_path=node.rel_path)))
                    continue
                if not node.is_palette:
                    continue
                dropped = sorted({str(k) for key in ("parameters", "params", "expressions")
                                  if isinstance(raw.get(key), dict) for k in raw[key]})
                found.append(("/" + node.path, node.name, self._interface(
                    {"kind": "palette", "palette": raw["palette"], "dropped_params": dropped},
                    node.name)))
            return found
        except Exception:  # noqa: BLE001 -- see the docstring
            return []

    @staticmethod
    def _norm_identity(path, root: str) -> str:
        """Canonical component identity for an operator path OR a connection source: drop
        empty segments and the root in front, by either of its names and once (core/wires.py
        ``below_root``; ticket 298), then rejoin.

        from_builder is INCONSISTENT — a top-level op lands at '/mixer' (root_comp dropped)
        while a multi-segment / root-qualified connection source resolves to
        '/project1/mixer/out1' — so BOTH operator paths and sources must pass through here
        before they can be compared. A source is then a BARE component reference IFF its
        normalized identity EXACTLY matches a known component identity: 'mixer' and
        '/project1/mixer' both normalize to 'mixer' (match), while an explicit 'comp/out1' or
        '/project1/comp/out1' normalizes to 'comp/out1' (no exact match -> treated as an
        explicit inner ref, no finding) EVEN IF a component happens to be named 'out1'."""
        return _norm_identity(path, root)

    # -- the rule ----------------------------------------------------------
    #
    # Owner policy (W3a review): a bare component SOURCE, judged against the component's real
    # inner out ops —
    #   * exactly one unambiguous output  -> WARNING, design stays VALID (the builder
    #                                        auto-resolves it to comp/out1; validate + build agree);
    #   * zero, or ambiguous multi-output -> ERROR (the user must name comp/<out>);
    #   * external_tox (inner interface not in the design; resolved at build via toeexpand)
    #                                     -> WARNING that it was not checked.
    # "Unambiguous" multi-output = a live-harvested palette entry whose connector order IS
    # index-truth (the builder binds index 0 deterministically); an in-design container or a
    # name-authority registration has no connector-truth ordering, so multi-output is ambiguous.
    def _finding_for_source(self, base: str, iface: dict, consumer: str):
        kind = iface.get("kind")
        if kind not in ("palette", "comp") or not iface.get("known"):
            return None  # unknown name / external .tox: reported per component
        outs = [o["name"] for o in (iface.get("outputs") or []) if o.get("name")]
        index_authority = bool(iface.get("index_authority")) and kind == "palette"
        what = f"component '{base}'"
        if kind == "palette":   # refused by the build's rule, in its words (core/wires.py)
            problem = out_of_loaded(base, iface.get("tox") or "", outs, index_authority, None,
                                    consumer)[1]
            if problem:
                return ("error", problem, f"{base}/{outs[0] if outs else 'out1'}")
        if not outs:
            return ("error", f"Cannot wire from component '{base}': a component is never itself "
                    f"a data source, and {what} has no inner out operator. Add an Out op inside "
                    f"it, or reference an explicit inner out op, e.g. \"from\": \"{base}/out1\".",
                    f"{base}/out1")
        if len(outs) == 1 or index_authority:
            # deterministic single/index-truth binding — the build auto-resolves it and this
            # design is VALID. An INFORMATIONAL warning only, deliberately without a rewrite
            # suggestion: the bare form is correct as written.
            return ("warning", f"Source '{base}' is a component, not a data source of its own; "
                    f"the build resolves it to its output '{outs[0]}'. This builds and validates "
                    f"correctly — noted for clarity, no change needed.", None)
        # ambiguous multi-output — the user must say which.
        return ("error", f"Cannot wire from component '{base}': a component is never itself a "
                f"data source; reference its inner out op. {what} has {len(outs)} out ops: "
                f"{outs}. Use an explicit source, e.g. \"from\": \"{base}/{outs[0]}\".",
                f"{base}/{outs[0]}")

    def validate(self, network_json) -> StageReport:
        errors: list[ValidationError] = []
        warnings: list[ValidationError] = []
        self._doc_cache = None  # re-read: a component registered since the last call counts

        def add(sev, code, msg, location, sugg=None):
            err = ValidationError(code=code, stage="component_wiring", severity=sev,
                                  message=msg, location=location, suggestion=sugg)
            (errors if sev == "error" else warnings).append(err)

        def place(i, end):    # where the caller wrote wire i (core/wires.py)
            return connection_place(network_json, i, end)

        components, connections = self._components_and_connections(network_json)

        # Per component, at every depth: a palette name nobody registered, parameters the
        # build drops. One of the design's own list that names a "parent" is inside that
        # component: it is told there, once.
        inside = self._nested_palettes(network_json)
        told = {path.split("/", 2)[-1] for path, _name, _iface in inside}
        for ident, name, iface in [*((i, i, f) for i, f in components.items() if i not in told),
                                   *inside]:
            said = iface.get("kind") == "external_tox" and _loaded.said_of(
                iface.get("rel_path") or name, iface.get("tox") or "",
                iface.get("dropped_params") or [], iface.get("link_off", False),
                iface.get("undeclared") or [])
            if said:
                add("warning", "EXTERNAL_TOX_VALUES_LOST", said, ident)
            if iface.get("kind") != "palette":
                continue
            for note in iface.get("notes") or []:
                add("warning", "COMPONENT_REGISTRATION", note, ident)
            if not iface.get("known"):
                add("error", "UNKNOWN_COMPONENT", iface.get("unknown_message")
                    or f"Unknown palette component '{iface.get('palette')}'.", ident)
            if iface.get("dropped_params"):
                add("warning", "PALETTE_PARAMETERS_DROPPED", palette_param_drop_message(
                    iface.get("palette"), name, iface["dropped_params"]), ident)

        for path, said in self._loaded_by_parameter(network_json):
            add("warning", "EXTERNAL_TOX_VALUES_LOST", said, "/" + path)

        unchecked: dict[str, list[str]] = {}
        into: dict[str, dict] = {}
        parent_wires = getattr(network_json, "parent_wires", None) or ()
        places = getattr(network_json, "wire_places", None) or ()
        for i, (src, dst) in enumerate(connections):
            if parent_wires and i < len(places) and places[i] in parent_wires:
                continue    # from component to component: no wire of data (core/wires.py)
            label = f"'{src}' -> '{dst}'"
            # SOURCE. `src` is the normalized identity. An EXACT match against a known
            # top-level component is a BARE component source (any path form).
            iface = components.get(src) if src else None
            if iface is not None:
                if iface.get("kind") == "external_tox":
                    unchecked.setdefault(src, []).append(label)
                else:
                    found = self._finding_for_source(src.split("/")[-1], iface,
                                                     (dst or "").split("/")[0])
                    if found:
                        sev, msg, sugg = found
                        add(sev, "COMPONENT_AS_SOURCE", msg, place(i, "from"), sugg)
            else:
                head, rest = loaded_end(src or "", components)
                iface = components.get(head)
                if iface is not None and iface.get("kind") == "external_tox":
                    # one from deeper inside is in ``unchecked_sources``, said below
                    if "/" not in rest or not getattr(network_json, "unchecked_sources", None):
                        unchecked.setdefault(head, []).append(label)
                elif iface is not None and iface.get("kind") == "palette" and iface.get("known"):
                    outs = [o["name"] for o in iface.get("outputs") or []]
                    problem = out_of_loaded(head, iface.get("tox") or "", outs, False, rest,
                                            (dst or "").split("/")[0])[1]
                    if problem:
                        add("error", "UNKNOWN_COMPONENT_OUTPUT", problem, place(i, "from"),
                            f"{head}/{outs[0]}" if outs else None)
            # TARGET: a wire into a palette / external_tox component.
            head, below = node_at(components, dst)
            iface, rest = components.get(head), "/".join(below)
            if iface is None or iface.get("kind") not in ("palette", "external_tox"):
                continue
            if iface.get("kind") == "external_tox":
                unchecked.setdefault(head, []).append(label)
                continue
            slot = into.setdefault(head, {"explicit": [], "bare": []})
            if rest:
                slot["explicit"].append((i, rest, src))
            else:
                slot["bare"].append((i, src))

        def family_of(source):      # of a component: of the Out op the wire takes
            head, _, inner = (source or "").partition("/")
            outs = (components.get(head) or {}).get("outputs") if head in components else None
            if outs is None:
                return families.get(source) or ""
            return next((o.get("family") or "" for o in outs
                         if not inner or o.get("name") == inner), "")

        families = self._families(network_json) if into else {}
        for head, slot in into.items():
            self._check_inputs(head, components[head], slot, add, place, family_of)

        for head, labels in unchecked.items():
            if head in told:        # with the wires of the design, below
                continue
            iface = components[head]
            add("warning", "EXTERNAL_TOX_NOT_CHECKED",
                _loaded.not_read(head, iface.get("tox") or "", labels), head)
        # ... below the top level, found by the walk over the design's wires (core/wires.py)
        for found in getattr(network_json, "unread_components", None) or []:
            add("warning", "EXTERNAL_TOX_NOT_CHECKED", found["sentence"], found["location"])

        # A component one of its own parameters fills, and an operator deep inside an
        # external .tox that a conversion operator reads, at any depth: the sentence the
        # build says too (core/wires.py ``not_checked``, tickets 236 and 294).
        for found in getattr(network_json, "unchecked_sources", None) or []:
            add("warning", "COMPONENT_NOT_CHECKED", found["sentence"], found["location"])
        # A parent wire beside an In or Out op that stays without a wire, and a wire between
        # two components nobody can see into, at any depth: the sentence the build says too
        # (core/wires.py ``no_data`` and ``both_filled``, ticket 231).
        for found in getattr(network_json, "parent_wire_warnings", None) or []:
            add("warning", found["code"], found["sentence"], found["place"])

        status = "PASS" if not errors else "FAIL"
        return StageReport(stage="component_wiring", status=status, errors=errors, warnings=warnings)

    @staticmethod
    def _check_inputs(comp: str, iface: dict, slot: dict, add, place, family_of) -> None:
        """Wires INTO a registered palette component, judged exactly as the builder's
        _write_palette_network_file judges them, in its words. ``family_of``: a source to
        the family it carries, "" when it is not known."""
        if not iface.get("known"):
            return  # unknown name: already one error for the component
        tox = iface.get("tox") or ""
        in_names = [d["name"] for d in iface.get("inputs") or []]
        explicit, bare = slot["explicit"], slot["bare"]
        # Which wires fit is the builder's rule, in its words (core/wires.py). One wire
        # written twice is one there; two sources on one In op are said here.
        wires = [{"in_op": suffix, "source": src, "at": i} for i, suffix, src in explicit]
        wires += [{"in_op": None, "source": src, "at": i} for i, src in bare]
        for w in wires:
            w["family"] = family_of(w["source"])
        by_in_op: dict = {}
        for w in wires:
            if w["in_op"] in in_names:
                by_in_op.setdefault(w["in_op"], {}).setdefault(w["source"], w["at"])
        for suffix, srcs in by_in_op.items():
            if len(srcs) > 1:
                add("error", "TWO_WIRES_ON_ONE_INPUT", two_wires(
                    comp, f"In op '{suffix}'",
                    [{"label": f"'{s}' -> '{comp}/{suffix}'"} for s in srcs], loaded=True),
                    place(list(srcs.values())[1], "to"))
        for kind, sentence, w, in_op in into_loaded(
                comp, tox, in_names, bool(iface.get("index_authority")), wires,
                families={d["name"]: d.get("family") for d in iface.get("inputs") or []})[1]:
            add("error", _INPUT_CODES[kind], sentence, place(w["at"], "to"),
                f"{comp}/{in_op}" if in_op else None)
