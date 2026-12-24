"""The live client does not send a script that closes the project to a component that would
close it over unsaved work without a word (ticket 195: component older than 1.26.0).

HERMETIC: the recorded-answers harness stands for TouchDesigner.
"""
from __future__ import annotations

import json

import pytest

import live_answers_harness as harness
from test_live_script_over_unsaved_work import FORMS, PLAIN

live = harness.load_client()
OLDER = {"data": {"mcpApiVersion": "1.25.0"}}
CURRENT = {"data": {"mcpApiVersion": "1.26.0", "looksBeforeClosing": True}}
RAN = {"data": {"result": None, "stdout": "", "stderr": ""}}


def ask(script, *replies, **more):
    """The answer's text, and the scripts that were sent."""
    outcome = harness.run_case(live, {
        "id": "x", "tool": "execute_python_script", "arguments": {"script": script, **more},
        "replies": list(replies)})
    sent = [json.loads(e["body"])["script"] for e in outcome["events"] if e.get("body")]
    return "\n".join(block.get("text", "") for block in outcome["content"]), sent


CLOSING = {**FORMS, **PLAIN}


@pytest.mark.parametrize("script", CLOSING.values(), ids=CLOSING)
def test_an_older_component_does_not_get_it(script):
    said, sent = ask(script, OLDER)
    assert sent == [] and "NOT sent" in said and "unsaved_work_is_lost=true" in said


@pytest.mark.parametrize("script", CLOSING.values(), ids=CLOSING)
def test_a_current_component_gets_it_and_decides(script):
    assert ask(script, CURRENT, RAN)[1] == [script]


def test_with_the_statement_nobody_is_asked():
    assert ask("project.quit()", RAN, unsaved_work_is_lost=True)[1] == ["project.quit()"]


@pytest.mark.parametrize("value", ["yes", 1, "true"])
def test_only_true_is_the_statement(value):
    """A current component takes nothing else, and an older one would close."""
    assert ask("project.quit()", OLDER, unsaved_work_is_lost=value)[1] == []


@pytest.mark.parametrize("reply", [
    {"raise": "ReadTimeout"}, {"raise": "ConnectError", "message": "refused"},
    {"status": 503, "text": "starting"}, {"json": []}, {"json": {"success": True, "data": None}},
])
def test_it_is_not_sent_when_nobody_could_be_asked(reply):
    said, sent = ask("project.quit()", reply)
    assert sent == [] and "NOT sent" in said


@pytest.mark.parametrize("script", [
    "result = 1", "import json\njson.load(open('a'))", "print(project.name)",
    "op('/project1/player').load()", "# project.quit()", "x = 'project.quit()'",
    "project.save('C:/a.toe')", "project.quit(",
])
def test_no_other_script_costs_a_question(script):
    assert ask(script, RAN)[1] == [script]
