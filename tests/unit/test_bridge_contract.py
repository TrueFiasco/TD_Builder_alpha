"""The bridge contract (ticket 60): ``MCP/live_client/bridge_contract.py``.

What an older webserver component lacks is one row each, with the version that
added it and the sentence the client says. These tests hold each row to four
things:

  * a reply without the field gives exactly the row's sentence, a reply with it
    gives none (the row's own two examples, and the client end to end on the
    cases in ``live_answer_cases.py`` that name the row);
  * a row with a check is read by the client: a call in the client names it, it
    has a case from an older component, and turning its check round changes the
    answer of that case or of its twin (ticket 96);
  * a sentence that names a version names its row's version;
  * every "A component older than X" paragraph in the webserver README has a row,
    and each row's README words stand in the paragraph of its version. The clauses
    of a paragraph are not read: a new clause in a paragraph that has a row fails
    nothing here.

Each live tool is one row (``LIVE_TOOLS`` in the client). These tests hold the
rows to the files the webserver reads: ``MCP/live_tool_risk.json`` says the same
risk class for every operation, and every row's method and route is one the
webserver registers under the row's operation id. The one tool whose exchange is
written out by hand (``capture_op_viewer``) is held to its row by its recorded
requests.

Nothing here needs TouchDesigner or the knowledge base.
"""
from __future__ import annotations

import ast
import dataclasses
import json
import re
import sys
from pathlib import Path
from types import MappingProxyType

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import live_answers_harness as harness  # noqa: E402
import live_answer_cases  # noqa: E402

REPO = harness.REPO
README = REPO / "MCP" / "td-webserver" / "README.md"
MODULES = REPO / "MCP" / "td-webserver" / "modules"
VERSION_PY = MODULES / "utils" / "version.py"
CONTROLLERS = MODULES / "mcp" / "controllers"
OPENAPI = MODULES / "td_server" / "openapi_server" / "openapi" / "openapi.yaml"
RISK_JSON = REPO / "MCP" / "live_tool_risk.json"

live = harness.load_client()
contract = live.bridge_contract
ROWS = list(contract.CAPABILITIES.values())
CASES = {c["id"]: c for c in live_answer_cases.cases()}
OLDER_CASES = [c for c in CASES.values() if c.get("lacks")]

_VERSION = re.compile(r"\b\d+\.\d+\.\d+\b")


def _ids(rows):
    return [row.key for row in rows]


# =============================================================================
# The rows themselves
# =============================================================================

def test_the_client_and_the_tests_read_one_table():
    """The client loads the module by path, once, whatever name the client itself
    was loaded under."""
    assert sys.modules["bridge_contract"] is contract
    assert Path(contract.__file__).resolve() == (
        REPO / "MCP" / "live_client" / "bridge_contract.py").resolve()


@pytest.mark.parametrize("row", ROWS, ids=_ids(ROWS))
def test_a_row_is_complete(row):
    assert row.kind in contract.KINDS
    assert contract.version_tuple(row.since) >= (1, 5, 0)
    assert row.shows
    tools = {t.name for t in live.TD_LIVE_TOOLS}
    assert row.tools and all(t == "*" or t in tools for t in row.tools), row.tools
    if row.kind == "cannot_tell":
        assert row.present is None and row.sentence is None, (
            "no reply shows this, so the client can say nothing")
        assert row.readme, "a row no reply shows is only the README's promise: name its words"
    else:
        assert row.present is not None, "name what in a reply shows it"
        assert row.has_example is not None, "give a reply that has it"
    if row.kind in ("says", "refuses"):
        assert row.sentence
    if row.kind == "leaves_out":
        assert row.sentence is None, "a part left out without a word has no sentence"
    if row.stamped and row.kind in ("says", "refuses", "cannot_tell"):
        assert row.readme, "the README's paragraph for this version must say it too"


_READ = [row for row in ROWS if row.present is not None]


