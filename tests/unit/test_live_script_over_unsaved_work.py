"""A script that closes or replaces the project with unsaved work (ticket 195, MCP API 1.26.0).

The first call does not run: the answer names the last unsaved changes and how many there
were since the last save. The same call with ``unsaved_work_is_lost`` runs; the statement
counts for that call only. With nothing unsaved a quit goes through at once. The plain
``project.quit()`` can open a dialog, so it is answered with the form that asks nothing.

HERMETIC: ``fake_td_network`` stands for TouchDesigner.
"""
from __future__ import annotations

import ast
import os
import sys

import pytest
from fake_td_network import network
from live_fakes import MODULES_DIR, load_webserver_module

api = load_webserver_module(os.path.join(MODULES_DIR, "mcp", "services", "api_service.py"),
                            "td_webserver_api_service_unsaved_work")
unsaved_work = sys.modules["utils.unsaved_work"]

QUIT = "project.quit(force=True)"
LOAD = "project.load('C:/show/other.toe')"


class Project:
    """td.project: what is unsaved, and what was asked of it."""

    def __init__(self, folder):
        self.folder, self.name = str(folder), "show.4.toe"
        self.modified = []
        self.done = []

    def quit(self, force=False, crash=False):  # noqa: A003
        self.done.append(("quit", force, crash))

    def load(self, path=None):
        self.done.append(("load", path))

    def save(self, path):
        with open(path, "wb") as f:
            f.write(b"saved")
        self.name = os.path.basename(path)
        self.modified = []
        self.done.append(("save", path))
        return True


class Undo:
    """td.ui.undo: a block that changed the network leaves a step."""

    globalState, state = True, False

    def __init__(self, td):
        self.undoStack, self._td = [], td    # noqa: N815 - TouchDesigner's name

    def _now(self):
        return [(o.path, getattr(o, "nodeX", 0)) for o in self._td.root.findChildren()]

    def startBlock(self, name, enable=True):  # noqa: N802
        self._open = name, self._now()

    def endBlock(self):  # noqa: N802
        name, before = self._open
        if self._now() != before:
            self.undoStack.insert(0, name)


@pytest.fixture
def td(monkeypatch, tmp_path):
    monkeypatch.setenv("TD_RESTORE_DIR", str(tmp_path / "restore_points"))
    fake = network()
    (tmp_path / "show.4.toe").write_bytes(b"as saved")
    fake.project = Project(tmp_path)
    fake.ui.undo = Undo(fake)
    monkeypatch.setattr(api, "td", fake)
    monkeypatch.setitem(sys.modules, "td", fake)
    return fake


@pytest.fixture
def service(td, monkeypatch):
    made = api.TouchDesignerApiService()
    monkeypatch.setattr(made, "_ensure_restore_point_tracked", lambda: None)
    monkeypatch.setattr(api, "_shader_states", lambda changed, dats: {})
    monkeypatch.setattr(api, "_look_before_save", lambda seconds: api._Look([], [], ""))
    return made


@pytest.fixture
def unsaved(td, service):
    """The project with three edits since the save, one of them a script."""
    td.project.modified = ["/project1"]
    service.create_node("/project1", "noiseTOP", "noise1")
    service.exec_python_script("import math\n# a note\nop('/project1/noise1').nodeX = 5")
    service.delete_node("/project1/noise1")
    td.project.done.clear()
    return service


def refusal(answer):
    assert answer["success"] is False
    return answer["error"]


# =============================================================================
# With unsaved work: the first call does not run
# =============================================================================

FORMS = {
    "quit": QUIT,
    "quit, first argument": "project.quit(True)",
    "a crash": "project.quit(crash=True)",
    "load": LOAD,
    "load without a path": "project.load()",
    "td.project": "td.project.quit(force=True)",
    "a name": "p = project\np.quit(force=True)",
    "a name for a name": "p = td.project\nq = p\nq.load('C:/show/other.toe')",
    "an import": "from td import project as p\np.quit(force=True)",
    "a name for the method": "leave = project.quit\nleave(force=True)",
    "in a function": "def leave():\n    project.quit(force=True)\nleave()",
    "after a condition": "if op('/project1'):\n    project.quit(force=True)",
    "a computed force": "yes = True\nproject.quit(force=yes)",
}


@pytest.mark.parametrize("script", FORMS.values(), ids=FORMS)
def test_with_unsaved_work_nothing_of_the_script_runs(td, unsaved, script):
    said = refusal(unsaved.exec_python_script("op('/project1').ran = 1\n" + script))
    assert td.project.done == [] and not hasattr(td.op("/project1"), "ran")
    assert said.startswith("The script was not run: ")
    assert "unsaved_work_is_lost" in said and 'save_td_project(mode="increment")' in said


