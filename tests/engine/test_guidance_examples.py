"""What the guidance prints can be copied (ticket 262).

A model copies the examples of the expert pages, the skills and the tool descriptions. Some
were refused by both tools (``toIndex`` on a wire, a wire to an operator that is not there),
others built with SUCCESS and lost the setting without a word (``bgr`` on a Container COMP).

Here every printed design goes through ``td_validate`` and ``td_build_project`` as it stands,
in both modes, neither may say a word, and the two files hold the same operators at the same
places (``"parent": "geo1"`` put an operator inside in a .tox and beside it in a .toe). Nothing is added to a design; only a fragment is
completed: one operator is put into a design, and a list of wires alone gets the operators it
names. ``tests/unit/test_guidance_menu_words.py`` looks the parameter names up.
"""
from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import re
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="pyyaml is in requirements-light")

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
import bootstrap  # noqa: E402

bootstrap.setup()
AGENTS = REPO / "Agents"

FENCE = re.compile(r"^(?P<quote>(?:> ?)?)```(?P<lang>\w*)\n(?P<body>.*?)^(?P=quote)```",
                   re.S | re.M)
# A block with one of these is a design, or a part of one.
DESIGN_WORDS = re.compile(r"\"?\b(?:operators|connections|table_data|customPars|customPages)\"?\s*:"
                          r"|\"?\btype\"?\s*:\s*\"?\w+(?:TOP|CHOP|SOP|POP|DAT|MAT|COMP)\b")
# A remark that says what the lines under it are, as in "// WRONG - Missing headers".
VERDICT = re.compile(r"^\s*(?://|#)\s*(WRONG|CORRECT|RIGHT|PREFERRED)\b.*$", re.M)
# A form to be filled in, not a design: "{{ISO8601}}", or one kind of several: "tox|toe".
FORM = re.compile(r"\{\{|\w\|\w")

# What a hand-over between two experts carries beside the design (key "design" on top). Both
# tools say of these that they have no effect, which is right.
HAND_OVER = {"name", "goal", "pattern", "created_by", "timestamp", "validation_summary",
             "uncertainties", "metadata", "ui_metadata"}


def _name(path: Path) -> str:
    return path.relative_to(REPO).as_posix()


def _without_remarks(text: str) -> str:
    """JSON without its ``// remarks`` (a ``//`` inside a string stays)."""
    return re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*', lambda m: m[1] or "", text)


def _data(body: str):
    """What a block holds, or None when it is neither JSON nor YAML. Lines that begin inside
    an object ("table_data": {...}) get their braces."""
    plain = _without_remarks(body)
    for read, text in ((json.loads, plain), (json.loads, "{" + plain + "}"),
                       (yaml.safe_load, body)):
        try:
            return read(text)
        except (ValueError, yaml.YAMLError):
            continue
    return None


def _parts(body: str):
    """(the verdict a remark gives, the lines under it): a block can print a wrong form and
    the right one."""
    cuts = [(m.start(), m[1]) for m in VERDICT.finditer(body)]
    if not cuts or body[:cuts[0][0]].strip():
        cuts.insert(0, (0, ""))
    for (start, verdict), (end, _) in zip(cuts, cuts[1:] + [(len(body), "")]):
        yield verdict, body[start:end]


def _designs_in(data):
    """The design ``data`` is: whole, or a fragment completed; None when it is none."""
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("design"), dict):
        return {k: v for k, v in data["design"].items() if k not in HAND_OVER}
    if "name" in data and {"type", "palette", "external_tox"} & set(data):
        return {"operators": [data]}
    if isinstance(data.get("operators"), list) or isinstance(data.get("containers"), list):
        return data
    if isinstance(data.get("table_data"), dict):
        return dict(data, operators=[{"name": n, "type": "table", "family": "DAT"}
                                     for n in data["table_data"]])
    if isinstance(data.get("connections"), list) and data["connections"]:
        ends = {str(c.get(k)) for c in data["connections"] for k in ("from", "to")}
        return dict(data, operators=[{"name": n, "type": "merge", "family": "CHOP"}
                                     for n in sorted(ends)])
    return None


