"""A trial build of the knowledge base starts from a finished one (ticket 349).

`build_kb.py --trial-from <KB folder> --out <folder>` needs no TouchDesigner, no main tree and
no corpus. A real build stays exactly as strict as it was.

HERMETIC: a made-up KB in a temporary folder, a stand-in for the embedding model and for the
vector index (tests/kb_trial_kit.py). No published KB, no model, no chromadb.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

import kb_trial_kit as kit

REPO = kit.REPO

import build_kb  # noqa: E402
import common as C  # noqa: E402
import scan_this_computer  # noqa: E402
import trial  # noqa: E402

CHUNKS = [kit.chunk("op:noisetop_class:overview", "an old text about Noise TOP", "td_operator"),
          kit.chunk("build:rule:old", "an old build rule", "td_build")]


@pytest.fixture
def start(tmp_path):
    return kit.make_kb(tmp_path / "start", CHUNKS)


def _run(start, out, sections="operators,build", **more):
    more.setdefault("store", kit.Store())
    more.setdefault("model", kit.Model())
    return trial.run(start, out, sections, **more)


def _main(monkeypatch, capsys, *words) -> tuple[int, str]:
    """build_kb.main() with these command-line words: (exit code, what it printed)."""
    monkeypatch.setattr(sys, "argv", ["build_kb.py", *words])
    monkeypatch.setattr(trial, "ChromaStore", kit.Store)
    monkeypatch.setattr(trial, "load_model", lambda *a, **k: kit.Model())
    with pytest.raises(SystemExit) as stop:
        build_kb.main()
    captured = capsys.readouterr()
    return stop.value.code, captured.out + captured.err


# --- it runs, with nothing but the starting KB and the checkout's tracked files --------------
def test_a_trial_of_two_sections_makes_a_kb(start, tmp_path):
    out = tmp_path / "trial"
    manifest = _run(start, out)
    assert manifest["sections"]["operators"] >= 4        # two overviews, two parameter pages
    assert manifest["sections"]["build"] > 1             # the converter, the rules, the docked DATs
    written = kit.Store().read(out)
    assert manifest["chunk_count"] == len(written) == manifest["vectordb_count"]
    texts = "\n".join(c["text"] for c in written)
    assert "Noise TOP (TOP operator)" in texts and "Wire/connect a CHOP into a TOP" in texts
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8")) == manifest


def test_it_runs_through_build_kb_s_own_command_line(start, tmp_path, monkeypatch, capsys):
    out = tmp_path / "trial"
    code, said = _main(monkeypatch, capsys, "--trial-from", str(start), "--out", str(out),
                       "--sections", "operators,build")
    assert code == 0, said
    assert "TRIAL" in said
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8"))["trial"] is True


def test_a_trial_asks_nothing_of_the_main_tree_or_touchdesigner(start, tmp_path, monkeypatch):
    """No preflight, no corrections, no notes, no installed program: each would raise here."""
    def never(*a, **k):
        raise AssertionError("a trial build must not call this")
    for name in ("preflight", "preflight_corrections", "preflight_expertise", "checkout_problem", "stage_graph"):
        monkeypatch.setattr(build_kb, name, never)
    for name in ("load_corrections", "enrich_tuplets", "enrich_param_rules", "enrich_docked_dats",
                 "enrich_python_class"):
        monkeypatch.setattr(C, name, never)
    monkeypatch.setattr(build_kb.corrections, "apply", never)
    monkeypatch.setattr(build_kb.wiki_pages, "refresh", never)
    assert _run(start, tmp_path / "trial")["trial"] is True


def test_the_sections_read_the_checkout_and_no_corpus(start, tmp_path, monkeypatch):
    """While a trial cuts its sections, the tracked files are those of its own checkout and the
    corpus folders point to an empty place. Afterwards every path is as it was."""
    import ingest_build
    corpus = tmp_path / "a corpus that must not be read"
    monkeypatch.setattr(C, "RES", corpus)
    monkeypatch.setattr(C, "HAIKU", corpus / "haiku_output")
    before = {name: getattr(C, name) for name in trial.REPOINTED}
    seen = {}
    real = ingest_build.build

    def looking(idn):
        seen.update({name: getattr(C, name) for name in trial.REPOINTED}, main=C.MAIN)
        return real(idn)
    monkeypatch.setattr(ingest_build, "build", looking)
    main = C.MAIN
    _run(start, tmp_path / "trial")
    assert seen["SHIPPED_KB"] == REPO / "KB"
    assert seen["GT_CENSUS"] == REPO / "eval" / "ground_truth" / "td_census.json"
    assert seen["GT_OPERATOR_TYPES"] == REPO / "eval" / "ground_truth" / "operator_types.json"
    assert seen["main"] == main == C.MAIN
    for name in ("RES", "HAIKU", "PAL_LOSSLESS", "SNIPPETS", "GT", "WIKI_DOCS"):
        assert corpus not in seen[name].parents and main not in seen[name].parents, name
        assert not seen[name].exists(), name
    assert {name: getattr(C, name) for name in trial.REPOINTED} == before


def test_the_paths_are_put_back_when_a_section_fails(start, tmp_path, monkeypatch):
    import ingest_build
    before = {name: getattr(C, name) for name in trial.REPOINTED}

    def broken(idn):
        raise RuntimeError("a chunker with a fault")
    monkeypatch.setattr(ingest_build, "build", broken)
    with pytest.raises(RuntimeError, match="a chunker with a fault"):
        _run(start, tmp_path / "trial")
    assert {name: getattr(C, name) for name in trial.REPOINTED} == before
    assert not (tmp_path / "trial").exists()


# --- what is copied, not rebuilt ------------------------------------------------------------
def test_graph_models_and_registry_are_copied_from_the_starting_kb(start, tmp_path):
    out = tmp_path / "trial"
    before = kit.files(start)
    _run(start, out)
    after = kit.files(out)
    for name in ("operators.json", kit.GRAPH, "models/made-up-model/weights.bin", "docked_contents.json"):
        assert after[name] == before[name], name
    assert kit.files(start) == before, "the starting KB is only read"


def test_the_copied_graph_is_one_the_starting_kb_vouches_for(start, tmp_path):
    """The trial writes a receipt for its files. It does not vouch for a graph that the
    starting KB's own receipt does not know."""
    (start / kit.GRAPH).write_bytes(b"another graph")
    with pytest.raises(trial.TrialError, match="graph"):
        _run(start, tmp_path / "trial")
    assert not (tmp_path / "trial").exists()