def test_the_answer_names_the_last_changes_and_their_number(td, unsaved):
    said = refusal(unsaved.exec_python_script(QUIT))
    assert "3 edits" in said and "since" in said
    at = [said.index(words) for words in (
        "delete_td_node /project1/noise1", "op('/project1/noise1').nodeX = 5",
        "create_td_node /project1/noise1")]
    assert at == sorted(at)                                   # the newest one first
    assert "by hand" in said


def test_a_script_that_is_held_back_is_no_edit_and_leaves_no_step(td, unsaved):
    before = unsaved._mutation_seq
    first, again = (refusal(unsaved.exec_python_script(QUIT)) for _ in range(2))
    assert unsaved._mutation_seq == before and "3 edits" in first and "3 edits" in again


def test_more_edits_than_are_listed_are_counted(td, service):
    td.project.modified = ["/project1"]
    for n in range(20):
        service.create_node("/project1", "noiseTOP", f"noise{n + 1}")
    said = refusal(service.exec_python_script(QUIT))
    assert "20 edits" in said and "noise20" in said and "noise1 " not in said
    assert len(said) < 2000


def test_a_save_starts_the_list_afresh(td, unsaved, tmp_path):
    (tmp_path / "show.4.toe").write_bytes(b"saved again, by whoever")
    unsaved.create_node("/project1", "noiseTOP", "noise9")
    said = refusal(unsaved.exec_python_script(QUIT))
    assert "1 edit " in said and "noise9" in said and "noise1" not in said


def test_changes_made_by_hand_alone_are_said_so(td, service):
    td.project.modified = ["/project1"]
    said = refusal(service.exec_python_script(QUIT))
    assert "0 edits" not in said and "None of it was made with these tools" in said


def test_the_undo_menu_adds_what_was_done_by_hand(td, unsaved):
    td.ui.undo.undoStack = ["Move Node", "TD Builder: create_td_node /project1/noise1",
                            "Change\nParameter"] + [f"Step {n}" for n in range(30)]
    said = refusal(unsaved.exec_python_script(QUIT))
    assert '"Move Node", "Change Parameter"' in said and "TD Builder: " not in said
    assert "Step 20" not in said


def test_a_stack_that_cannot_be_read_says_nothing(td, unsaved):
    class Broken:
        @property
        def undoStack(self):  # noqa: N802
            raise RuntimeError("no")
    td.ui.undo = Broken()
    assert "Undo" not in refusal(unsaved.exec_python_script(QUIT))


def test_when_touchdesigner_does_not_say_the_call_is_held_back_too(td, service):
    del td.project.modified
    said = refusal(service.exec_python_script(QUIT))
    assert "does not say whether" in said and td.project.done == []


# =============================================================================
# The statement
# =============================================================================

@pytest.mark.parametrize("script", FORMS.values(), ids=FORMS)
def test_with_the_statement_it_runs(td, unsaved, script):
    answer = unsaved.exec_python_script(script, unsaved_work_is_lost=True)
    assert answer["success"] is True, answer
    assert len(td.project.done) == 1


def test_the_statement_counts_for_one_call(td, unsaved):
    unsaved.exec_python_script(QUIT, unsaved_work_is_lost=True)
    td.project.done.clear()
    assert refusal(unsaved.exec_python_script(QUIT)) and td.project.done == []


@pytest.mark.parametrize("value", [None, False, 0, "", "false", "no", 1, "yes", [True], {}])
def test_only_true_is_the_statement(td, unsaved, value):
    assert refusal(unsaved.exec_python_script(QUIT, unsaved_work_is_lost=value))
    assert td.project.done == []


# =============================================================================
# Nothing unsaved: at once
# =============================================================================

@pytest.mark.parametrize("script", FORMS.values(), ids=FORMS)
def test_with_nothing_unsaved_it_runs_at_once(td, service, script):
    answer = service.exec_python_script(script)
    assert answer["success"] is True, answer
    assert len(td.project.done) == 1


def test_a_script_that_only_read_does_not_hold_a_quit_back(td, service):
    service.exec_python_script("result = op('/project1').path")
    assert service.exec_python_script(QUIT)["success"] is True


def test_an_edit_that_left_a_step_counts_more_than_touchdesigners_list(td, service):
    """``project.modified`` is not in TouchDesigner's help."""
    service.create_node("/project1", "noiseTOP", "noise1")
    assert td.project.modified == []
    assert "noise1" in refusal(service.exec_python_script(QUIT))


