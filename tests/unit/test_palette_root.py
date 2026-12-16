"""AM7 — the palette root when the system Documents lookup is unavailable.

TouchDesigner's app.userPaletteFolder is <Documents>/Derivative/Palette, where
<Documents> is the system's (possibly OneDrive-redirected) Documents folder.
When that lookup fails, the fallback used to take the first home-based
Documents folder that merely existed — on a redirected machine the plain
~/Documents stub TouchDesigner never reads. It now prefers the folder that
already holds Derivative/Palette, and says when the choice is a guess.

Hermetic: a fake home folder; on Windows the shell32 lookup is forced to fail.
"""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import paths  # noqa: E402


class _FailingWindll:
    def __getattr__(self, name):
        raise OSError("simulated: shell32 known-folder lookup failed")


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.delenv("TD_USER_PALETTE_DIR", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    if os.name == "nt":
        monkeypatch.setattr(ctypes, "windll", _FailingWindll())
    return tmp_path


def test_fallback_prefers_the_documents_folder_that_holds_the_palette(home):
    (home / "Documents").mkdir()                       # the redirect's stub
    real = home / "OneDrive" / "Documents" / "Derivative" / "Palette"
    real.mkdir(parents=True)
    root, note = paths.user_palette_dir_info()
    assert root == real
    assert note is None
    assert paths.user_palette_dir() == real


def test_fallback_finds_a_named_onedrive_folder(home):
    (home / "Documents").mkdir()
    real = home / "OneDrive - Studio" / "Documents" / "Derivative" / "Palette"
    real.mkdir(parents=True)
    assert paths.user_palette_dir_info() == (real, None)


def test_an_uncertain_choice_says_so_and_names_the_override(home):
    (home / "Documents").mkdir()
    (home / "OneDrive" / "Documents").mkdir(parents=True)
    root, note = paths.user_palette_dir_info()
    assert root == home / "Documents" / "Derivative" / "Palette"
    assert note and "TD_USER_PALETTE_DIR" in note and str(root) in note


def test_the_override_is_certain(home, monkeypatch):
    monkeypatch.setenv("TD_USER_PALETTE_DIR", str(home / "pal"))
    assert paths.user_palette_dir_info() == (home / "pal", None)


def test_a_guessed_root_is_reported_in_the_register_answer(tmp_path, monkeypatch):
    """The register_component answer carries the note, so the caller can tell
    the user which folder was used and which setting overrides it."""
    np = pytest.importorskip("numpy")
    from kb_build import user_components as uc

    pal = tmp_path / "pal"
    monkeypatch.setenv("TD_BUILDER_USER_DIR", str(tmp_path / "user"))
    monkeypatch.setattr(uc, "user_palette_dir_info",
                        lambda: (pal, "palette folder could not be confirmed; "
                                      "set TD_USER_PALETTE_DIR"))

    class Coll:
        rows = {}

        def get(self, ids=None, where=None, include=None):
            return {"ids": [], "embeddings": [], "documents": [], "metadatas": []}

        def delete(self, **_k):
            pass

        def upsert(self, **_k):
            pass

    class Model:
        def encode(self, texts, **_k):
            return np.array([[1.0, 1.0] for _ in texts])

    monkeypatch.setattr(uc, "_open_user_collection", lambda create=False: (None, Coll()))
    monkeypatch.setattr(uc, "_resolve_user_regime", lambda: {
        "model_id": "m", "normalize": False, "query_prefix": ""})
    monkeypatch.setattr(uc, "_kb_sha", lambda: None)
    monkeypatch.setattr(uc, "parse_component", lambda p: {
        "manifest": {"inputs": [], "outputs": [], "operator_count": 1},
        "inner_type": "COMP:base", "subcompname": None,
        "contained_operators": ["CHOP:lfo"], "custom_parameters": [],
        "parse_warnings": []})
    src = tmp_path / "glow.tox"
    src.write_text("stub", encoding="utf-8")
    res = uc.commit_specs([{"tox_path": str(src), "summary": "s"}],
                          save_to_palette=True, model=Model())
    assert res[0]["ok"] is True, res[0]
    assert "TD_USER_PALETTE_DIR" in res[0]["palette_note"]
