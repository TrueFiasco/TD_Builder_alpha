#!/usr/bin/env python3
"""
Unified Graph Query
Queries BOTH old graph (wiki docs) AND enhanced graph (examples)
Ensures we find all available data
"""

import importlib.util
import re
from pathlib import Path
from typing import Dict, List, Optional, Any, Set, Union
from collections import defaultdict

import python_classes  # the KB's class records (ticket 224; pure)

_FAMILIES = ('CHOP', 'TOP', 'SOP', 'MAT', 'DAT', 'COMP', 'POP')
USED_IN_IDS = 8                 # example ids a "none of its own" answer names
_WELL_FORMED_CLASS = re.compile(r'^([a-z0-9]+)(CHOP|TOP|SOP|MAT|DAT|COMP|POP)_Class$')


def _compact_op_key(name: str) -> str:
    """'Movie File In TOP' / 'moviefileinTOP' / 'Art-Net DAT' -> one comparable key
    ('moviefileintop', 'artnetdat'): lower-cased, everything but letters and digits dropped."""
    return re.sub(r'[^a-z0-9]', '', (name or '').lower())

def _strip_class_suffix(name: str) -> str:
    """'feedbackTOP_Class' (the Python class name, as KB recipes spell it) ->
    'feedbackTOP'."""
    return name[:-len('_Class')] if isinstance(name, str) and name.endswith('_Class') else name


# Docked-DAT specs (KB/docked_dats.json), loaded once and surfaced in get_operator_info
# so experts see which helper DATs the builder auto-creates + docks for an op.
_DOCKED_DATS_KB: Optional[Dict] = None


def _load_docked_dats_kb() -> Dict:
    """Load + cache the docked-DAT specs (KB/docked_dats.json). Returns {} if absent."""
    global _DOCKED_DATS_KB
    if _DOCKED_DATS_KB is None:
        import json
        try:
            from paths import kb_docked_dats_path
            with open(kb_docked_dats_path(), 'r', encoding='utf-8') as f:
                _DOCKED_DATS_KB = json.load(f)
        except Exception as e:
            print(f"Warning: docked_dats.json not loaded: {e}")
            _DOCKED_DATS_KB = {}
    return _DOCKED_DATS_KB