@pytest.mark.parametrize("undo_off", [False, True])
def test_a_script_that_left_no_step_is_listed_as_such(td, service, monkeypatch, undo_off):
    if undo_off:
        monkeypatch.setenv("TD_BUILDER_LIVE_UNDO", "0")
    td.project.modified = ["/project1"]
    service.exec_python_script("op('/project1').path")
    said = refusal(service.exec_python_script(QUIT))
    assert ("left nothing in the Undo menu" in said) is not undo_off


# =============================================================================
# At the moment of the call: a script that changes something first, or saves first
# =============================================================================

def test_a_change_by_the_script_itself_stops_it_at_the_call(td, service):
    script = ("project.modified.append('/project1')\nop('/project1').ran = 1\n"
              + QUIT + "\nop('/project1').after = 1")
    said = refusal(service.exec_python_script(script))
    assert "stopped at project.quit" in said and "What it did before that is done" in said
    assert td.project.done == []
    assert td.op("/project1").ran == 1 and not hasattr(td.op("/project1"), "after")


def test_a_script_that_saves_and_then_quits_goes_through(td, unsaved, tmp_path):
    new = str(tmp_path / "show.5.toe").replace("\\", "/")
    answer = unsaved.exec_python_script(f"project.save('{new}')\n{QUIT}")
    assert answer["success"] is True, answer
    assert [step[0] for step in td.project.done] == ["save", "quit"]


def test_a_project_nobody_could_see_in_the_text_is_seen_at_the_call(td, unsaved):
    said = refusal(unsaved.exec_python_script("for p in [project]:\n    p.quit(force=True)"))
    assert "stopped at project.quit" in said and td.project.done == []


# =============================================================================
# The plain quit() can open a dialog
# =============================================================================

PLAIN = {
    "no argument": "project.quit()",
    "force off": "project.quit(force=False)",
    "force 0": "project.quit(0)",
    "a name": "p = project\np.quit()",
    "seen at the call only": "for p in [project]:\n    p.quit()",
    "a computed force": "no = False\nproject.quit(force=no)",
}


@pytest.mark.parametrize("statement", [False, True])
@pytest.mark.parametrize("script", PLAIN.values(), ids=PLAIN)
def test_the_plain_quit_never_runs(td, service, script, statement):
    said = refusal(service.exec_python_script(script, unsaved_work_is_lost=statement))
    assert "project.quit(force=True)" in said and "dialog" in said
    assert td.project.done == []


# =============================================================================
# What is none of this runs as before
# =============================================================================

OTHERS = {
    "json.load": "import io, json\nresult = json.load(io.StringIO('[1]'))",
    "a method of the script's own": "class C:\n    def quit(self):\n        return 1\nresult = C().quit()",
    "a text": "op('/project1').note = 'project.quit(force=True)'",
    "a name of the script's own": "def quit():\n    return 1\nresult = quit()",
    "an assignment to .load": "class C: pass\nc = C()\nc.load = 3\nresult = c.load",
}


@pytest.mark.parametrize("script", OTHERS.values(), ids=OTHERS)
def test_what_only_looks_like_it_runs(td, unsaved, script):
    answer = unsaved.exec_python_script(script)
    assert answer["success"] is True, answer
    assert td.project.done == []


def test_an_error_reads_as_it_did(td, service):
    said = refusal(service.exec_python_script("x = 1\nx.load"))
    assert "'int' object has no attribute 'load'" in said and "line 2" in said
    assert "unsaved_work" not in said


# =============================================================================
# time.sleep under another name
# =============================================================================

@pytest.mark.parametrize("script", [
    "import time\ntime.sleep(5)",
    "import time as t\nt.sleep(5)",
    "from time import sleep\nsleep(5)",
    "from time import sleep as x\nx(5)",
    "def f():\n    import time as t\n    t.sleep(5)\nf()",
    "import os, time as t\nt.sleep(5)",
])
def test_sleep_is_refused_under_every_name_an_import_gives_it(service, script):
    assert "time.sleep" in refusal(service.exec_python_script(script))


@pytest.mark.parametrize("script", [
    "import time as t\nresult = t.time()",
    "class T:\n    def sleep(self, n):\n        return n\nt = T()\nresult = t.sleep(5)",
    "from time import time as x\nresult = x()",
])
def test_what_does_not_sleep_runs(service, script):
    assert service.exec_python_script(script)["success"] is True


# =============================================================================
# The rule by itself
# =============================================================================

def test_most_scripts_cost_one_look_and_are_not_changed():
    tree = ast.parse("a = op('/x')\na.par.tx = 1\n")
    before = ast.dump(tree)
    assert unsaved_work.closings(tree) == []
    unsaved_work.follow(tree)
    assert ast.dump(tree) == before
