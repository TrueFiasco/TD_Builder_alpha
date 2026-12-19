"""kb_build/build_kb.py refuses to build on stale ground truth, BEFORE it deletes
anything, and never receipts a stale graph as a success.

HERMETIC: temporary folders and hand-built JSON only. No KB, no ML deps, and no
real build is ever run -- `main()` is only driven far enough to prove it stops.

WHY. The KB build reads its ground truth from the MAIN tree by design
(kb_build/common.py). A main tree left checked out on an old branch has no
census and an `operator_types.json` that is the old 685-entry wiki scrape; a
rebuild in that state re-fabricates the phantom create tokens and every gate
stays green, because KB/operators.json is gitignored. The build also used to
catch a failed graph rebuild, copy the SHIPPED gpickle over it, and receipt
those stale bytes as a successful build.
"""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import build_kb  # noqa: E402
import common as C  # noqa: E402
import corrections  # noqa: E402

REAL_CENSUS = REPO / "eval" / "ground_truth" / "td_census.json"
REAL_TYPES = REPO / "eval" / "ground_truth" / "operator_types.json"


def _census(ops: dict[str, list[str]]) -> dict:
    return {"_schema": "td_census/1", "operators": ops,
            "by_family": {f: len(v) for f, v in ops.items()},
            "total_operators": sum(len(v) for v in ops.values())}


def _types(ops: dict[str, list[str]]) -> dict:
    return {"operators": {f: [{"name": t, "td_create": t} for t in v]
                          for f, v in ops.items()},
            "by_family": {f: len(v) for f, v in ops.items()},
            "total_operators": sum(len(v) for v in ops.values())}


OPS = {"POP": ["noisePOP", "nullPOP"], "TOP": ["noiseTOP"]}


def _write(tmp_path: Path, census, types_doc):
    cp, tp = tmp_path / "td_census.json", tmp_path / "operator_types.json"
    if census is not None:
        cp.write_text(json.dumps(census), encoding="utf-8")
    if types_doc is not None:
        tp.write_text(json.dumps(types_doc), encoding="utf-8")
    return cp, tp


# --- preflight(): pure check over two files ---------------------------------

def test_tracked_ground_truth_passes():
    assert build_kb.preflight(REAL_CENSUS, REAL_TYPES) == []


def test_matching_files_pass(tmp_path):
    assert build_kb.preflight(*_write(tmp_path, _census(OPS), _types(OPS))) == []


def test_missing_census_refuses(tmp_path):
    problems = build_kb.preflight(*_write(tmp_path, None, _types(OPS)))
    assert len(problems) == 1 and "census missing" in problems[0]


def test_missing_operator_types_refuses(tmp_path):
    problems = build_kb.preflight(*_write(tmp_path, _census(OPS), None))
    assert len(problems) == 1 and "operator_types.json missing" in problems[0]


def test_unreadable_census_refuses(tmp_path):
    cp, tp = _write(tmp_path, None, _types(OPS))
    cp.write_text("{not json", encoding="utf-8")
    problems = build_kb.preflight(cp, tp)
    assert len(problems) == 1 and "census unreadable" in problems[0]


def test_phantom_in_operator_types_refuses(tmp_path):
    stale = {"POP": OPS["POP"] + ["forcePOP"], "TOP": OPS["TOP"]}
    problems = build_kb.preflight(*_write(tmp_path, _census(OPS), _types(stale)))
    assert any("not in the census" in p and "forcePOP" in p for p in problems), problems


def test_missing_real_operator_refuses(tmp_path):
    short = {"POP": ["noisePOP"], "TOP": OPS["TOP"]}
    problems = build_kb.preflight(*_write(tmp_path, _census(OPS), _types(short)))
    assert any("missing from operator_types.json" in p and "nullPOP" in p
               for p in problems), problems


def test_old_685_entry_scrape_refuses(tmp_path):
    """The ticket's own example: the old wiki scrape had 685 entries against the
    census. It must hard-fail, whatever else it contains."""
    census = json.loads(REAL_CENSUS.read_text(encoding="utf-8"))
    real = census["total_operators"]
    ops = {f: list(v) for f, v in census["operators"].items()}
    scrape = {f: list(v) for f, v in ops.items()}
    scrape["POP"] += [f"phantom{i}POP" for i in range(685 - real)]
    problems = build_kb.preflight(*_write(tmp_path, census, _types(scrape)))
    assert any("685" in p and str(real) in p for p in problems), problems


def test_legacy_shape_without_td_create_refuses(tmp_path):
    """A file whose entries carry no OPType cannot be compared -- refuse."""
    legacy = {"operators": {"POP": [{"name": "Noise_POP"}, {"name": "Null_POP"}],
                            "TOP": [{"name": "Noise_TOP"}]}}
    problems = build_kb.preflight(*_write(tmp_path, _census(OPS), legacy))
    assert problems, "an operator_types.json with no td_create must not pass"


