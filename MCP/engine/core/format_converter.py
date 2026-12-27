"""Format Converter - Hub for converting between all JSON format layers.

Enables seamless conversion:
- Layer 1 (Builder) ↔ Layer 2 (Extended)
- Layer 2 (Extended) ↔ Layer 3 (Canonical)
- Layer 2 (Extended) ↔ Layer 4 (Lossless)
"""

import json
import re
from typing import Dict, List, Any, Optional, Tuple
from .models import (
    TDNetwork, Operator, Connection, Metadata, Position, Flags,
    OperatorFamily, FormatLayer, LosslessData, CanonicalData,
    Input, ExtraFile, ParameterValue, ExpressionLanguage, ParameterMode
)
from .operator_registry import OperatorRegistry
from .glsl_uniforms import design_names as _names_of_uniforms
from .glsl_uniforms import design_uniform_findings
from .custom_pars import names_of as _custom_names_of
from .custom_pars import design_custom_par_findings
from .item_lists import design_item_list_findings
from . import built_empty as _built_empty
from . import design as _design
from . import design_parts as _design_parts
from . import input_limits as _input_limits
from . import machine_filled as _machine_filled
from . import loaded_component as _loaded_component
from . import menu_values as _menu_values
from . import node_keys as _node_keys
from . import switched_off as _switched_off
from . import wires as _wires
from . import node_layout as _node_layout
from . import dat_files as _dat_files
from . import operator_flags as _operator_flags
from .component_registry import (
    connectors as _registry_connectors,
    registry_notes as _registry_notes,
    load_registry as _load_component_registry,
    unknown_component_message,
)

_FAMILIES = tuple(f.value for f in OperatorFamily)
# The flags to_builder always names. The others it names only when they are off and a new
# operator has them on, so a design made from a file switches nothing on (ticket 212).
_FLAGS_READ = ("display", "render", "bypass", "lock")
_FLAGS_KEPT_OFF = ("viewer", "activate", "pickable", "expose")
# What of a design the canonical form carries (``FormatConverter.not_carried``): the keys of
# the design, of its "meta" and of a top-level operator that from_builder and to_canonical
# keep. Whatever else a design holds is refused by name, so a key that is not here is never
# dropped without a word.
_CARRIED = {
    "design": ("operators", "connections", "meta"),
    "meta": ("project_name", "mode", "root_comp"),
    "operator": ("name", "path", "type", "family", "flags", "position", "viewport", "tile",
                 "params", "inputs"),
}
# What neither direction of a conversion carries, in one set of words (tickets 239 and 293).
_INTO = 'a "{}" into another component'
_AT_THE_TOP = ', which the build puts at the top level, by "name"'
_TWO_NAMES = 'a "name" that is not the end of its "path"'
_THE_ROOT = "the root as an operator of its own"


def _uniform_names(node: dict) -> set:
    """The names under which ``node``, an operator of a design, gives a value to a uniform it
    lists (core/glsl_uniforms.py)."""
    try:
        return _names_of_uniforms(node, _design.merged_params(node), _design.token(node))
    except Exception:  # noqa: BLE001 -- parameters or a type no reader can walk: named elsewhere
        return set()


class DesignError(ValueError):
    """A builder design that cannot be read at all (an operator that is not an object,
    has no name, no or an unknown family, ...). ``problems`` lists one sentence per
    fault, each naming the node and the form to use; td_validate reports them as
    ordinary validation errors."""

    def __init__(self, problems: List[str]):
        self.problems = list(problems)
        super().__init__(" ".join(self.problems))


def _is_component_node(node: Dict[str, Any]) -> bool:
    """A palette or external .tox reference: the builder writes a COMP for it whatever
    type/family the node carries, so validation treats it as a COMP too."""
    return bool(node.get("palette") or node.get("external_tox") or node.get("externaltox"))


def _root_comp(meta: Dict[str, Any]) -> str:
    """The name of the root component the design's ``meta`` gives, or ``project1``, which
    is what the build writes: ``null``, a number or a list there ended the walk over the
    nodes inside the components, and none of them was judged (ticket 145)."""
    root = meta.get("root_comp")
    return root if isinstance(root, str) and root.strip() else "project1"


def _called(node: Dict[str, Any], default: Optional[str] = None):
    """What one of a design's own operators is called: its ``name``, which is all the build
    reads, whatever its ``path`` says (ticket 239). The ``path`` where it gives no name a
    build can write."""
    name = node.get("name", default)
    return name if _design.usable_name(name) else node.get("path") or name


def _parts(path: Any) -> List[str]:
    """The names in a path, from the root down."""
    return [part for part in str(path or "").split("/") if part]


def _above(node: Dict[str, Any]) -> List[str]:
    """What the ``path`` of an operator says it is in, from the root down."""
    return _parts(node.get("path"))[:-1]


def _phrases(lost: Dict[str, List[str]], advice: Dict[str, str]) -> str:
    """What is not carried, each part with the nodes that have it and what to do."""
    phrases = []
    for what, names in lost.items():
        shown = ", ".join(names[:5]) + (
            f" and {len(names) - 5} more" if len(names) > 5 else "")
        phrases.append(what + (f" ({shown})" if shown else "") + advice.get(what, ""))
    return "; ".join(phrases)


def _key_not_text(node: Dict[str, Any]) -> Optional[str]:
    """``"type"`` or ``"family"`` when a node gives it and it is not text, else None."""
    for key in ("type", "family"):
        if node.get(key) is not None and not isinstance(node.get(key), str):
            return key
    return None


def extract_component_io(node: Dict[str, Any], family: "OperatorFamily",
                         listed: Optional[Dict[int, dict]] = None) -> Optional[Dict[str, Any]]:
    """Capture a builder node's component interface BEFORE `from_builder` flattens the
    network (which deletes a COMP's inner ops, leaving a downstream validator blind).

    The component-source validator (a component is never itself a data source, BUG-3) needs
    to see a bare-COMP source's inner OUT ops to tell a clean single-output (advisory) from
    an ambiguous multi/zero-output (error). We stash that here, onto the Operator's
    `custom_data['component_io']`, so it survives conversion.

    Returns a descriptor, or None for a non-component op:
      * external_tox reference        -> {"kind": "external_tox"} (inner interface lives in
                                         an external .tox loaded at build → validator defers)
      * palette reference             -> {"kind": "palette", "palette": name}
      * COMP with in-design children  -> {"kind": "comp", "out_ops": [...], "in_ops": [...]}

    The In and Out ops are the ones the builder finds, in connector order
    (core/design.py ``connectors``); ``listed`` is the design's listed expressions.
    """
    if node.get("external_tox") or node.get("externaltox"):
        return {"kind": "external_tox"}
    if node.get("palette"):
        return {"kind": "palette", "palette": node["palette"]}
    if family != OperatorFamily.COMP:
        return None
    # a component's OUT interface is its DIRECT children typed 'out' (nested containers own
    # their own outs); same shape the offline builder's container_io_map resolves against.
    ins, outs = _design.connectors(node, listed)
    return {
        "kind": "comp",
        "out_ops": [e["name"] for e in outs],
        "in_ops": [e["name"] for e in ins],
    }


def _built(tree, node: Dict[str, Any]) -> Dict[str, Any]:
    """The node a build writes for ``node``, one of the top level as the design ``tree``
    lists it (core/design.py): with everything that names it as ``"parent"`` inside it."""
    at = tree.node_of(tree.own(node))
    return node if at is None else at.raw


def declared_paths(builder_json: Dict[str, Any], root_comp: str = "project1") -> set:
    """Every absolute path the builder will create for a builder-shape design: top-level
    operators, every container, and every operator inside a container at any depth.

    `from_builder` keeps a design's top-level `operators` as its operators, so a wire such
    as ``A/out1`` -> ``B/in1`` resolves to ``/project1/A/out1`` yet nothing in the converted
    network owns that path. The reference stage unions this set in so it knows what the
    builder knows: the nodes core/design.py reads, which are the nodes the builder writes
    (an operator that names a ``"parent"`` sits inside it). A top-level node that gives a
    ``"path"`` (td_convert's shape) keeps it. A design that was read already
    (``design.Design``) is taken as it is.
    """
    paths: set = set()
    root = f"/{root_comp}"
    for node in _design.read(builder_json, root=root_comp).walk():
        named = node.raw.get("path") if not node.scope else None
        if not (named or node.raw.get("name") or node.kind == "parent"):
            continue        # a node that gives no name: nothing can be wired to it by name
        if isinstance(named, str) and named.startswith("/"):
            paths.add("/".join(["", *_above(node.raw), node.name]))
        else:
            paths.add("/".join((root,) + node.scope + (node.name,)))
    return paths


