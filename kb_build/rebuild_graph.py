"""
§6.11 / deferral #1 — knowledge-graph rebuild (transform, not from scratch).

The enhanced gpickle the graph MCP tools consume (find_operator_combination,
get_network_patterns, find_similar_patterns) has two measured defects
(tool_coverage baseline): find_operator_combination resolves only 4/8 intents and
get_network_patterns signatures are 100% readMe-polluted. Both are node-content
problems, so we transform the shipped graph in place rather than re-derive 37k
nodes:

  1. HELPER FILTER — drop readMe/annotate/info helper ops from ExampleNetwork
     operators and from NetworkPattern signatures (the DAT:text / COMP:annotate
     nodes that pollute every signature).
  2. OPTYPE NORMALIZATION — rewrite the TD short .n token base to the canonical
     OPType base on example + pattern operator tokens, so a natural canonical
     query (COMP:geometry, COMP:camera, TOP:composite) resolves. The tool matches
     req_type as a SUBSTRING of the example type, so the example must carry the
     long canonical form.
  3. CANONICAL IDENTITY — enrich Operator nodes with the spaced canonical name +
     python_class + .n token, joined from operators.json.
  4. CENSUS NODES — give every operator in the live census an Operator node
     (keyed on family + OPType), so an operator new since the graph was made is
     not invisible to list_pop_operators / query_graph(family=...). Nodes for
     operators the census no longer has are reported; only the ones the
     registry retires are deleted (step 6).
  5. RECAPTURED EXAMPLES (edit 8) -- the ExampleNetwork nodes of the
     operators in opsnippets.RECAPTURE get the examples read again from the
     installed TouchDesigner (operators inside components included), with
     their OperatorInstance / ParameterConfig nodes and wires.
  6. LIFECYCLE (edits 6 and 7) -- the Operator nodes of retired operators
     (``idn.retired``) are removed with their edges; a kept old operator's node
     carries ``lifecycle`` and ``successor`` from the registry, so family
     listings can leave it out while a lookup by its old name still finds the
     pointer.

Reads the shipped gpickle, writes the rebuilt one to the output folder it is
given (build_kb passes its --out; the stand-alone command takes --out, default
Output/KB). Never commits a KB.
"""
from __future__ import annotations

import argparse
import json
import pickle
import re
import sys
from collections import Counter
from pathlib import Path

import common as C
import opsnippets

# TD short .n-token base -> canonical OPType base. The 3 that break the measured
# intents (geo/cam/comp) plus well-known TD abbreviations; each canonical target is
# verified to exist in operators.json before it is applied (see build()).
ABBREV = {
    ("COMP", "geo"): "geometry",
    ("COMP", "cam"): "camera",
    ("TOP", "comp"): "composite",
    ("TOP", "chanmix"): "channelmix",
    ("TOP", "hsvrgb"): "hsvtorgb",
    ("TOP", "rgbhsv"): "rgbtohsv",
    ("TOP", "tex3d"): "texture3d",
    ("DAT", "datexec"): "datexecute",
    ("DAT", "parexec"): "parameterexecute",
    ("COMP", "geotext"): "geometry",
}

# An op is a non-structural helper if its name or type marks it as documentation.
_HELPER_NAME = re.compile(r"(readme|annotate|comment)", re.I)
_HELPER_TYPES = {"COMP:annotate"}


def _is_helper(op: dict, primary: str = "") -> bool:
    """``primary`` is the example's own operator ('DAT/textDAT'): there only a
    readMe of that type is a helper, or an Annotate COMP example loses its
    annotates and a Text DAT example its Text DATs."""
    name = str(op.get("name") or "")
    ty = str(op.get("type") or "")
    if opsnippets.is_own_type(ty, primary.rpartition("/")[2]):
        return "readme" in name.lower()
    if ty in _HELPER_TYPES:
        return True
    if ty == "DAT:text" and _HELPER_NAME.search(name):
        return True
    return bool(_HELPER_NAME.search(name))


def _norm_type(ty: str) -> str:
    """Apply the abbreviation map to a 'FAMILY:base' token."""
    if not ty or ":" not in ty:
        return ty
    fam, b = ty.split(":", 1)
    repl = ABBREV.get((fam.upper(), b.lower()))
    return f"{fam}:{repl}" if repl else ty


def _polluted(sig: str) -> bool:
    s = (sig or "").lower()
    return "dat:text" in s or "readme" in s