# --- preflight_corrections(): the approved corrections and the installed help ----

def test_corrections_for_another_build_refuse(tmp_path):
    census = dict(_census(OPS), td_build="099.2025.1")
    cp, _ = _write(tmp_path, census, _types(OPS))
    problems = build_kb.preflight_corrections(cp)
    assert len(problems) == 1 and "no KB corrections for TouchDesigner 099.2025.1" in problems[0]


def test_a_census_without_install_roots_refuses(tmp_path):
    real = json.loads(REAL_CENSUS.read_text(encoding="utf-8"))
    census = {k: v for k, v in real.items() if k not in ("td_install_root", "offline_help_root")}
    cp, _ = _write(tmp_path, census, None)
    problems = build_kb.preflight_corrections(cp)
    assert len(problems) == 1 and "td_install_root" in problems[0]


def test_a_missing_installed_help_refuses(tmp_path):
    real = json.loads(REAL_CENSUS.read_text(encoding="utf-8"))
    census = dict(real, td_install_root=str(tmp_path / "noTD"),
                  offline_help_root=str(tmp_path / "noTD" / "help"))
    cp, _ = _write(tmp_path, census, None)
    problems = build_kb.preflight_corrections(cp)
    assert len(problems) == 1 and "TDParameterHelp.json" in problems[0]


_REAL = json.loads(REAL_CENSUS.read_text(encoding="utf-8"))


@pytest.mark.skipif(not (Path(_REAL.get("td_install_root") or "/none") / "Config"
                         / "TDParameterHelp.json").is_file(),
                    reason="needs the installed TouchDesigner the census was captured on")
def test_tracked_corrections_pass_on_this_machine():
    assert build_kb.preflight_corrections(REAL_CENSUS) == []


def _fake_install(root: Path) -> Path:
    """Every file the build reads from the installed TouchDesigner, empty."""
    import opsnippets
    import td_stubs
    files = [root / "Config" / f for f in corrections.InstalledHelp.HELP_FILES]
    files += td_stubs.input_paths(root)
    files += [opsnippets.snippet_tox(t, root) for t in opsnippets.RECAPTURE]
    files.append(root / opsnippets.TOEEXPAND_REL)
    for f in files:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("{}", encoding="utf-8")
    (root / "help").mkdir()
    return root


# '2025.33550': the build the tracked census (and so the corrections) are for.
_CENSUS_TAIL = json.loads(REAL_CENSUS.read_text(encoding="utf-8"))["td_build"].split(".", 1)[1]


def _census_of(tmp_path, root: Path) -> Path:
    real = json.loads(REAL_CENSUS.read_text(encoding="utf-8"))
    cp, _ = _write(tmp_path, dict(real, td_install_root=str(root),
                                  offline_help_root=str(root / "help")), None)
    return cp


def test_another_installed_version_refuses(tmp_path, monkeypatch):
    """TouchDesigner updates in place: the census names the folder, not what is
    in it now. Mixing two versions' texts would be silent."""
    cp = _census_of(tmp_path, _fake_install(tmp_path / "TD"))
    monkeypatch.setattr(corrections, "installed_build", lambda root: "0.99." + _CENSUS_TAIL)
    assert build_kb.preflight_corrections(cp) == []
    monkeypatch.setattr(corrections, "installed_build", lambda root: "0.99.2025.40000")
    problems = build_kb.preflight_corrections(cp)
    assert len(problems) == 1 and "2025.40000" in problems[0] and _CENSUS_TAIL in problems[0]
    monkeypatch.setattr(corrections, "installed_build", lambda root: None)
    assert "cannot tell which version" in build_kb.preflight_corrections(cp)[0]


def test_every_file_read_from_touchdesigner_is_checked_first(tmp_path, monkeypatch):
    import opsnippets
    import td_stubs
    monkeypatch.setattr(corrections, "installed_build", lambda root: "0.99." + _CENSUS_TAIL)
    root = _fake_install(tmp_path / "TD")
    cp = _census_of(tmp_path, root)
    gone = [td_stubs.input_paths(root)[0], opsnippets.snippet_tox("glslPOP", root),
            root / opsnippets.TOEEXPAND_REL]
    for f in gone:
        f.unlink()
    problems = build_kb.preflight_corrections(cp)
    assert len(problems) == 3
    for f in gone:
        assert any(str(f) in p for p in problems), f


# --- main(): the refusal happens before anything is touched ---------------------