@pytest.mark.parametrize("row", _READ, ids=_ids(_READ))
def test_a_reply_without_it_gives_the_sentence_and_a_reply_with_it_gives_none(row):
    assert contract.has(row.key, row.has_example, **row.context)
    assert not contract.has(row.key, row.lacks_example, **row.context)
    if row.sentence:
        said = row.sentence.format(**row.context)
        assert contract.note_for(row.key, row.lacks_example, **row.context) == said
        assert contract.note_for(row.key, row.has_example, **row.context) is None
        assert contract.sentence(row.key, **row.context) == said


def test_a_row_no_reply_shows_cannot_be_asked():
    for row in ROWS:
        if row.present is None:
            with pytest.raises(ValueError):
                contract.has(row.key, {})


_SAYING = [row for row in ROWS if row.sentence]


@pytest.mark.parametrize("row", _SAYING, ids=_ids(_SAYING))
def test_a_sentence_that_names_a_version_names_its_row_s(row):
    named = set(_VERSION.findall(row.sentence))
    assert named <= {row.since}, (
        f"{row.key} arrived in MCP API {row.since}; its sentence names {sorted(named)}")


def _component_version() -> str:
    return re.search(r'MCP_API_VERSION\s*=\s*"([\d.]+)"',
                     VERSION_PY.read_text(encoding="utf-8")).group(1)


def test_no_row_is_newer_than_the_component():
    current = _component_version()
    newer = [row.key for row in ROWS
             if contract.version_tuple(row.since) > contract.version_tuple(current)]
    assert not newer, f"rows newer than MCP API {current}: {newer}"


# =============================================================================
# End to end: the client's own answer on a reply from an older component
# =============================================================================

def _answer(case_id: str) -> str:
    outcome = harness.run_case(live, CASES[case_id])
    assert "raised" not in outcome, outcome.get("raised")
    texts = []
    for block in outcome["content"]:
        if block["type"] != "text":
            continue
        assert "text" in block, (
            f"case {case_id}: keep an older-component case under {harness.LONG_TEXT} bytes, "
            "so its whole text can be read")
        texts.append(block["text"])
    return "\n".join(texts)


def test_every_row_with_a_check_has_a_case():
    """Not only the rows with a sentence: a part that is left out without a word, or
    done here, is an answer too."""
    covered = {c["lacks"] for c in OLDER_CASES}
    unknown = covered - set(contract.CAPABILITIES)
    assert not unknown, f"cases name rows that do not exist: {sorted(unknown)}"
    missing = [row.key for row in _READ if row.key not in covered]
    assert not missing, (
        f"no case in live_answer_cases.py has lacks= for {missing}: add a reply from an "
        "older component and its twin from a current one")


@pytest.mark.parametrize("case", OLDER_CASES, ids=[c["id"] for c in OLDER_CASES])
def test_the_client_says_the_row_s_sentence_to_an_older_component_only(case):
    row = contract.CAPABILITIES[case["lacks"]]
    assert case["twin"] in CASES, f"case {case['id']} names no twin from a current component"
    older, current = _answer(case["id"]), _answer(case["twin"])
    if row.sentence:
        said = row.sentence.format(**case["context"])
        assert said in older, f"the answer to an older component lacks: {said}"
        assert said not in current, f"the answer to a current component says: {said}"
    else:
        # Left out, or done here, without a word: no row's sentence is in the answer
        # (a sentence is known by its words up to its first named field).
        if row.kind == "leaves_out":
            assert older != current, "the part is left out, so the two answers differ"
        for other in _SAYING:
            start = other.sentence.split("{", 1)[0]
            assert start not in older or start in current, (
                f"{row.key} is a row without a sentence, yet the answer says: {start}")


# =============================================================================
# The client reads the table: a row's check is the only test of its field
# =============================================================================

_ASKING = ("has", "note_for")


