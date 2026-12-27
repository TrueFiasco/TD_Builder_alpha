"""What the guidance prints can be copied (ticket 262).

A model copies the examples of the expert pages, the skills and the tool descriptions. Some
were refused by both tools (``toIndex`` on a wire, a wire to an operator that is not there),
others built with SUCCESS and lost the setting without a word (``bgr`` on a Container COMP).

Here every printed design goes through ``td_validate`` and ``td_build_project`` as it stands,
in both modes, neither may say a word, and the two files hold the same operators at the same
places (``"parent": "geo1"`` put an operator inside in a .tox and beside it in a .toe).
Nothing is added to a design; only a fragment is completed: one operator, or a list of them, is
put into a design, and a list of wires alone gets the operators it names. What the tools do not
say is asked here as well: an ``op('slider1')`` the example does not hold, a Merge CHOP that
gets nothing. ``tests/unit/test_guidance_menu_words.py`` looks the parameter names up.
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
DESIGN_WORDS = re.compile(r"\"?\b(?:operators|connections|table_data|customPars|customPages|family"
                          r"|palette|external_tox)\"?\s*:"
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
    if isinstance(data, list) and data and all(
            isinstance(d, dict) and "name" in d and {"type", "palette", "external_tox"} & set(d)
            for d in data):
        return {"operators": data}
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
        starts, ends = ({str(c.get(k)) for c in data["connections"]} for k in ("from", "to"))
        return dict(data, operators=[
            {"name": n, "type": "merge" if n in ends else "constant", "family": "CHOP"}
            for n in sorted(starts | ends)])
    return None


def examples_of(text: str, where: str):
    """(place, "WRONG", "PASSED OVER" or "", the design or None when it cannot be read) for each
    block of ``text`` with a word of a design in it. Passed over is what cannot go through the
    tools: code, a form to fill in, and what is read but is no design (a plan, a report)."""
    for m in FENCE.finditer(text):
        body = re.sub(r"^> ?", "", m["body"], flags=re.M) if m["quote"] else m["body"]
        if not DESIGN_WORDS.search(body):
            continue
        above = [x for x in text[:m.start()].splitlines() if x.strip(" >")][-1:] or [""]
        for remark, part in _parts(body):
            if not DESIGN_WORDS.search(part):
                continue
            wrong = "WRONG" if remark == "WRONG" or (not remark and "WRONG" in above[0]) else ""
            data = _data(part) if m["lang"] in ("", "json", "yaml") else {}
            design = _designs_in(data)
            if design is None and not wrong and (FORM.search(part) or data is not None):
                wrong = "PASSED OVER"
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
            f"{fence}yaml\noperators:\n  - name: \"n\"\n   bad\n{fence}\n"
            f"{fence}json\n{{\"name\": \"s\", \"type\": \"select\", \"family\": \"TOP\"}}\n{fence}\n"
            f"{fence}yaml\n- name: \"s\"\n  type: \"select\"\n  family: \"TOP\"\n{fence}\n"
            f"{fence}yaml\nplan:\n  operators: []\n{fence}\n"
            f"{fence}python\nbuild({{\"operators\": []}})\n{fence}\n")
    got = [(place.partition(":")[2].partition(" ")[2], wrong, design)
           for place, wrong, design in examples_of(text, "x")]
    assert got == [
        ("", "WRONG", {"connections": [{"from": "a", "to": "b"}], "operators": [
            {"name": "a", "type": "constant", "family": "CHOP"},
            {"name": "b", "type": "merge", "family": "CHOP"}]}),
        ("", "", {"operators": [{"name": "n", "type": "noiseTOP"}]}),
        ("CORRECT", "", {"table_data": {"t": [["a"]]},
                         "operators": [{"name": "t", "type": "table", "family": "DAT"}]}),
        ("WRONG", "WRONG", {"table_data": {"t": []},
                            "operators": [{"name": "t", "type": "table", "family": "DAT"}]}),
        ("", "PASSED OVER", None),
        ("", "", None),
        ("", "", {"operators": [{"name": "s", "type": "select", "family": "TOP"}]}),
        ("", "", {"operators": [{"name": "s", "type": "select", "family": "TOP"}]}),
        ("", "PASSED OVER", None),
        ("", "PASSED OVER", None),
    ]


def test_an_example_is_called_wrong_only_here():
    """"WRONG" over an example keeps it out of the test below, so the list is held."""
    called = sorted(place.partition(":")[0] for place, wrong, _ in _pages() if wrong == "WRONG")
    assert called == ["Agents/experts/td_designer/build.md",      # a table_data key of no operator
                      "Agents/experts/td_designer/build.md",      # what both tools answer to it
                      "Agents/experts/td_designer/build.md",      # table_data without headers
                      "Agents/experts/td_glsl_expert/build.md"]   # a shader under "parameters"


def test_a_block_is_passed_over_only_here():
    """A block with the words of a design that no test below sees: the list is held too, so a
    new example the reader cannot take is noticed."""
    over = sorted(place.partition(":")[0].removeprefix("Agents/experts/")
                  for place, wrong, _ in _pages() if wrong == "PASSED OVER")
    assert over == ["critic/build.md",              # a check, as Python
                    "network_builder/build.md",     # the call, with "..." for the design
                    "network_builder/build.md",     # a report of a build
                    "network_builder/plan.md",      # the form of a plan
                    "td_designer/plan.md",          # the form of a plan
                    "td_designer/self_improve.md",  # the form of a new pattern
                    "ui_expert/plan.md",            # the form of a plan
                    "ui_expert/plan.md"]            # a plan


def _all(design):
    """(operator, the operators beside it, the wires beside it) at every depth."""
    ops = [o for o in design.get("operators") or [] if isinstance(o, dict)]
    for op in ops:
        yield op, ops, design.get("connections") or []
        yield from _all(op)
    for box in design.get("containers") or []:
        yield box, design["containers"], design.get("connections") or []
        yield from _all(box)


def not_there(design) -> list[str]:
    """What an example of more than one operator leaves open, where the tools say nothing: an
    ``op('x')`` that is not in it, and an operator that only passes data on and gets none."""
    found = list(_all(design))
    if len(found) < 2:
        return []           # one operator, a part of the reader's own design
    names = {str(op.get("name")) for op, _, _ in found}
    said = [f"op('{path}') is not in the example"
            for path in re.findall(r"\bop\(\\*['\"]([^'\"\\]+)\\*['\"]\)", json.dumps(design))
            if path.strip("./").split("/")[0] not in names]
    for op, _, wires in found:
        kind = re.sub(r"(TOP|CHOP|SOP|POP|DAT|MAT|COMP)$", "", str(op.get("type"))).lower()
        wired = op.get("inputs") or any(
            str(w.get("to")).split("/")[0] == op["name"] for w in wires if isinstance(w, dict))
        given = {str(k).lower() for k in op.get("parameters") or {}}
        if kind in ("merge", "out", "null", "rename") and not wired:
            said.append(f"{op['name']}: nothing is wired into it")
        if kind == "select" and not wired and not given & {"top", "chops", "chop", "sop", "pop",
                                                           "dat", "mat"}:
            said.append(f"{op['name']}: selects from nothing")
    return said


def test_what_an_example_leaves_open_is_found():
    slider = {"name": "slider1", "type": "sliderCOMP"}
    geo = {"name": "geo1", "type": "geoCOMP",
           "parameters": {"tx": {"expr": "op('slider1').panel.u"}}}
    noise, out = {"name": "n", "type": "noiseCHOP"}, {"name": "out1", "type": "outCHOP"}
    select = {"name": "s", "type": "selectCHOP", "parameters": {"channames": "*"}}
    assert not_there({"operators": [geo, slider]}) == []
    assert not_there({"operators": [geo, noise]}) == ["op('slider1') is not in the example"]
    assert not_there({"operators": [geo]}) == []
    assert not_there({"operators": [noise, out], "connections": [{"from": "n", "to": "out1"}]}) == []
    assert not_there({"operators": [noise, dict(out, inputs=["n"])]}) == []
    assert not_there({"operators": [dict(slider, operators=[noise, out, select])]}) == [
        "out1: nothing is wired into it", "s: selects from nothing"]


@pytest.mark.parametrize("place, design", PAGE_EXAMPLES)
def test_a_printed_design_leaves_nothing_open(place, design):
    assert design is not None and not_there(design) == [], place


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


def _templates(node, where=""):
    """(place, design) of each ``network_json`` in the GLSL templates: an operator, or its
    ``uniforms`` alone. It gets the shader printed beside it, and what that shader reads."""
    if not isinstance(node, dict):
        return
    if isinstance(node.get("network_json"), dict):
        shader = node.get("shader_code") or node["shader_usage"]
        if "void main" not in shader:
            shader += "\nout vec4 fragColor;\nvoid main() { fragColor = vec4(1.0); }\n"
        op = {"name": "glsl1", "type": "glslTOP", **node["network_json"], "shader": shader}
        beside = [{"name": n, "type": "constant", "family": "CHOP"} for n in sorted(set(
            re.findall(r"op\('(\w+)'\)", json.dumps(node["network_json"]))))]
        wires = []
        if "sTD2DInputs[0]" in shader:
            beside.append({"name": "in_picture", "type": "noise", "family": "TOP"})
            wires.append({"from": "in_picture", "to": op["name"]})
        yield where, {"operators": [op, *beside], "connections": wires}
    for key, value in node.items():
        yield from _templates(value, f"{where}/{key}")


@pytest.mark.requires_kb
def test_the_designs_in_the_glsl_templates_build_as_printed(server, tmp_path):
    text = (AGENTS / "expertise" / "td_glsl_templates.yaml").read_text(encoding="utf-8")
    found = dict(_templates(yaml.safe_load(text)))
    assert len(found) >= 4 and text.count("network_json:") == len(found), sorted(found)
    faults = [f"{where}: {said}" for i, (where, design) in enumerate(found.items())
              for said in _said(server, design, tmp_path / str(i))]
    assert faults == []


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


# --- a panel with several widgets of the palette (ticket 316) ----------------------

# The words of ``align`` that lay the children out; ``none``, the default, does not.
LAID_OUT = {"horizlr", "horizrl", "verttb", "vertbt", "gridrows", "gridcols", "nodes"}


def _widgets():
    """The palette's components that are panels, by name (the folder ``UI``)."""
    listed = json.loads((REPO / "KB" / "palette_components.json").read_text(encoding="utf-8"))
    return {name for name, spec in listed["components"].items()
            if str(spec.get("tox_path")).replace("\\", "/").startswith("UI/")}


