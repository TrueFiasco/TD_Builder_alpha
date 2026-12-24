"""Every live tool's answer, compared with a recorded one (ticket 60).

``tests/fixtures/live_answers/tools.json`` holds each live tool as a session sees
it: name, description, input schema, risk hints. ``answers.json`` holds, for each
case in ``live_answer_cases.py``, the requests the client sent (method, path,
query, body, the wait) and the answer it gave (failure or not, every block).

The client runs end to end: ``call_live_tool`` with its real ``TDClient`` over
``httpx.MockTransport``. Nothing here needs TouchDesigner or the knowledge base.

A test fails when an answer, a request, a description or a schema differs from
the recording. If the change is meant, record again on purpose
(``py -3.11 tests/unit/record_live_answers.py``) and list the changed cases in
the pull request: the diff of ``answers.json`` is that list.
"""
from __future__ import annotations

import difflib
import json
import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import live_answers_harness as harness  # noqa: E402
import live_answer_cases  # noqa: E402

live = harness.load_client()
CASES = live_answer_cases.cases()
RECORDED = json.loads(harness.ANSWERS_JSON.read_text(encoding="utf-8"))
RECORDED_TOOLS = json.loads(harness.TOOLS_JSON.read_text(encoding="utf-8"))

HOW = ("If this change is meant, record again with "
       "`py -3.11 tests/unit/record_live_answers.py` and list the case in the pull request.")


def _explain(case_id: str, was: dict, now: dict) -> str:
    lines = [f"The live answer of case {case_id} changed. {HOW}"]
    for key in sorted(set(was) | set(now)):
        if was.get(key) == now.get(key):
            continue
        if key == "content":
            old, new = was.get(key) or [], now.get(key) or []
            lines.append(f"content: {len(old)} block(s) recorded, {len(new)} now")
            for i in range(max(len(old), len(new))):
                a = old[i] if i < len(old) else {}
                b = new[i] if i < len(new) else {}
                if a == b:
                    continue
                if "text" in a and "text" in b:
                    lines.append(f"block {i}:")
                    lines.extend(difflib.unified_diff(
                        a["text"].splitlines(), b["text"].splitlines(),
                        "recorded", "now", lineterm="", n=2))
                else:
                    lines.append(f"block {i}: recorded {json.dumps(a, ensure_ascii=False)[:600]}")
                    lines.append(f"block {i}: now      {json.dumps(b, ensure_ascii=False)[:600]}")
        else:
            lines.append(f"{key}: recorded {json.dumps(was.get(key), ensure_ascii=False)[:1200]}")
            lines.append(f"{key}: now      {json.dumps(now.get(key), ensure_ascii=False)[:1200]}")
    return "\n".join(lines)


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_live_answer_is_the_recorded_one(case):
    assert case["id"] in RECORDED, f"case {case['id']} has no recording. {HOW}"
    was, variables = RECORDED[case["id"]], dict(os.environ)
    now = json.loads(json.dumps(harness.run_case(live, case), ensure_ascii=False))
    assert now == was, _explain(case["id"], was, now)
    # the harness puts back the variables it sets, not one the client itself would change
    assert dict(os.environ) == variables


def test_a_case_has_its_own_settings_and_leaves_the_computers(monkeypatch):
    monkeypatch.setenv("TD_API_TOKEN_FILE", "the user's own")
    monkeypatch.setenv("TD_API_TOKEN", "the user's own")
    monkeypatch.delenv("TD_BUILDER_LIVE_MAX_REQUEST_BYTES", raising=False)
    names = ("TD_API_TOKEN", "TD_API_TOKEN_FILE", "TD_BUILDER_LIVE_MAX_REQUEST_BYTES")
    before = dict(os.environ)
    script = harness._Script(CASES[0])
    with harness._pinned(live, script, {"max_request_bytes": 5}):
        assert [os.environ.get(n) for n in names] == ["recorded-test-token", None, "5"]
    with pytest.raises(ZeroDivisionError), harness._pinned(live, script, {}):
        assert [os.environ.get(n) for n in names] == ["recorded-test-token", None, None]
        1 / 0
    assert dict(os.environ) == before


def test_every_recording_has_its_case():
    gone = sorted(set(RECORDED) - {c["id"] for c in CASES})
    assert not gone, f"recorded answers without a case: {gone}. {HOW}"


def test_tool_list_is_the_recorded_one():
    """Name, description, schema (with its key order) and risk hints of every tool,
    in list order. The live inventory hash of the eval covers the names only."""
    now = json.loads(json.dumps(harness.describe_tools(live), ensure_ascii=False))
    was_tools = {t["name"]: t for t in RECORDED_TOOLS["tools"]}
    now_tools = {t["name"]: t for t in now["tools"]}
    assert list(now_tools) == list(was_tools), "the tool list or its order changed. " + HOW
    for name, tool in now_tools.items():
        # dumps keeps key order, so a reordered schema shows too
        assert json.dumps(tool, ensure_ascii=False) == json.dumps(
            was_tools[name], ensure_ascii=False), f"{name} changed. {HOW}"
    for key in ("handlers", "argument_aliases", "argument_hints", "error_check_tools"):
        assert now[key] == RECORDED_TOOLS[key], f"{key} changed. {HOW}"


def test_every_tool_has_cases():
    """A tool added without a case would leave its answers unrecorded."""
    with_cases = {c["tool"] for c in CASES}
    missing = sorted(t.name for t in live.TD_LIVE_TOOLS if t.name not in with_cases)
    assert not missing, f"live tools without a recorded case: {missing}"
    assert set(live_answer_cases.MINIMAL) == {t.name for t in live.TD_LIVE_TOOLS}