def test_the_registry_is_taken_as_it_is(start, tmp_path):
    """No note, no correction and no tuplet is added: the sections read the starting registry."""
    idn = trial.TrialIdentity(start)
    assert idn.raw == json.loads((start / "operators.json").read_text(encoding="utf-8"))
    assert idn.tuplets_injected == idn.param_rules_applied == idn.docked_attached == 0
    assert idn.n_token(idn.operators[0]) == "noiseTOP"
    assert idn.identity_meta(idn.operators[1])["n_token"] == "choptoTOP"


# --- the rule of machine_menus.py on load ---------------------------------------------------
def _with_a_machine_menu(folder):
    ops = kit.operators()
    ops[0]["parameters"].append({
        "code": "localaddress", "display_name": "Local Address", "page": "Noise", "type": "menu",
        "menuNames": ["192.0.2.77"], "menuLabels": ["192.0.2.77"], "default": "192.0.2.77",
        "description": "The address to use."})
    return kit.make_kb(folder, CHUNKS, ops)


def test_a_menu_filled_from_a_computer_loses_its_values_on_load(tmp_path):
    start = _with_a_machine_menu(tmp_path / "start")
    out = tmp_path / "trial"
    manifest = _run(start, out)
    assert manifest["machine_menu_records_changed"] == 1
    registry = (out / "operators.json").read_text(encoding="utf-8")
    assert "192.0.2.77" not in registry
    par = [p for p in json.loads(registry)["operators"][0]["parameters"] if p["code"] == "localaddress"][0]
    assert par["machine_menu"] is True and "menuNames" not in par and "default" not in par
    assert not any("192.0.2.77" in c["text"] or "192.0.2.77" in json.dumps(c["meta"])
                   for c in kit.Store().read(out))
    assert "192.0.2.77" in (start / "operators.json").read_text(encoding="utf-8"), "the start is only read"