def panels_not_laid_out(node, where="", widgets=None):
    """The place of each panel in ``node`` that holds two or more palette widgets and has no
    ``align``. A build can neither place nor size such a widget and all of them are saved at
    the same place, so without it they lie on one another (read in 2025.33550). Read are a
    design (``operators``), a pattern (``children``) and a layout or a region of a plan, whose
    ``widgets`` can be names alone. A design's own top level is a network, not a panel."""
    widgets = _widgets() if widgets is None else widgets
    if isinstance(node, list):
        for i, item in enumerate(node):
            name = item.get("name", i) if isinstance(item, dict) else i
            yield from panels_not_laid_out(item, f"{where}/{name}", widgets)
        return
    if not isinstance(node, dict):
        return
    inside = [k for key in ("operators", "children") for k in node.get(key) or []
              if isinstance(k, dict) and k.get("palette") in widgets]
    if "regions" not in node and isinstance(node.get("widgets"), list):
        inside += node["widgets"]       # of a plan with regions, those are the panels
    values = node.get("parameters") if isinstance(node.get("parameters"), dict) else {}
    top = "name" not in node and "operators" in node
    given = {str(values.get("align")), str(node.get("align"))}
    if len(inside) > 1 and not top and not LAID_OUT & given:
        yield where
    for key, value in node.items():
        yield from panels_not_laid_out(value, f"{where}/{key}", widgets)