class FormatConverter:
    """
    Hub for converting between Builder, Extended, Canonical, and Lossless formats.

    Conversion flows:
    - Builder → Extended: Enrich with defaults from registry
    - Extended → Builder: Strip to essentials
    - Extended → Canonical: Compress with string tables
    - Canonical → Extended: Decompress
    - Extended → Lossless: Add file data (requires .toe.dir)
    - Lossless → Extended: Extract structure
    """

    def __init__(self, registry: Optional[OperatorRegistry] = None, component_registry=None):
        """
        Initialize format converter.

        Args:
            registry: OperatorRegistry for validation and defaults
            component_registry: zero-argument callable returning the merged component
                registry ({"components", "skipped"}). Default: the shipped KB merged with
                the user's registry, re-read when either file changes — the same merge the
                builder uses (core.component_registry).
        """
        self.registry = registry or OperatorRegistry()
        self.component_registry = component_registry or _load_component_registry

    # =========================================================================
    # Layer 1: Builder JSON ↔ Extended JSON
    # =========================================================================

    def from_builder(self, builder_json: Dict[str, Any]) -> TDNetwork:
        """
        Convert Builder JSON (Layer 1) → Extended JSON (Layer 2).

        Enriches simple builder format with:
        - Default flags
        - Resolved paths
        - Complete op_type strings
        - Default positions

        Args:
            builder_json: Builder JSON dict

        Returns:
            TDNetwork in Extended format
        """
        if not isinstance(builder_json, dict):
            raise DesignError([_design.not_an_object(builder_json)])
        # Ticket 151: the design itself, out of its "network_design" wrapper, as both
        # builders take it; a wrapper no build would read whole is a refusal.
        wrapper = _design.wrapper_problems(builder_json)
        if wrapper:
            raise DesignError(wrapper)
        unread_keys = _design.unread_notes(builder_json)
        builder_json = _design.network_of(builder_json)
        meta = builder_json.get("meta") or {}
        if not isinstance(meta, dict):
            meta = {}

        # Create metadata
        metadata = Metadata(
            project_name=meta.get("project_name", "untitled"),
            mode=meta.get("mode", "toe"),
            root_comp=_root_comp(meta)
        )

        # The design read once, as both builds read it (core/design_parts.py): ``tree`` is
        # what is built of it, and ``problems`` has a sentence for each part no build would
        # write (ticket 78).
        parts = _design_parts.settle(
            builder_json, root=metadata.root_comp,
            toe={"toe": True, "tox": False}.get(str(meta.get("mode") or "").strip().lower()))
        tree = parts.design
        written_at = _wires.inputs_at(builder_json, tree.copies)

        # Every node is checked before conversion: a malformed one becomes a sentence in
        # DesignError (reported as a validation error), never a Python exception.
        problems: List[str] = []
        nodes = []
        listed = []
        for _where, node, problem, _about_type in self._top_level(tree):
            listed.append(node)
            if problem:
                problems.append(problem)
            else:
                nodes.append(node)
        problems.extend(found["message"] for found in self._types_not_text(
            tree, listed, metadata.root_comp))

        # Every wire, at any depth, read by the rules the builder uses (core/wires.py):
        # the same refusals in the same words.
        # (connector order reads the expressions listed apart from their operator)
        registry_cache: Dict[str, Any] = {"listed": tree.listed}
        input_notes: List[str] = []
        missing_ends: List[dict] = []
        misfits: List[dict] = []
        reached: set = set()    # the objects of ``tree`` with a wire on their first input
        unchecked: List[dict] = []      # components a parameter fills, with a wire out of them
        counted: List[dict] = []    # components a number reaches by another place (ticket 277)
        joined: List[dict] = []     # the parent wires between two components (ticket 231)
        empty: List[str] = []       # each DAT to SOP that has a table and holds nothing (ticket 286)
        problems.extend(parts.problems)
        problems.extend(_wires.design_wire_problems(
            tree.network, lambda node: self._wire_component_inputs(node, registry_cache),
            self._wire_input_limits, input_notes, tree.listed, missing=missing_ends,
            docked_specs=_node_layout.load_docked_specs(), written_at=written_at,
            docked=_node_layout.docked_paths(tree), misfits=misfits, reached=reached,
            unchecked=unchecked, joined=joined, counted=counted, empty=empty))
        if problems:    # the parts check says some of the top level's sentences too
            raise DesignError(list(dict.fromkeys(problems)))

        # Convert operators list to Operator objects. From here on a node is the one a build
        # writes, and it goes by the path it is written at, as the wires of ``tree`` do.
        scopes = [at.scope if at else () for at in (tree.node_of(tree.own(n)) for n in nodes)]
        nodes = [_built(tree, node) for node in nodes]
        operators = [self._builder_node_to_operator(node, metadata.root_comp, registry_cache, scope)
                     for node, scope in zip(nodes, scopes)]
        paths = ["/".join((*scope, operator.name)) for scope, operator in zip(scopes, operators)]

        # The input each wire goes to, decided as the builder decides it (per-operator
        # `inputs` and top-level `connections` together): the wires the operators' own
        # `inputs` give, and those of the list.
        entries: Dict[int, str] = {}    # id(Input or Connection) -> where the caller wrote it
        wires = tree.network.get("connections")
        connections, top_wires = self._place_top_level_wires(
            wires if isinstance(wires, list) else [], nodes, operators, paths,
            metadata.root_comp, registry_cache, written_at, entries)
        # ... and in step with them where each of them is written (ticket 157)
        wire_places = [entries.get(id(inp)) for op in operators for inp in op.inputs]

        # Also accept top-level `connections` array — same shape ToeBuilderBridge accepts.
        # Purely additive: if absent, behavior is unchanged.
        if top_wires:
            seen = {(c.source, c.target, c.target_input) for c in connections}
            for resolved in top_wires:
                key = (resolved.source, resolved.target, resolved.target_input)
                if key not in seen:
                    connections.append(resolved)
                    wire_places.append(entries.get(id(resolved)))
                    seen.add(key)

        # Create network
        network = TDNetwork(
            format_version="2.0.0",
            format_layer=FormatLayer.EXTENDED,
            metadata=metadata,
            operators=operators,
            connections=connections
        )
        # Where the caller wrote each of ``connections``: the stages name a wire by it
        # (core/wires.py connection_place), never by its place in this list.
        network.wire_places = wire_places
        # The ends of every wire, at any depth, that name no operator, for the reference
        # stage: judged and said by the rules the build stops on (core/wires.py).
        network.missing_ends = [
            {"end": m["end"], "sentence": m["sentence"], "place": _wires.place_of(
                f"/{metadata.root_comp}/{m['entry']}" if m["nested"] else m["entry"], m["end"])}
            for m in missing_ends]
        # ... and the wires that join two families, for the logical stage (ticket 216).
        network.two_family_wires = [
            {"families": m["families"], "sentence": m["sentence"], "place":
                f"/{metadata.root_comp}/{m['entry']}" if m["nested"] else m["entry"]}
            for m in misfits]
        # ... and the components a parameter fills, whose outputs nobody checked, for the
        # component stage (ticket 236).
        network.unchecked_sources = [
            {"sentence": u["sentence"], "location":
                f"/{metadata.root_comp}/{u['component']}" if u["nested"] else u["component"]}
            for u in unchecked if u["node"] is None]
        # ... and the wires of a component below the top level whose .tox only the build
        # reads (ticket 267). The component-wiring stage says it for the top level's.
        network.unread_components = [
            {"location": f"/{metadata.root_comp}/{u['component']}",
             "sentence": _loaded_component.not_read(
                 u["component"], _loaded_component.path_of(u["node"]), u["labels"])}
            for u in unchecked if u["node"] is not None and u["nested"]]
        # ... and the numbers that reach another In op of a component than its list has in
        # that place: a warning, in the words of the build's (ticket 277).
        network.counted_findings = [
            {"sentence": c["sentence"], "place": _wires.place_of(
                f"/{metadata.root_comp}/{c['entry']}" if c["nested"] else c["entry"], "to")}
            for c in counted]
        # ... and where the parent wires between two components stand, which take no Out op
        # (ticket 231): the component-wiring stage does not ask for one.
        network.parent_wires = {j["entry"] for j in joined}
        # ... and those that may have been meant for data, or that nobody could check: that
        # stage warns, as the build does.
        network.parent_wire_warnings = [
            {"code": "COMPONENT_NOT_CHECKED" if j["unseen"] else "PARENT_WIRE_CARRIES_NO_DATA",
             "sentence": j["sentence"], "place": _wires.place_of(
                f"/{metadata.root_comp}/{j['entry']}" if j["nested"] else j["entry"], "to")}
            for j in joined if j["sentence"]]
        # Only the top-level operators become Operators above. Every other node the builder
        # writes (core/design.py reads them: containers and what is inside them, at any
        # depth) is kept for the reference stage (its path) and the semantic stage (its
        # operator type; not its parameters, see _nested_operators).
        network.declared_paths = declared_paths(tree, metadata.root_comp)
        # The custom parameters each top-level operator declares, by its place in
        # ``operators``: its own parameters, which the semantic and schema stages must not
        # take for unknown ones.
        # With them the ones a loaded .tox declares, which no design lists (ticket 251).
        network.custom_par_names = {
            place: sorted(names) for place, node in enumerate(nodes)
            for names in [{*_custom_names_of(node),
                           *_loaded_component.names_given(node)}] if names}
        # The same for a value under the name of a uniform the operator lists (ticket 272).
        network.uniform_names = {place: sorted(names) for place, node in enumerate(nodes)
                                 for names in [_uniform_names(node)] if names}
        network.nested_operators = self._nested_operators(tree, nodes, metadata.root_comp)
        # Every palette reference below the top level, for the component-wiring stage: the
        # build refuses a name nobody registered and drops parameter values at any depth,
        # where the converted operators carry only the top level's (ticket 217).
        network.nested_palettes = self._nested_palettes(tree, registry_cache)
        # Same reason for GLSL `uniforms`: judged on the design, at any depth, by the rule
        # set the builder uses (core/glsl_uniforms.py); the td_rules stage reports them.
        network.uniform_findings = design_uniform_findings(tree)
        network.custom_par_findings = design_custom_par_findings(tree)
        network.item_list_findings = design_item_list_findings(tree)
        # Parameters given more than once: the build writes the last one, and says so in
        # the same words (core/menu_values.py, ticket 211).
        network.twice_findings = _menu_values.given_twice(tree)
        # A value under a name that stands for several parameters, with no place there
        # (core/param_groups.py, ticket 248): the build leaves it out with these words.
        network.several_findings = _menu_values.stands_for_several(parts)
        # A component's extension asked for as an expression (ticket 246), said the same way.
        network.extension_findings = _menu_values.extension_findings(parts)
        # Values that stand as a .parm file has them, quotation marks and all: written
        # letter for letter, with the same warning (core/menu_values.py, ticket 260).
        in_a_files_form = _menu_values.in_a_files_form(parts.design)
        network.file_form_findings = [in_a_files_form] if in_a_files_form else []
        # A table "table_data" gives null (core/design_parts.py, ticket 215): the build
        # writes an empty one, with the same warning.
        network.table_findings = parts.notes
        # A parameter that names a helper DAT and holds a space or a bracket (ticket 270):
        # the same, a warning in the build's own words.
        network.link_text_findings = parts.link_texts
        # A text on a DAT that may not keep it: nobody has read it (ticket 296): the same.
        network.unread_text_findings = parts.unread_texts
        # A list with more values than its operator has fields (ticket 242): the same.
        network.left_over_findings = parts.left_over
        # The keys at the top of the design that nothing reads (ticket 164): a warning.
        network.unread_key_findings = unread_keys
        # A plain text written as a text that may have been meant as an expression, and an
        # expression written without its "=" (core/menu_values.py, ticket 259): a warning.
        network.text_findings = _menu_values.text_findings(parts) if parts else []
        # Parameters whose text finds no operator of the built file (ticket 219,
        # core/op_paths.py): a warning, in the words of the build's.
        network.operator_name_findings = parts.warnings
        # Operators of a type TouchDesigner deprecated (ticket 278): a warning, in the
        # words of the build's (core/op_types.py).
        network.retired_findings = parts.retired
        # Operators wired below the inputs they need: a hint, never an error.
        network.input_findings = input_notes
        # Button, Slider, Field, Table, Animation and Time COMPs that list nothing inside
        # (core/built_empty.py, ticket 249): a warning, in the words of the build's.
        # ... and each DAT to SOP that has a table and holds nothing (ticket 286).
        network.empty_findings = _built_empty.findings(tree) + empty
        # Geometry COMPs with nothing in them to draw, flags that have no effect
        # (core/operator_flags.py, ticket 212).
        network.flag_findings = _operator_flags.design_flag_findings(tree)
        # DATs whose text the design leaves to a file, a "file" nothing reads
        # (core/dat_files.py, ticket 237).
        network.dat_file_findings = _dat_files.findings(parts)
        # Keys of an operator that nothing reads, a text or a place given where it does
        # nothing (core/node_keys.py, tickets 250 and 281).
        network.node_key_findings = _node_keys.findings(parts)
        # A pulse with a value, a parameter without a name (core/menu_values.py, ticket 281).
        network.left_out_findings = _menu_values.left_out_findings(parts)
        # Entries of an "expressions" list no operator gets (core/design.py).
        network.expression_findings = _design.listed_expressions(
            tree.network, _design.own_roots(tree.network), any_root=True)[1]
        # Nodes the builder would put on top of each other, docked helper DATs included,
        # placed by the builder's own numbers and read by its own rules (core/node_layout.py:
        # the token the builder writes, the helpers it docks): advice, never an error.
        network.layout_findings = _node_layout.design_layout_findings(tree)
        # A position that is not [x, y], in the words of the build's warning (ticket 251).
        network.position_findings = _node_layout.position_findings(tree)
        # A "parent" that is not where the node is built: the build says the same.
        network.parent_findings = parts.remarks
        # A size that counts for nothing, in the words the build warns in (ticket 214).
        network.size_findings = _menu_values.size_findings(tree, reached)
        # Values of parameters a switch beside them leaves off (core/switched_off.py, ticket 220).
        network.switched_off_findings = _switched_off.findings(tree, reached)
        # Values for menus the computer fills: written, not checked (core/machine_filled.py,
        # ticket 325).
        network.machine_filled_finding = _machine_filled.finding(parts)
        # Values of a COMP whose own parameter "externaltox" loads a file: the file's saved
        # ones replace them (core/loaded_component.py, ticket 264).
        network.loaded_by_parameter = _loaded_component.said_by_parameter(tree)

        return network

    def to_builder(self, network: TDNetwork) -> Dict[str, Any]:
        """
        Convert Extended JSON (Layer 2) → Builder JSON (Layer 1).

        Strips Extended format to essentials:
        - Remove default flags
        - Use local paths where possible
        - Remove op_type (redundant with family:type)
        - Remove positions (optional in builder)

        Args:
            network: TDNetwork in Extended format

        Returns:
            Builder JSON dict
        """
        builder = {
            "meta": {
                "project_name": network.metadata.project_name,
                "mode": network.metadata.mode,
                "root_comp": network.metadata.root_comp
            },
            "operators": []
        }

        for operator in network.operators:
            node = self._operator_to_builder_node(operator, self._params_given(network, operator))
            builder["operators"].append(node)

        # Wires an operator's own `inputs` do not already carry (top-level connections,
        # a canonical network's wires), each with its input number. A wire into a component a
        # file was read from names the In op instead, as the file does.
        carried = {(op.path, inp.index) for op in network.operators for inp in op.inputs}
        roots = [f"/{root}/" for root in (network.metadata.root_comp, _design.PROJECT_ROOT)]

        def end(path):
            """Without the root in front, once: a build knows it as project1 only, and not
            where an operator has that name (core/wires.py ``below_root``)."""
            return next((path[len(root) - 1:] for root in roots if path.startswith(root)), path)

        wires = [{"from": end(c.source), "to": end(f"{c.target}/{c.in_op}")} if c.in_op else
                 {"from": end(c.source), "to": end(c.target), "to_input": c.target_input}
                 for c in network.connections
                 if c.in_op or (c.target, c.target_input) not in carried]
        if wires:
            builder["connections"] = wires

        return builder

    # (family, type) the way the builder reads them (core/node_layout.py).
    _split_family = staticmethod(_node_layout.split_family)

    def _top_level(self, tree):
        """(where, the node, the sentence for what is wrong with it or None, whether that
        sentence is about its type) for each node of the top level td_validate converts,
        as the design lists it: the operators, also one that names a ``"parent"``, and a
        container that is a palette / external .tox reference (the builder writes it as
        that component, so it is a component node here too). The type is judged on the node
        as it is built: an operator with no type that others name as their ``"parent"`` is
        a Base COMP."""
        def judged(node, where):
            problem = self._form_problem(node, where)
            if problem:
                return where, node, problem, False
            problem = self._type_problem(_built(tree, node), where)
            return where, node, problem, bool(problem)

        for key in ("operators", "containers"):
            nodes = tree.listed_as.get(key)
            for idx, node in enumerate(nodes if isinstance(nodes, list) else []):
                if key == "operators" or (isinstance(node, dict) and _is_component_node(node)):
                    yield judged(node, tree.place_of(node) or f"{key}[{idx}]")

    def _node_problem(self, node: Any, where: str) -> Optional[str]:
        """One sentence naming what is wrong with a builder node and the form to use, or
        None when it converts."""
        return self._form_problem(node, where) or self._type_problem(node, where)

    def _form_problem(self, node: Any, where: str) -> Optional[str]:
        """What is wrong with a builder node apart from its type: it is no object, it has
        no name, or it names its component with something that is not text."""
        if not isinstance(node, dict):
            return _design_parts.not_an_object(where, node)
        entry = where.startswith("containers[")     # called "container" when it leaves it out
        name = _called(node, "container" if entry else None)
        if not _design.usable_name(name):
            return _design_parts.no_name(where)
        return _design_parts.component_problem(f"{where} ('{name}')", node)

    def _type_problem(self, node: Dict[str, Any], where: str) -> Optional[str]:
        """What is wrong with the type a builder node states, for a node whose form is
        right (``_form_problem``): it is not text, it names two families or none, or a
        family that is none. A palette / external .tox reference states no type to judge."""
        if _is_component_node(node):
            return None
        name = _called(node)
        label = f"{where} ('{name}')" if name else where
        for key in ("type", "family"):
            if node.get(key) is not None and not isinstance(node.get(key), str):
                return (f"{label}: \"{key}\" must be a string, e.g. \"type\": \"TOP:noise\" or "
                        f"\"type\": \"noise\" with \"family\": \"TOP\".")
        family_str, type_str = self._split_family(node)
        prefix = type_str.split(":", 1)[0].strip().upper() if ":" in type_str else ""
        if prefix in _FAMILIES:
            return (f"{label}: \"type\" '{node.get('type')}' and \"family\" '{node.get('family')}' "
                    f"disagree. Give the family once, e.g. \"type\": \"{prefix}:"
                    f"{type_str.split(':', 1)[1]}\".")
        if not family_str:
            return _design_parts.no_family(label)
        if family_str not in _FAMILIES:
            return _design_parts.not_a_family(label, family_str, _FAMILIES)
        return None

    def _types_not_text(self, tree, top_level, root_comp: str) -> List[Dict[str, Any]]:
        """One ``{"message", "stated"}`` for every node below the top level whose "type" or
        "family" is given and is not text: the sentence a top-level node gets for it
        (``_type_problem``), with the node named by its place ('comp1/x'). No token can be
        read for such a node, so neither tool has a type to judge, and the builder would
        stop on it without a sentence (ticket 84). A palette / external .tox reference
        states no type to judge. A design no reader can walk gives nothing: the build
        names that."""
        seen = {id(tree.own(n)) for n in top_level}
        out: List[Dict[str, Any]] = []
        try:
            for node in tree.in_design_order():
                raw = node.raw
                if id(node.given) in seen or node.kind == "parent" or _is_component_node(raw):
                    continue
                key = _key_not_text(raw)
                if key:
                    place = node.path[len(root_comp) + 1:] \
                        if node.path.startswith(root_comp + "/") else node.path
                    out.append({"message": (
                        f"'{place}': \"{key}\" must be a string, e.g. \"type\": \"TOP:noise\" "
                        f"or \"type\": \"noise\" with \"family\": \"TOP\"."),
                        "stated": raw.get("type")})
        except Exception:  # noqa: BLE001 -- a design no reader can walk: the build names it
            pass
        return out

    def _top_level_type(self, node: Dict[str, Any]):
        """(family, type) of a top-level node as its Operator carries them: an explicit
        `family` field or the `family:type` colon-form, any case (the builder upper-cases
        it). A palette / external .tox reference is a COMP whatever it says: the builder
        writes the placeholder COMP for it."""
        family_str, type_str = self._split_family(node)
        if _is_component_node(node):
            if family_str != "COMP" or not type_str:
                type_str = "base"
            family_str = "COMP"
        return family_str, type_str

    def operator_types(self, builder_json: Any):
        """The operator types of a builder design as td_validate judges them, for a caller
        that asks about the types alone: td_build_project, before it builds (ticket 84).

        Returns (unreadable, operators):

          unreadable  one ``{"message", "stated"}`` for each top-level node whose type
                      cannot be read (it is not text, names no family, two, or one that
                      is none) and each node below it whose type is not text: the
                      sentence ``from_builder`` raises for that node, and the type as
                      the design wrote it;
          operators   every other node the build writes, as the semantic stage reads its
                      type ({"path", "name", "family", "type", "location", ...}): a
                      top-level one as its Operator carries it, the others as
                      ``_nested_operators`` gives them. ``"stated"`` is the type as the
                      design wrote it; ``"placed"`` says the design named no family and
                      the type judged is the token the builder writes for it.

        ``from_builder`` stops at the first fault of a design's form (a wire to nowhere,
        a part no build would write) and reaches the types once the form is right. This
        does not stop: the tool in front of the builder must not let a made-up type
        through while another fault is still there. A design no reader can walk gives
        what could be read."""
        if not isinstance(builder_json, dict):
            return [], []
        builder_json = _design.network_of(builder_json)
        meta = builder_json.get("meta")
        root_comp = _root_comp(meta if isinstance(meta, dict) else {})
        tree = _design_parts.settle(builder_json, root=root_comp).design
        unreadable: List[Dict[str, Any]] = []
        operators: List[Dict[str, Any]] = []
        top_level = []
        for at, (where, node, problem, about_type) in enumerate(self._top_level(tree)):
            top_level.append(node)
            if problem and not about_type and isinstance(node, dict) \
                    and not _is_component_node(node):
                # Ticket 145: an operator with no usable name. The build writes it all the
                # same (``op1``), so its type is judged all the same.
                problem = self._type_problem(_built(tree, node), where)
                about_type = bool(problem)
            if problem:
                if about_type:
                    unreadable.append({"message": problem, "stated": node.get("type")})
                continue
            family, type_name = self._top_level_type(_built(tree, node))
            name = str(_called(node) or "").strip("/").split("/")[-1] or f"op{at}"
            operators.append({"path": "/".join(["", *_above(node), name]), "name": name,
                              "family": family, "type": type_name, "parameters": {},
                              "location": where, "stated": node.get("type")})
        unreadable.extend(self._types_not_text(tree, top_level, root_comp))
        try:
            nested = self._nested_operators(tree, top_level, root_comp)
        except Exception as fault:  # noqa: BLE001 -- not judged is refused, never passed
            nested = []
            unreadable.append({"message": (
                "The operators inside the components of this design could not be read, so "
                f"their types were not checked ({type(fault).__name__}: {fault})."),
                "stated": None})
        return unreadable, operators + nested

    def _nested_operators(self, tree, converted, root_comp: str) -> List[Dict[str, Any]]:
        """Every node the builder writes that is not one of the ``converted`` top-level
        nodes, as the semantic stage reads an operator: {"path", "name", "family", "type",
        "parameters", "custom_parameters", "location"}. Family and type are the ones the
        node states (read as a top-level node's are), else those of the token the builder
        writes for it; a container that gives no type is a Container COMP, a palette or
        external .tox placeholder a Base COMP. A node whose type cannot be read at all is
        not judged here: ``_types_not_text`` has the sentence for a type that is not text,
        ``design_parts.settle`` for a missing type and a family that is none. Both tools
        ask both.

        ``"parameters"`` is always empty: the semantic stage looks every name it is given
        up in the KB's parameter list, and that check stays at the top level until the
        lists come from measurement (owner ruling, 23 December 2026; ticket 83). They miss
        209 names TouchDesigner has, such as ``pageindex``, so a nested operator's valid
        parameters would be refused. The day the check is widened (ticket 59, stage 3),
        the parameters go here; ``"custom_parameters"`` already names the node's own
        declared ones, which are never unknown."""
        seen = {id(tree.own(n)) for n in converted}
        out: List[Dict[str, Any]] = []
        for node in tree.in_design_order():
            raw = node.raw
            if id(node.given) in seen:
                continue
            family, type_name, placed = "", "", False
            if node.kind == "parent" or _is_component_node(raw):
                family, type_name = "COMP", "base"
            elif _key_not_text(raw):
                continue    # no token to judge: _types_not_text has the sentence for it
            else:
                try:
                    family, type_name = self._split_family(raw)
                except Exception:  # noqa: BLE001 -- a type that is not text
                    family, type_name = "", ""
                if node.kind != "operator" and not raw.get("type"):
                    family, type_name = "COMP", "container"
                placed = family not in _FAMILIES or not type_name or ":" in type_name
                if placed:
                    family, _, type_name = node.token.partition(":")
                if family not in _FAMILIES or not type_name.strip():
                    continue    # design_parts.settle has the sentence for it
            out.append({"path": "/" + node.path, "name": node.name, "family": family,
                        "type": type_name, "parameters": {},
                        "custom_parameters": sorted(_custom_names_of(raw)),
                        "location": "/" + node.path, "stated": raw.get("type"),
                        "placed": placed})
        return out

    def _nested_palettes(self, tree, registry_cache: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Every palette and external_tox reference the build writes inside a component, in
        design order: {"path", "name", "interface"}. ``path`` is the one the build gives it
        (``/project1/c/pal``), the form of every nested finding's location; ``interface``
        is what ``_component_interface`` gives a top-level one."""
        out: List[Dict[str, Any]] = []
        for node in tree.in_design_order():
            raw = node.raw
            if not node.scope or not isinstance(raw, dict) or not _is_component_node(raw):
                continue
            io = ({"kind": "palette", "palette": raw["palette"]} if raw.get("palette")
                  else {"kind": "external_tox"})
            out.append({"path": "/" + node.path, "name": node.name, "interface": dict(
                self._component_interface(raw, io, registry_cache), rel_path=node.rel_path)})
        return out

    def _component_interface(self, node: Dict[str, Any], io: Dict[str, Any],
                             registry_cache: Dict[str, Any]) -> Dict[str, Any]:
        """What validation knows about a component's connectors, resolved the way the
        builder resolves them (palette: the merged registry via the shared
        ``connectors``; external_tox: unknown until the build reads the .tox; a COMP the
        design defines: its own In/Out ops). Stored on
        ``custom_data['component_interface']`` for the reference, component-wiring and
        logical stages."""
        kind = io.get("kind")
        if kind == "palette":
            if "registry" not in registry_cache:
                try:
                    registry_cache["registry"] = self.component_registry() or {}
                except Exception:  # noqa: BLE001 - an unreadable registry knows nothing
                    registry_cache["registry"] = {}
            reg = registry_cache["registry"]
            name = io.get("palette")
            spec = (reg.get("components") or {}).get(name)
            dropped = sorted({str(k) for key in ("parameters", "params", "expressions")
                              for k in (node.get(key) or {})
                              if isinstance(node.get(key), dict)})
            if spec is None:
                return {"kind": "palette", "palette": name, "known": False,
                        "unknown_message": unknown_component_message(
                            name, reg, node.get("name")),
                        "dropped_params": dropped}
            return {"kind": "palette", "palette": name, "known": True,
                    "tox": str(spec.get("tox_path") or f"{name}.tox").replace("\\", "/"),
                    "notes": _registry_notes(name, node.get("name", "container"), reg),
                    "dropped_params": dropped, **_registry_connectors(spec)}
        if kind == "external_tox":
            try:
                given = _design.merged_params(
                    node, (registry_cache.get("listed") or {}).get(id(node)))
            except ValueError:      # a parameter key that is no object: refused elsewhere
                given = {}
            return {"kind": "external_tox", "known": False,
                    "tox": _loaded_component.path_of(node),
                    "link_off": _loaded_component.link_off(given),
                    "dropped_params": _loaded_component.lost_values(given, node),
                    "undeclared": _loaded_component.undeclared(given, node)}

        # A COMP the design defines: its In and Out ops as the builder finds them, in
        # TouchDesigner's connector order (connectorder, then the name), each with the
        # family of the token the builder writes (core/design.py).
        def connector(e):
            return {"name": e["name"], "family": e["family"] if e["family"] in _FAMILIES else ""}

        ins, outs = _design.connectors(node, registry_cache.get("listed"))
        return {"kind": "comp", "known": True, "index_authority": False,
                "inputs": [connector(e) for e in ins],
                "outputs": [connector(e) for e in outs]}

    def _builder_node_to_operator(self, node: Dict[str, Any], root_comp: str,
                                  registry_cache: Optional[Dict[str, Any]] = None,
                                  scope: tuple = ()) -> Operator:
        """Convert builder node to Operator. ``scope`` are the names of the components it
        is built in, for a node of the top level that names a ``"parent"``."""
        # The name is what the build reads. A "path" (td_convert's shape) says what the
        # operator is in, and ends with that name whatever is written there (ticket 239).
        name = [part for part in _called(node, "container").split("/") if part][-1]
        path = "/".join(["", *((root_comp, *scope) if scope else _above(node)), name])
        parent = "/".join(path.split("/")[:-1]) or None

        family_str, type_str = self._top_level_type(node)
        try:
            family = OperatorFamily(family_str)
        except ValueError:
            raise DesignError([self._node_problem(node, f"operator '{path}'")
                               or f"operator '{path}': unknown family '{family_str}'."])

        type_name = type_str

        # The flags the build gives it: a new operator's, with the design's in their place
        # (ticket 212; ``"flags"`` that is no object: design_parts.settle refused it)
        on = _operator_flags.settled(
            _design.token(dict(node, family=family_str, type=type_str)), node.get("flags"))
        flags = Flags(**{flag: on.get(flag, False) for flag in _FLAGS_READ + _FLAGS_KEPT_OFF})

        # Get parameters
        # A palette placeholder takes no parameter values (the builder drops them with a
        # warning, reported by the component-wiring stage), so none are checked here.
        parameters = ({} if node.get("palette")
                      else self._each_parameter(node.get("params", {})))

        # Optional position (so builder JSON can preserve network layout)
        position = None
        pos_data = node.get("position")
        if isinstance(pos_data, dict):
            viewport = pos_data.get("viewport")
            tile = pos_data.get("tile")
            if isinstance(tile, list) and 2 <= len(tile) < 4:   # without the size of its tile
                usual = ((_node_layout.COMP_TILE_W, _node_layout.COMP_TILE_H)
                         if _is_component_node(node)
                         else (_node_layout.TILE_W, _node_layout.TILE_H))
                size = _node_layout.tile_size(
                    node, _design.token(dict(node, family=family_str, type=type_str)), usual)
                tile = [*tile[:2], *size]
            if viewport is not None or tile is not None:
                position = Position(viewport=viewport, tile=tile)

        # Optional TD-specific metadata (used by fixture pipelines)
        custom_data = {}
        td_data = node.get("td", {})
        if isinstance(td_data, dict):
            if "parlanguage" in td_data:
                custom_data["parlanguage"] = td_data["parlanguage"]

        # Optional extra files (fixture passthrough, e.g. `.table` / `.text`)
        extra_files = {}
        extra_files_data = node.get("extra_files", {})
        if isinstance(extra_files_data, dict):
            for ext, file_data in extra_files_data.items():
                if not isinstance(file_data, dict):
                    continue
                content = file_data.get("content")
                if content is None:
                    continue
                extra_files[ext] = ExtraFile(
                    content=content,
                    is_binary=bool(file_data.get("is_binary", False)),
                    encoding=file_data.get("encoding", "utf-8"),
                )

        # Inputs: filled by _place_top_level_wires, which reads an operator's own
        # `inputs` with the builder's rules and numbers them with its top-level wires.
        inputs = []

        # Preserve the component interface BEFORE the network is flattened — a COMP's inner
        # ops are dropped by this conversion, blinding the component-source validator (BUG-3).
        component_io = extract_component_io(
            node, family, (registry_cache or {}).get("listed"))
        if component_io is not None:
            custom_data = {**custom_data, "component_io": component_io,
                           "component_interface": self._component_interface(
                               node, component_io,
                               registry_cache if registry_cache is not None else {})}

        return Operator(
            path=path,
            name=name,
            family=family,
            type=type_name,
            parent=parent,
            position=position,
            flags=flags,
            parameters=parameters,
            inputs=inputs,
            extra_files=extra_files,
            custom_data=custom_data,
        )

    @staticmethod
    def _params_given(network: TDNetwork, operator: Operator) -> Dict[str, Any]:
        """The parameters of ``operator`` as a design gives them. Those of a network read out
        of a file (it knows the file's own list of contents) say what the file leaves out
        where a design that leaves it out means something else (ticket 290)."""
        params = operator.parameters
        if not (params and network.lossless_data and network.lossless_data.toc_order):
            return params
        return _menu_values.with_menu_of_a_file(params, _design.token(
            {"type": operator.type, "family": operator.family.value}))

    def _operator_to_builder_node(self, operator: Operator,
                                  parameters: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Convert Operator to builder node, with ``parameters`` (``_params_given``) in place
        of its own."""
        parameters = operator.parameters if parameters is None else parameters
        # Use path as-is (already absolute)
        node = {
            "path": operator.path,
            "family": operator.family.value,
            "type": operator.type,
            "name": operator.name,
            "flags": {
                "bypass": operator.flags.bypass,
                "display": operator.flags.display,
                "render": operator.flags.render,
                "lock": operator.flags.lock
            }
        }

        starts = _operator_flags.starting(
            _design.token({"type": operator.type, "family": operator.family.value}))
        node["flags"].update((flag, False) for flag in _FLAGS_KEPT_OFF
                             if starts.get(flag) and not getattr(operator.flags, flag))

        # Preserve layout if present (optional in builder format)
        if operator.position and (operator.position.tile or operator.position.viewport):
            node["position"] = {
                "tile": operator.position.tile,
                "viewport": operator.position.viewport,
            }

        # Keep a palette / external .tox reference (the COMP type above is only its stand-in)
        cio = (operator.custom_data or {}).get("component_io") or {}
        if cio.get("kind") == "palette":
            node["palette"] = cio.get("palette")
        elif cio.get("kind") == "external_tox":
            node["external_tox"] = (operator.custom_data.get("component_interface") or {}).get("tox")

        # Preserve TD-specific metadata if present
        if operator.custom_data:
            td_data = {}
            if "parlanguage" in operator.custom_data:
                td_data["parlanguage"] = operator.custom_data["parlanguage"]
            if td_data:
                node["td"] = td_data

        # Preserve extra files for fixture workflows (keep scoped to data-carrying types)
        if operator.extra_files:
            # `toeexpand` emits additional operator sidecars beyond `.text/.table` (e.g. GLSL `.oldacbo`, some `.data`).
            # Keep this list tight but sufficient for small tox/toe fixtures to rebuild/collapse reliably.
            kept_exts = {"table", "text", "data", "oldacbo"}
            extra = {}
            for ext, ef in operator.extra_files.items():
                if ext not in kept_exts:
                    continue
                extra[ext] = {
                    "content": ef.content,
                    "is_binary": ef.is_binary,
                    "encoding": ef.encoding,
                }
            if extra:
                node["extra_files"] = extra

        # Add parameters if any (non-defaults only in builder)
        if parameters:
            node["params"] = self._serialize_parameters(parameters)

        # Add inputs if any
        if operator.inputs:
            node["inputs"] = [
                {"index": inp.index, "src": inp.src}
                for inp in operator.inputs
            ]

        return node

    def _wire_input_limits(self, node: Dict[str, Any], scope_name=None):
        """(OPType, minimum, maximum inputs, source parameter set from the first wire or
        None) of an ordinary operator for the shared wire rules, by the token the builder
        writes for it: the answer the builder gets (core/input_limits.py); None when not
        known (never judged)."""
        if _is_component_node(node):
            return None
        return _input_limits.limits_for_node(node, scope_name)

    def _wire_component_inputs(self, node: Dict[str, Any], registry_cache: Dict[str, Any]):
        """(In op names in connector order, index authority, tox, Out op names) of a
        registered palette node, for the shared wire rules; None when unknown here (an
        external .tox is read only by the build)."""
        if not node.get("palette") or not isinstance(node["palette"], str):
            return None
        if "registry" not in registry_cache:
            try:
                registry_cache["registry"] = self.component_registry() or {}
            except Exception:  # noqa: BLE001 - an unreadable registry knows nothing
                registry_cache["registry"] = {}
        spec = (registry_cache["registry"].get("components") or {}).get(node.get("palette"))
        if spec is None:
            return None
        io = _registry_connectors(spec)
        tox = str(spec.get("tox_path") or f"{node.get('palette')}.tox").replace("\\", "/")
        return ([d["name"] for d in io["inputs"]], io["index_authority"], tox,
                [d["name"] for d in io["outputs"]],
                *({d["name"]: d["family"] for d in io[side]} for side in ("inputs", "outputs")))

    def _place_top_level_wires(self, top_level, nodes, operators, paths, root_comp: str,
                               registry_cache: Dict[str, Any], written_at,
                               entries: Dict[int, str]
                               ) -> Tuple[List[Connection], List[Connection]]:
        """Top-level wires and the top-level operators' own `inputs`, numbered the way
        the builder numbers them (core/wires.py): a wire's number decides its input,
        'op/in2' on an ordinary operator is input 1, a number into a registered palette
        component names its In op, and wires without a number take the free inputs in
        the order given. Fills each operator's `inputs`; returns the wires those make and the
        top-level ones, as Connections. Only readable wires arrive here (the rest are
        DesignErrors).
        ``paths`` are the paths of the operators below the top level, as the wires name
        them: ``g/noise1`` for one that names the ``"parent"`` ``g``. ``entries`` receives
        where the design holds each Input and Connection made here (``written_at``:
        core/wires.py ``inputs_at``)."""
        by_path = {path: (node, op) for path, node, op in zip(paths, nodes, operators)}
        plain = {path for path, (_, op) in by_path.items()
                 if not (op.custom_data or {}).get("component_io")}

        def steps(end, home=()):
            """The names of an end from the top level down: 'project1/n', '/n', '../project1/n'
            and 'p/../n' are 'n'. With a component called project1, '/project1/out1' is its
            'out1' (core/wires.py ``own_level``, ``below_root``)."""
            down = []
            for step in [*home, *_wires.below_root(_wires.own_level(
                    [p for p in end.split("/") if p], None), by_path)]:
                if step == ".." and down and down[-1] != "..":
                    down.pop()
                else:
                    down.append(step)
            return down

        def path_of(names):
            """The path of what the names of an end lead to. What is no operator of this list
            (a component's Out op, a docked helper DAT) is named from the root."""
            at = by_path.get("/".join(names))
            return at[1].path if at else "/".join(["", root_comp, *names])

        wires = []
        for i, conn in enumerate(top_level):
            w, _ = _wires.read_wire(conn, "")
            if w:
                wires.append(dict(w, op=None, home=[],
                                  entry=written_at(conn) or f"connections[{i}]"))
        for path, node, op in zip(paths, nodes, operators):
            got, _ = _wires.read_op_inputs(node, "", None if "name" in node else op.name)
            wires.extend(dict(w, op=op, to=path, home=path.split("/")[:-1],
                              entry=written_at(node, w["at"])) for w in got)
        groups: Dict[str, List[dict]] = {}
        for w in wires:
            home, source, target = w["home"], steps(w["from"], w["home"]), steps(w["to"])
            at, below = _wires.node_at(by_path, "/".join(source))
            if at in plain and len(below) == 1 and _wires.out_suffix(below[0]):
                source = source[:-1]    # 'noise1/out1' on an ordinary one is 'noise1'
            n = w["input"]
            w["slot"] = n or 0
            at, below = _wires.node_at(by_path, "/".join(target))
            if w["op"] is None and at in plain and len(below) == 1:
                is_in, sn, problem = _wires.in_suffix(below[0])
                if is_in and not problem:
                    target, n, below = [at], (sn if sn is not None else n), []
                    w["input"] = n
            if at in plain and not below:
                groups.setdefault(at, []).append(w)
            elif w["op"] is None and n is not None and at:
                io = self._wire_component_inputs(by_path[at][0], registry_cache)
                if io is not None:
                    name, problem = _wires.component_input(
                        at, io[2], io[0], io[1], n, "/".join(below) or None, "")
                    if name and not problem:
                        target, w["slot"] = [at, name], 0
            beside = source[:len(home)] == home and len(source) > len(home)
            w["src"] = "/".join(source[len(home):]) if beside else path_of(source)
            w["ends"] = path_of(source), path_of(target)
        for target, ws in groups.items():
            placed, _ = _wires.place(target, ws)
            for slot, w in placed:
                w["slot"] = slot
        top_wires, own_wires = [], {}
        for w in wires:
            wire = Connection(source=w["ends"][0], target=w["ends"][1], source_output=0,
                              target_input=w["slot"])
            if w["op"] is not None:
                made = Input(index=w["slot"], src=w["src"])     # as the operator sees it
                w["op"].inputs.append(made)
                own_wires[id(made)] = wire
            else:
                made = wire
                top_wires.append(made)
            entries[id(made)] = w["entry"]
        for op in operators:
            op.inputs.sort(key=lambda i: i.index)
        return [own_wires[id(inp)] for op in operators for inp in op.inputs], top_wires

    # =========================================================================
    # Layer 3: Canonical JSON ↔ Extended JSON
    # =========================================================================

    def to_canonical(self, network: TDNetwork) -> Dict[str, Any]:
        """
        Convert Extended JSON (Layer 2) → Canonical JSON (Layer 3).

        Compresses using string tables for deduplication.

        Args:
            network: TDNetwork in Extended format

        Returns:
            Canonical JSON dict
        """
        # Build string table
        string_table = []
        string_map = {}  # str -> index

        def get_string_index(s: str) -> int:
            """Get or create string table index."""
            if s not in string_map:
                string_map[s] = len(string_table)
                string_table.append(s)
            return string_map[s]

        # Compress operators to array format
        compressed_nodes = []
        for operator in network.operators:
            node_record = [
                get_string_index(operator.path),          # 0: path
                get_string_index(operator.parent or ""),  # 1: parent
                get_string_index(operator.name),          # 2: name
                get_string_index(operator.family.value),  # 3: family
                get_string_index(operator.type),          # 4: type
                operator.position.viewport if operator.position else None,  # 5: viewport
                operator.position.tile if operator.position else None,      # 6: tile
                self._flags_to_bitmask(operator.flags),   # 7: flags bitmask
                self._serialize_parameters(self._params_given(network, operator))  # 8: parameters
            ]
            compressed_nodes.append(node_record)

        canonical = {
            "format_version": "2.0.0",
            "format_layer": "canonical",
            "metadata": {
                "project_name": network.metadata.project_name,
                "mode": network.metadata.mode,
                "root_comp": network.metadata.root_comp
            },
            "string_table": string_table,
            "compressed_nodes": compressed_nodes,
            "connections": [
                {
                    "from": get_string_index(conn.source),
                    "to": get_string_index(conn.target),
                    "to_input": conn.target_input
                }
                for conn in network.connections
            ]
        }

        return canonical

    def from_canonical(self, canonical_json: Dict[str, Any]) -> TDNetwork:
        """
        Convert Canonical JSON (Layer 3) → Extended JSON (Layer 2).

        Decompresses string tables.

        Args:
            canonical_json: Canonical JSON dict

        Returns:
            TDNetwork in Extended format
        """
        string_table = canonical_json.get("string_table", [])
        compressed_nodes = canonical_json.get("compressed_nodes", [])

        # Create metadata
        meta = canonical_json.get("metadata", {})
        metadata = Metadata(
            project_name=meta.get("project_name", "untitled"),
            mode=meta.get("mode", "toe"),
            root_comp=meta.get("root_comp", "project1")
        )

        # Decompress operators
        operators = []
        for node_record in compressed_nodes:
            path = string_table[node_record[0]]
            parent_str = string_table[node_record[1]] if node_record[1] < len(string_table) else ""
            parent = parent_str if parent_str else None
            name = string_table[node_record[2]]
            family = OperatorFamily(string_table[node_record[3]])
            type_name = string_table[node_record[4]]
            viewport = node_record[5]
            tile = node_record[6]
            flags_bitmask = node_record[7]
            parameters = self._each_parameter(node_record[8])

            position = Position(viewport=viewport, tile=tile) if (viewport or tile) else None
            flags = self._bitmask_to_flags(flags_bitmask)

            operator = Operator(
                path=path,
                name=name,
                family=family,
                type=type_name,
                parent=parent,
                position=position,
                flags=flags,
                parameters=parameters
            )
            operators.append(operator)

        # Decompress connections
        connections_data = canonical_json.get("connections", [])
        connections = []
        for conn_data in connections_data:
            connections.append(Connection(
                source=string_table[conn_data["from"]],
                target=string_table[conn_data["to"]],
                target_input=conn_data.get("to_input", 0)
            ))

        network = TDNetwork(
            format_version="2.0.0",
            format_layer=FormatLayer.EXTENDED,
            metadata=metadata,
            operators=operators,
            connections=connections
        )

        return network

    def _serialize_parameters(self, params: Any) -> Any:
        """Convert parameter values into JSON-serializable structures."""
        if isinstance(params, ParameterValue):
            data = {
                "value": params.value,
                "expression": params.expression,
                "language": params.language.value if params.language else None,
                "mode": params.mode.value if params.mode else None,
                "td_mode": getattr(params, "td_mode", None),
            }
            return {k: v for k, v in data.items() if v is not None}

        if isinstance(params, dict):
            return {k: self._serialize_parameters(v) for k, v in params.items()}

        if isinstance(params, list):
            return [self._serialize_parameters(v) for v in params]

        return params

    def _each_parameter(self, params: Any) -> Any:
        """The parameters of one operator, each value read on its own. The map itself is
        never one value, though its names may be those of a value object's keys: an Examine
        DAT's ``expression`` (ticket 253)."""
        if isinstance(params, dict):
            return {k: self._deserialize_parameters(v) for k, v in params.items()}
        return self._deserialize_parameters(params)

    def _deserialize_parameters(self, params: Any) -> Any:
        """Convert JSON parameter objects into ParameterValue instances when applicable."""
        if isinstance(params, dict):
            keys = set(params.keys())

            # Heuristic: ParameterValue dicts use semantic keys; vector dicts usually use numeric string keys.
            # Important: plain parameter maps can legitimately contain keys like "language" or "mode",
            # so only treat a dict as a ParameterValue when it includes an actual payload key.
            is_param_value = (
                ("value" in keys or "expression" in keys)
                and bool(keys & {"expression", "mode", "language", "td_mode"})
                and keys.issubset({"value", "expression", "language", "mode", "td_mode"})
            )
            if is_param_value:
                mode_str = params.get("mode", ParameterMode.CONSTANT.value)
                lang_str = params.get("language", ExpressionLanguage.PYTHON.value)
                try:
                    mode = ParameterMode(mode_str)
                except ValueError:
                    mode = ParameterMode.CONSTANT
                try:
                    language = ExpressionLanguage(lang_str)
                except ValueError:
                    language = ExpressionLanguage.PYTHON

                td_mode = params.get("td_mode", None)
                if td_mode is not None:
                    try:
                        td_mode = int(td_mode)
                    except (TypeError, ValueError):
                        td_mode = None

                return ParameterValue(
                    value=params.get("value"),
                    expression=params.get("expression"),
                    language=language,
                    mode=mode,
                    td_mode=td_mode,
                )

            return {k: self._deserialize_parameters(v) for k, v in params.items()}

        if isinstance(params, list):
            return [self._deserialize_parameters(v) for v in params]

        return params

    def _flags_to_bitmask(self, flags: Flags) -> int:
        """Convert Flags to bitmask."""
        bitmask = 0
        if flags.display:
            bitmask |= 1  # bit 0
        if flags.render:
            bitmask |= 2  # bit 1
        if flags.bypass:
            bitmask |= 4  # bit 2
        if flags.lock:
            bitmask |= 8  # bit 3
        if flags.viewer:
            bitmask |= 16  # bit 4
        if flags.current:
            bitmask |= 32  # bit 5
        if flags.pickable:
            bitmask |= 64  # bit 6
        if flags.activate:
            bitmask |= 128  # bit 7
        if not flags.expose:
            bitmask |= 256  # bit 8: hidden
        return bitmask

    def _bitmask_to_flags(self, bitmask: int) -> Flags:
        """Convert bitmask to Flags."""
        return Flags(
            display=bool(bitmask & 1),
            render=bool(bitmask & 2),
            bypass=bool(bitmask & 4),
            lock=bool(bitmask & 8),
            viewer=bool(bitmask & 16),
            current=bool(bitmask & 32),
            pickable=bool(bitmask & 64),
            activate=bool(bitmask & 128),
            expose=not bitmask & 256
        )

    # =========================================================================
    # Helper: Direct conversions
    # =========================================================================

    def builder_to_lossless(self, builder_json: Dict[str, Any]) -> Dict[str, Any]:
        """
        Direct conversion: Builder → Lossless.

        Note: Lossless requires .toe.dir file data, so this only creates structure.

        Args:
            builder_json: Builder JSON

        Returns:
            Extended JSON with lossless_data placeholder
        """
        network = self.from_builder(builder_json)
        network.format_layer = FormatLayer.LOSSLESS
        network.lossless_data = LosslessData()
        return network

    def builder_to_canonical(self, builder_json: Dict[str, Any]) -> Dict[str, Any]:
        """Direct conversion: Builder → Canonical. Raises DesignError for a design that
        cannot be read, and for one the canonical form cannot hold whole (``not_carried``)."""
        network = self.from_builder(builder_json)
        lost = self.not_carried(builder_json)
        if lost:
            raise DesignError(["The canonical form cannot hold this design whole, so nothing "
                               f"was converted. Not carried: {lost}. "
                               "td_build_project builds the design as it is."])
        # An operator called like the root gets the root in front: "/project1" beside
        # "/project1/a" is what a file says that lists its root (ticket 293, ``not_said``).
        root = f"/{network.metadata.root_comp}"
        placed = {f"/{name}": f"{root}/{name}" for name in (
            _design.PROJECT_ROOT, network.metadata.root_comp)}
        for operator in network.operators:
            if operator.path in placed:
                operator.path, operator.parent = placed[operator.path], root
        for wire in network.connections:
            wire.source = placed.get(wire.source, wire.source)
            wire.target = placed.get(wire.target, wire.target)
        return self.to_canonical(network)

    def not_carried(self, builder_json: Dict[str, Any]) -> str:
        """The parts of a design the canonical form does not carry (ticket 186), a phrase
        for each with the nodes that have it and, where the form has a place for the same
        thing, how to write it there. The design is read by its reader (core/design.py):
        its nodes, and the keys that only remark on something. Each node is told of as the
        design lists it: one that names a ``"parent"`` by that key."""
        tree = _design.read(builder_json)
        flat = tree.listed_as
        lost: Dict[str, List[str]] = {}     # what is lost -> the nodes that have it
        advice: Dict[str, str] = {}

        def lose(what, node, instead=""):
            lost.setdefault(what, []).append(node)
            if instead:
                advice.setdefault(what, f", write {instead}")

        def left_over(held, kind):
            """The keys of ``held`` that hold something and are not carried."""
            return [(key, value) for key, value in held.items()
                    if key not in _CARRIED[kind] and key not in _design.REMARK_KEYS
                    and not str(key).startswith("_") and value not in (None, "", [], {})]

        for key, value in left_over(flat, "design"):
            if key == "containers":
                continue                    # by name, below
            lose(f'"{key}" of the design', "",
                 '"meta": ' + json.dumps({"project_name": value}) if key == "project" else "")
        meta = flat.get("meta")
        root_comp = _root_comp(meta if isinstance(meta, dict) else {})
        for key, _ in left_over(meta if isinstance(meta, dict) else {}, "meta"):
            lose(f'"{key}" of "meta"', "")
        for raw in (raw for key in ("containers", "operators") for raw in flat.get(key) or []):
            node = tree.node_of(tree.own(raw))
            if node is None:                # no object: from_builder refuses it. An entry
                if isinstance(raw, dict):   # that only lists what is in its "parent"
                    lose('"containers"', str(raw.get("parent")))
                continue
            if node.kind != "operator":
                lose('"containers"', node.name)
                continue
            for key, value in left_over(raw, "operator"):
                instead = ""
                if key == "parameters":
                    instead = 'the values under "params"'
                elif key == "expressions" and isinstance(value, dict):
                    name, text = next(iter(value.items()))
                    instead = '"params": ' + json.dumps({name: {"expr": text}})
                lose(f'"{key}"', node.name, instead)
            if not _wires.in_the_root(_above(raw), root_comp):
                lose(_INTO.format("path"), f"{node.name} at {raw['path']}")
            family, kind = self._top_level_type(raw)
            if not _is_component_node(raw) and node.token != _design.token(
                    dict(raw, family=family, type=kind), node.container_path, node.is_container):
                lose('the type', node.name, f'"type": "{node.token}"')   # e.g. none is given
            starts = _operator_flags.starting(node.token)
            for flag, on in _operator_flags.given(raw.get("flags")).items():
                if on and flag not in _FLAGS_READ and not starts.get(flag):
                    lose(f'"flags" {flag}', node.name)
            at = _node_layout.stated_position(raw)
            if at is not None and not (isinstance(at, dict) and set(at) <= {"tile", "viewport"}):
                got = _node_layout.given_position(raw)
                lose('"position"', node.name,
                     '"position": ' + json.dumps({"tile": got}) if got else "")
        advice['"containers"'] = " with what is inside them"
        advice[_INTO.format("path")] = _AT_THE_TOP
        return _phrases(lost, advice)

    def canonical_to_builder(self, canonical_json: Dict[str, Any]) -> Dict[str, Any]:
        """Direct conversion: Canonical → Builder. Raises DesignError for a file that says
        more of where its operators are than a design's own list can (``not_said``)."""
        network = self.from_canonical(canonical_json)
        lost = self.not_said(network)
        if lost:
            raise DesignError(["The builder design of this file would not build what the file "
                               f"says, so nothing was converted. Not carried: {lost}."])
        return self.to_builder(network)

    @staticmethod
    def not_said(network: TDNetwork) -> str:
        """What a canonical file says of its operators that the builder design does not
        (ticket 293), in the words of ``not_carried``. The design is one list, and a build
        writes each operator of it into the root, by its ``name``: a file whose ``path``,
        ``parent`` and ``name`` say anything else built other files without a word."""
        root_comp = _root_comp({"root_comp": network.metadata.root_comp})
        lost: Dict[str, List[str]] = {}
        # what is listed as an operator and has others in it, where that is the root itself
        roots = {(root,) for root in (_design.PROJECT_ROOT, root_comp)} & {
            tuple(above) for op in network.operators
            for above in (_parts(op.path)[:-1], _parts(op.parent))}
        for op in network.operators:
            path, parent = _parts(op.path), _parts(op.parent)
            if not _wires.in_the_root(path[:-1], root_comp):
                lost.setdefault(_INTO.format("path"), []).append(f"{op.name} at {op.path}")
            elif not _wires.in_the_root(parent, root_comp):
                lost.setdefault(_INTO.format("parent"), []).append(f"{op.name} in {op.parent}")
            elif op.path and not path or tuple(path) in roots:
                lost.setdefault(_THE_ROOT, []).append(f"{op.name} at {op.path}")
            elif path and path[-1] != op.name:
                lost.setdefault(_TWO_NAMES, []).append(f"{op.name} at {op.path}")
        instead = _AT_THE_TOP + ('. Write a builder design with each of these in the '
                                 '"operators" of its component')
        return _phrases(lost, {
            _INTO.format("path"): instead, _INTO.format("parent"): instead,
            _TWO_NAMES: ', where a build reads the "name" and a wire the "path": '
                        'write the same name in both',
            _THE_ROOT: ', which every build writes itself: leave it out'})

    def convert(self, network_json: Dict[str, Any], source: str, target: str) -> Dict[str, Any]:
        """The conversion between the two JSON layers ("builder", "canonical") that the
        td_convert tool and its command line both make. A design in the layer it is wanted
        in is given back as it is."""
        if source == target:
            return network_json
        if source == "builder":
            return self.builder_to_canonical(network_json)
        return self.canonical_to_builder(network_json)