def test_a_clean_registry_reports_no_changed_record(start, tmp_path):
    assert _run(start, tmp_path / "trial")["machine_menu_records_changed"] == 0


# --- what it refuses ------------------------------------------------------------------------
def test_version_is_refused(start, tmp_path, monkeypatch, capsys):
    out = tmp_path / "trial"
    code, said = _main(monkeypatch, capsys, "--trial-from", str(start), "--out", str(out), "--version", "0.3.1")
    assert code == 2 and "REFUSED" in said and "--version" in said
    assert not out.exists()


@pytest.mark.parametrize("option", ["--no-vectordb", "--no-models"])
def test_the_switches_that_leave_parts_out_are_refused(option, start, tmp_path, monkeypatch, capsys):
    out = tmp_path / "trial"
    code, said = _main(monkeypatch, capsys, "--trial-from", str(start), "--out", str(out), option)
    assert code == 2 and "REFUSED" in said and option in said
    assert not out.exists()


@pytest.mark.parametrize("where", ["the starting folder", "inside the starting folder", "KB/", "inside KB/",
                                   "the default output folder", "no --out"])
def test_an_out_folder_that_is_not_the_trial_s_own_is_refused(where, start, tmp_path, monkeypatch, capsys):
    default = tmp_path / "default out"
    monkeypatch.setattr(C, "OUT", default)
    out = {"the starting folder": start, "inside the starting folder": start / "trial",
           "KB/": REPO / "KB", "inside KB/": REPO / "KB" / "trial",
           "the default output folder": default, "no --out": None}[where]
    before = kit.files(start)
    with pytest.raises(trial.TrialError):
        trial.run(start, out, "operators,build", store=kit.Store(), model=kit.Model())
    assert kit.files(start) == before
    assert not default.exists() and not (REPO / "KB" / "trial").exists()


def test_the_command_line_refuses_the_default_output_folder(start, tmp_path, monkeypatch, capsys):
    """--out has a default, so a trial without --out would write there."""
    code, said = _main(monkeypatch, capsys, "--trial-from", str(start))
    assert code == 2 and "REFUSED" in said and "--out" in said


def test_the_starting_folder_may_not_lie_in_the_out_folder(start, tmp_path):
    with pytest.raises(trial.TrialError):
        _run(start, tmp_path)


def test_a_starting_folder_without_a_registry_is_refused(start, tmp_path):
    (start / "operators.json").unlink()
    with pytest.raises(trial.TrialError, match="operators.json"):
        _run(start, tmp_path / "trial")
    assert not (tmp_path / "trial").exists()


def test_a_registry_no_build_finished_is_refused(tmp_path):
    """The registry a build starts from has no td_build: only a finished one does."""
    start = kit.make_kb(tmp_path / "start", CHUNKS,
                        registry={"metadata": {}, "operators": kit.operators(), "classes": [], "concepts": []})
    with pytest.raises(trial.TrialError, match="finished"):
        _run(start, tmp_path / "trial")
    assert not (tmp_path / "trial").exists()


def test_a_starting_folder_that_is_no_folder_is_refused(tmp_path):
    with pytest.raises(trial.TrialError):
        _run(tmp_path / "nothing here", tmp_path / "trial")


def test_an_out_folder_that_holds_a_real_kb_is_refused(start, tmp_path):
    real = kit.make_kb(tmp_path / "a real KB", CHUNKS)
    before = kit.files(real)
    with pytest.raises(trial.TrialError, match="no trial"):
        _run(start, real)
    assert kit.files(real) == before