class UnifiedGraphQuery:
    """
    Queries both knowledge sources:
    1. Old graph (td_knowledge_graph.gpickle) - Wiki documentation with ALL operators
    2. Enhanced graph (td_knowledge_graph_enhanced.gpickle) - Real examples with network topology
    """

    def __init__(self,
                 graphrag_json_path: str = "./td_graphrag.json",
                 enhanced_graph_path: str = "./td_knowledge_graph_enhanced.gpickle",
                 enriched_wiki_path: str = "./kb_pipeline/data/wiki_docs/td_universal_parsed_enriched.json"):

        print("[INIT] Loading Unified Graph Query...")

        # Load wiki documentation directly from JSON (no networkx needed!)
        self.wiki_data = {}
        self.wiki_loaded = False

        # Also load enriched wiki (with ground truth params)
        self.enriched_wiki = {}
        self._operators_file = None          # the operators.json this graph has parsed
        self._operator_identities = []
        self.enriched_loaded = False
        # The wiki pages of operators.json's `concepts` list, as stored: the offline
        # server reads them through get_operator_info (guide_pages.py, ticket 56).
        self.guide_records: List[Dict] = []
        # Its `classes` list, the pages on TouchDesigner's Python classes, each member
        # kept once (python_classes.py, ticket 224).
        self.class_records: List[tuple] = []
        # The TouchDesigner build the parameters' `starts_at` values were read on
        # (ticket 101), "" for a KB without them.
        self.starts_measured_on = ""

        # B04 cross-op indices — built from td_graphrag.json when present, ELSE
        # rebuilt from operators.json (_build_indices_from_enriched) so dropping the
        # 58MB graphrag dump doesn't disable get_related_operators. Pre-init here so it
        # returns [] cleanly only when NEITHER source is available.
        self.op_id_to_name: Dict[str, str] = {}
        self.op_id_to_family: Dict[str, str] = {}
        self.op_name_to_id: Dict[str, str] = {}
        self.related_to_index: Dict[str, List[str]] = defaultdict(list)
        self.param_to_ops: Dict[str, List[str]] = defaultdict(list)
        self.universal_params: Set[str] = set()
        self.indices_loaded = False   # True once EITHER source populates the indices

        try:
            print("  Loading wiki documentation (td_graphrag.json)...")
            import json
            with open(graphrag_json_path, 'r', encoding='utf-8') as f:
                graphrag = json.load(f)

            # Index operators and their parameters
            nodes = graphrag['graph']['nodes']
            edges = graphrag['graph']['edges']

            # Build operator index
            operator_nodes = {n['id']: n for n in nodes if n.get('type') == 'operator'}
            parameter_nodes = {n['id']: n for n in nodes if n.get('type') == 'parameter'}

            # Build parameter relationships
            for op_id, op_node in operator_nodes.items():
                op_props = op_node.get('properties', {})
                params = {}

                # Find parameters connected to this operator
                param_edges = [e for e in edges if e['from'] == op_id and e['type'] == 'has_parameter']

                for edge in param_edges:
                    param_id = edge['to']
                    if param_id in parameter_nodes:
                        param_props = parameter_nodes[param_id].get('properties', {})
                        param_code = param_props.get('code', param_id)
                        params[param_code] = {
                            'code': param_code,
                            'display_name': param_props.get('display_name', param_code),
                            'section': param_props.get('section', 'Unknown'),
                            'description': param_props.get('description', '')
                        }

                op_name = op_props.get('name', op_id)
                self.wiki_data[op_name.lower()] = {
                    'operator_name': op_name,
                    'family': op_props.get('family', 'Unknown'),
                    'description': op_props.get('description', ''),
                    'parameters': params
                }

            # B04 — build operator/param indices for get_related_operators.
            # Source A: related_to edges (wiki cross-references).
            # Source B: has_parameter edges (already iterated above per-operator —
            # we re-scan once here to build the cross-op param→ops index).
            for op_id, op_node in operator_nodes.items():
                op_props = op_node.get('properties', {})
                self.op_id_to_name[op_id] = op_props.get('name', op_id)
                self.op_id_to_family[op_id] = op_props.get('family', 'Unknown')
            self.op_name_to_id = {
                name.lower(): op_id for op_id, name in self.op_id_to_name.items()
            }

            for edge in edges:
                etype = edge.get('type')
                if etype == 'related_to' and edge.get('from') != edge.get('to'):
                    self.related_to_index[edge['from']].append(edge['to'])
                elif etype == 'has_parameter':
                    param_id = edge.get('to')
                    if param_id in parameter_nodes:
                        code = parameter_nodes[param_id].get('properties', {}).get('code')
                        if code:
                            self.param_to_ops[code].append(edge['from'])

            # Universal-param filter: any param code on > 50% of ops is "noise"
            # (think `bypass`, `active`, `pulse` — shared everywhere, not meaningful for similarity).
            threshold = max(1, len(operator_nodes) // 2)
            self.universal_params = {
                code for code, op_ids in self.param_to_ops.items()
                if len(set(op_ids)) > threshold
            }

            self.wiki_loaded = True
            self.indices_loaded = True
            print(f"    [OK] Wiki documentation loaded: {len(self.wiki_data)} operators")
            print(f"    [OK] Cross-op indices: {len(self.related_to_index)} ops with related_to, "
                  f"{len(self.param_to_ops)} param codes, "
                  f"{len(self.universal_params)} universal-noise codes")
        except Exception as e:
            print(f"    [WARNING] Could not load wiki documentation: {e}")
            print("    Will use enhanced graph only")

        # Load enriched wiki docs (with ground truth params)
        try:
            import json
            from pathlib import Path
            enriched_path = Path(enriched_wiki_path)
            if not enriched_path.is_absolute():
                enriched_path = Path(__file__).parent / enriched_wiki_path

            if enriched_path.exists():
                print(f"  Loading enriched wiki (ground truth params)...")
                with open(enriched_path, 'r', encoding='utf-8') as f:
                    enriched_data = json.load(f)
                # For the search's router, which else parses these 38 MB a second time
                # (operator_identities_in).
                self._operators_file = enriched_path.resolve()
                self._operator_identities = [
                    {'name': op.get('name'), 'python_class': op.get('python_class'),
                     'family': op.get('family')}
                    for op in enriched_data.get('operators', []) if isinstance(op, dict)]

                # Index by operator name
                for op in enriched_data.get('operators', []):
                    name = op.get('name', '')
                    if name:
                        params = {}
                        for p in op.get('parameters', []):
                            code = p.get('code', '')
                            if code:
                                params[code] = p
                        self.enriched_wiki[name.lower()] = {
                            'operator_name': name,
                            'family': op.get('family', ''),
                            'python_class': op.get('python_class', ''),
                            # the live '.n' create token ('COMP:geo' for Geometry COMP):
                            # the type example networks record their operators under
                            'build_token': op.get('build_token', ''),
                            'summary': op.get('summary', ''),
                            'parameters': params,
                            'related_operators': op.get('related_operators', []),
                        }
                        # An operator TouchDesigner no longer creates: renamed,
                        # replaced or deprecated, and what to use instead.
                        if op.get('lifecycle'):
                            self.enriched_wiki[name.lower()]['lifecycle'] = op['lifecycle']
                            self.enriched_wiki[name.lower()]['successor'] = op.get('successor')

                self.guide_records = [c for c in (enriched_data.get('concepts') or [])
                                      if isinstance(c, dict)]
                self.class_records = python_classes.light_records(enriched_data.get('classes'))
                self.starts_measured_on = str(
                    (enriched_data.get('metadata') or {}).get('starts_measured_on') or '')
                self.enriched_loaded = True
                enrichment_meta = enriched_data.get('metadata', {}).get('enrichment', {})
                print(f"    [OK] Enriched wiki loaded: {len(self.enriched_wiki)} operators, +{enrichment_meta.get('params_added', 0)} params from ground truth")
        except Exception as e:
            print(f"    [INFO] Enriched wiki not loaded: {e}")

        # If td_graphrag.json was absent (v0.2 KB drops the 58MB wiki dump), rebuild the
        # cross-op indices from operators.json so get_related_operators keeps working.
        if not self.wiki_loaded and self.enriched_wiki:
            self._build_indices_from_enriched()
        if not self.indices_loaded:
            # BOTH sources failed (graphrag absent AND operators.json unreadable):
            # every graph query will return empty -- say so once instead of
            # letting related-operator lookups look silently broken.
            print("    [WARN] No graph indices loaded (graphrag.json absent AND "
                  "operators.json unavailable); get_related_operators and graph "
                  "queries will return EMPTY. Check the KB install.")

        # Load enhanced graph (examples with network topology)
        print("  Loading enhanced graph (real examples)...")
        spec = importlib.util.spec_from_file_location("enhanced_graph_query", str(Path(__file__).parent / "enhanced_graph_query.py"))
        enh_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(enh_module)
        self.enhanced_graph_query = enh_module.EnhancedGraphQuery(enhanced_graph_path)
        self._normalize_op_type = enh_module._normalize_op_type_for_filter
        print(f"    [OK] Enhanced graph loaded: {len(self.enhanced_graph_query.nodes)} nodes")

        print("[OK] Unified Graph Query ready!\n")

    def _build_indices_from_enriched(self) -> None:
        """Rebuild the cross-op indices from operators.json when td_graphrag.json is
        absent (the v0.2 KB drops the 58MB wiki dump). op_id = lowercased operator name,
        which is self-consistent with _resolve_op_id (it only maps name.lower() -> op_id).

        Restores all three get_related_operators signals without graphrag:
          - param_to_ops / universal_params  -> 'shared_parameters' (B). Rebuilt from the
            REGROUNDED params, so it's cleaner than the wiki's.
          - related_to_index                 -> 'mentioned_together' (A). From operators.json
            `related_operators`, FILTERED to ops that resolve to a real record (drops the
            wiki-parser noise like "A pulse from a CHOP").
          - (co_occurs_in_examples (C) needs only the gpickle, already loaded.)
        """
        for nl, info in self.enriched_wiki.items():
            self.op_id_to_name[nl] = info.get('operator_name', nl)
            self.op_id_to_family[nl] = info.get('family', 'Unknown')
            self.op_name_to_id[nl] = nl
        for nl, info in self.enriched_wiki.items():
            for code in (info.get('parameters') or {}):
                self.param_to_ops[code].append(nl)
        # universal-noise params: any code on > 50% of ops (matches the graphrag threshold)
        threshold = max(1, len(self.enriched_wiki) // 2)
        self.universal_params = {
            code for code, ops in self.param_to_ops.items() if len(set(ops)) > threshold
        }
        rel_edges = 0
        for nl, info in self.enriched_wiki.items():
            for rel in (info.get('related_operators') or []):
                rid = self._resolve_op_id(str(rel))
                if rid and rid != nl and rid not in self.related_to_index[nl]:
                    self.related_to_index[nl].append(rid)
                    rel_edges += 1
        self.indices_loaded = True
        print(f"    [OK] Cross-op indices rebuilt from operators.json (no graphrag): "
              f"{len(self.op_name_to_id)} ops, {len(self.param_to_ops)} param codes, "
              f"{len(self.universal_params)} universal-noise, {rel_edges} related_to edges")

    @property
    def nodes(self):
        """Return nodes from enhanced graph (for compatibility)"""
        return self.enhanced_graph_query.nodes

    @property
    def edges(self):
        """Return edges from enhanced graph (for compatibility)"""
        return self.enhanced_graph_query.edges

    def operator_identities_in(self, kb_root) -> Optional[List[Dict]]:
        """Name, class and family of every operator, if this graph has parsed
        ``<kb_root>/operators.json``; else None, and the caller reads its own file.

        The search's router needs these three of each operator. Handing them over saves
        it a second parse of the file (about 1 s at the start)."""
        # getattr: a graph made without its load (the tests) has parsed nothing
        identities = getattr(self, "_operator_identities", None)
        parsed = getattr(self, "_operators_file", None)
        if not identities or parsed is None:
            return None
        try:
            same = (Path(kb_root) / "operators.json").resolve() == parsed
        except OSError:
            return None
        return identities if same else None

    def get_operator_info(self, operator_name: str) -> Optional[Dict]:
        """
        Get comprehensive operator info from ALL sources:
        1. Wiki documentation (graphrag)
        2. Enriched wiki (with ground truth params)
        3. Enhanced graph (real examples)
        """
        result = {
            'operator_name': operator_name,
            'wiki_data': None,
            'enriched_data': None,
            'example_data': None,
            'has_wiki_docs': False,
            'has_enriched': False,
            'has_examples': False
        }

        # Get from wiki documentation (comprehensive parameter list)
        # Try multiple name variations
        if self.wiki_loaded:
            try:
                wiki_info = self._lookup_doc(self.wiki_data, operator_name)
                if wiki_info:
                    result['wiki_data'] = wiki_info
                    result['has_wiki_docs'] = True
            except Exception as e:
                print(f"Warning: Could not query wiki data: {e}")

        # Get from enriched wiki (has ground truth params)
        if self.enriched_loaded:
            try:
                enriched_info = self._lookup_doc(self.enriched_wiki, operator_name)
                if enriched_info:
                    result['enriched_data'] = enriched_info
                    result['has_enriched'] = True
            except Exception as e:
                print(f"Warning: Could not query enriched wiki: {e}")

        # Get from enhanced graph (real examples)
        try:
            example_info = self.enhanced_graph_query.get_operator_info(operator_name)
            if example_info:
                result['example_data'] = example_info
                result['has_examples'] = True
        except Exception as e:
            print(f"Warning: Could not query enhanced graph: {e}")

        # Merge the results
        if result['has_wiki_docs'] or result['has_enriched'] or result['has_examples']:
            merged = self._merge_operator_info(result)
            if not (result['has_wiki_docs'] or result['has_enriched']):
                # Only the examples graph knows this name. Never hand back an unmarked
                # shell: an empty parameter list reads as "this operator has no
                # parameters". `summary` carries the warning too, because compact mode
                # keeps only name/family/type/summary/parameters.
                merged['documentation'] = 'missing'
                merged['summary'] = (
                    f"No documentation in the knowledge base for '{operator_name}'; only its "
                    "use in example networks is known, so no parameters are listed. Check "
                    "the name (the documented form is spaced, e.g. 'Movie File In TOP') or "
                    "try hybrid_search."
                )
            return merged

        return None

    # --- operator-name resolution -------------------------------------------------
    def _doc_alias_index(self) -> Dict[str, str]:
        """compact key -> documentation key (the lower-cased spaced name).

        Lets a class-style name ('moviefileinTOP') reach the documented entry
        ('movie file in top'). Sources, strongest first:
          1. the documented name itself, compacted;
          2. a well-formed `python_class` ('flexTOP_Class' for 'Nvidia Flex TOP'):
             only the `<lower><FAMILY>_Class` shape with the entry's own family,
             because the field also holds scraped prose and nulls;
          3. the examples graph's Operator nodes, which carry `canonical_name`
             next to their class-style `name` / `optype`.
        A key claimed by two different operators at the same strength is dropped
        rather than guessed. Built once, on first use.
        """
        idx = getattr(self, '_alias_index', None)
        if idx is not None:
            return idx
        docs = set(getattr(self, 'wiki_data', {})) | set(getattr(self, 'enriched_wiki', {}))
        idx = {}
        ambiguous: Set[str] = set()

        def add_tier(pairs):
            tier: Dict[str, Set[str]] = defaultdict(set)
            for alias, key in pairs:
                if alias and key in docs:
                    tier[alias].add(key)
            for alias, keys in tier.items():
                if alias in idx or alias in ambiguous:
                    continue
                if len(keys) == 1:
                    idx[alias] = next(iter(keys))
                else:
                    ambiguous.add(alias)

        add_tier((_compact_op_key(k), k) for k in docs)
        cls_pairs = []
        for k, info in getattr(self, 'enriched_wiki', {}).items():
            m = _WELL_FORMED_CLASS.match(info.get('python_class') or '')
            if m and m.group(2) == (info.get('family') or '').upper():
                cls_pairs.append((_compact_op_key(m.group(1) + m.group(2)), k))
        add_tier(cls_pairs)
        graph_pairs = []
        try:
            nodes = list(self.enhanced_graph_query.nodes.values())
        except Exception:
            nodes = []
        for n in nodes:
            if n.get('type') != 'Operator' or not n.get('canonical_name'):
                continue
            key = str(n['canonical_name']).lower()
            for alias in (n.get('name'), n.get('optype')):
                graph_pairs.append((_compact_op_key(alias), key))
        add_tier(graph_pairs)
        self._alias_index = idx
        return idx

    def _lookup_doc_key(self, table: Dict[str, Any], operator_name: str) -> Optional[str]:
        """Find operator_name's key in a documentation table (keys are lower-cased
        spaced names). Tries, in order: exact; name + ' FAMILY' (bare 'speed' ->
        'speed chop', first family wins); a concatenated family suffix split off
        ('speedchop' -> 'speed chop'); then the alias index, which is what makes
        multi-word class-style names ('moviefileinTOP') resolve."""
        if not table or not operator_name:
            return None
        low = operator_name.lower()
        if low in table:
            return low
        for fam in _FAMILIES:
            k = (operator_name + ' ' + fam).lower()
            if k in table:
                return k
        for fam in _FAMILIES:
            if low.endswith(fam.lower()):
                k = (operator_name[:-len(fam)] + ' ' + fam).lower()
                if k in table:
                    return k
        k = self._doc_alias_index().get(_compact_op_key(operator_name))
        if k in table:
            return k
        return None

    def _lookup_doc(self, table: Dict[str, Any], operator_name: str) -> Optional[Dict]:
        k = self._lookup_doc_key(table, operator_name)
        return table.get(k) if k else None

    def documented_without_spaces(self, name: str) -> List[str]:
        """The documented operators that ``name`` is written without its spaces and its
        family: their name ('chromakey' is Chroma Key TOP) or the stem of their
        TouchDesigner type ('flex' is Nvidia Flex TOP, type flexTOP). Display names, in
        family order ('leapmotion': Leap Motion CHOP, Leap Motion TOP). A build token is
        no such name: 'comp' is not Composite TOP, whose token is TOP:comp."""
        c = _compact_op_key(name)
        if not c:
            return []
        idx = self._doc_alias_index()
        out: List[str] = []
        for fam in _FAMILIES:
            k = idx.get(c + fam.lower())
            info = self._doc_entry(k) if k else {}
            if (info.get('family') or '').upper() == fam:
                n = info.get('operator_name') or k
                if n not in out:
                    out.append(n)
        return out

    # --- one name resolution for every lookup that takes an operator name ------
    def _doc_entry(self, key: str) -> Dict:
        return (getattr(self, 'enriched_wiki', {}).get(key)
                or getattr(self, 'wiki_data', {}).get(key) or {})

    def _build_token_index(self) -> Dict[str, str]:
        """'top:comp' -> documentation key ('composite top'), from the live '.n'
        create tokens recorded in operators.json. Built once, on first use."""
        idx = getattr(self, '_token_index', None)
        if idx is None:
            idx = {}
            for k, info in getattr(self, 'enriched_wiki', {}).items():
                bt = (info.get('build_token') or '').lower()
                if ':' in bt:
                    idx.setdefault(bt, k)
            self._token_index = idx
        return idx

    def _operator_ref(self, key: str) -> Dict[str, Any]:
        """A documented operator as {name, family, tokens}. `tokens` are the
        'FAMILY:type' strings example networks record it under, build token
        first (Geometry COMP -> 'COMP:geo'): operator instances use the build
        token, but some example operator lists use the display-derived type
        ('COMP:geometry'), so the class-style and display-derived types are
        included too (none of them is another operator's build token)."""
        info = self._doc_entry(key)
        fam = (info.get('family') or '').upper()
        name = info.get('operator_name') or key
        bt = info.get('build_token') or ''
        tokens = [bt] if ':' in bt else []
        m = _WELL_FORMED_CLASS.match(info.get('python_class') or '')
        if m:
            tokens.append(f"{fam}:{m.group(1)}")
        base = _compact_op_key(name)
        if fam and base.endswith(fam.lower()):
            base = base[:-len(fam)]
        tokens.append(f"{fam}:{base}")
        return {"name": name, "family": fam, "tokens": list(dict.fromkeys(tokens))}

    def resolve_operator(self, name: str, family: Optional[str] = None) -> Dict[str, Any]:
        """Resolve any spelling of an operator name to the operator(s) it means.

        Accepts what get_operator_info and find_operator_examples accept: the
        spaced name ('Noise TOP'), class-style ('noiseTOP', 'moviefileinTOP'),
        colon form ('TOP:noise'), the build token ('COMP:geo', 'geoCOMP'), or a
        bare name ('noise'; 'ALL:noise' is the explicit any-family form).

        Returns {"query", "status", "operators": [{name, family, tokens}],
        "suggestions"} where status is "exact" (one operator), "multi-family" (a
        bare name that names one operator in each of several families) or
        "unknown" (suggestions = up to 3 near documented names).
        """
        q = _strip_class_suffix((name or '').strip())
        out: Dict[str, Any] = {"query": (name or '').strip(), "status": "unknown",
                               "operators": [], "suggestions": []}
        if not q:
            return out
        normalize = getattr(self, '_normalize_op_type', None)
        pfam, ptype = normalize(q) if normalize else (None, q.lower())
        explicit_all = q.upper().startswith('ALL:')
        fam = '' if explicit_all else (family or pfam or '').strip().upper()
        if fam == 'ALL':
            fam, explicit_all = '', True
        tables = [t for t in (getattr(self, 'enriched_wiki', {}),
                              getattr(self, 'wiki_data', {})) if t]
        tok_idx = self._build_token_index()

        def doc_key(query):
            for t in tables:
                k = self._lookup_doc_key(t, query)
                if k:
                    return k
            return None

        def family_of(k):
            return (self._doc_entry(k).get('family') or '').upper()

        keys: List[str] = []
        if fam:
            spaced = q if (pfam and ':' not in q) else f"{ptype} {fam}"
            token = tok_idx.get(f"{fam}:{ptype}".lower())
            # The colon form is a type token first ('TOP:comp' is Composite TOP);
            # a type that already spells its family ('CHOP:dattochop') last.
            cands = (token, doc_key(spaced)) if ':' in q else (doc_key(spaced), token)
            if ptype.endswith(fam.lower()):
                cands += (doc_key(ptype),)
            for k in cands:
                if k and family_of(k) in ('', fam):
                    keys = [k]
                    break
        else:
            base = ptype if explicit_all else q
            for f in _FAMILIES:
                for k in (doc_key(f"{base} {f}"), tok_idx.get(f"{f}:{base}".lower())):
                    if k and family_of(k) == f:
                        if k not in keys:
                            keys.append(k)
                        break
        refs = [self._operator_ref(k) for k in keys]

        if not refs:
            # Operators only the example networks know (no documentation entry).
            seen = self._example_operator_types()
            for f in ([fam] if fam else list(_FAMILIES)):
                tok = f"{f}:{ptype}"
                if tok.lower() in seen:
                    refs.append({"name": f"{ptype}{f}", "family": f, "tokens": [tok],
                                 "documented": False})

        out["operators"] = refs
        if len(refs) == 1:
            out["status"] = "exact"
        elif refs:
            out["status"] = "multi-family"
        else:
            out["suggestions"] = self.suggest_operator_names(q)
        return out

    def _example_operator_types(self) -> Set[str]:
        """Lower-cased 'FAMILY:type' of every operator instance in the examples."""
        s = getattr(self, '_example_types', None)
        if s is None:
            try:
                s = {(n.get('operator_type') or '').lower()
                     for n in self.enhanced_graph_query.nodes.values()
                     if n.get('type') == 'OperatorInstance'}
            except Exception:
                s = set()
            self._example_types = s
        return s

    def suggest_operator_names(self, name: str, n: int = 3) -> List[str]:
        """Up to n documented operator names nearest to `name` (spelling-insensitive)."""
        import difflib
        by_key: Dict[str, str] = {}
        for t in (getattr(self, 'enriched_wiki', {}), getattr(self, 'wiki_data', {})):
            for k, info in t.items():
                by_key.setdefault(_compact_op_key(k), info.get('operator_name') or k)
        hits = difflib.get_close_matches(_compact_op_key(name), list(by_key), n=n, cutoff=0.6)
        return [by_key[h] for h in hits]

    def operator_names_by_family(self, family: str) -> Dict[str, list]:
        """Documented operator names of a family, from operators.json.

        {"operators": the names a design may build, "retired": [{"name", "lifecycle",
        "successor"}] for each one TouchDesigner renamed, replaced or deprecated}. The
        KB's ``lifecycle`` decides, never a missing build token: Annotate, Button and
        Slider COMP have none and are sound (ticket 278). Empty lists when the
        documentation did not load."""
        fam = (family or '').strip().upper()
        real, retired = set(), {}
        for info in getattr(self, 'enriched_wiki', {}).values():
            if (info.get('family') or '').upper() != fam:
                continue
            name = info.get('operator_name')
            if not name:
                continue
            if info.get('lifecycle'):
                retired[name] = {"name": name, "lifecycle": info['lifecycle'],
                                 "successor": info.get('successor')}
            else:
                real.add(name)
        return {"operators": sorted(real, key=str.lower),
                "retired": [retired[n] for n in sorted(retired, key=str.lower)]}

    def parameter_usage_summary(self, ref: Dict[str, Any], parameter_name: Optional[str],
                                top_values: int = 8, example_ids: int = 3) -> Dict[str, Any]:
        """How the example networks set one operator's parameters.

        {"operator", "token", "used_in": {"instances", "examples"}, "parameters":
        [{"name", "set_on", "values": {value: count}, "other_values"?, "examples"}]}
        Parameters are ordered by how many instances set them; values by count.
        """
        census = self.enhanced_graph_query.parameter_census(ref["tokens"], parameter_name)
        by_param: Dict[str, Dict[str, Any]] = {}
        for c in census["configs"]:
            p = by_param.setdefault(c["parameter_name"], {
                "insts": set(), "values": defaultdict(int), "examples": []})
            p["insts"].add(c["instance_id"])
            v = str(c["value"])
            p["values"][v if len(v) <= 60 else v[:60] + "…"] += 1
            if c["example_id"] not in p["examples"]:
                p["examples"].append(c["example_id"])
        params = []
        for pname, p in sorted(by_param.items(), key=lambda kv: (-len(kv[1]["insts"]), kv[0])):
            vals = sorted(p["values"].items(), key=lambda kv: (-kv[1], kv[0]))
            entry = {"name": pname, "set_on": len(p["insts"]),
                     "values": dict(vals[:top_values])}
            if len(vals) > top_values:
                entry["other_values"] = len(vals) - top_values
            entry["examples"] = p["examples"][:example_ids]
            params.append(entry)
        return {
            "operator": ref["name"],
            "token": ref["tokens"][0] if ref.get("tokens") else None,
            "used_in": {"instances": census["instances"],
                        "examples": len(census["examples"])},
            "parameters": params,
        }

    def get_example(self, example_id: str) -> Optional[Dict]:
        """One example network in full (same shape as find_operator_examples)."""
        return self.enhanced_graph_query.get_example(example_id)

    def _merge_operator_info(self, result: Dict) -> Dict:
        """Merge wiki data + enriched wiki + example data into unified response"""
        merged = {}

        # Use example data as base (has the newer structure)
        if result['example_data']:
            merged = result['example_data'].copy()

        # Add wiki data
        if result['wiki_data']:
            wiki = result['wiki_data']

            # Merge parameters (wiki has comprehensive parameter list)
            if 'parameters' in wiki:
                # Old graph has detailed parameters
                merged['wiki_parameters'] = wiki['parameters']
                merged['wiki_parameter_count'] = len(wiki['parameters'])

            # Add other wiki metadata
            if 'description' in wiki:
                merged['wiki_description'] = wiki['description']

            if 'python_api' in wiki:
                merged['wiki_python_api'] = wiki['python_api']

            if 'related_operators' in wiki:
                merged['wiki_related_operators'] = wiki['related_operators']

        # Add enriched wiki data (ground truth params)
        if result.get('enriched_data'):
            enriched = result['enriched_data']

            if 'parameters' in enriched:
                # Merge with existing wiki params, enriched takes precedence
                existing_params = merged.get('wiki_parameters', {})
                enriched_params = enriched['parameters']

                # Combine: start with wiki, add/update from enriched
                all_params = {**existing_params, **enriched_params}
                merged['wiki_parameters'] = all_params
                merged['wiki_parameter_count'] = len(all_params)

                # Count how many came from ground truth
                gt_params = [p for p in enriched_params.values() if p.get('source') == 'ground_truth']
                merged['ground_truth_param_count'] = len(gt_params)

            # td_graphrag.json operator nodes carry no `description` property,
            # so wiki['description'] is always ''. Fall back to enriched summary.
            # mcp_server.py compact mode (line 1400) reads `summary`, so surface
            # the text under both keys.
            if enriched.get('summary'):
                if not merged.get('wiki_description'):
                    merged['wiki_description'] = enriched['summary']
                if not merged.get('summary'):
                    merged['summary'] = enriched['summary']

            if enriched.get('lifecycle'):
                merged['lifecycle'] = enriched['lifecycle']
                merged['successor'] = enriched.get('successor')

        # TE5: the description arrives under both keys, nearly always the same
        # text (662 of 663 operators). `summary` is the field readers use
        # (compact mode, tests, the skill); drop a byte-identical duplicate.
        if merged.get('wiki_description') is not None and \
                merged.get('wiki_description') == merged.get('summary'):
            del merged['wiki_description']

        # Add data source flags
        merged['has_wiki_docs'] = result['has_wiki_docs']
        merged['has_enriched'] = result.get('has_enriched', False)
        # C7: agree with example_count by construction. `has_examples` from the graph
        # only means an Operator node exists (it can have DEMONSTRATES edges whose linked
        # networks are all is_useful=False, so example_count=0). Derive the OUTPUT flag
        # from the count actually served so the two fields never contradict each other.
        merged['has_examples'] = bool(merged.get('example_count', 0))

        # BUG-019 FIX: Ensure top-level name and family are always set.
        # Fall through to enriched_data: the cross-family converter/execute DATs
        # (DAT to CHOP, POP to CHOP, CHOP/Parameter Execute) have no wiki/example
        # family, so compact mode returned family:"" for exactly the ops most
        # involved in wiring.
        enr = result.get('enriched_data') or {}
        merged['name'] = result.get('operator_name', merged.get('operator_name', ''))
        merged['family'] = ((result.get('wiki_data') or {}).get('family')
                            or (result.get('example_data') or {}).get('family')
                            or enr.get('family', ''))
        # compact mode reads op_type/type; nothing upstream sets either, so
        # derive it from the ground-truth python class ("feedbackTOP_Class"
        # -> "feedbackTOP") when available.
        if not (merged.get('op_type') or merged.get('type')):
            pyc = enr.get('python_class') or ''
            if pyc.endswith('_Class'):
                merged['op_type'] = pyc[:-len('_Class')]

        # Surface the docked-DAT spec: the helper DATs the *builder* auto-creates + docks
        # for this op (GLSL shader/info DATs, callback scripts, table DATs, ...). Experts
        # author only the content; they do not hand-create or wire these. See the builder
        # (toe_builder_bridge._write_docked_dats) and KB/docked_dats.json.
        key, specs = self._docked_dats_lookup(merged.get('family', ''), merged.get('name', ''))
        if specs:
            merged['docked_dats'] = specs
            merged['docked_dats_key'] = key

        return merged

    def _docked_dats_lookup(self, family: str, name: str):
        """Find this op's docked-DAT spec in KB/docked_dats.json (keyed 'FAMILY:type',
        e.g. 'TOP:glsl'). Resolves the type from the operator name robustly: lowercased,
        spaces/underscores removed, any trailing family suffix stripped (so 'glslTOP',
        'GLSL', 'glsl' and 'Web Server'/'webserverDAT' all resolve). Returns (key, specs)
        or (None, None)."""
        dd = _load_docked_dats_kb()
        if not dd or not name:
            return None, None
        n = name.lower().replace(' ', '').replace('_', '')
        type_cands = [n]
        for suf in ('top', 'chop', 'sop', 'dat', 'comp', 'mat', 'pop'):
            if n.endswith(suf) and len(n) > len(suf):
                type_cands.append(n[:-len(suf)])
        fam = (family or '').upper()
        fam_cands = [fam] if fam and fam != 'UNKNOWN' else \
            ['TOP', 'CHOP', 'SOP', 'DAT', 'COMP', 'MAT', 'POP']
        for f in fam_cands:
            for t in type_cands:
                k = '%s:%s' % (f, t)
                if k in dd:
                    return k, dd[k]
        return None, None

    def get_operator_parameters(self, operator_name: str) -> Optional[Dict[str, Any]]:
        """Return the parameter dict for an operator (extractor over get_operator_info).

        Output shape: {param_code: {code, display_name, type, section, description,
        default, menuNames, menuLabels, range, source, ...}} — same shape as
        get_operator_info(...)['wiki_parameters']. Returns {} when the operator is
        known but has no parameter records; None when the operator is unknown.
        """
        info = self.get_operator_info(operator_name)
        if info is None:
            return None
        return info.get('wiki_parameters') or {}

    def _resolve_op_id(self, operator_name: str) -> Optional[str]:
        """Map an operator name to its td_graphrag op-id, trying common name variants.

        Uses the same name resolution as get_operator_info (_lookup_doc_key), so a
        class-style name ('moviefileinTOP') resolves here too.
        """
        k = self._lookup_doc_key(self.op_name_to_id, operator_name)
        return self.op_name_to_id.get(k) if k else None

    def get_related_operators(self, operator_name: str, limit: int = 20) -> List[Dict[str, Any]]:
        """Return operators related to operator_name via three blended signals.

        Sources combined:
          - 'mentioned_together'    — `related_to` edges in td_graphrag.json (wiki cross-refs)
          - 'shared_parameters'     — operators that share non-universal parameter codes
          - 'co_occurs_in_examples' — operators that appear in the same example networks

        Output per entry: {name, family, sources: [...], scores: {...}}.
        Ranking: descending by len(sources), then by max(scores.values()).
        Returns [] for unknown operators (rather than None).
        """
        if not self.indices_loaded:   # graphrag OR the operators.json fallback
            return []

        target_id = self._resolve_op_id(operator_name)
        if target_id is None:
            return []

        candidates: Dict[str, Dict[str, Any]] = {}

        # Source A — wiki cross-references
        for rid in self.related_to_index.get(target_id, []):
            if rid == target_id:
                continue
            entry = candidates.setdefault(rid, {"sources": set(), "scores": {}})
            entry["sources"].add("mentioned_together")
            entry["scores"]["mentioned_together"] = entry["scores"].get("mentioned_together", 0) + 1

        # Source B — shared parameters (excluding universal-noise params)
        target_params = {
            code for code, op_ids in self.param_to_ops.items()
            if target_id in op_ids and code not in self.universal_params
        }
        overlap_counts: Dict[str, int] = defaultdict(int)
        for code in target_params:
            for op_id in self.param_to_ops.get(code, []):
                if op_id != target_id:
                    overlap_counts[op_id] += 1
        for op_id, count in overlap_counts.items():
            if count >= 2:  # need ≥2 shared non-universal params to count
                entry = candidates.setdefault(op_id, {"sources": set(), "scores": {}})
                entry["sources"].add("shared_parameters")
                entry["scores"]["shared_parameters"] = count

        # Source C — example co-occurrence (best-effort; A and B already work)
        try:
            target_name = self.op_id_to_name[target_id]
            examples = self.enhanced_graph_query.find_examples_by_operator(target_name, limit=50)
            co_occur_counts: Dict[str, int] = defaultdict(int)
            for ex in examples:
                for op in ex.get('operators', []):
                    op_type = op.get('type', '')
                    co_op_name = op_type.split(':')[-1] if ':' in op_type else op_type
                    co_op_id = self._resolve_op_id(co_op_name)
                    if co_op_id and co_op_id != target_id:
                        co_occur_counts[co_op_id] += 1
            # Filter: drop operators that co-occur with > 50% of queried examples (utility ops).
            co_threshold = max(2, len(examples) // 2)
            for op_id, count in co_occur_counts.items():
                if count >= 2 and count < co_threshold:
                    entry = candidates.setdefault(op_id, {"sources": set(), "scores": {}})
                    entry["sources"].add("co_occurs_in_examples")
                    entry["scores"]["co_occurs_in_examples"] = count
        except Exception:
            pass

        ranked = sorted(
            candidates.items(),
            key=lambda kv: (len(kv[1]["sources"]), max(kv[1]["scores"].values(), default=0)),
            reverse=True,
        )

        return [
            {
                "name":    self.op_id_to_name.get(op_id, op_id),
                "family":  self.op_id_to_family.get(op_id, "Unknown"),
                "sources": sorted(entry["sources"]),
                "scores":  entry["scores"],
            }
            for op_id, entry in ranked[:limit]
        ]

    def find_examples_by_operator(
        self,
        operator_name: str,
        limit: int = 10,
        family: Optional[str] = None,
    ) -> Union[List[Dict], Dict]:
        """Find real examples (from the enhanced graph).

        B24 — optional `family` disambiguates bare names; forwarded unchanged.

        When the name (with its family) resolves to a documented operator, the
        match is exact only, never a substring fallback onto a different operator,
        and if that operator has no servable examples the answer says so:

            {"_resolution": "no-examples", "operator": "GLSL POP", "family": "POP",
             "examples": [], "message": "... get_operator_info ... hybrid_search ..."}

        Without examples of its own is not without a use: `used_in` then lists the
        examples of other operators that hold it (ticket 224).

        A bare name the examples do not know as it is written ('Audio File In') is
        looked up as the operators it names. One no operator has is said to be
        unknown, with the nearest documented names, never a bare [].
        """
        egq = self.enhanced_graph_query
        operator_name = _strip_class_suffix(operator_name)
        doc_key = self._resolve_family_scoped_doc_key(operator_name, family)
        if doc_key is None:
            found = egq.find_examples_by_operator(operator_name, limit, family=family)
            if not getattr(self, 'enriched_wiki', None):
                return found
            if found:
                return self._name_uses_of_empty_families(found, operator_name)
            res = self.resolve_operator(operator_name, family)
            if res["status"] != "unknown":
                return self._examples_of_each(operator_name, res["operators"], limit)
            sugg = res["suggestions"]
            return {
                "_resolution": "unknown-operator",
                "_query": operator_name,
                "examples": [],
                "suggestions": sugg,
                "message": (
                    f"'{operator_name}' is not an operator the knowledge base knows"
                    + (f"; did you mean {', '.join(sugg)}?" if sugg else ".")
                    + " Check the name with get_operator_info or "
                      "query_graph(command='family', family=<FAMILY>)."),
            }

        info = self._doc_entry(doc_key)
        display = info.get('operator_name') or doc_key
        fam = (info.get('family') or family or '').upper()
        candidates = [operator_name, display]
        m = _WELL_FORMED_CLASS.match(info.get('python_class') or '')
        if m:
            candidates.append(m.group(1) + m.group(2))
        for cand in dict.fromkeys(candidates):
            found = egq.find_examples_by_operator(
                cand, limit, family=family, allow_substring=False)
            if found:
                return found
        answer = {
            "_resolution": "no-examples",
            "_query": operator_name,
            "operator": display,
            "family": fam,
            "examples": [],
        }
        used = self.examples_that_use(self._operator_ref(doc_key))
        if used:
            answer["used_in_count"] = len(used)
            answer["used_in"] = used[:USED_IN_IDS]
            answer["message"] = (
                f"{display} has no example network of its own. It is used in {len(used)} "
                f"example(s) of other operators"
                + (f"; used_in names the {USED_IN_IDS} smallest"
                   if len(used) > USED_IN_IDS else "")
                + f". One of them in full: find_operator_examples(operator='{display}', "
                  f"example_id='{used[0]}'). What they set on it: "
                  f"find_parameter_usage(operator_type='{display}').")
        else:
            answer["message"] = (
                f"{display} is a known operator, but the knowledge base has no example "
                f"networks for it. This is a gap in the examples, not a failed search. "
                f"Use get_operator_info('{display}') for its parameters and "
                f"hybrid_search for usage notes.")
        return answer

    def _examples_of_each(self, query: str, refs: List[Dict], limit: int):
        """find_examples_by_operator's answer for the operators a bare name means: that of
        the one, or the examples per family as the examples graph gives them."""
        refs = [r for r in refs if r.get("documented") is not False]
        answers = {r["family"]: self.find_examples_by_operator(r["name"], limit) for r in refs}
        if len(refs) < 2:
            return next(iter(answers.values()), [])
        return self._name_uses_of_empty_families({
            "_resolution": "multi-family",
            "_query": query,
            "_families": sorted(answers),
            "results_by_family": {f: a if isinstance(a, list) else []
                                  for f, a in sorted(answers.items())},
        }, query)

    def _name_uses_of_empty_families(self, found, query: str):
        """A multi-family answer with, for each family it has no example of, the examples
        of other operators that hold that family's operator."""
        if not isinstance(found, dict):
            return found
        used = {}
        for fam, examples in (found.get("results_by_family") or {}).items():
            refs = [] if examples else self.resolve_operator(query, fam)["operators"]
            ids = self.examples_that_use(refs[0]) if len(refs) == 1 else []
            if ids:
                used[refs[0]["name"]] = {"used_in_count": len(ids), "used_in": ids[:USED_IN_IDS]}
        return {**found, "none_of_its_own": used} if used else found

    def examples_that_use(self, ref: Dict[str, Any]) -> List[str]:
        """Ids of the useful example networks, of whatever operator, that hold the operator
        ``ref`` (from resolve_operator), the one with the fewest operators first."""
        idx = getattr(self, '_uses_index', None)
        if idx is None:
            idx = defaultdict(set)
            for n in self.enhanced_graph_query.nodes.values():
                if n.get('type') != 'ExampleNetwork' or not n.get('is_useful'):
                    continue
                ops = n.get('operators') or []
                for op in ops:
                    idx[(op.get('type') or '').lower()].add((len(ops), n.get('example_id')))
            self._uses_index = idx
        held = {u for t in ref.get("tokens") or [] for u in idx.get(t.lower(), ())}
        return [eid for _, eid in sorted(held) if eid]

    def _resolve_family_scoped_doc_key(self, operator_name: str,
                                       family: Optional[str]) -> Optional[str]:
        """Documentation key for a name whose family is known (from the name itself
        or the `family` argument). None for bare names, so their multi-family
        bucketing stays with the enhanced graph."""
        normalize = getattr(self, '_normalize_op_type', None)
        if normalize is None or not operator_name:
            return None
        parsed_fam, parsed_type = normalize(operator_name)
        fam = (family or parsed_fam or '').strip().upper()
        if not fam or fam == 'ALL':
            return None
        query = operator_name if (parsed_fam and ':' not in operator_name) \
            else f"{parsed_type} {fam}"
        # The build token ('Geo COMP' / 'COMP:geo' -> Geometry COMP); the colon
        # form is a type token first ('TOP:comp' is Composite TOP).
        token_key = self._build_token_index().get(f"{fam}:{parsed_type}".lower())
        key = ((token_key if ':' in operator_name else None)
               or self._lookup_doc_key(self.enriched_wiki, query)
               or self._lookup_doc_key(self.wiki_data, query)
               or token_key)
        if not key:
            return None
        info = self._doc_entry(key)
        if (info.get('family') or '').upper() not in ('', fam):
            return None
        return key

    def find_examples_by_operator_combination(self, operators: List[str],
                                              require_connection: bool = True,
                                              limit: int = 10) -> Union[List[Dict], Dict]:
        """Examples that contain every operator named in `operators`.

        Each name is resolved like every other lookup (resolve_operator) to the
        exact type tokens the example networks use, so 'Noise TOP', 'noiseTOP',
        'TOP:noise' and 'Composite TOP' (recorded as 'TOP:comp') all match. A bare
        name is accepted when it names one operator; 'ALL:noise' opts into every
        family. A miss is never a bare []: the answer says which names are
        unknown or ambiguous, or that the operators exist but no example holds
        them together.
        """
        egq = self.enhanced_graph_query
        if not getattr(self, 'enriched_wiki', None) or \
                any(not isinstance(o, str) for o in operators or []):
            return egq.find_examples_by_operator_combination(
                operators, require_connection, limit)
        unknown, ambiguous, refs_per = [], [], []
        for raw in operators or []:
            res = self.resolve_operator(raw)
            refs = res["operators"]
            explicit_all = raw.strip().upper().startswith('ALL:')
            if res["status"] == "unknown":
                unknown.append({"name": raw, "suggestions": res["suggestions"]})
            elif res["status"] == "multi-family" and not explicit_all:
                ambiguous.append({"name": raw, "operators": [r["name"] for r in refs]})
            refs_per.append(refs)
        if unknown or ambiguous:
            parts = []
            if unknown:
                parts.append("unknown operator name(s): " + "; ".join(
                    u["name"] + (f" (did you mean {', '.join(u['suggestions'])}?)"
                                 if u["suggestions"] else "") for u in unknown))
            if ambiguous:
                parts.append("name(s) that match several operators: " + "; ".join(
                    f"{a['name']} -> {', '.join(a['operators'])}" for a in ambiguous))
            return {
                "error": "operator name(s) not resolved: " + " | ".join(parts),
                "unknown": unknown,
                "ambiguous": ambiguous,
                "hint": ("Name each operator as 'Noise TOP', 'noiseTOP' or 'TOP:noise'; "
                         "'ALL:noise' deliberately matches every family."),
            }
        token_sets = [{t for r in refs for t in r["tokens"]} for refs in refs_per]
        found = egq.examples_with_operator_sets(token_sets, require_connection, limit)
        if found:
            return found
        names = [" / ".join(r["name"] for r in refs) for refs in refs_per]
        together = egq.examples_with_operator_sets(token_sets, False, 1) \
            if require_connection and len(token_sets) > 1 else []
        if together:
            msg = (f"Some example networks contain {' + '.join(names)}, but none wires "
                   f"them to each other; require_connection=false returns those.")
        else:
            # Only when no example holds them together: one search per operator.
            solo = {n: bool(egq.examples_with_operator_sets([s], False, 1))
                    for n, s in zip(names, token_sets)}
            absent = [n for n, has in solo.items() if not has]
            msg = (f"No example network contains {' + '.join(names)} together."
                   + (f" No example uses {', '.join(absent)} at all." if absent else
                      " Each is used in other examples: find_operator_examples shows them."))
        return {"_resolution": "no-match", "operators": names, "examples": [],
                "message": msg}

    def find_parameter_usage(self, operator_type: str, parameter_name: str,
                            limit: int = 10,
                            op_tokens: Optional[List[str]] = None) -> List[Dict]:
        """Find parameter usage examples (from enhanced graph only).

        Several hits often sit in the same example (three lights in one scene).
        Each example body is returned once, with the first hit in it; a later
        hit in the same example carries ``{"example_id", "_body_in_earlier_hit":
        True}`` instead of the body (TE3). Every hit keeps its own operator
        instance, type and value.

        `op_tokens` (from resolve_operator) makes the operator and parameter
        match exactly; without it the legacy substring match applies.
        """
        kw = {'op_tokens': op_tokens} if op_tokens else {}
        hits = self.enhanced_graph_query.find_parameter_examples(
            operator_type, parameter_name, limit, **kw)
        seen = set()
        for hit in hits:
            ex = hit.get('example') if isinstance(hit, dict) else None
            eid = ex.get('example_id') if isinstance(ex, dict) else None
            if eid is None:
                continue
            if eid in seen:
                hit['example'] = {'example_id': eid, '_body_in_earlier_hit': True}
            else:
                seen.add(eid)
        return hits

    def get_network_patterns(self, min_frequency: int = 2) -> List[Dict]:
        """Get common network patterns (from enhanced graph only)"""
        return self.enhanced_graph_query.get_network_patterns(min_frequency)

    def find_similar_networks(self, example_id: str, limit: int = 5) -> List[Dict]:
        """Find similar network structures via shared NetworkPattern membership.

        Delegates to EnhancedGraphQuery.find_similar_patterns — the previous call
        to find_similar_networks raised AttributeError because that name does not
        exist on EnhancedGraphQuery.
        """
        return self.enhanced_graph_query.find_similar_patterns(example_id, limit)

    def search_by_text(self, query: str, limit: int = 10) -> List[Dict]:
        """Search by text content (from enhanced graph only)"""
        return self.enhanced_graph_query.search_by_text(query, limit)

    def get_operators_by_family(self, family: str) -> List[Dict]:
        """
        Get all operators in a family from BOTH sources
        Returns more comprehensive list than enhanced graph alone
        """
        operators = set()
        results = []

        # Get from wiki documentation (comprehensive list)
        if self.wiki_loaded:
            try:
                for op_name_lower, op_data in self.wiki_data.items():
                    if op_data.get('family', '').upper() == family.upper():
                        op_name = op_data['operator_name']
                        operators.add(op_name)
                        results.append({
                            'name': op_name,
                            'source': 'wiki',
                            'data': op_data
                        })
            except Exception as e:
                print(f"Warning: Could not query wiki data by family: {e}")

        # Get from enhanced graph (real examples). The hasattr guard makes a
        # missing method an explicit, visible warning instead of a silently
        # swallowed AttributeError (which previously made family queries wiki-only).
        if hasattr(self.enhanced_graph_query, "get_operators_by_family"):
            try:
                enh_ops = self.enhanced_graph_query.get_operators_by_family(family)
                for op in enh_ops or []:
                    op_name = op.get('name', op.get('operator_name'))
                    # A renamed or deprecated operator's node keeps its pointer
                    # (`lifecycle`, `successor`) for lookups by its old name,
                    # but a family listing offers only operators to build.
                    if op.get('lifecycle'):
                        continue
                    if op_name and op_name not in operators:
                        operators.add(op_name)
                        results.append({
                            'name': op_name,
                            'source': 'examples',
                            'data': op
                        })
            except Exception as e:
                print(f"Warning: enhanced graph family query failed: {e}")
        else:
            print("Warning: enhanced_graph_query lacks get_operators_by_family (stale build?)")

        return results


def main():
    """Test unified query"""
    import sys

    unified = UnifiedGraphQuery()

    if len(sys.argv) < 2:
        print("\nTest queries:")
        print('  python unified_graph_query.py "speed"')
        print('  python unified_graph_query.py "analyze"')
        return

    operator = sys.argv[1]

    print(f"\n{'='*70}")
    print(f"QUERYING: {operator}")
    print(f"{'='*70}\n")

    # Get operator info from both sources
    info = unified.get_operator_info(operator)

    if not info:
        print(f"[ERROR] Operator '{operator}' not found in either source")
        return

    print(f"[OK] Operator: {info['operator_name']}")
    print(f"  Has wiki docs: {info['has_wiki_docs']}")
    print(f"  Has examples: {info['has_examples']}")
    print()

    # Show wiki parameters
    if 'wiki_parameters' in info:
        print(f"Wiki Parameters ({info['wiki_parameter_count']}):")
        for param_name, param_info in list(info['wiki_parameters'].items())[:10]:
            print(f"  • {param_name}")
        if info['wiki_parameter_count'] > 10:
            print(f"  ... and {info['wiki_parameter_count'] - 10} more")
        print()

    # Show example parameters
    if 'common_parameters' in info:
        print(f"Example Parameters ({len(info['common_parameters'])}):")
        for param_name, values in list(info['common_parameters'].items())[:5]:
            print(f"  • {param_name}: {values[:3]}")
        print()

    # Show example count
    if 'example_count' in info:
        print(f"Real Examples: {info['example_count']}")

    print()


if __name__ == '__main__':
    main()