def _rows_the_client_names() -> dict:
    """``{row key: {"has", "note_for", "sentence"}}``: every call in the client that
    names a row, as ``bridge_contract.has("key", ...)``. The key may sit in a
    conditional (``"a" if asked else "b"``): every text in the first argument counts."""
    tree = ast.parse(harness.CLIENT_PY.read_text(encoding="utf-8"))
    named = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in _ASKING + ("sentence",)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "bridge_contract" and node.args):
            continue
        keys = [n.value for n in ast.walk(node.args[0])
                if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        assert keys, f"td_live_client.py:{node.lineno}: write the row's key in the call itself"
        for key in keys:
            named.setdefault(key, set()).add(node.func.attr)
    return named


NAMED = _rows_the_client_names()

# A row whose sentence the client says on the strength of another row's check: the
# receipt after an edit reads "older" when ``glsl_compiled`` says the reply has no
# "compiled" and the receipt carries no Info DAT text either. Both rows have the
# same check; the test below holds them to it.
_SAID_ON_ANOTHER_ROW_S_CHECK = {"glsl_receipt_compiled": "glsl_compiled"}

_ASKED = [row for row in _READ if NAMED.get(row.key, set()) & set(_ASKING)]


def test_the_client_names_only_rows_that_exist():
    unknown = set(NAMED) - set(contract.CAPABILITIES)
    assert not unknown, f"td_live_client.py names rows that do not exist: {sorted(unknown)}"
    assert len(NAMED) >= 40, sorted(NAMED)       # the scan found the calls


def test_every_row_with_a_check_is_named_by_a_call_in_the_client():
    """Finding 41 of the code review of 23 December 2026: 14 rows carried a check the
    client never asked. It tested those fields with code of its own, so the table was
    a second copy and an edit of a row changed no answer."""
    unnamed = [row.key for row in _READ if row.key not in NAMED]
    assert not unnamed, (
        f"no call in td_live_client.py names {unnamed}. Where the client reads that "
        "part of the reply, ask the row (bridge_contract.has); if no reply shows the "
        "gap, the row is kind cannot_tell and has no check")


def test_the_one_row_whose_check_no_call_asks_shares_it_with_the_row_asked():
    only_said = {row.key for row in _READ
                 if row.key in NAMED and not NAMED[row.key] & set(_ASKING)}
    assert only_said == set(_SAID_ON_ANOTHER_ROW_S_CHECK), (
        "a row with a check is asked with has or note_for where its sentence is said; "
        f"these are named by sentence() alone: {sorted(only_said)}")
    for key, other in _SAID_ON_ANOTHER_ROW_S_CHECK.items():
        row, asked = contract.CAPABILITIES[key], contract.CAPABILITIES[other]
        assert NAMED[other] & set(_ASKING)
        for reply in (row.has_example, row.lacks_example, asked.has_example,
                      asked.lacks_example):
            assert contract.has(key, reply, **row.context) == contract.has(
                other, reply, **asked.context), (key, other, reply)


@pytest.mark.parametrize("row", _ASKED, ids=_ids(_ASKED))
def test_turning_a_row_s_check_round_changes_an_answer(row, monkeypatch):
    """The proof that the client reads the row and not a copy of it: with the row's
    check saying the opposite, the answer to its older-component case or to that
    case's twin is another one (another text, or a failure)."""
    ids = sorted({case_id for c in OLDER_CASES if c["lacks"] == row.key
                  for case_id in (c["id"], c["twin"])})
    assert ids, f"{row.key} has no case"
    before = {case_id: harness.run_case(live, CASES[case_id]) for case_id in ids}
    turned = dataclasses.replace(
        row, present=lambda reply, **context: not row.present(reply, **context))
    monkeypatch.setattr(contract, "CAPABILITIES", MappingProxyType(
        {**contract.CAPABILITIES, row.key: turned}))
    changed = [case_id for case_id in ids
               if harness.run_case(live, CASES[case_id]) != before[case_id]]
    assert changed, (
        f"with the check of {row.key} turned round, the answers to {ids} are the same: "
        "the client does not read this row there")


# =============================================================================
# The webserver README
# =============================================================================

def _readme_paragraphs() -> dict:
    """``{version: words}`` for each "older than" paragraph of the README's
    Updating section, whitespace folded."""
    text = README.read_text(encoding="utf-8")
    section = text.split("\n## Updating\n", 1)[1].split("\n## ", 1)[0]
    marks = list(re.finditer(
        r"(?:A component older than|Components shipped before MCP API) (\d+\.\d+\.\d+)", section))
    out = {}
    for i, mark in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(section)
        assert mark.group(1) not in out, f"two paragraphs for {mark.group(1)}"
        out[mark.group(1)] = " ".join(section[mark.start():end].split())
    return out


def test_every_version_paragraph_in_the_readme_has_a_row():
    paragraphs = _readme_paragraphs()
    assert len(paragraphs) >= 11, sorted(paragraphs)
    have = {row.since for row in ROWS}
    missing = sorted(set(paragraphs) - have, key=contract.version_tuple)
    assert not missing, (
        f"the README says what a component older than {missing} lacks, and "
        "bridge_contract.CAPABILITIES has no row for it")


_IN_README = [row for row in ROWS if row.readme]


@pytest.mark.parametrize("row", _IN_README, ids=_ids(_IN_README))
def test_a_row_s_readme_words_stand_in_its_version_s_paragraph(row):
    paragraphs = _readme_paragraphs()
    assert row.since in paragraphs, (
        f"the README has no 'A component older than {row.since}' paragraph")
    assert " ".join(row.readme.split()) in paragraphs[row.since], (
        f"the README's paragraph for {row.since} does not say: {row.readme}")


# =============================================================================
# The live tools: one row each
# =============================================================================

TOOLS = list(live.LIVE_TOOLS)
_HTTP = ("GET", "POST", "PUT", "PATCH", "DELETE")

# Tools whose exchange with TouchDesigner is still written out by hand instead of
# made from the row's arguments. Ticket 60 moves them one group at a time; a tool
# that takes more than one request to answer (capture_op_viewer) stays here.
HAND_WRITTEN = {"capture_op_viewer"}


def _tool_ids(tools):
    return [tool.name for tool in tools]


def _openapi() -> dict:
    return json.loads(OPENAPI.read_text(encoding="utf-8"))   # JSON under a .yaml name


def _registered_routes() -> dict:
    """``{(method, route): operation id}`` as the webserver registers them: the
    OpenAPI schema, and the ``*_ROUTES`` tables of the three handler modules."""
    routes = {}
    for path, item in _openapi()["paths"].items():
        for method, operation in item.items():
            if method.upper() in _HTTP and operation.get("operationId"):
                routes[(method.upper(), path)] = operation["operationId"]
    for module in ("feedback_handlers.py", "session_handlers.py", "node_handlers.py"):
        tree = ast.parse((CONTROLLERS / module).read_text(encoding="utf-8"))
        found = 0
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)
                    and any(isinstance(t, ast.Name) and t.id.endswith("_ROUTES")
                            for t in node.targets)):
                continue
            for key, value in zip(node.value.keys, node.value.values):
                method, path = ast.literal_eval(key)
                routes[(method, path)] = value.id
                found += 1
        assert found, f"no *_ROUTES table in {module}"
    return routes