def add_census_operator_nodes(nodes: dict, census: dict[str, list[str]],
                              idn: C.Identity) -> dict:
    """Create an Operator node for each census operator that has none, then
    check every family's census operators all have a node. Mutates ``nodes``;
    returns {family: {census, had, created, not_in_census}}. An Operator node
    is matched on (family, name == OPType), the shape the graph tools read.

    Raises RuntimeError if a family still misses a census operator afterwards,
    which fails the build (build_kb.stage_graph)."""
    by_token: dict[str, dict] = {}
    for o in idn.operators:
        t = idn.n_token(o)
        if t:
            by_token.setdefault(t, o)
    have: dict[str, set] = {}
    for n in nodes.values():
        if n.get("type") == "Operator":
            have.setdefault(n.get("family") or "", set()).add(n.get("name"))
    report: dict[str, dict] = {}
    for fam in sorted(set(census) | set(have)):
        real = list(census.get(fam) or [])
        had = have.get(fam, set())
        created = []
        for t in real:
            if t in had:
                continue
            rec = by_token.get(t)
            nid = f"op:{fam}/{t}"
            if nid in nodes:                    # id taken by a differently named node
                nid = f"op:{fam}/{t}#census"
            nodes[nid] = {
                "type": "Operator", "id": nid, "name": t, "family": fam,
                "full_key": f"{fam}/{t}", "example_count": 0,
                "has_text_knowledge": False, "has_network_knowledge": False,
                "canonical_name": rec.get("name") if rec else None,
                "python_class": rec.get("python_class") if rec else None,
                "n_token": t, "optype": t, "source": "census",
            }
            created.append(t)
        real_set = set(real)
        report[fam] = {"census": len(real), "had": len(real_set & had),
                       "created": created,
                       "not_in_census": sorted(x for x in had if x and x not in real_set)}
    after: dict[str, set] = {}
    for n in nodes.values():
        if n.get("type") == "Operator":
            after.setdefault(n.get("family") or "", set()).add(n.get("name"))
    short = {f: len(set(v) - after.get(f, set())) for f, v in census.items()
             if set(v) - after.get(f, set())}
    if short:
        raise RuntimeError(f"graph lacks Operator nodes for census operators {short}; "
                           f"the census node pass is broken -- fix it before staging a graph")
    return report


def inject_recaptured(nodes: dict, edges: list, fresh: dict[str, list[dict]]) -> dict:
    """Put the recaptured examples (opsnippets.recaptured) into the graph:
    the ExampleNetwork node's operators / connections / network_pattern /
    is_useful, and its OperatorInstance + ParameterConfig nodes with their
    CONTAINS_OPERATOR / HAS_PARAMETER / CONNECTS_TO edges (old ones replaced).
    A node the graph lacks is created under its operator. Mutates both."""
    import copy

    stats = Counter()
    old_ids: set[str] = set()
    new_edges: list[dict] = []
    for optype, examples in sorted(fresh.items()):
        fam = opsnippets.primary_type(optype).partition(":")[0]
        for ex in examples:
            eid = f"{fam}/{optype}/{ex['name']}"
            nid = f"ex:{eid}"
            node = nodes.get(nid)
            if node is None:
                node = nodes[nid] = {
                    "type": "ExampleNetwork", "id": nid, "example_id": eid,
                    "operator_type": f"{fam}/{optype}", "example_name": ex["name"],
                    "label": "", "topic": "", "text_explanation": "", "has_text": False}
                if f"op:{fam}/{optype}" in nodes:
                    new_edges.append({"from": f"op:{fam}/{optype}", "to": nid,
                                      "type": "DEMONSTRATES",
                                      "properties": {"example_name": ex["name"]}})
                stats["examples_created"] += 1
            ops = copy.deepcopy(ex["operators"])
            node["operators"] = ops
            node["connections"] = copy.deepcopy(ex["connections"])
            node["network_pattern"] = dict(ex.get("network_pattern") or {})
            node["has_network"] = bool(ops)
            node["is_useful"] = any(not _is_helper(o, node["operator_type"]) for o in ops)
            if not node.get("text_explanation"):
                readme = opsnippets.readme_text(ex)
                if readme:
                    node["text_explanation"] = " ".join(readme.split())[:600]
                    node["has_text"] = True
            stats["examples_recaptured"] += 1
            stats["examples_useful"] += int(node["is_useful"])

            prefix = f"inst:{eid}/"
            old_ids |= {k for k, n in nodes.items()
                        if (n.get("type") == "OperatorInstance" and k.startswith(prefix))
                        or (n.get("type") == "ParameterConfig"
                            and str(n.get("operator_instance", "")).startswith(prefix))}
            for o in ops:
                iid = prefix + o["name"]
                role = "documentation" if _is_helper(o, node["operator_type"]) else "functional"
                nodes[iid] = {"type": "OperatorInstance", "id": iid, "name": o["name"],
                              "operator_type": o["type"], "in_example": eid,
                              "parameters": dict(o.get("parameters") or {})}
                new_edges.append({"from": nid, "to": iid, "type": "CONTAINS_OPERATOR",
                                  "properties": {"operator_type": o["type"], "role": role}})
                for pk, pv in (o.get("parameters") or {}).items():
                    pid = f"param:{iid}/{pk}"
                    nodes[pid] = {"type": "ParameterConfig", "id": pid, "parameter_name": pk,
                                  "value": pv, "operator_instance": iid}
                    new_edges.append({"from": iid, "to": pid, "type": "HAS_PARAMETER",
                                      "properties": {"parameter_name": pk,
                                                     "is_key_parameter": False}})
            for c in node["connections"]:
                new_edges.append({"from": prefix + c["from"], "to": prefix + c["to"],
                                  "type": "CONNECTS_TO",
                                  "properties": {"to_input": c.get("to_input", "0")}})
    keep_new = {e["to"] for e in new_edges} | {e["from"] for e in new_edges}
    stale = old_ids - keep_new
    for k in stale:
        nodes.pop(k, None)
    if old_ids:
        edges[:] = [e for e in edges
                    if e.get("from") not in old_ids and e.get("to") not in old_ids]
    edges.extend(new_edges)
    stats["stale_nodes_removed"] = len(stale)
    return dict(stats)