def test_main_refuses_before_deleting_anything(tmp_path, monkeypatch):
    out = tmp_path / "out"
    sentinel = out / "vector_db" / "chroma.sqlite3"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_text("previous build", encoding="utf-8")

    monkeypatch.setattr(C, "GT_CENSUS", tmp_path / "absent_census.json")
    monkeypatch.setattr(C, "GT_OPERATOR_TYPES", REAL_TYPES)

    def _must_not_run(*a, **k):
        raise AssertionError("build work started after a failed preflight")
    monkeypatch.setattr(C, "Identity", _must_not_run)
    monkeypatch.setattr(C, "build_vector_db", _must_not_run)
    monkeypatch.setattr(sys, "argv", ["build_kb.py", "--out", str(out)])

    with pytest.raises(SystemExit) as ei:
        build_kb.main()
    assert ei.value.code not in (0, None)
    assert sentinel.read_text(encoding="utf-8") == "previous build"


def test_main_refuses_a_menu_list_that_is_not_touchdesigners(tmp_path, monkeypatch, capsys):
    """Ticket 52: a listed menu that differs from the measurement fails the KB
    build. corrections.apply() raises inside Identity; main stops there, before
    any stage writes under --out."""
    out = tmp_path / "out"
    # The tracked census, not common.GT_CENSUS (a path in the main tree, absent on
    # CI), and no installed TouchDesigner: both preflights are stubbed.
    monkeypatch.setattr(C, "GT_CENSUS", REAL_CENSUS)
    monkeypatch.setattr(build_kb, "preflight", lambda *a: [])
    monkeypatch.setattr(build_kb, "preflight_corrections", lambda *a: [])
    monkeypatch.setattr(build_kb, "preflight_expertise", lambda *a: [])

    def _menu_differs(*a, **k):
        raise corrections.CorrectionError(
            "1 menu lists differ from what TouchDesigner 2025.33550 offers: "
            "Count CHOP.output lists other words or labels than TouchDesigner offers")
    monkeypatch.setattr(C, "Identity", _menu_differs)
    monkeypatch.setattr(C, "build_vector_db", lambda *a, **k: pytest.fail("stage ran"))
    monkeypatch.setattr(sys, "argv", ["build_kb.py", "--out", str(out)])
    with pytest.raises(SystemExit) as ei:
        build_kb.main()
    assert ei.value.code == 2
    said = capsys.readouterr().out
    assert "[corrections] REFUSED" in said and "Count CHOP.output" in said
    assert not any(p.is_file() for p in out.rglob("*")), "nothing written under --out"


def test_main_checks_the_file_identity_reads(tmp_path, monkeypatch):
    """When the tracked operator_types.json is absent, Identity falls back to the
    legacy corpus copy -- the preflight must check THAT file, not skip."""
    cp, _ = _write(tmp_path, _census(OPS), None)
    legacy = tmp_path / "legacy_operator_types.json"
    legacy.write_text(json.dumps(_types({"POP": ["forcePOP"]})), encoding="utf-8")
    monkeypatch.setattr(C, "GT_CENSUS", cp)
    monkeypatch.setattr(C, "GT_OPERATOR_TYPES", tmp_path / "absent.json")
    monkeypatch.setattr(C, "GT_OPERATOR_TYPES_LEGACY", legacy)
    assert C.operator_types_path() == legacy
    assert build_kb.preflight(C.GT_CENSUS, C.operator_types_path()) != []


# --- graph: a failed rebuild is a failed build ------------------------------------

def test_failed_graph_rebuild_raises_and_stages_no_stale_graph(tmp_path, monkeypatch):
    shipped = tmp_path / "shipped"
    shipped.mkdir()
    (shipped / "knowledge_graph_enhanced.gpickle").write_bytes(b"stale shipped bytes")
    monkeypatch.setattr(C, "SHIPPED_KB", shipped)

    def _boom(idn, out_dir):
        raise ValueError("graph rebuild exploded")
    monkeypatch.setitem(sys.modules, "rebuild_graph",
                        types.SimpleNamespace(build=_boom))

    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(RuntimeError, match="graph rebuild failed"):
        build_kb.stage_graph(object(), out)
    assert not (out / "knowledge_graph_enhanced.gpickle").exists()


def test_successful_graph_rebuild_returns_stats(tmp_path, monkeypatch):
    shipped = tmp_path / "shipped"
    shipped.mkdir()
    (shipped / "knowledge_graph_enhanced.gpickle").write_bytes(b"x")
    monkeypatch.setattr(C, "SHIPPED_KB", shipped)
    seen = []

    def _ok(idn, out_dir):
        seen.append(out_dir)
        return {"stats": {"nodes": 3}}
    monkeypatch.setitem(sys.modules, "rebuild_graph", types.SimpleNamespace(build=_ok))
    out = tmp_path / "out"
    assert build_kb.stage_graph(object(), out) == {"nodes": 3}
    assert seen == [out], "the graph must go to the build's own output folder"