def examples_of(text: str, where: str):
    """(place, "WRONG" or "", the design or None when it cannot be read) for each block of
    ``text`` that is a design or a part of one."""
    for m in FENCE.finditer(text):
        body = re.sub(r"^> ?", "", m["body"], flags=re.M) if m["quote"] else m["body"]
        if m["lang"] not in ("", "json", "yaml") or not DESIGN_WORDS.search(body):
            continue
        above = [x for x in text[:m.start()].splitlines() if x.strip(" >")][-1:] or [""]
        for remark, part in _parts(body):
            if not DESIGN_WORDS.search(part):
                continue
            wrong = "WRONG" if remark == "WRONG" or (not remark and "WRONG" in above[0]) else ""
            data = _data(part)
            design = _designs_in(data)
            if design is None and (FORM.search(part) or data is not None):
                continue                    # a form to fill in, or no design after all
            line = text[:m.start()].count("\n") + 1
            yield f"{where}:{line}{' ' + remark if remark else ''}", wrong, design


def _pages():
    for path in sorted(AGENTS.rglob("*.md")):
        yield from examples_of(path.read_text(encoding="utf-8"), _name(path))


def _json_objects(text: str):
    """Every JSON object printed inside a sentence."""
    decoder, at = json.JSONDecoder(), 0
    while (at := text.find("{", at)) >= 0:
        try:
            value, at = decoder.raw_decode(text, at)
            yield value
        except ValueError:
            at += 1


def _tool_texts(node, where):
    """(place, text) of each description in a tool's schema."""
    if isinstance(node, dict):
        if isinstance(node.get("description"), str):
            yield where, node["description"]
        for key, value in node.items():
            yield from _tool_texts(value, f"{where}.{key}")


PAGE_EXAMPLES = [pytest.param(place, design, id=place) for place, wrong, design in _pages()
                 if not wrong]


# --- the reader -----------------------------------------------------------------

def test_the_reader_finds_the_examples():
    assert len(PAGE_EXAMPLES) >= 28, "the reader has gone quiet: did the pages change their form?"
    found = {p.values[0].partition(":")[0] for p in PAGE_EXAMPLES}
    assert {f"Agents/experts/{e}/build.md" for e in (
        "network_builder", "td_designer", "td_glsl_expert", "ui_expert")} <= found


def test_the_reader_reads_each_form():
    fence = "```"
    text = (f"**WRONG** (refused):\n{fence}json\n{{\"connections\": [{{\"from\": \"a\", \"to\": \"b\"}}]}}\n{fence}\n"
            f"> {fence}json\n> {{\"name\": \"n\", \"type\": \"noiseTOP\"}}\n> {fence}\n"
            f"Both:\n{fence}json\n// CORRECT\n\"table_data\": {{\"t\": [[\"a\"]]}}  // rows\n"
            f"// WRONG\n\"table_data\": {{\"t\": []}}\n{fence}\n"
            f"{fence}yaml\noperators:\n  - name: \"n\"\n    type: \"{{{{kind}}}}\"\n   bad\n{fence}\n"
            f"{fence}yaml\noperators:\n  - name: \"n\"\n   bad\n{fence}\n")
    got = [(place.partition(":")[2].partition(" ")[2], wrong, design)
           for place, wrong, design in examples_of(text, "x")]
    assert got == [
        ("", "WRONG", {"connections": [{"from": "a", "to": "b"}], "operators": [
            {"name": "a", "type": "merge", "family": "CHOP"},
            {"name": "b", "type": "merge", "family": "CHOP"}]}),
        ("", "", {"operators": [{"name": "n", "type": "noiseTOP"}]}),
        ("CORRECT", "", {"table_data": {"t": [["a"]]},
                         "operators": [{"name": "t", "type": "table", "family": "DAT"}]}),
        ("WRONG", "WRONG", {"table_data": {"t": []},
                            "operators": [{"name": "t", "type": "table", "family": "DAT"}]}),
        ("", "", None),
    ]


def test_an_example_is_called_wrong_only_here():
    """"WRONG" over an example keeps it out of the test below, so the list is held."""
    called = sorted(place.partition(":")[0] for place, wrong, _ in _pages() if wrong)
    assert called == ["Agents/experts/td_designer/build.md",      # a table_data key of no operator
                      "Agents/experts/td_designer/build.md",      # table_data without headers
                      "Agents/experts/td_glsl_expert/build.md"]   # a shader under "parameters"