def apply_lifecycle(nodes: dict, edges: list, idn: C.Identity) -> dict:
    """Remove the Operator nodes (and edges) of retired operators; tag the
    nodes of kept old ones with ``lifecycle`` / ``successor``. Matched on
    family + the spelling-insensitive name or canonical name; a node the
    census lists is never touched. Mutates both; returns what it did."""
    census = {(f, t) for f, ts in (idn.census or {}).items() for t in ts}
    retired = {(f, C._norm(n)) for f, n in getattr(idn, "retired", set()) or ()}
    kept = {(o.get("family"), C._norm(o.get("name"))): o
            for o in idn.operators if o.get("lifecycle")}
    removed, tagged = [], []
    for nid, n in list(nodes.items()):
        if n.get("type") != "Operator":
            continue
        fam = n.get("family")
        if (fam, n.get("name")) in census:
            continue
        keys = {C._norm(n.get("name")), C._norm(n.get("canonical_name"))} - {""}
        if any((fam, k) in retired for k in keys):
            del nodes[nid]
            removed.append(nid)
            continue
        rec = next((kept[(fam, k)] for k in sorted(keys) if (fam, k) in kept), None)
        if rec is not None:
            n["lifecycle"] = rec["lifecycle"]
            n["successor"] = rec.get("successor")
            tagged.append(nid)
    if removed:
        gone = set(removed)
        edges[:] = [e for e in edges if e.get("from") not in gone and e.get("to") not in gone]
    return {"removed": sorted(removed), "tagged": sorted(tagged)}


def _values_as_texts(graph: dict) -> None:
    """The values of the shipped graph as texts, by the rule the server reads it with
    (MCP/server_core/enhanced_graph_query.py)."""
    if str(C.REPO) not in sys.path:
        sys.path.insert(0, str(C.REPO))
    import bootstrap
    bootstrap.setup()
    from enhanced_graph_query import values_as_texts
    values_as_texts(graph)