def test_a_panel_that_is_not_laid_out_is_found():
    two = [{"name": "a", "palette": "sliderVert"}, {"name": "b", "palette": "buttonToggle"}]

    def panel(kids=two, **more):
        return {"operators": [{"name": "ui", "type": "containerCOMP", "operators": kids, **more}]}

    def found(node):
        return list(panels_not_laid_out(node))

    assert found(panel()) == ["/operators/ui"]
    assert found(panel(parameters={"w": 800, "align": "none"})) == ["/operators/ui"]
    assert found(panel(parameters={"align": "verttb"})) == []
    assert found(panel(kids=two[:1])) == []
    assert found(panel(kids=[two[0], {"name": "n", "palette": "audioAnalysis"}])) == []
    assert found({"operators": two}) == []                      # a network, not a panel
    assert found({"p": {"hierarchy": [{"name": "c", "children": two}]}}) == ["/p/hierarchy/c"]
    assert found({"mixer": {"widgets": two}}) == ["/mixer"]
    assert found({"mixer": {"align": "horizlr", "widgets": two}}) == []
    plan = {"regions": [{"name": "fx", "widgets": ["a", "b"]}], "widgets": two}
    assert found({"ui_plan": plan}) == ["/ui_plan/regions/fx"]


def test_every_printed_panel_with_several_widgets_is_laid_out():
    read, found = 0, []
    for path in sorted(AGENTS.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        for m in FENCE.finditer(text):
            data = _data(re.sub(r"^> ?", "", m["body"], flags=re.M)) \
                if m["lang"] in ("", "json", "yaml") else None
            line = text[:m.start()].count("\n") + 1
            read += "sliderVert" in json.dumps(data, default=str)
            found += [f"{_name(path)}:{line}{at}" for at in panels_not_laid_out(data)]
    for path in sorted((AGENTS / "expertise").glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        read += "sliderVert" in json.dumps(data, default=str)
        found += [f"{_name(path)}{at}" for at in panels_not_laid_out(data)]
    assert read >= 7, "the reader has gone quiet: did the pages change their form?"
    assert found == [], "its widgets lie on one another; give the panel \"align\""
