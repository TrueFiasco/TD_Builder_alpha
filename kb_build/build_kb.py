"""
TD Builder v0.2 KB rebuild orchestrator (Phase 1, anatomy rebuild).

Runs the implemented §6 ingesters in plan order, accumulates condensed pointer
chunks, and stages the rebuilt KB under ``New KB build/Output/KB``:
  vector_db/                  — ChromaDB collection ``td_unified`` (MiniLM)
  operators.json              — identity/hydration registry (name-integrity GT)
  operators.base.json.xz      — the registry this build started from, for the next build
  knowledge_graph_enhanced.gpickle — reused shipped graph (adapter load only)
  models/, param_lane/        — the re-score model; what a search without torch reads
                                (build_search_files.py)
  manifest.json               — model, counts, chunk_type/store histograms
  sources.lock.json           — pinned inputs (sha256 + size) + TD build

The build is ADDITIVE/section-by-section: each new ingester grows the cumulative
index so its eval delta is attributable. NEVER commit a KB.

  py -3.11 kb_build/build_kb.py                 # build every implemented section
  py -3.11 kb_build/build_kb.py --sections palette,operators

A TRIAL build starts from a finished KB and needs none of the above (trial.py):
  python kb_build/build_kb.py --trial-from <KB folder> --out <new folder> --sections operators,build
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import base_registry
import common as C
import corrections
import opsnippets
import td_stubs
import wiki_pages

REPO = Path(__file__).resolve().parents[1]      # this checkout (C.MAIN is the main tree)

# (module, label) in plan build order. Missing modules are skipped (so the index
# can grow one section at a time). §6.1 + §6.2 share ingest_operators.
SECTION_ORDER = [
    ("ingest_palette", "palette"),          # §6.4
    ("ingest_recipes", "recipes"),          # §6.6 recipes/patterns
    ("ingest_guides", "guides"),            # §6.x Write_a_* authoring guides (type:guide)
    ("ingest_examples", "examples"),        # §6.7 OPSnippets real_example
    ("ingest_curriculum", "curriculum"),    # §6.8 lesson_pattern
    ("ingest_operators", "operators"),      # §6.1 operator_overview + §6.2 parameter_group
    ("ingest_python", "python"),            # §6.3 class_method / python_class_overview / python_pattern
    ("ingest_concepts", "concepts"),        # §6.5 concept
    ("ingest_build", "build"),              # §6.9 build_instruction / docked
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def _load_json(path: Path, what: str, problems: list[str]):
    if not path.is_file():
        problems.append(f"{what} missing: {path}")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        problems.append(f"{what} unreadable: {path} ({e})")
        return None


def preflight(census_path: Path, op_types_path: Path) -> list[str]:
    """Problems that make a build unsafe; [] means go.

    Runs BEFORE main() creates, overwrites or deletes anything. The build reads
    its ground truth from the MAIN tree (common.py), so a main tree checked out
    on an old branch feeds it a missing census and the old 685-entry wiki
    scrape as operator_types.json -- and a build on that re-fabricates phantom
    create tokens with every gate green. The census is the creatable authority;
    operator_types.json is generated from it and must name exactly its OPTypes.
    """
    problems: list[str] = []
    census = _load_json(census_path, "census", problems)
    op_types = _load_json(op_types_path, "operator_types.json", problems)
    if census is None or op_types is None:
        return problems

    real = {t for names in (census.get("operators") or {}).values() for t in names}
    if not real:
        return problems + [f"census lists no operators: {census_path}"]

    listed: list[str] = []
    untyped = 0
    for entries in (op_types.get("operators") or {}).values():
        for e in entries:
            t = e.get("td_create") if isinstance(e, dict) else None
            if t:
                listed.append(t)
            else:
                untyped += 1
    if untyped:
        problems.append(f"operator_types.json: {untyped} entries carry no td_create "
                        f"(not generated from the census): {op_types_path}")
    if len(listed) + untyped != len(real):
        problems.append(f"operator_types.json has {len(listed) + untyped} entries, "
                        f"the census {len(real)}: {op_types_path}")
    extra = sorted(set(listed) - real)
    if extra:
        problems.append(f"operator_types.json names {len(extra)} operators not in the "
                        f"census: {', '.join(extra[:10])}{' ...' if len(extra) > 10 else ''}")
    missing = sorted(real - set(listed))
    if missing:
        problems.append(f"{len(missing)} census operators missing from operator_types.json: "
                        f"{', '.join(missing[:10])}{' ...' if len(missing) > 10 else ''}")
    # Both files name the TouchDesigner build they come from; the KB is stamped
    # with it, so they must agree.
    cb = census.get("td_build")
    tb = (op_types.get("provenance") or {}).get("td_build")
    if cb and tb and str(cb) != str(tb):
        problems.append(f"the census is from TouchDesigner {cb} but operator_types.json "
                        f"from {tb}; regenerate it from the census "
                        f"(py -3.11 kb_build/gen_operator_types.py) before building")
    return problems


def preflight_corrections(census_path: Path) -> list[str]:
    """The approved corrections for the census build (kb_build/corrections_data)
    and the installed TouchDesigner the build reads text, type files and examples
    from: every file there, and the version the census names. [] means go;
    otherwise one clear sentence per problem."""
    try:
        C.load_corrections(census_path)
    except corrections.CorrectionError as e:
        return [str(e)]
    root = opsnippets.td_install_root(census_path)
    files = (td_stubs.input_paths(root) + opsnippets.input_paths(census_path)
             + [root / opsnippets.TOEEXPAND_REL])
    return [f"a file of the installed TouchDesigner is missing: {f}"
            for f in files if not f.is_file()]


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def checkout_problem(repo: Path, main: Path) -> Optional[str]:
    """Why ``repo`` is not the main tree's `main`, or None (ticket 66).

    The census, operator types and corpus come from the main tree (common.MAIN),
    the expertise text from the checkout the build runs in. The two agree only
    when that checkout IS the main tree, on branch `main`: a worktree or the main
    tree on another branch (or a detached HEAD) would mix two trees."""
    try:
        same = Path(repo).resolve() == Path(main).resolve()
    except OSError:
        same = False
    if not same:
        return (f"the build runs from {Path(repo)}, not the main tree {Path(main)}: the "
                f"census and corpus come from the main tree, so the expertise must too. "
                f"Run kb_build/build_kb.py from the main tree")
    try:
        head = _git(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    except OSError as e:
        return f"cannot run git to check the main tree's branch ({e})"
    branch = head.stdout.strip()
    if head.returncode != 0 or not branch:
        return ("the main tree is not on a branch (detached HEAD): check out `main` "
                "before building")
    if branch != "main":
        return (f"the main tree is on branch {branch}, not main: the KB is built from "
                f"`main` only (git -C \"{Path(main)}\" switch main)")
    return None


def preflight_expertise(paths: Optional[dict] = None, repo: Optional[Path] = None,
                        main: Optional[Path] = None) -> list[str]:
    """The expertise files the build reads (ticket 53): each must exist, be the
    TRACKED file of ``repo`` (never the untracked June copy under
    ``New KB build/Resources/expertise``) and carry no uncommitted change, so
    the KB holds exactly the committed text. And ``repo`` must be the main tree
    ``main``, on branch `main` (ticket 66, checkout_problem). [] means go;
    otherwise one sentence per problem, naming the file. ``paths`` = {name:
    path}, default the build's own (common.EXPERTISE_INPUTS); ``repo`` default
    common.REPO (this checkout), ``main`` default common.MAIN."""
    repo = Path(repo) if repo is not None else C.REPO
    main = Path(main) if main is not None else C.MAIN
    wrong_tree = checkout_problem(repo, main)
    if wrong_tree:
        return [wrong_tree]
    if paths is None:
        paths = {n: C.expertise_path(n) for n in C.EXPERTISE_INPUTS}
    corpus = C.RES / "expertise"
    problems: list[str] = []
    for name, p in paths.items():
        p = Path(p)
        if corpus in p.parents:
            problems.append(f"expertise {name} is read from the untracked corpus copy "
                            f"(New KB build/Resources/expertise), not the tracked "
                            f"Agents/expertise/{name}")
            continue
        if not p.is_file():
            problems.append(f"expertise {name} is missing: {_lock_path(p)}")
            continue
        try:
            rel = p.resolve().relative_to(Path(repo).resolve()).as_posix()
        except ValueError:
            problems.append(f"expertise {name} lies outside the repository the build "
                            f"runs from: {p.name}")
            continue
        try:
            tracked = _git(repo, "ls-files", "--error-unmatch", "--", rel)
        except OSError as e:
            problems.append(f"expertise {name}: cannot run git to check it ({e})")
            continue
        if tracked.returncode != 0:
            problems.append(f"expertise {name} is not tracked by git: {rel}")
            continue
        if _git(repo, "diff", "--quiet", "HEAD", "--", rel).returncode != 0:
            problems.append(f"expertise {name} has uncommitted changes: {rel} "
                            f"(commit or discard them; the KB must hold committed text)")
    return problems


def stage_graph(idn, out_dir: Path) -> dict:
    """Rebuild the graph (canonical identity + OPType normalization + readMe
    filter, §6.11) into ``out_dir`` -- the build's own --out, never the default
    folder. A failure FAILS THE BUILD: this used to catch it, copy the
    stale shipped gpickle into the output and receipt those bytes as success."""
    import rebuild_graph
    try:
        return rebuild_graph.build(idn, out_dir)["stats"]
    except Exception as e:
        raise RuntimeError(f"graph rebuild failed ({e!r}); no graph staged -- "
                           f"the shipped gpickle is NOT a substitute") from e


def _lock_path(p: Path) -> str:
    """An input's path as the lock names it. The lock ships in the public KB
    download, so it never carries this machine's folders: corpus files are named
    from the corpus, repo files from the repo (this checkout or the main tree),
    a file of the installed program (Derivative/TouchDesigner...) from
    'TouchDesigner/' on, and anything else by its bare file name."""
    p = Path(p)
    for root in (C.RES, REPO, C.MAIN):
        if root in p.parents:
            return p.relative_to(root).as_posix()
    for i, part in enumerate(p.parts[1:], start=1):
        if part.lower().startswith("touchdesigner") and p.parts[i - 1].lower() == "derivative":
            return "/".join(("TouchDesigner",) + p.parts[i + 1:])
    return p.name


def registry_header(meta: dict, n_operators: int, td_build: str, menu_record: dict) -> dict:
    """operators.json's ``metadata`` for this build: the operator count, the
    TouchDesigner build and the menu record (corrections.menu_record) of this KB,
    not those of an earlier stage."""
    out = {**(meta or {}), "total_operators": n_operators, "td_build": td_build, **menu_record}
    if isinstance(out.get("regrounded"), dict):
        out["regrounded"] = {k: v for k, v in out["regrounded"].items() if k != "operators_out"}
    return out


def stage_registry(idn, out_dir: Path, td_build: str, page_stats: dict) -> None:
    """Write the Identity's registry into ``out_dir`` as operators.json, and the registry it
    started from beside it for the next build (base_registry.py)."""
    if corrections.menus_digest(idn.operators) != idn.menu_record["menus_digest"]:
        raise RuntimeError("a menu list changed after it was compared with TouchDesigner's "
                           "(corrections.check_menus); no registry written")
    idn.raw["metadata"] = registry_header(idn.raw.get("metadata"), len(idn.operators), td_build,
                                          idn.menu_record)
    # The corrections are for this build (corrections.load), so its starting values are too.
    if any(corrections.STARTS_AT in p for o in idn.operators for p in o.get("parameters") or []):
        idn.raw["metadata"]["starts_measured_on"] = td_build
    # `parser_version` above is the 2025 parse of the operator pages; this says
    # which parse wrote the page records' text and names in this build.
    idn.raw["metadata"]["concept_pages"] = wiki_pages.summary(page_stats)
    (out_dir / "operators.json").write_text(
        json.dumps(idn.raw, indent=2, ensure_ascii=False), encoding="utf-8")
    base_registry.keep(idn.source_path, out_dir)


def write_sources_lock(inputs: list[Path], out_dir: Path, td_build: str):
    recs = []
    for p in sorted(set(inputs), key=lambda x: str(x)):
        if p.exists() and p.is_file():
            recs.append({"path": _lock_path(p),
                         "sha256": _sha256(p), "size": p.stat().st_size})
        else:
            recs.append({"path": _lock_path(p), "missing": True})
    lock = {
        "td_build": td_build,
        "corpus_root": _lock_path(C.RES),
        "embedding_model": C.MODEL_ID,
        "generated": datetime.now(timezone.utc).isoformat(),
        "inputs": recs,
    }
    (out_dir / "sources.lock.json").write_text(json.dumps(lock, indent=2), encoding="utf-8")


def release_header(version: Optional[str]) -> dict:
    """The manifest's first fields for a KB that is to be published as ``version``; {}
    without one. The server compares ``version`` with its own (compat.py)."""
    if version is None:
        return {}
    if not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", version):
        raise ValueError(f"--version takes three plain numbers, such as 0.3.0, not {version!r}")
    return {
        "name": "td-builder-mega-kb",
        "version": version,
        "release": {
            "tag": f"kb-v{version}",
            "asset": f"td_builder_kb_v{version}.zip",
            "note": "Large artifacts are fetched into KB/ by scripts/fetch_vector_db.py (sha256-pinned in "
                    "scripts/vector_db_release.json). Small files that DO ship in git: README.md, "
                    "manifest.json, wiki_supplemental/, docked_dats.json.",
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sections", default="all", help="comma list, or 'all' implemented")
    ap.add_argument("--out", default=str(C.OUT))
    ap.add_argument("--no-vectordb", action="store_true", help="assemble rows + report only (no embed)")
    ap.add_argument("--no-models", action="store_true", help="skip the one-time cross-encoder fetch/bundle")
    ap.add_argument("--version", help="the number it is to be published under, such as 0.3.0: "
                                      "the manifest then gets its version and release")
    ap.add_argument("--trial-from", metavar="KB_FOLDER",
                    help="a TRIAL build: start from the finished KB in this folder, with no "
                         "TouchDesigner, no main tree and no corpus (trial.py). Needs --out; never published")
    args = ap.parse_args()
    if args.trial_from:
        # Nothing below runs for a trial, and nothing in trial.py runs for a real build.
        import trial
        sys.exit(trial.main(args))
    try:
        header = release_header(args.version)
    except ValueError as e:
        ap.error(str(e))

    # Before ANYTHING under --out is created, overwritten or deleted.
    problems = preflight(C.GT_CENSUS, C.operator_types_path())
    if not problems:
        problems = preflight_corrections(C.GT_CENSUS)
    problems += preflight_expertise()
    if problems:
        print("[preflight] REFUSED -- ground truth or expertise text is missing or stale "
              "(is the main tree on `main`, with no uncommitted changes?). Nothing was changed.")
        for prob in problems:
            print(f"  - {prob}")
        sys.exit(2)
    # preflight_corrections refused a census that names no build.
    td_build = C.source_td_build(C.GT_CENSUS)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    want = None if args.sections == "all" else {s.strip() for s in args.sections.split(",")}

    print("[load] Identity registry (operator_ground_truth + operators.json)...")
    try:
        idn = C.Identity()
    except corrections.CorrectionError as e:
        # Among them: a menu list that is not the one TouchDesigner offers
        # (corrections.check_menus). Nothing under --out has been written yet.
        print(f"[corrections] REFUSED -- {e}. Nothing was written.")
        sys.exit(2)
    print(f"  operators={len(idn.operators)} classes={len(idn.classes)} concepts={len(idn.concepts)}")
    print(f"  python_class: filled={idn.python_class_filled} "
          f"corrected={idn.python_class_corrected} "
          f"still-null={sum(1 for o in idn.operators if not o.get('python_class'))} "
          f"(nulls remaining are fossils absent from the census -- W7c retires them)")
    for fam, name, cur, derived in idn.python_class_unverified:
        # Not an error: a populated value disagreeing with the derivation is
        # REPORTED, never overwritten, until it is arbitrated against live TD.
        print(f"  ! python_class unverified: {fam} {name}: {cur!r} != derived {derived!r}")
    print(f"  TouchDesigner build (from the census): {td_build}")
    if getattr(idn, "corrections", None):
        print(f"  corrections for TouchDesigner {td_build} (kb_build/corrections_data):")
        print(corrections.summary_line(idn.corrections))
    # Not an error either: these operators are not in the census, so they get
    # no create token. Listed so a missing token is never silent.
    print(f"  create token: none for {len(idn.n_token_missing)} operators not in the census"
          + (f": {', '.join(f'{n} ({f})' for f, n, _ in idn.n_token_missing)}"
             if idn.n_token_missing else ""))

    # Page records: their own names and their whole text, read again from the
    # wiki HTML of the corpus (ticket 73). Before the sections, which read them,
    # and before the registry is written.
    page_stats = wiki_pages.refresh(idn.concepts, C.WIKI_DOCS)
    print(wiki_pages.summary_line(page_stats))

    rows: list[dict] = []
    inputs: list[Path] = [idn.source_path, C.GT_OPERATOR_TYPES, C.GT_CENSUS]
    inputs += corrections.input_paths(td_build)
    inputs += corrections.help_paths(C.GT_CENSUS)
    inputs += page_stats["inputs"]
    section_counts: dict[str, int] = {}

    for mod_name, label in SECTION_ORDER:
        if want is not None and label not in want:
            continue
        try:
            mod = importlib.import_module(mod_name)
        except ModuleNotFoundError:
            continue
        sec_rows = mod.build(idn)
        rows.extend(sec_rows)
        section_counts[label] = len(sec_rows)
        inputs.extend(getattr(mod, "INPUTS", []))
        print(f"[ingest] {label:12s} -> {len(sec_rows):5d} chunks")

    if not rows:
        print("No rows produced (no ingesters matched). Nothing to build.")
        return

    print(f"\n[total] {len(rows)} chunks across {len(section_counts)} section(s)")
    ctype_hist = Counter(r["chunk_type"] for r in rows)
    store_hist = Counter(r["meta"].get("__source_store") for r in rows)
    for ct, n in ctype_hist.most_common():
        print(f"    {ct:24s} {n}")

    # --- emit registry (regrounded + tuplet-enriched) + graph for adapter construction ---
    # Was a verbatim copy of the shipped operators.json; now writes the Identity's
    # registry — regrounded base (build-gate) + injected tuplet components — so the
    # runtime get_parameter_detail resolves tuplet codes (lag1=0.2) and the staged
    # registry matches the chunks. Classes are preserved; the concept (page)
    # records were read again above (wiki_pages.refresh).
    # An earlier build's search files belong to the registry this one replaces, and a build
    # with --no-models or --no-vectordb makes none.
    import build_search_files
    build_search_files.clear(out_dir)
    stage_registry(idn, out_dir, td_build, page_stats)
    print(f"[operators] registry source={idn.source_path.name}  "
          f"operators={len(idn.operators)}  tuplet components injected={idn.tuplets_injected}  "
          f"rules/fixes={idn.param_rules_applied}  docked summaries={idn.docked_attached}")
    # Deduped docked-DAT default templates (live-TD harvest): registry docked_dats
    # entries reference these by default_md5.
    dd_defaults = C.GT / "docked_dats" / "docked_dat_defaults.json"
    if dd_defaults.exists():
        shutil.copy2(dd_defaults, out_dir / "docked_contents.json")
        print(f"[docked] staged docked_contents.json "
              f"({len(json.loads(dd_defaults.read_text(encoding='utf-8')))} unique templates)")
    gp = C.SHIPPED_KB / "knowledge_graph_enhanced.gpickle"
    if gp.exists():
        print(f"[graph] rebuilt gpickle: {stage_graph(idn, out_dir)}")

    search_files, incomplete = None, ""
    if not args.no_vectordb:
        print("\n[embed] building vector_db (MiniLM, single-thread)...")
        count = C.build_vector_db(rows, out_dir)
        print(f"[ok] vector_db collection '{C.COLLECTION}' = {count} docs")

        # Phase-2 retrieval-stack artifacts (id-aligned to the vector DB just built).
        try:
            import build_bm25
            bm = build_bm25.build_from_vectordb(out_dir)
            print(f"[bm25] lexical_index = {bm['count']} rows ({bm['size_bytes']/1e6:.2f} MB)")
        except Exception as e:
            print(f"[bm25] SKIPPED ({e}) — retrieval_stack will fall back to dense-only")
        if not args.no_models:
            try:
                import build_models
                mr = build_models.build_models(out_dir)
                print(f"[models] cross-encoder {mr['status']}: {mr['path']}")
            except Exception as e:
                print(f"[models] SKIPPED ({e}) — bundle the reranker before enabling rerank")
        if args.no_models:
            print("[search files] skipped (--no-models)")
        else:
            # The build goes on without them: they can be made afterwards, the rest takes
            # twenty minutes. But it does not end as if nothing were missing.
            try:
                search_files = build_search_files.build(out_dir)
            except Exception as e:
                incomplete = (f"the four search files are missing ({type(e).__name__}: {e}). Make them with "
                              f"py -3.11 kb_build/build_search_files.py --kb <this folder>")
    else:
        count = 0

    lex_pkl = out_dir / "lexical_index" / "bm25.pkl"
    ce_dir = out_dir / "models" / "ms-marco-MiniLM-L-6-v2"
    manifest = {
        **header,
        "phase": "2-retrieval-stack",
        "generated": datetime.now(timezone.utc).isoformat(),
        "td_build": td_build,
        "embedding_model": C.MODEL_ID,
        "collection": C.COLLECTION,
        "operators_without_create_token": [f"{n} ({f})" for f, n, _ in idn.n_token_missing],
        "chunk_count": len(rows),
        "vectordb_count": count,
        "sections": section_counts,
        "chunk_type_histogram": dict(ctype_hist),
        "store_histogram": dict(store_hist),
        # Phase-2 retrieval-stack artifacts (id-aligned to the vector DB).
        "retrieval_stack": {
            "bm25_index": "lexical_index/bm25.pkl" if lex_pkl.exists() else None,
            "reranker": "models/ms-marco-MiniLM-L-6-v2" if (ce_dir / "config.json").exists() else None,
            "pipeline": "dense + BM25 -> RRF(k=60) -> operator-aware router -> cross-encoder rerank "
                        "-> score-floor(calibrated) + dedup",
        },
        # Hashes, shape and embedding model of the four files 0.3.1 searches with.
        "search_files": search_files,
        "source_pipeline": "kb_build (v0.2 condensed pointer chunks + Phase-2 retrieval artifacts)",
        "notes": "Condensed pointer chunks hydrate from operators.json + Resources via MCP tools. "
                 "graph (gpickle) rebuilt (canonical identity, readMe-clean). lexical_index/ + models/ "
                 "back the Phase-2 retrieval stack in MCP/server_core/search/retrieval_stack.py.",
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    write_sources_lock(inputs, out_dir, td_build)
    # W2d: receipt the staged pickles LAST so it hashes the final bytes
    # (graph rebuilt above, bm25 built above). Without this the runtime
    # refuses to unpickle a maintainer-built KB.
    C.write_kb_receipt(out_dir, "kb_build")
    print(f"\n[staged] {out_dir}")
    print(f"  manifest.json  sources.lock.json  operators.json  vector_db/  knowledge_graph_enhanced.gpickle")
    if not header:
        print("  The manifest has no version: a KB to be published is built with --version X.Y.Z")
    if incomplete:
        print(f"\n[build] NOT COMPLETE: {incomplete}")
        sys.exit(1)


if __name__ == "__main__":
    main()