def build(idn: C.Identity, out_dir: Path | None = None,
          fresh: dict[str, list[dict]] | None = None) -> dict:
    """Rebuild the graph into ``out_dir`` (default C.OUT, the stand-alone
    command's folder). build_kb MUST pass its own output folder: writing to
    the default instead left ``--out X`` without a graph while the default
    folder was overwritten unasked. ``fresh``: the recaptured examples
    (default opsnippets.recaptured(), the same ones the chunks use)."""
    if fresh is None:
        fresh = opsnippets.recaptured()
    src = C.SHIPPED_KB / "knowledge_graph_enhanced.gpickle"
    g = pickle.loads(src.read_bytes())
    _values_as_texts(g)             # what is read again below are texts already
    nodes, edges = g["nodes"], g["edges"]
    recaptured = inject_recaptured(nodes, edges, fresh)

    # verify abbreviation targets exist in operators.json (family base set)
    fam_bases = {}
    for o in idn.operators:
        fam = o.get("family")
        if not fam:
            continue
        nb = re.sub(r"[^a-z0-9]", "", (o.get("name") or "").lower()).replace(fam.lower(), "")
        nt = idn.n_token(o) or ""
        fam_bases.setdefault(fam, set()).add(nb)
        if nt:
            fam_bases[fam].add(re.sub(r"[^a-z0-9]", "", nt.lower()).replace(fam.lower(), ""))
    applied = {k: v for k, v in ABBREV.items() if v in fam_bases.get(k[0], set())}
    dropped_abbrev = {k: v for k, v in ABBREV.items() if k not in applied}

    stats = Counter()

    # --- ExampleNetwork: filter helpers + normalize op tokens ---
    for n in nodes.values():
        if n.get("type") != "ExampleNetwork":
            continue
        ops = n.get("operators", []) or []
        kept = []
        for op in ops:
            if _is_helper(op, str(n.get("operator_type") or "")):
                stats["ex_helpers_dropped"] += 1
                continue
            new_ty = _norm_type(op.get("type", ""))
            if new_ty != op.get("type"):
                stats["ex_types_normalized"] += 1
                op["type"] = new_ty
            kept.append(op)
        n["operators"] = kept

    # --- NetworkPattern: drop helper tokens + normalize + recompute signature ---
    kept_patterns = {}
    for nid, n in list(nodes.items()):
        if n.get("type") != "NetworkPattern":
            continue
        try:
            toks = json.loads((n.get("operator_types") or "[]").replace("'", '"'))
        except Exception:
            toks = [t.strip() for t in (n.get("pattern_signature") or "").split("+")]
        clean = []
        for t in toks:
            t = t.strip()
            if not t or t == "DAT:text" or t in _HELPER_TYPES or _HELPER_NAME.search(t):
                continue
            clean.append(_norm_type(t))
        clean = sorted(set(clean))
        if len(clean) < 2:                      # nothing meaningful left → drop the pattern
            del nodes[nid]
            stats["patterns_dropped"] += 1
            continue
        n["operator_types"] = json.dumps(clean)
        n["pattern_signature"] = " + ".join(clean)
        kept_patterns[nid] = n
    stats["patterns_kept"] = len(kept_patterns)
    stats["patterns_polluted_after"] = sum(1 for n in kept_patterns.values()
                                           if _polluted(n.get("pattern_signature", "")))

    # --- Operator nodes: canonical identity from operators.json ---
    by_fam_base = {}
    for o in idn.operators:
        fam = o.get("family")
        if not fam:
            continue
        nb = re.sub(r"[^a-z0-9]", "", (o.get("name") or "").lower())
        by_fam_base[(fam, nb)] = o
    for n in nodes.values():
        if n.get("type") != "Operator":
            continue
        fam = n.get("family")
        nm = re.sub(r"[^a-z0-9]", "", str(n.get("name") or "").lower())
        rec = by_fam_base.get((fam, nm))
        if rec:
            n["canonical_name"] = rec.get("name")
            n["python_class"] = rec.get("python_class")
            n["n_token"] = idn.n_token(rec)
            n["optype"] = n["n_token"] or ""      # census-gated, never a stripped class
            stats["operators_identity_enriched"] += 1

    # --- retired operators lose their node; kept old ones carry the pointer ---
    lifecycle = apply_lifecycle(nodes, edges, idn)
    stats["operator_nodes_retired"] = len(lifecycle["removed"])
    stats["operator_nodes_tagged"] = len(lifecycle["tagged"])
    print(f"[graph] lifecycle: removed {lifecycle['removed']}; tagged {lifecycle['tagged']}")

    # --- every census operator gets a node; ones the census lacks are reported ---
    census = idn.census
    if not census:
        raise RuntimeError("no live census to check the graph's operators against; "
                           "restore eval/ground_truth/td_census.json in the main tree")
    census_report = add_census_operator_nodes(nodes, census, idn)
    stats["operator_nodes_created"] = sum(len(r["created"]) for r in census_report.values())
    stats["operator_nodes_not_in_census"] = sum(len(r["not_in_census"])
                                                for r in census_report.values())
    for fam, r in census_report.items():
        print(f"[graph] {fam}: census {r['census']}, had {r['had']}, "
              f"created {len(r['created'])} {r['created'][:8]}"
              f"{' ...' if len(r['created']) > 8 else ''}; "
              f"not in census (kept, owner decides): {r['not_in_census']}")

    out_dir = Path(out_dir) if out_dir is not None else C.OUT
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "knowledge_graph_enhanced.gpickle"
    out.write_bytes(pickle.dumps(g, protocol=pickle.HIGHEST_PROTOCOL))

    return {"out": str(out), "nodes": len(nodes), "edges": len(edges),
            "abbrev_applied": {f"{k[0]}:{k[1]}": v for k, v in applied.items()},
            "abbrev_skipped": {f"{k[0]}:{k[1]}": v for k, v in dropped_abbrev.items()},
            "census": census_report,
            "lifecycle": lifecycle,
            "recaptured_examples": recaptured,
            "stats": dict(stats)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="rebuild the knowledge graph into a staged KB")
    ap.add_argument("--out", default=str(C.OUT),
                    help="KB folder to write the gpickle + receipt to (default: Output/KB)")
    args = ap.parse_args(argv)
    out_dir = Path(args.out)
    idn = C.Identity()
    res = build(idn, out_dir)
    print(json.dumps(res, indent=2))
    # standalone rebuild replaced the gpickle in the staged KB -> re-receipt it
    # (inside build_kb the final kb_build receipt covers this instead)
    C.write_kb_receipt(out_dir, "rebuild_graph")


if __name__ == "__main__":
    main()