def test_every_tool_is_declared_once():
    names = _tool_ids(TOOLS)
    assert len(names) == len(set(names))
    assert names == [tool.name for tool in live.TD_LIVE_TOOLS], (
        "the tool list a session sees is made from the rows, in their order")
    assert sorted(names) == sorted(live.TD_LIVE_HANDLERS)


@pytest.mark.parametrize("row", TOOLS, ids=_tool_ids(TOOLS))
def test_what_a_session_sees_of_a_tool_is_made_from_its_row(row):
    tool = next(t for t in live.TD_LIVE_TOOLS if t.name == row.name)
    assert tool.inputSchema == contract.input_schema(row)
    assert list(tool.inputSchema["properties"]) == [arg.name for arg in row.args]
    assert tool.annotations is live._ANNOTATIONS[row.risk]
    assert tool.description.startswith(row.description)
    names = [arg.name for arg in row.args]
    assert len(names) == len(set(names)), f"{row.name} declares an argument twice"
    for other, real in row.aliases.items():
        assert real in names and other not in names, (row.name, other, real)
    for wrong in row.hints:
        assert wrong not in names, (row.name, wrong)
    # A tool that edits has an error check, and only such a tool.
    assert (row.error_check is not None) == (row.risk == "DESTRUCTIVE"), row.name