# --- each example, through both tools --------------------------------------------

@contextlib.contextmanager
def _no_collapse():
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def placeholder(ext):
        def collapse(self, name):
            path = Path(self.output_dir) / f"{name}.{ext}"
            path.write_bytes(b"placeholder for a collapsed file " * 4)
            return path
        return collapse

    keep = ToxBuilder._collapse_tox, ToeBuilderBridge._collapse
    ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = placeholder("tox"), placeholder("toe")
    try:
        yield
    finally:
        ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = keep


def _said(server, design, folder) -> list[str]:
    """What td_validate and the build, as a .toe and as a .tox, have to say to ``design``."""
    def ask(tool, arguments):
        return json.loads(asyncio.run(server.call_tool(tool, arguments))[0].text)

    verdict = ask("td_validate", {"network": copy.deepcopy(design)})
    said = [f"td_validate: {m['message']}" for m in verdict["errors"] + verdict["warnings"]]
    with _no_collapse():
        for mode in ("toe", "tox"):
            answer = ask("td_build_project", {
                "project_name": "example", "output_dir": str(folder / mode), "mode": mode,
                "network_design": copy.deepcopy(design)})
            if answer["status"] != "SUCCESS":
                said.append(f"{mode}: {answer.get('message')}")
            said += [f"{mode}: {w}" for w in answer.get("warnings") or []]
    if not said:
        toe = _places(folder / "toe" / "example.toe.dir" / "project1")
        tox = _places(folder / "tox" / "example.tox.dir" / "example")
        said += [f"only in the .toe: {sorted(toe - tox)}, only in the .tox: {sorted(tox - toe)}"
                 ] if toe != tox or not toe else []
    return said


def _places(root: Path) -> set[str]:
    return {p.relative_to(root).with_suffix("").as_posix() for p in root.rglob("*.n")}


def test_the_places_in_a_built_file_are_read(tmp_path):
    for name in ("geo1.n", "geo1.parm", "geo1/s.n"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    assert _places(tmp_path) == {"geo1", "geo1/s"}


@pytest.mark.requires_kb
@pytest.mark.parametrize("place, design", PAGE_EXAMPLES)
def test_a_printed_design_builds_as_printed(server, tmp_path, place, design):
    assert design is not None, f"{place}: this block is a design, and it cannot be read"
    assert _said(server, design, tmp_path) == [], f"{place}: {json.dumps(design)[:400]}"


@pytest.mark.requires_kb
def test_the_designs_in_the_tool_descriptions_build_as_printed(server, tmp_path):
    read, faults = 0, []
    for tool in asyncio.run(server.list_tools()):
        texts = [(tool.name, tool.description or ""), *_tool_texts(tool.inputSchema, tool.name)]
        for where, text in texts:
            for value in _json_objects(text):
                design = _designs_in(value)
                if design is None:
                    continue
                read += 1
                faults += [f"{where}: {s}" for s in _said(server, design, tmp_path / str(read))]
    assert read >= 2, "the reader found no design in the tool descriptions"
    assert faults == []


@pytest.mark.requires_kb
def test_the_second_output_of_a_palette_component_is_there(server, tmp_path):
    """Three places say how to name a second output; the component they name must have one."""
    texts = {_name(p): p.read_text(encoding="utf-8") for p in AGENTS.rglob("*.md")}
    texts["td_build_project"] = next(t.description for t in asyncio.run(server.list_tools())
                                     if t.name == "td_build_project")
    named = {}
    for where, text in texts.items():
        parts = dict(re.findall(r'"name": "(\w+)", "palette": "(\w+)"', text))
        for wire in re.findall(r'"from": "(\w+/out[2-9])"', text):
            named[where] = (wire, parts.get(wire.partition("/")[0]))
    assert len(named) >= 3
    for where, (wire, palette) in named.items():
        assert palette, f"{where}: {wire} names a component the page does not show"
        design = {"operators": [{"name": wire.partition("/")[0], "palette": palette},
                                {"name": "n", "type": "null", "family": "CHOP"}],
                  "connections": [{"from": wire, "to": "n"}]}
        assert _said(server, design, tmp_path / Path(where).parent.name) == [], where
