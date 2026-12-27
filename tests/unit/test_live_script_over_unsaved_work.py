"""A script that closes or replaces the project with unsaved work (ticket 195, MCP API 1.26.0).

The first call does not run: the answer names the last unsaved changes and how many there
were since the last save. The same quit with ``unsaved_work_is_lost`` runs; the statement
counts for that call only. With nothing unsaved a quit goes through at once. The plain
``project.quit()`` can open a dialog, so it is run as the form that asks nothing.

A load has no such form: over unsaved work TouchDesigner asks in a window (read on
2025.33550). So the statement does not cover it (ticket 326).

What is unsaved is a comparison with the project right after the last save: TouchDesigner's
own list, ``project.modified``, has names in it although nobody changed anything.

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
        # Read on 2025.33550: a project nobody touched has names in it, and a save leaves
        # them there. An operator that is made adds its own.
        self.modified = ["/", "/local", "/project1"]
        self.done = []

    def quit(self, force=False, crash=False):  # noqa: A003
        self.done.append(("quit", force, crash))

    def load(self, path=None):
        self.done.append(("load", path))

    def save(self, path):
        """False when no file was saved, as TouchDesigner's help says; the project stays
        where it was."""
        if not os.path.isdir(os.path.dirname(path)):
            return False
        with open(path, "wb") as f:
            f.write(b"saved")
        self.folder, self.name = os.path.split(path)
        self.done.append(("save", path))
        return True


class Undo:
    """td.ui.undo: an open block stands on top under its name, whatever it did so far; closed,
    it stays only when it changed the network (measured on 2025.33070)."""

    globalState, state = True, False

    def __init__(self, td):
        self.undoStack, self._td = [], td    # noqa: N815 - TouchDesigner's name

    def _now(self):
        return [(o.path, getattr(o, "nodeX", 0)) for o in self._td.root.findChildren()]

    def startBlock(self, name, enable=True):  # noqa: N802
        self._before = self._now()
        self.undoStack.insert(0, name)

    def endBlock(self):  # noqa: N802
        if self._now() == self._before:
            del self.undoStack[0]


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
    monkeypatch.setattr(api.temp_viewers, "remove_all", lambda: None)
    return made


@pytest.fixture
def saved(td, service):
    """The project right after ``save_td_project(mode="increment")``."""
    answer = service.save_project(mode="increment")
    assert answer["success"] is True, answer
    td.project.done.clear()
    return service


@pytest.fixture
def unsaved(td, service):
    """The project with three edits since the save, one of them a script."""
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
LOADS = {name: script for name, script in FORMS.items() if "load" in script}
QUITS = {name: script for name, script in FORMS.items() if name not in LOADS}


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


def test_changes_made_by_hand_alone_are_named(td, saved):
    td.project.modified.append("/project1/noise7")
    td.ui.undo.undoStack.insert(0, "Create Node")
    said = refusal(saved.exec_python_script(QUIT))
    assert "No edit went through these tools" in said and "has unsaved work" in said
    assert "/project1/noise7" in said and '"Create Node"' in said and "/local" not in said


def test_a_change_by_hand_in_a_component_that_is_listed_already_is_seen(td, saved):
    """It adds no name to the list, but a step to the Undo menu."""
    td.ui.undo.undoStack[:0] = ["Change Parameter"]
    said = refusal(saved.exec_python_script(QUIT))
    assert "has unsaved work" in said and '"Change Parameter"' in said
    assert "older than the save" not in said


def test_something_undone_since_the_save_is_unsaved_work(td, service):
    td.ui.undo.undoStack = ["Move Node", "Create Node"]
    assert service.save_project(mode="increment")["success"] is True
    td.ui.undo.undoStack = ["Create Node"]
    assert "has unsaved work" in refusal(service.exec_python_script(QUIT))


def test_the_undo_menu_adds_what_was_done_by_hand(td, unsaved):
    td.ui.undo.undoStack = ["Move Node", "TD Builder: create_td_node /project1/noise1",
                            "Change\nParameter"] + [f"Step {n}" for n in range(30)]
    said = refusal(unsaved.exec_python_script(QUIT))
    assert '"Move Node", "Change Parameter"' in said and "TD Builder: " not in said
    assert "Step 20" not in said


def test_long_names_are_cut(td, saved, tmp_path):
    """Five long names gave an answer of 45,519 characters, over the limit of 24 KB."""
    long = "/project1/" + "a_component_with_a_name/" * 400
    td.project.modified += [f"{long}op{n}" for n in range(9)]
    td.ui.undo.undoStack[:0] = [f"{'Change Parameter ' * 500}{n}" for n in range(9)]
    for n in range(8):
        saved._count_edit(f"create_td_node {long}n{n}", True)
    said = refusal(saved.exec_python_script(QUIT))
    assert len(said) < 3000
    assert "op3" in said and "n7" in said and "and 4 more" in said     # the end tells them apart


def test_in_a_project_without_a_file_the_way_on_is_one_that_works(td, service, tmp_path):
    (tmp_path / "show.4.toe").unlink()
    td.project.name = "NewProject.1.toe"
    service.create_node("/project1", "noiseTOP", "noise1")
    assert service.save_project(mode="increment")["success"] is False
    said = refusal(service.exec_python_script(QUIT))
    assert 'save_td_project(mode="increment")' not in said and "project.save(" in said
    new = str(tmp_path / "show.toe").replace("\\", "/")
    assert service.exec_python_script(f"project.save('{new}')")["success"] is True
    assert service.exec_python_script(QUIT)["success"] is True


def test_a_stack_that_cannot_be_read_says_nothing(td, unsaved):
    class Broken:
        @property
        def undoStack(self):  # noqa: N802
            raise RuntimeError("no")
    td.ui.undo = Broken()
    assert "Undo menu also" not in refusal(unsaved.exec_python_script(QUIT))


def _undo_off(td):
    td.ui.undo.globalState = False


def _nothing(td):
    pass


@pytest.mark.parametrize("change, service_is", [
    (_nothing, "service"),                                    # opened, never saved here
    (lambda td: delattr(td.project, "modified"), "saved"),
    (_undo_off, "saved"),
    (lambda td: open(os.path.join(td.project.folder, td.project.name), "wb").close(), "saved"),
], ids=["never saved here", "no list", "the Undo menu is off", "saved by somebody else"])
def test_what_is_not_known_is_held_back_and_said(td, request, change, service_is):
    asked = request.getfixturevalue(service_is)
    change(td)
    said = refusal(asked.exec_python_script(QUIT))
    assert "can have unsaved work" in said and "is not known here" in said
    assert td.project.done == []


@pytest.mark.parametrize("modified, sure", [(False, True), ([], True), (True, False)])
def test_an_older_touchdesigner_says_yes_or_no(td, service, modified, sure):
    td.project.modified = modified
    assert service.exec_python_script(QUIT)["success"] is sure


# =============================================================================
# The statement
# =============================================================================

@pytest.mark.parametrize("script", QUITS.values(), ids=QUITS)
def test_with_the_statement_a_quit_runs(td, unsaved, script):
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


AT_THE_CALL = "for p in [project]:\n    p.load('C:/show/other.toe')"


@pytest.mark.parametrize("stated", [None, True], ids=["without the statement", "with it"])
@pytest.mark.parametrize("script", [*LOADS.values(), AT_THE_CALL], ids=[*LOADS, "seen at the call"])
def test_a_load_over_unsaved_work_waits_for_a_save(td, unsaved, script, stated):
    said = refusal(unsaved.exec_python_script(script, unsaved_work_is_lost=stated))
    assert td.project.done == [] and "delete_td_node /project1/noise1" in said
    assert "unsaved_work_is_lost does not cover project.load" in said and "a window of its own" in said
    # The way out, followed:
    assert 'call save_td_project(mode="increment")' in said
    assert unsaved.save_project(mode="increment")["success"] is True
    td.project.done.clear()
    answer = unsaved.exec_python_script(script, unsaved_work_is_lost=stated)
    assert answer["success"] is True and [step[0] for step in td.project.done] == ["load"]
    assert answer["data"]["loading"] is True        # it comes after the answer


LOADS_NOW = "TouchDesigner loads the project after this answer"


def test_a_script_that_fails_after_its_load_says_that_it_loads(td, saved):
    said = refusal(saved.exec_python_script(LOAD + "\n1 / 0"))
    assert [step[0] for step in td.project.done] == ["load"]
    assert said.startswith("Script execution failed: division by zero")
    assert LOADS_NOW in said and "get_td_info" in said


def test_a_script_that_fails_before_its_load_does_not_say_so(td, saved):
    said = refusal(saved.exec_python_script("1 / 0\n" + LOAD))
    assert td.project.done == [] and LOADS_NOW not in said


def test_a_load_that_raises_is_no_load(td, saved, monkeypatch):
    def load(*_a, **_k):
        raise OSError("no such file")
    monkeypatch.setattr(td.project, "load", load)
    said = refusal(saved.exec_python_script(LOAD))
    assert "no such file" in said and LOADS_NOW not in said


@pytest.mark.parametrize("script, line", [
    ("op('/project1').nodeX = 5\n" + LOAD, 1),
    ("project.save('{new}')\nop('/project1').nodeX = 5\n" + LOAD, 2),
    ("project.save('C:/nowhere/x.9.toe')\n" + LOAD, None),
    ("if op('/nowhere'):\n    project.quit()\n" + LOAD, None),
], ids=["a change of the script", "one after its save", "a save that failed", "beside a quit"])
def test_no_statement_takes_a_load_past_the_script_s_own_work(td, unsaved, tmp_path, script, line):
    new = str(tmp_path / "show.9.toe").replace("\\", "/")
    said = refusal(unsaved.exec_python_script(script.replace("{new}", new), unsaved_work_is_lost=True))
    assert "project.load(...)" in said and "does not cover project.load" in said
    assert (f"At line {line} the script itself" in said) is (line is not None)
    assert "load" not in [step[0] for step in td.project.done]


@pytest.mark.parametrize("change", [_undo_off, lambda td: delattr(td.project, "modified")],
                         ids=["the Undo menu is off", "no list"])
def test_where_a_save_does_not_show_it_saves_and_loads_in_one_script(td, saved, tmp_path, change):
    """Else a load would be held back for good: it stays unknown whether anything is unsaved."""
    change(td)
    saved.save_project(mode="increment")
    td.project.done.clear()
    said = refusal(saved.exec_python_script(LOAD, unsaved_work_is_lost=True))
    assert "save_td_project" not in said and "in one script" in said and "project.save(" in said
    new = str(tmp_path / "show.9.toe").replace("\\", "/")
    assert saved.exec_python_script(f"project.save('{new}')\n{LOAD}")["success"] is True
    assert [step[0] for step in td.project.done] == ["save", "load"]


# =============================================================================
# Nothing unsaved: at once
# =============================================================================

@pytest.mark.parametrize("script", FORMS.values(), ids=FORMS)
def test_with_nothing_unsaved_it_runs_at_once(td, saved, script):
    answer = saved.exec_python_script(script)
    assert answer["success"] is True, answer
    assert len(td.project.done) == 1


def test_a_script_that_left_no_step_holds_it_back_and_says_so(td, saved):
    """It changed something that TouchDesigner cannot undo, or nobody can tell."""
    assert saved.exec_python_script("op('/project1').storage['speed'] = 5")["success"] is True
    said = refusal(saved.exec_python_script(QUIT))
    assert "can have unsaved work" in said and "left nothing in the Undo menu" in said


READS = {
    "a value": "result = op('/project1').path",
    "a parameter": "print(op('/project1').par.Speed.eval())",
    "nothing": "",
    "a report": ("out = []\nfor o in op('/project1').findChildren(maxDepth=2):\n"
                 "    out.append((o.path, o.errors(), len(o.inputConnectors)))\nresult = out"),
    "a table of its own": ("d = {}\nfor o in op('/project1').children:\n    d[o.name] = o.nodeX\n"
                           "sorted(d.items(), key=lambda kv: kv[1])"),
    "counting": "n = 0\nfor o in root.children:\n    n += 1\nf'{n} operators'",
    "a function of its own": "def f(o):\n    return str(o.nodeX)\nf(op('/project1'))",
}


@pytest.mark.parametrize("script", READS.values(), ids=READS)
def test_a_script_that_only_reads_is_no_unsaved_work(td, saved, script):
    for _ in range(2):
        answer = saved.exec_python_script(script)
        assert answer["success"] is True, answer
    assert saved.exec_python_script(QUIT)["success"] is True


def test_a_script_that_only_reads_and_fails_is_no_unsaved_work(td, saved):
    refusal(saved.exec_python_script("result = op('/project1').pathh"))
    assert saved.exec_python_script(QUIT)["success"] is True


@pytest.mark.parametrize("change", ["op('/project1').nodeX = 5", "op('/project1').storage['a'] = 1"])
def test_a_script_that_changes_something_and_fails_is(td, saved, change):
    refusal(saved.exec_python_script(change + "\n1 / 0"))
    said = refusal(saved.exec_python_script(QUIT))
    assert "ended with an error" in said


@pytest.mark.parametrize("script", READS.values(), ids=READS)
def test_a_script_may_read_and_then_close(td, saved, script):
    answer = saved.exec_python_script(f"{script}\n{QUIT}")
    assert answer["success"] is True, answer
    assert len(td.project.done) == 1


# Each of them changes something, or could: none of it can be seen in the Undo menu or in
# TouchDesigner's list while the script runs.
CHANGES = {
    "a position": "op('/project1/n1').nodeX = 77",
    "a parameter": "op('/project1/n1').par.amp = 0.7",
    "a parameter by name": "op('/project1/n1').par['amp'] = 0.7",
    "a parameter, setattr": "setattr(op('/project1/n1').par, 'amp', 0.7)",
    "added to": "op('/project1/n1').nodeX += 5",
    "a storage": "op('/project1').storage['a'] = 1",
    "a storage, by a name": "s = op('/project1').storage\ns['a'] = 1",
    "a storage, by a method": "s = op('/project1').storage\ns.update(a=1)",
    "a new operator": "op('/project1').create('noiseTOP', 'n2')",
    "deleted": "op('/project1/n1').destroy()",
    "deleted from a storage": "op('/project1').storage['a'] = 1\ndel op('/project1').storage['a']",
    "in a loop": "for o in op('/project1').children:\n    o.nodeX = 1",
    "a loop over it": "for op('/project1/n1').nodeX in range(3):\n    pass",
    "after a condition": "if op('/project1/n1'):\n    op('/project1/n1').nodeX = 5",
    "a function of its own": "def f():\n    op('/project1/n1').nodeX = 5\nf()",
    "a lambda": "f = lambda: op('/project1/n1').destroy()\nf()",
    "a method under another name": "d = op('/project1/n1').destroy\nd()",
    "a built-in name given away": "print = op('/project1/n1').destroy\nprint()",
    "a method nobody knows": "op('/project1/n1').cook(force=True)",
    "a text that is run": "exec(\"op('/project1/n1').nodeX = 5\")",
    "in a list": "[o.destroy() for o in list(op('/project1').children)]",
    "caught": "try:\n    op('/project1/n1').nodeX = 5\n    1 / 0\nexcept ZeroDivisionError:\n    pass",
}


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
def test_a_script_that_changes_something_and_closes_is_not_run(td, saved, change):
    """Its own Undo step is still open, so neither the menu nor the list shows it."""
    n1 = td.op("/project1").create("noiseTOP", "n1")
    said = refusal(saved.exec_python_script(f"{change}\n{QUIT}"))
    assert said.startswith("The script was not run: ") and "the script itself" in said
    assert td.project.done == [] and n1.valid and n1.nodeX == 0
    answer = saved.exec_python_script(f"{change}\n{QUIT}", unsaved_work_is_lost=True)
    assert answer["success"] is True, answer
    assert len(td.project.done) == 1


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
def test_a_change_after_the_script_s_own_save_stops_it_at_the_call(td, saved, tmp_path, change):
    td.op("/project1").create("noiseTOP", "n1")
    new = str(tmp_path / "show.8.toe").replace("\\", "/")
    said = refusal(saved.exec_python_script(f"project.save('{new}')\n{change}\n{QUIT}"))
    assert "stopped at project.quit" in said and "What it did before that is done" in said
    assert [step[0] for step in td.project.done] == ["save"]


LONG = "\n" * 1000


@pytest.mark.parametrize("before, runs", [("", True), (LONG, False)], ids=["short", "long"])
def test_a_script_too_long_to_be_read_counts_as_a_change(td, saved, tmp_path, before, runs):
    """Reading a script's text takes TouchDesigner's main thread, 5 s for 20,000 lines."""
    new = str(tmp_path / "show.8.toe").replace("\\", "/")
    for script in (f"{before}result = 1\n{QUIT}", f"{before}project.save('{new}')\n{QUIT}",
                   f"{before}from __future__ import annotations\nproject.save('{new}2')\n{QUIT}"):
        assert saved.exec_python_script(script)["success"] is runs, script[-80:]
        td.project.done.clear()


def test_a_long_script_that_closes_nothing_runs_as_before(td, saved):
    script = '"""What it does."""\nfrom __future__ import annotations\n' + LONG + "result = 7"
    assert saved.exec_python_script(script)["data"]["result"] == 7


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
def test_a_change_the_script_saves_before_it_closes_goes_through(td, saved, tmp_path, change):
    td.op("/project1").create("noiseTOP", "n1")
    new = str(tmp_path / "show.8.toe").replace("\\", "/")
    answer = saved.exec_python_script(f"{change}\nproject.save('{new}')\n{QUIT}")
    assert answer["success"] is True, answer
    assert [step[0] for step in td.project.done] == ["save", "quit"]


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
def test_a_script_that_saves_its_change_at_its_end_leaves_nothing_unsaved(
        td, saved, tmp_path, change):
    td.op("/project1").create("noiseTOP", "n1")
    new = str(tmp_path / "show.8.toe").replace("\\", "/")
    assert saved.exec_python_script(f"{change}\nproject.save('{new}')")["success"] is True
    assert saved.exec_python_script(QUIT)["success"] is True


@pytest.mark.parametrize("script", [
    "def save(n):\n    project.save('{0}/show.' + str(n) + '.toe')\n"
    "[save(8), op('/project1').create('noiseTOP')]\n" + QUIT,
    "[project.save('{0}/show.8.toe'), op('/project1').create('noiseTOP')]\n" + QUIT,
], ids=["in a function", "in one line"])
def test_a_change_in_the_line_of_the_save_counts_as_after_it(td, saved, tmp_path, script):
    script = script.replace("{0}", str(tmp_path).replace("\\", "/"))
    assert "stopped at project.quit" in refusal(saved.exec_python_script(script))


# =============================================================================
# A save that did not save
# =============================================================================

FAILED = "ok = project.save('C:/nowhere-at-all/x.9.toe')"


def test_a_failed_save_leaves_the_work_unsaved(td, unsaved):
    answer = unsaved.exec_python_script(FAILED)
    assert answer["success"] is True, answer
    said = refusal(unsaved.exec_python_script(QUIT))
    assert "4 edits" in said and "has unsaved work" in said and td.project.done == []


def test_a_failed_save_and_the_quit_in_one_script(td, unsaved):
    said = refusal(unsaved.exec_python_script(f"{FAILED}\n{QUIT}"))
    assert "3 edits" in said and "stopped at project.quit" in said and td.project.done == []


def test_a_save_that_failed_after_one_that_worked(td, unsaved, tmp_path):
    new = str(tmp_path / "show.8.toe").replace("\\", "/")
    script = f"project.save('{new}')\nop('/project1').nodeX = 3\n{FAILED}"
    assert unsaved.exec_python_script(script)["success"] is True
    assert refusal(unsaved.exec_python_script(QUIT))


@pytest.mark.parametrize("save", [
    lambda project, path: False,
    lambda project, path: None,
    lambda project, path: True,                                    # it says so, and no file is there
    lambda project, path: Project.save(project, path) and False,   # a file, and it says no
], ids=["False", "None", "True without a file", "False with a file"])
def test_a_save_counts_when_it_says_so_and_the_file_is_new(td, unsaved, tmp_path, save):
    td.project.save = lambda path: save(td.project, path)
    new = str(tmp_path / "show.8.toe").replace("\\", "/")
    for script in (f"project.save('{new}')\n{QUIT}", QUIT):
        assert refusal(unsaved.exec_python_script(script))
    assert not [step for step in td.project.done if step[0] == "quit"]


def test_a_numbered_save_that_says_no_is_not_remembered(td, unsaved):
    td.project.save = lambda path: Project.save(td.project, path) and False
    unsaved.save_project(mode="increment")
    assert refusal(unsaved.exec_python_script(QUIT))


@pytest.mark.parametrize("end, at_once", [
    ("", True), ("\nresult = project.name", True), ("\nprint(str(project.name))", True),
    ("\nop('/project1').nodeX = 9", False), ("\nresult = op('/project1').destroy()", False),
])
def test_a_script_that_ends_with_a_save_leaves_nothing_unsaved(td, unsaved, tmp_path, end, at_once):
    new = str(tmp_path / "show.9.toe").replace("\\", "/")
    assert unsaved.exec_python_script(f"project.save('{new}'){end}")["success"] is True
    assert unsaved.exec_python_script(QUIT)["success"] is at_once


@pytest.mark.parametrize("undo_off", [False, True])
def test_a_script_that_left_no_step_is_listed_as_such(td, service, monkeypatch, undo_off):
    if undo_off:
        monkeypatch.setenv("TD_BUILDER_LIVE_UNDO", "0")
    service.exec_python_script("op('/project1').storage['a'] = 1")
    said = refusal(service.exec_python_script(QUIT))
    assert ("left nothing in the Undo menu" in said) is not undo_off


# =============================================================================
# At the moment of the call: a script that changes something first, or saves first
# =============================================================================

def test_a_script_stopped_at_the_call_has_done_what_stands_before_it(td, saved):
    script = ("op('/project1').ran = 1\nfor p in [project]:\n    " + QUIT.replace("project", "p")
              + "\nop('/project1').after = 1")
    said = refusal(saved.exec_python_script(script))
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
# A plain quit() can open a dialog: it is run as quit(force=True)
# =============================================================================

PLAIN = {
    "no argument": "project.quit()",
    "force off": "project.quit(force=False)",
    "force 0": "project.quit(0)",
    "a name": "p = project\np.quit()",
    "seen at the call only": "for p in [project]:\n    p.quit()",
    "a computed force": "no = False\nproject.quit(force=no)",
}


@pytest.mark.parametrize("script", PLAIN.values(), ids=PLAIN)
def test_a_plain_quit_is_held_back_like_the_others(td, unsaved, script):
    assert "unsaved_work_is_lost" in refusal(unsaved.exec_python_script(script))
    assert td.project.done == []


@pytest.mark.parametrize("script", PLAIN.values(), ids=PLAIN)
def test_a_plain_quit_opens_no_dialog(td, saved, script):
    assert saved.exec_python_script(script)["success"] is True
    assert td.project.done == [("quit", True, False)]


def test_a_plain_quit_with_the_statement_opens_no_dialog(td, unsaved):
    assert unsaved.exec_python_script("project.quit()", unsaved_work_is_lost=True)["success"]
    assert td.project.done == [("quit", True, False)]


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
    unsaved_work.follow(tree, api._is_project_save)
    assert ast.dump(tree) == before