def test_the_risk_file_agrees_with_the_rows():
    """``MCP/live_tool_risk.json`` is read by the webserver inside TouchDesigner
    (where the client cannot be imported), so it stays a file; it must say what the
    rows say, operation by operation."""
    on_file = json.loads(RISK_JSON.read_text(encoding="utf-8"))["operations"]
    from_rows = contract.risk_operations(TOOLS)
    assert len(from_rows) == len(TOOLS), "two tools share an operation id"
    assert on_file == from_rows, (
        "MCP/live_tool_risk.json and LIVE_TOOLS differ: "
        f"only in the file {sorted(set(on_file) - set(from_rows))}, "
        f"only in the rows {sorted(set(from_rows) - set(on_file))}, "
        f"different {sorted(k for k in set(on_file) & set(from_rows) if on_file[k] != from_rows[k])}")


@pytest.mark.parametrize("row", TOOLS, ids=_tool_ids(TOOLS))
def test_a_row_s_route_is_one_the_webserver_registers(row):
    registered = _registered_routes()
    assert (row.method, row.route) in registered, (
        f"{row.name}: the webserver registers no {row.method} {row.route}")
    assert registered[(row.method, row.route)] == row.operation, (
        f"{row.name}: {row.method} {row.route} is operation "
        f"{registered[(row.method, row.route)]!r}, the row says {row.operation!r}")


def test_no_route_is_without_a_tool():
    served = {(row.method, row.route) for row in TOOLS}
    assert set(_registered_routes()) == served


def test_the_tools_still_written_out_by_hand_are_these():
    """Shrinks as tools move to the one runner; a tool listed here does not get a
    new argument from its row alone."""
    assert {row.name for row in TOOLS if row.exchange is not None} == HAND_WRITTEN


def _requests(case: dict) -> list:
    return [e for e in harness.run_case(live, case)["events"] if "method" in e]


@pytest.mark.parametrize("name", sorted(HAND_WRITTEN))
def test_a_hand_written_exchange_sends_what_its_row_says(name):
    """Finding 42 of the code review of 23 December 2026: the row said a 20 s wait,
    "Failed", and format and quality sent only when given, none of which the exchange
    did. The exchange now takes the route, the wait and the failure words from its
    row; its request bodies are still written out, so the recorded requests are
    compared with the row here: the first is the row's request plus the phase, and no
    request holds a name the row does not list."""
    row = next(r for r in TOOLS if r.name == name)
    names = set(contract.wire_names(row))
    assert set(row.also_sends) <= names
    ran, added = 0, set()
    for case in CASES.values():
        if case["tool"] != name:
            continue
        requests = _requests(case)
        if not requests:
            continue        # refused before anything was sent
        ran += 1
        for request in requests:
            assert (request["method"], request["url"]) == (row.method, row.route), case["id"]
            assert request["read_timeout"] == contract.read_timeout(row, {}), case["id"]
            body = json.loads(request["body"])
            assert set(body) <= names, (
                f"case {case['id']}: {name} sends {sorted(set(body) - names)}, which its "
                "row does not list (an Arg, or also_sends)")
            added |= set(body) & set(row.also_sends)
        route, sent = contract.build_request(row, case["arguments"])
        assert route == row.route
        assert json.loads(requests[0]["body"]) == {**sent, "phase": "prime"}, case["id"]
    assert ran >= 15, f"only {ran} recorded cases of {name} send a request"
    assert added == set(row.also_sends), (
        f"no recorded request of {name} holds {sorted(set(row.also_sends) - added)}")


