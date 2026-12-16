"""Static-invariant guard for the live TD WebServer service modules.

The pre-mutation restore point (``api_service._ensure_session_restore_point``) must
NEVER raise a TouchDesigner modal dialog: the WebServer DAT's ``onHTTPRequest`` runs
on TD's single main thread, so any modal freezes the whole live connection with no
timeout rescue (that is why the fix uses a pure filesystem copy — ``_snapshot_toe`` —
and never ``project.save()``).

This is a REGRESSION TRIPWIRE over COMMITTED SOURCE. It fails if a maintainer
reintroduces a dialog-capable call anywhere in the td-webserver modules:
  - ``<...>.project.save(...)`` — no-arg save increments (and can pop an overwrite
    modal if the increment target exists); ``save(<path>)`` is Save-As (rebinds).
    EXACTLY ONE call is allowed (build-review ticket 08, owner ruling: saves are
    allowed if they cannot raise a dialog): the one in ``api_service._save_to_new_file``,
    with an explicit path, whose caller ensures the path does not exist.
  - a ``ui`` / ``td.ui`` file/message dialog (``messageBox`` / ``chooseFile`` /
    ``chooseFolder``).

LIMITS (documented on purpose): AST matches the literal source spelling only. It does
NOT catch aliased forms (``p = td.project; p.save()``), ``getattr(x, 'save')()``, or
arbitrary user scripts run via ``exec_python_script``. Runtime safety comes from
``_ensure_session_restore_point`` no longer touching ``td.project`` plus the
filesystem-only ``_snapshot_toe`` primitive — this test just keeps the source honest.

Pattern mirrors the AST source-scan in ``tests/unit/test_output_budgets.py``. No
TouchDesigner, KB, or ML deps — it only reads and parses text.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TD_WEBSERVER = REPO / "MCP" / "td-webserver"
MODULES = TD_WEBSERVER / "modules"
API_SERVICE = MODULES / "mcp" / "services" / "api_service.py"

# ``ui``/``td.ui`` methods that pop a blocking modal. Exact names only — do NOT add
# ``openFile``/``folderDialog`` (not real TD ``ui`` methods → dead clauses).
_DIALOG_METHODS = {"messageBox", "chooseFile", "chooseFolder"}


def _module_files() -> list[Path]:
    # Scan the WHOLE td-webserver tree, not just modules/, so the top-level thin
    # bootstrap (import_modules.py) — which runs in the WebServer DAT's main-thread
    # context and is the canonical source for the embedded DAT text — is covered too.
    files = sorted(TD_WEBSERVER.rglob("*.py"))
    assert files, f"no service modules found under {TD_WEBSERVER}"
    return files


def _is_project_save(call: ast.Call) -> bool:
    """True for ``<...>.project.save(...)`` OR bare ``project.save(...)``.

    Exact ``attr == "save"`` so ``top.saveByteArray(...)`` (capture_service) does NOT
    match. The receiver must be ``.project`` — as an attribute (``td.project``) so the
    ``td.project`` dict-VALUE in exec_python_script's globals (not a call) doesn't match,
    OR as a bare ``project`` Name (``from td import project``; TD exposes ``project`` as a
    module-level singleton), so neither spelling of the dialog-capable call slips through.
    Mirrors ``_receiver_is_ui``, which likewise accepts both a bare and attribute receiver.
    """
    f = call.func
    if not (isinstance(f, ast.Attribute) and f.attr == "save"):
        return False
    recv = f.value
    return (
        (isinstance(recv, ast.Attribute) and recv.attr == "project")
        or (isinstance(recv, ast.Name) and recv.id == "project")
    )


def _receiver_is_ui(value: ast.AST) -> bool:
    """Receiver resolves to bare ``ui`` or ``td.ui`` — required, so an unrelated
    ``obj.messageBox(...)`` does not false-trip."""
    if isinstance(value, ast.Name) and value.id == "ui":
        return True
    return isinstance(value, ast.Attribute) and value.attr == "ui"


def _is_ui_dialog(call: ast.Call) -> bool:
    f = call.func
    return (
        isinstance(f, ast.Attribute)
        and f.attr in _DIALOG_METHODS
        and _receiver_is_ui(f.value)
    )


# The one function allowed to call project.save(path), in api_service.py only.
ALLOWED_SAVE_FUNCTION = "_save_to_new_file"


def _offenders(tree: ast.Module, label: str, allow_save: bool) -> list[str]:
    """Dialog-capable calls in one parsed module.

    ``allow_save`` (api_service.py only): ONE ``project.save(<path>)`` is tolerated,
    inside ``ALLOWED_SAVE_FUNCTION`` and with a positional path. Any other save call
    — a second one in that function, one anywhere else, or one with no path — is an
    offender.
    """
    allowed = set()
    if allow_save:
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and fn.name == ALLOWED_SAVE_FUNCTION:
                saves = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and _is_project_save(n)]
                if len(saves) == 1 and saves[0].args:
                    allowed.add(id(saves[0]))
    out: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _is_project_save(node):
            if id(node) not in allowed:
                out.append(f"{label}:{node.lineno} project.save(...)")
        elif _is_ui_dialog(node):
            out.append(f"{label}:{node.lineno} ui.{node.func.attr}(...)")
    return out


def test_no_project_save_or_ui_dialog_in_service_modules():
    """No committed td-webserver source may call ``project.save()`` or a ``ui`` dialog
    — both can raise a TD modal that hangs the single-threaded WebServer DAT — except
    the one guarded ``project.save(path)`` in ``api_service._save_to_new_file``."""
    offenders: list[str] = []
    for path in _module_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        offenders += _offenders(tree, str(path.relative_to(REPO)), allow_save=(path == API_SERVICE))
    assert not offenders, (
        "dialog-capable call(s) in td-webserver service modules — these can hang the "
        "WebServer thread; save only through api_service._save_to_new_file (an explicit "
        "path that does not exist) or the filesystem-only _snapshot_toe:\n  "
        + "\n  ".join(offenders)
    )


def test_the_one_allowed_save_exists_and_is_the_only_one():
    """The exemption is used exactly once, with a path."""
    tree = ast.parse(API_SERVICE.read_text(encoding="utf-8"))
    saves = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and _is_project_save(n)]
    assert len(saves) == 1, f"expected exactly one project.save in api_service, got {len(saves)}"
    fn = _find_func(tree, ALLOWED_SAVE_FUNCTION)
    assert saves[0] in list(ast.walk(fn)) and saves[0].args


@pytest.mark.parametrize("extra", [
    # a second save in the allowed function
    "def _save_to_new_file(target):\n    td.project.save(target)\n    td.project.save(target)\n",
    # a save anywhere else
    "def _save_to_new_file(target):\n    return td.project.save(target)\n"
    "def other(p):\n    td.project.save(p)\n",
    # the allowed function, but with no path
    "def _save_to_new_file(target):\n    return td.project.save()\n",
    # module level
    "def _save_to_new_file(target):\n    return td.project.save(target)\n"
    "project.save('x.toe')\n",
])
def test_a_second_save_anywhere_still_fails(extra):
    assert _offenders(ast.parse(extra), "synthetic", allow_save=True)


def test_the_exemption_holds_only_in_api_service():
    src = "def _save_to_new_file(target):\n    return td.project.save(target)\n"
    assert not _offenders(ast.parse(src), "api_service", allow_save=True)
    assert _offenders(ast.parse(src), "other_module", allow_save=False)


def _only_call(src: str) -> ast.Call:
    """Parse a one-expression snippet and return its Call node."""
    return ast.parse(src, mode="eval").body  # type: ignore[return-value]


def test_project_save_matcher_has_teeth():
    """The matcher fires on real project.save() forms and ignores the look-alikes,
    so the tripwire above cannot be defeated by a rename or false-trip on saveByteArray."""
    assert _is_project_save(_only_call("td.project.save()"))
    assert _is_project_save(_only_call("td.project.save(path)"))
    assert _is_project_save(_only_call("self.td.project.save()"))
    assert _is_project_save(_only_call("project.save()"))              # bare: from td import project
    assert _is_project_save(_only_call("project.save(path)"))
    # Negatives that MUST NOT match:
    assert not _is_project_save(_only_call("top.saveByteArray(ext)"))   # capture_service
    assert not _is_project_save(_only_call("obj.save()"))               # not on .project
    assert not _is_project_save(_only_call("shutil.copyfile(a, b)"))    # the sanctioned primitive


def test_ui_dialog_matcher_has_teeth():
    """Fires on ui/td.ui dialogs, ignores unrelated same-named methods."""
    assert _is_ui_dialog(_only_call("ui.messageBox('t', 'm')"))
    assert _is_ui_dialog(_only_call("td.ui.chooseFile()"))
    assert _is_ui_dialog(_only_call("td.ui.chooseFolder()"))
    # Negatives:
    assert not _is_ui_dialog(_only_call("dialog.messageBox()"))   # receiver isn't ui
    assert not _is_ui_dialog(_only_call("ui.panel()"))            # not a dialog method


def _find_func(tree: ast.Module, name: str) -> ast.FunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} not found in {API_SERVICE}")


def _assigns_project_attr(func: ast.FunctionDef) -> list[int]:
    """Lines of any ``<...>.project.<attr> = ...`` assignment target (a rebind)."""
    def is_project_attr_target(t: ast.AST) -> bool:
        return (
            isinstance(t, ast.Attribute)
            and isinstance(t.value, ast.Attribute)
            and t.value.attr == "project"
        )

    hits: list[int] = []
    for node in ast.walk(func):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        else:
            continue
        for t in targets:
            for sub in ast.walk(t):
                if is_project_attr_target(sub):
                    hits.append(node.lineno)
    return hits


def test_restore_point_does_not_rebind_project():
    """Structural no-rebind: none of ``_ensure_session_restore_point``,
    ``_snapshot_toe``, or ``save_project`` (D3) assigns to ``td.project.*``
    (name/folder/path). Only ``project.save(path)`` rebinds and we don't call it —
    this also forbids a direct attribute rebind."""
    tree = ast.parse(API_SERVICE.read_text(encoding="utf-8"))
    for fn in ("_ensure_session_restore_point", "_snapshot_toe", "save_project"):
        hits = _assigns_project_attr(_find_func(tree, fn))
        assert not hits, f"{fn} assigns td.project.* (rebind) at lines {hits}"
