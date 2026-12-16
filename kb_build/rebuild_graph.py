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
     operators the census no longer has are reported, never deleted.

Reads the shipped gpickle, writes the rebuilt one to the output folder it is
given (build_kb passes its --out; the stand-alone command takes --out, default
Output/KB). Never commits a KB.
"""
from __future__ import annotations

import argparse
import json
import pickle
import re
from collections import Counter
from pathlib import Path

import common as C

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
    fam, _, base = ty.partition(":")
    if base and (base + fam).lower() == primary.rpartition("/")[2].lower():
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
        report[fam] = {"census": len(real), "had": len(set(real) & had),
                       "created": created,
                       "not_in_census": sorted(x for x in had if x and x not in set(real))}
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


def build(idn: C.Identity, out_dir: Path | None = None) -> dict:
    """Rebuild the graph into ``out_dir`` (default C.OUT, the stand-alone
    command's folder). build_kb MUST pass its own output folder: writing to
    the default instead left ``--out X`` without a graph while the default
    folder was overwritten unasked."""
    src = C.SHIPPED_KB / "knowledge_graph_enhanced.gpickle"
    g = pickle.loads(src.read_bytes())
    nodes, edges = g["nodes"], g["edges"]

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