def test_an_out_folder_with_other_files_is_refused(start, tmp_path):
    out = tmp_path / "trial"
    out.mkdir()
    (out / "notes.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(trial.TrialError):
        _run(start, out)
    assert [p.name for p in out.iterdir()] == ["notes.txt"]


def test_a_trial_may_be_made_again_in_its_own_folder(start, tmp_path):
    out = tmp_path / "trial"
    first = _run(start, out)
    again = _run(start, out)
    assert again["sections"] == first["sections"]


def test_a_trial_that_fails_while_it_writes_leaves_a_folder_that_says_trial(start, tmp_path):
    """Nothing can take the half-written folder for a KB, and the trial can be made again in it."""
    class Failing(kit.Store):
        def write(self, out, chunks):
            raise OSError("the disk is full")
    out = tmp_path / "trial"
    with pytest.raises(OSError):
        _run(start, out, store=Failing())
    assert trial.is_trial(out)
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8"))["complete"] is False
    assert "complete" not in _run(start, out)


def test_a_missing_package_is_named_before_anything_is_written(start, tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "chromadb", sys)       # anything that imports
    monkeypatch.setitem(sys.modules, "rank_bm25", None)     # Python's way to say: not installed
    with pytest.raises(trial.TrialError, match="rank_bm25"):
        _run(start, tmp_path / "trial", store=trial.ChromaStore())
    assert not (tmp_path / "trial").exists()


def test_a_section_the_build_does_not_have_is_refused(start, tmp_path):
    with pytest.raises(trial.TrialError, match="operatros"):
        _run(start, tmp_path / "trial", sections="operatros")
    assert not (tmp_path / "trial").exists()


def test_a_refusal_writes_nothing_and_ends_with_code_2(start, tmp_path, monkeypatch, capsys):
    (start / "operators.json").unlink()
    out = tmp_path / "trial"
    code, said = _main(monkeypatch, capsys, "--trial-from", str(start), "--out", str(out))
    assert code == 2 and "REFUSED" in said and "Nothing was written" in said
    assert not out.exists()


# --- the manifest ---------------------------------------------------------------------------
def test_the_manifest_says_trial_and_names_the_starting_kb(start, tmp_path):
    out = tmp_path / "trial"
    manifest = _run(start, out)
    assert manifest["trial"] is True
    assert manifest["trial_from"]["version"] == "0.0.1"
    assert manifest["trial_from"]["tag"] == "kb-v0.0.1"
    assert manifest["trial_from"]["operators_sha256"] == kit.files(start)["operators.json"]
    assert manifest["trial_from"]["chunk_count"] == len(CHUNKS)
    assert manifest["td_build"] == kit.TD_BUILD
    for key in ("version", "release", "name"):
        assert key not in manifest, f"a trial KB has no {key}: nothing may take it for a published one"


def test_the_trial_folder_names_no_folder_of_the_computer(start, tmp_path):
    out = tmp_path / "trial"
    _run(start, out)
    for name in ("manifest.json", "sources.lock.json", "kb_receipt.json"):
        text = (out / name).read_text(encoding="utf-8")
        for folder in (tmp_path, REPO, Path.home()):
            assert str(folder) not in text and folder.as_posix() not in text, name
            assert json.dumps(str(folder))[1:-1] not in text, name


def test_a_trial_of_a_trial_says_so(start, tmp_path):
    first = tmp_path / "trial"
    _run(start, first)
    manifest = _run(first, tmp_path / "second")
    assert manifest["trial_from"]["trial"] is True
    assert manifest["trial_from"]["trial_from"]["version"] == "0.0.1"


# --- a trial KB is never published ----------------------------------------------------------
def _zip_step() -> str:
    """The Python text of the zip step, as docs/RELEASING.md gives it."""
    text = (REPO / "docs" / "RELEASING.md").read_text(encoding="utf-8")
    found = re.findall(r"^ *@'\n(.*?)^ *'@ \| py -3\.11 - \"<built KB>\"", text, re.S | re.M)
    assert len(found) == 1, "the zip step of docs/RELEASING.md was not found"
    lines = found[0].splitlines()
    indent = min(len(ln) - len(ln.lstrip()) for ln in lines if ln.strip())
    return "\n".join(ln[indent:] for ln in lines)


def _zip(folder: Path, out: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-", str(folder), str(out)], input=_zip_step(), cwd=REPO,
                          capture_output=True, text=True)


def test_the_zip_step_refuses_a_trial_folder(start, tmp_path):
    out = tmp_path / "trial"
    _run(start, out)
    done = _zip(out, tmp_path / "kb.zip")
    assert done.returncode != 0 and "trial" in done.stderr
    assert not (tmp_path / "kb.zip").exists()


def test_the_zip_step_looks_for_the_word_before_anything_else(tmp_path):
    """A folder that lacks listed files and is a trial is refused as a trial."""
    folder = tmp_path / "half"
    folder.mkdir()
    (folder / "manifest.json").write_text(json.dumps({"trial": True}), encoding="utf-8")
    done = _zip(folder, tmp_path / "kb.zip")
    assert done.returncode != 0 and "trial" in done.stderr and "not in the built folder" not in done.stderr


def test_the_zip_step_still_refuses_a_folder_that_lacks_a_listed_file(start, tmp_path):
    done = _zip(start, tmp_path / "kb.zip")
    assert done.returncode != 0 and "not in the built folder" in done.stderr
    assert not (tmp_path / "kb.zip").exists()


def _never_look(monkeypatch):
    def never(*a, **k):
        raise AssertionError("the scan must refuse before it reads anything of the computer")
    monkeypatch.setattr(scan_this_computer, "this_computer", never)
    monkeypatch.setattr(scan_this_computer, "touchdesigners_help", never)


def test_the_scan_refuses_a_trial_folder(start, tmp_path, monkeypatch, capsys):
    out = tmp_path / "trial"
    _run(start, out)
    _never_look(monkeypatch)
    assert scan_this_computer.main([str(out)]) == 2
    said = capsys.readouterr().out
    assert "trial" in said and "no clean result" in said


def test_the_scan_refuses_a_zip_of_a_trial_folder(start, tmp_path, monkeypatch, capsys):
    out = tmp_path / "trial"
    _run(start, out)
    packed = tmp_path / "kb.zip"
    with zipfile.ZipFile(packed, "w") as z:
        z.write(out / "manifest.json", "manifest.json")
        z.write(out / "operators.json", "operators.json")
    _never_look(monkeypatch)
    assert scan_this_computer.main([str(packed)]) == 2
    assert "trial" in capsys.readouterr().out


def test_is_trial_reads_only_the_manifest_s_word(start, tmp_path):
    assert trial.is_trial(start) is False
    assert trial.is_trial(tmp_path / "nothing here") is False
    out = tmp_path / "trial"
    _run(start, out)
    assert trial.is_trial(out) is True


# --- a real build is as strict as before ----------------------------------------------------
def test_without_the_option_every_preflight_check_still_runs(tmp_path, monkeypatch, capsys):
    """The three checks of a real build, in their order, and a refusal before the first chunk."""
    asked = []
    monkeypatch.setattr(build_kb, "preflight", lambda *a: asked.append("ground truth") or [])
    monkeypatch.setattr(build_kb, "preflight_corrections", lambda *a: asked.append("corrections") or ["no TouchDesigner"])
    monkeypatch.setattr(build_kb, "preflight_expertise", lambda *a: asked.append("expertise") or ["not the main tree"])
    monkeypatch.setattr(C, "Identity", lambda: pytest.fail("a refused build loads no registry"))
    out = tmp_path / "out"
    code, said = _main(monkeypatch, capsys, "--out", str(out))
    assert code == 2 and asked == ["ground truth", "corrections", "expertise"]
    assert "[preflight] REFUSED" in said and "no TouchDesigner" in said and "not the main tree" in said
    assert "TRIAL" not in said and not out.exists()


def test_without_the_option_this_checkout_is_refused_as_before(tmp_path, monkeypatch, capsys):
    """No test machine is the main tree with TouchDesigner installed: the real checks refuse here,
    with the very problems the functions give."""
    expected = build_kb.preflight(C.GT_CENSUS, C.operator_types_path())
    if not expected:
        expected = build_kb.preflight_corrections(C.GT_CENSUS)
    expected += build_kb.preflight_expertise()
    if not expected:
        pytest.skip("this is the main tree on `main` with TouchDesigner installed: a real build would start")
    capsys.readouterr()
    out = tmp_path / "out"
    code, said = _main(monkeypatch, capsys, "--out", str(out), "--sections", "operators,build")
    assert code == 2 and not out.exists()
    for problem in expected:
        assert problem in said


def test_the_real_checks_refuse_the_same_after_a_trial_has_run(start, tmp_path):
    def problems():
        return (build_kb.preflight(C.GT_CENSUS, C.operator_types_path()), build_kb.preflight_expertise())
    before, main = problems(), C.MAIN
    _run(start, tmp_path / "trial")
    assert problems() == before and C.MAIN == main


@pytest.mark.parametrize("option", ["--main", "--main-tree", "--repo", "--resources", "--corpus", "--kb"])
def test_no_option_moves_the_main_tree(option, tmp_path, monkeypatch, capsys):
    main = C.MAIN
    code, said = _main(monkeypatch, capsys, option, str(tmp_path))
    assert code == 2 and "unrecognized arguments" in said
    assert C.MAIN == main


def test_the_only_options_are_the_known_ones():
    """A new option of build_kb.py is looked at here: none may name where a real build reads from."""
    source = (REPO / "kb_build" / "build_kb.py").read_text(encoding="utf-8")
    options = set(re.findall(r"add_argument\(\s*\"(--[a-z-]+)\"", source))
    assert options == {"--sections", "--out", "--no-vectordb", "--no-models", "--version", "--trial-from"}


def test_no_environment_variable_moves_the_main_tree(tmp_path):
    """common.py reads no environment variable, and a new process gives the same paths whatever is set."""
    for name in ("common.py", "build_kb.py", "trial.py", "base_registry.py"):
        source = (REPO / "kb_build" / name).read_text(encoding="utf-8")
        assert "environ" not in source and "getenv" not in source, name
    show = ("import sys, json; sys.path.insert(0, sys.argv[1]); import common as C; "
            "print(json.dumps([str(C.MAIN), str(C.RES), str(C.OUT), str(C.SHIPPED_KB), str(C.GT_CENSUS), "
            "str(C.GT_OPERATOR_TYPES), str(C.REGROUNDED)]))")

    def paths(extra: dict) -> list:
        done = subprocess.run([sys.executable, "-c", show, str(REPO / "kb_build")], capture_output=True,
                              text=True, check=True, env={**os.environ, **extra}, cwd=tmp_path)
        return json.loads(done.stdout)
    plain = paths({})
    names = ("MAIN", "TD_BUILDER_MAIN", "TD_BUILDER_ROOT", "TD_BUILDER_HOME", "TD_BUILDER_KB", "TD_BUILDER_KB_DIR",
             "KB_MAIN", "KB_BUILD_MAIN", "KB_ROOT", "REPO", "REPO_ROOT", "RES", "OUT", "TRIAL_FROM")
    assert paths({name: str(tmp_path) for name in names}) == plain
    assert plain[0] == str(C.MAIN)
    assert all(p.startswith(plain[0]) for p in plain[1:])


def test_a_trial_never_changes_main_itself():
    assert "MAIN" not in trial.REPOINTED


def test_the_real_registry_load_still_refuses_a_finished_registry(start):
    """Only the trial reads a finished registry. The loader of a real build refuses it as before."""
    import base_registry
    with pytest.raises(build_kb.corrections.CorrectionError, match="earlier KB build"):
        base_registry.load(start / "operators.json")


# --- the embedding model ---------------------------------------------------------------------
def test_the_model_is_loaded_as_a_real_build_loads_it_when_that_works(start):
    asked = []

    def torch_way():
        asked.append("torch")
        return kit.Model()
    model = trial.load_model(start, torch_way=torch_way, onnx_way=lambda kb: pytest.fail("not needed"))
    assert asked == ["torch"] and isinstance(model, kit.Model)


def test_without_it_the_model_the_starting_kb_holds_is_used(start, capsys):
    def torch_way():
        raise ImportError("no sentence_transformers here")
    held = start / trial.EMBEDDER
    held.parent.mkdir(parents=True)
    held.write_bytes(b"a model")
    model = trial.load_model(start, torch_way=torch_way, onnx_way=lambda kb: kit.Model())
    assert isinstance(model, kit.Model)
    assert "ImportError" in capsys.readouterr().out


def test_with_neither_the_trial_stops_and_names_the_model(start):
    def torch_way():
        raise OSError(f"cannot reach the model from {Path.home()}")
    with pytest.raises(trial.TrialError) as stop:
        trial.load_model(start, torch_way=torch_way, onnx_way=lambda kb: pytest.fail("the KB holds no model"))
    assert C.MODEL_ID in str(stop.value) and "OSError" in str(stop.value)
    assert str(Path.home()) not in str(stop.value)