def test_a_hand_written_exchange_words_a_refusal_as_its_row_says():
    row = next(r for r in TOOLS if r.name == "capture_op_viewer")
    assert row.failed == "Capture failed"
    assert _answer("viewer.pull_refused") == f"{row.failed}: Viewer handle expired"
    assert _answer("viewer.two_phase_never_converges").startswith(
        f"{row.failed}: viewer never converged")


def test_only_a_hand_written_exchange_adds_names_of_its_own():
    assert [row.name for row in TOOLS if row.also_sends] == sorted(HAND_WRITTEN)
    with pytest.raises(AssertionError):
        _tool(also_sends=("phase",))


# =============================================================================
# The OpenAPI schema of the twelve routes it declares
# =============================================================================

def _declared(operation: dict, schema: dict):
    """``(query or body names, path names)`` an OpenAPI operation declares."""
    names = {p["name"] for p in operation.get("parameters", []) if p.get("in") == "query"}
    in_path = {p["name"] for p in operation.get("parameters", []) if p.get("in") == "path"}
    body = operation.get("requestBody")
    if body:
        spec = body["content"]["application/json"]["schema"]
        if "$ref" in spec:
            spec = schema["components"]["schemas"][spec["$ref"].rsplit("/", 1)[1]]
        names |= set(spec.get("properties", {}))
    return names, in_path


def _in_openapi():
    schema = _openapi()
    found = []
    for path, item in schema["paths"].items():
        for method, operation in item.items():
            if method.upper() in _HTTP:
                row = next(r for r in TOOLS if (r.method, r.route) == (method.upper(), path))
                found.append((row, operation, schema))
    return found


@pytest.mark.parametrize("row,operation,schema", _in_openapi(),
                         ids=[row.name for row, _o, _s in _in_openapi()])
def test_the_openapi_schema_declares_what_a_row_sends(row, operation, schema):
    declared, declared_in_path = _declared(operation, schema)
    sends = set(contract.wire_names(row)) | ({"script_id"} if row.keeps_result else set())
    in_path = {arg.wire_name for arg in row.args if arg.in_path}
    assert in_path == declared_in_path, row.name
    assert not sends - declared, (
        f"{row.name} sends {sorted(sends - declared)} that openapi.yaml does not declare "
        f"for {row.operation}: declare it there and rebuild the component "
        "(MCP/td-webserver/build_standalone_tox.py)")
    assert not declared - sends, (
        f"openapi.yaml declares {sorted(declared - sends)} for {row.operation}, "
        f"which {row.name} never sends")


def test_the_openapi_schema_names_the_component_s_version():
    """The schema is built into the component, so it carries the component's version:
    a version bump that forgets the schema fails here."""
    assert _openapi()["info"]["version"] == _component_version()


# =============================================================================
# An argument is one Arg line
# =============================================================================

def _tool(*args, **more):
    return contract.LiveTool(name="t", description="", risk="READ_ONLY", operation="t",
                             method="GET", route="/t", args=args,
                             answer=lambda reply, arguments, sent: [], **more)


def test_adding_an_argument_is_one_line_in_the_row():
    """Ticket 60, criterion 1. The schema a session sees and the request both come
    from the Arg, so a new argument is one line: nothing else names it."""
    row = next(r for r in TOOLS if r.name == "get_td_node_errors")
    more = dataclasses.replace(row, args=row.args + (
        contract.Arg("depth", {"type": "integer"}, wire="maxDepth"),))
    assert contract.input_schema(more)["properties"]["depth"] == {"type": "integer"}
    assert contract.input_schema(more)["required"] == contract.input_schema(row)["required"]
    assert contract.build_request(more, {"node_path": "/a", "depth": 2}) == (
        row.route, {"nodePath": "/a", "maxDepth": 2})
    assert contract.build_request(more, {"node_path": "/a"}) == (row.route, {"nodePath": "/a"})


_SCHEMA = {"type": "string"}


@pytest.mark.parametrize("arg,arguments,sent", [
    (contract.Arg("a", _SCHEMA, send="always"), {"a": 0}, {"a": 0}),
    (contract.Arg("a", _SCHEMA, send="always", default=None), {}, {"a": None}),
    (contract.Arg("a", _SCHEMA, send="always", default=5), {"a": None}, {"a": None}),
    (contract.Arg("a", _SCHEMA, send="or", default="/"), {}, {"a": "/"}),
    (contract.Arg("a", _SCHEMA, send="or", default="/"), {"a": ""}, {"a": "/"}),
    (contract.Arg("a", _SCHEMA), {}, {}),
    (contract.Arg("a", _SCHEMA), {"a": None}, {}),
    (contract.Arg("a", _SCHEMA), {"a": 0}, {"a": 0}),
    (contract.Arg("a", _SCHEMA, send="truthy"), {"a": 0}, {}),
    (contract.Arg("a", _SCHEMA, send="truthy"), {"a": 1}, {"a": 1}),
    (contract.Arg("a", _SCHEMA, wire="b"), {"a": 1}, {"b": 1}),
    (contract.Arg("a", _SCHEMA, wire=None, send="always"), {"a": 1}, {}),
    (contract.Arg("a", _SCHEMA, to_wire=lambda value, arguments: contract.SKIP), {"a": 1}, {}),
    (contract.Arg("a", _SCHEMA, to_wire=lambda value, arguments: value * 2), {"a": 2}, {"a": 4}),
], ids=["always", "always-default", "always-given-none", "or-absent", "or-empty",
        "given-absent", "given-none", "given-zero", "truthy-zero", "truthy-one",
        "another-wire-name", "never-sent", "skipped", "changed"])
def test_when_an_argument_is_sent(arg, arguments, sent):
    assert contract.build_request(_tool(arg), arguments) == ("/t", sent)


def test_an_argument_can_refuse_the_call():
    arg = contract.Arg("a", _SCHEMA, to_wire=lambda value, arguments: contract.Refusal("no"))
    said = contract.build_request(_tool(arg), {"a": 1})
    assert isinstance(said, contract.Refusal) and said == "no"


def test_an_argument_can_go_into_the_route():
    row = dataclasses.replace(
        _tool(contract.Arg("a", _SCHEMA, wire="aId", send="always", in_path=True),
              contract.Arg("b", _SCHEMA)), route="/t/{aId}")
    assert contract.build_request(row, {"a": "x", "b": 1}) == ("/t/x", {"b": 1})
    assert contract.wire_names(row) == ("b",)       # the query or body only
    assert contract.build_request(row, {"a": "x/y?z=1&#%", "b": 1}) == (
        "/t/x%2Fy%3Fz%3D1%26%23%25", {"b": 1})       # one part of the address, whatever it holds
    assert contract.build_request(row, {"a": 5, "b": 1})[0] == "/t/5"


def test_a_list_or_dict_default_is_never_handed_out():
    arg = contract.Arg("a", _SCHEMA, send="always", default=[])
    first = contract.build_request(_tool(arg), {})[1]["a"]
    first.append(1)
    assert contract.build_request(_tool(arg), {})[1] == {"a": []}


def test_the_wait_can_follow_what_is_sent():
    row = _tool(read_timeout=lambda sent: 120.0 if sent.get("id") else 20.0)
    assert contract.read_timeout(row, {"id": "x"}) == 120.0
    assert contract.read_timeout(row, {}) == 20.0
    assert contract.read_timeout(_tool(read_timeout=5.0), {}) == 5.0
