"""The checked TouchDesigner facts of tickets 05 and 42 to 47 reach what an agent reads.

HERMETIC: the notes and recipes are read from kb_build/, the names they use are
checked against the tracked measurement of the build the KB follows
(corrections_data/measured_names_*.txt), and the answers come from the MCP tools
over a small registry made here. No KB, no ML deps, nothing from the main tree.

WHY. The build matches a note to its operator by exact name and says nothing when
none matches, so a note with a mistyped operator or parameter never reaches the KB
and no build log shows it.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import re
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO / "kb_build"), str(REPO / "MCP" / "server_core"), str(REPO / "MCP" / "engine")):
    if p not in sys.path:
        sys.path.insert(0, p)

import common as C  # noqa: E402
import corrections  # noqa: E402
import ingest_concepts  # noqa: E402
import ingest_python  # noqa: E402
import ingest_recipes  # noqa: E402
import machine_menus  # noqa: E402
from core import menu_rule  # noqa: E402

CENSUS = REPO / "eval" / "ground_truth" / "td_census.json"


@pytest.fixture(scope="module")
def names():
    """({operator: its parameter names}, {operator: {parameter: its menu, as menu_rule reads
    one}}) as measured on the TouchDesigner build of the census. A menu TouchDesigner fills from
    the machine has no words in the tracked data (machine_menus.py), so none can reach a message
    here."""
    data, params = corrections.load(C.source_td_build(CENSUS))
    menus = {op: {code: {"type": "menu", "menuNames": words, "menuLabels": labels}
                  for code, (words, labels) in m.items()}
             for op, m in corrections.measured_menus(data, params).items()}
    for op, c in data["operators"].items():
        for code, old in c.get("former_words", {}).items():
            menus[op][code]["former_words"] = old
    for op, codes in params.items():
        for code in codes & machine_menus.NAMES:
            menus[op].setdefault(code, {})[machine_menus.MARK] = True
    for key, mark in (("machine_menus", machine_menus.MARK),
                      (corrections.ANY_WORD, corrections.ANY_WORD)):
        for op, codes in data[key].items():
            for code in codes:
                menus[op].setdefault(code, {})[mark] = True
    return params, menus


# --- every note names something real ---------------------------------------------
# What a text writes like a name and is none. One line per reason; a line that no text needs
# any more fails test_the_allow_list_holds_nothing_unused.
NOT_NAMES = {
    "a channel a CHOP makes": "chan1 ready1 segment_pulse timer_active timer_fraction "
                              "timer_fraction0 timer_frames timer_pulse",
    "a node's name in an example": "ann annotate1 geo1 mat null1 spot1 torus1",
    "a node inside the palette's Lister": "lister out_selected",
    "a column of a TreeLister's table": "path",
    "a GLSL type or layout": "float3 local_size std430",
    "an argument of a Python method": "force fraction includeUtility",
    "a word of a search pattern": "or",
    "an old name TouchDesigner still accepts": "sizex",
    "plain English one letter from a menu word":
        "about constant found ignored input inputs modes named rendered script sound with",
    "plain English one letter from a parameter":
        "alone callback clamps close colour cycles driven emit initializes instances justify "
        "light materials mode offset panel passes renders reset size starts",
}


ALLOWED = frozenset(" ".join(NOT_NAMES.values()).split())

OPERATOR = re.compile(r"(?:[A-Z0-9][\w-]*|in|to|from)(?: (?:[A-Z0-9][\w-]*|in|to|from))* "
                      r"(?:CHOP|COMP|DAT|MAT|POP|SOP|TOP)\b")
VALUE = re.compile(r"""\b([A-Za-z]\w*)=(?:'([^']*)'|(\w+))?""")             # cyclic='no', cyclic=no
QUOTED = re.compile(r"""(?<!\w)(['"`])([a-z][a-z0-9_]*)\1(?!\w)""")       # 'replace', `gain`
BARE = re.compile(r"(?<![\w.])[a-z][a-z0-9_]*(?![\w(])")                  # gain; not .gain, gain(
SENTENCE = re.compile(r"(?<=[.;!?])\s+")
NEXT = r"(?:, (?:or |and )?| or | and )"
LIST = re.compile(rf"{BARE.pattern}(?:{NEXT}{BARE.pattern})+")            # reinit, restart or none


def operators_named(text: str, params: dict) -> set[str]:
    """The operators a text names in full, each by its longest name ('Use a Null CHOP',
    'POP to CHOP', 'Environment Light COMP' and not also 'Light COMP')."""
    phrases = [m[0].split() for m in OPERATOR.finditer(text)]
    names = (next((n for k in range(len(p)) if (n := " ".join(p[k:])) in params), None)
             for p in phrases)
    return {n for n in names if n}


def one_letter_apart(a: str, b: str) -> bool:
    """One letter added, dropped or changed, or two neighbours swapped."""
    if len(a) == len(b):
        d = [k for k in range(len(a)) if a[k] != b[k]]
        return len(d) == 1 or (len(d) == 2 and d[1] == d[0] + 1
                               and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]])
    short, long = sorted((a, b), key=len)
    if len(long) - len(short) > 1:
        return False
    return any(long[:k] + long[k + 1:] == short for k in range(len(long)))


def takes_any_word(menu: dict) -> bool:
    return menu_rule.why_silent(menu) in (menu_rule.MACHINE, menu_rule.ANY_WORD)


def closest(menu: dict, word: str) -> str:
    likely = menu_rule.judge(menu, word).candidates
    return f"; closest: {', '.join(likely)}" if likely else ""


def is_known(menu: dict, word: str) -> bool:
    """A word of the menu, the label of one, or an old word TouchDesigner still accepts."""
    verdict = menu_rule.judge(menu, word)
    return verdict.kind == menu_rule.ACCEPT or verdict.why in (menu_rule.OLD_WORD, menu_rule.LABEL)


def text_problems(label, ops, text, names, allowed=ALLOWED, param=None) -> list[str]:
    """The parameters and menu words in ``text`` that do not exist, sentence by sentence. The
    parameters and menus that count are those of the operators the text is keyed to and of
    those it names in full. A sentence's own menus are those whose parameter it names, and that
    of ``param``, the parameter the whole text is keyed to. Rules 2 to 4 are for lowercase words.

    1. ``name=word`` and ``name='word'``: the name is a parameter, and the word one of its
       menu words where it is a menu.
    2. A quoted or backticked word is a parameter or a menu word: one of the sentence's own
       menus where it has any (a label or an old word will do), else of any of the operators'.
    3. A bare word is one of the two when it has a digit or an underscore. Without them it is
       a problem only when it is one letter from a parameter or a menu word of five letters or
       more; a final s too many or too few is no misspelling.
    4. Where a sentence lists bare words and two or more are of one of its own menus, all are.

    A menu that keeps any word, or that TouchDesigner fills from the machine, judges nothing: a
    sentence that names one is checked only for ``name=`` and for a bare word one letter from
    a parameter. What this cannot catch is in kb_build/README.md, "Checked facts". A number may
    be any block of a sequence (vec3name is checked as vec0name)."""
    params, menus = names
    ops = {o for o in ops if o in params} | operators_named(text, params)
    codes = set().union(*(params[o] for o in ops))
    words = {w for o in ops for menu in menus[o].values() for w in menu.get("menuNames", ())}
    judged = {w for o in ops for menu in menus[o].values() if not takes_any_word(menu)
              for w in menu["menuNames"]}
    long_codes, long_words = ([w for w in sorted(ws) if len(w) >= 5] for ws in (codes, judged))

    def code_of(token):
        return next((c for c in (token, re.sub(r"\d+", "0", token, count=1)) if c in codes), None)

    bad = {}        # the word: what is wrong with it
    for sentence in SENTENCE.split(text):
        named = {code_of(t) for t in BARE.findall(sentence)} | {param}
        own = {f"{o} {c}": menus[o][c] for o in sorted(ops) for c in named if c in menus[o]}
        any_word = any(map(takes_any_word, own.values()))
        for name, quoted, plain in VALUE.findall(sentence):
            code, word = code_of(name), quoted or plain
            if code is None:
                if name not in allowed:
                    bad.setdefault(name, f"no parameter `{name}`")
            elif word:
                menu = [menus[o][code] for o in ops if code in menus[o]]
                if menu and not any(takes_any_word(m) or word in m["menuNames"] for m in menu):
                    bad.setdefault(word, f"`{word}` is no menu word of {name}"
                                         f"{closest(menu[0], word)}")
        sentence = VALUE.sub(" ", sentence)
        for _, token in QUOTED.findall(sentence):
            if code_of(token) or token in allowed or any_word:
                continue
            if own and not any(is_known(m, token) for m in own.values()):
                code, menu = next(iter(own.items()))
                bad.setdefault(token, f"`{token}` is no menu word of {code}{closest(menu, token)}")
            elif not own and token not in words:
                bad.setdefault(token, f"`{token}` is no parameter and no menu word")
        sentence = QUOTED.sub(" ", sentence)
        for run in LIST.findall(sentence) if own and not any_word else ():
            listed = [t for t in re.split(NEXT, run) if t not in allowed]
            for code, menu in own.items():
                if sum(t in menu["menuNames"] for t in listed) >= 2:
                    for t in listed:
                        if not (code_of(t) or is_known(menu, t)):
                            bad.setdefault(t, f"`{t}` is listed with words of {code} and is none"
                                              f"{closest(menu, t)}")
        for token in BARE.findall(sentence):
            if code_of(token) or token in words or token in allowed or token in bad:
                continue
            if re.search(r"[0-9_]", token):
                if not any_word:
                    bad[token] = f"`{token}` is no parameter and no menu word"
                continue
            near = [f"parameter {c}" for c in long_codes if one_letter_apart(token, c)]
            if not (near or any_word):
                near = [f"menu word {w}" for w in long_words if one_letter_apart(token, w)
                        and w + "s" != token and token + "s" != w]
            if near:
                bad[token] = f"`{token}` is one letter from the {near[0]}"
    return [f"{label}: {b}" for b in bad.values()]


def note_texts():
    """(label, the operators and the parameter it is keyed to, text) of all the build adds in
    words of its own."""
    for (_, name), text in C.OP_SUMMARY_NOTES.items():
        yield f"note on {name}", [name], None, text
    for (_, name, code), text in C.PARAM_RULES.items():
        yield f"rule on {name}.{code}", [name], code, text
    for r in ingest_recipes.RECIPES:
        yield f"recipe {r['id']}", r["ops"], None, r["text"]
    for term, text in ingest_concepts.CONCEPT_NOTES.items():
        yield f"concept {term}", [], None, text
    for name, text in ingest_python.CALLBACK_FIXES.items():
        yield f"callback {name}", [], None, text
    for _, text in C.SUMMARY_FIXES:
        yield f"summary fix {text[:30]!r}", [], None, text


def key_problems(summary_notes: dict, param_rules: dict, recipes: list, names) -> list[str]:
    """The notes the build would drop: keyed to an operator or a parameter that does not
    exist. And the recipes that list an operator that does not."""
    params, _ = names
    real = {(name.rsplit(" ", 1)[-1], name) for name in params}
    bad = [f"note on {fam} {name!r}: no such operator"
           for fam, name in summary_notes if (fam, name) not in real]
    for fam, name, code in param_rules:
        if (fam, name) not in real:
            bad.append(f"rule on {fam} {name!r}: no such operator")
        elif code not in params[name]:
            bad.append(f"rule on {name}: no parameter {code}")
    return bad + [f"recipe {r['id']}: no such operator {o!r}"
                  for r in recipes for o in r["ops"] if o not in params]


def test_every_note_and_recipe_is_keyed_to_something_real(names):
    assert key_problems(C.OP_SUMMARY_NOTES, C.PARAM_RULES, ingest_recipes.RECIPES, names) == []


@pytest.mark.parametrize("notes, rules, recipes", [
    ({("CHOP", "Look Up CHOP"): "NOTE: x"}, {}, []),
    ({("TOP", "Lookup CHOP"): "NOTE: x"}, {}, []),
    ({}, {("CHOP", "Null CHOP", "cooktypes"): "x"}, []),
    ({}, {("CHOP", "Null Chop", "cooktype"): "x"}, []),
    ({}, {}, [{"id": "made_up", "ops": ["Null CHOP", "Nul CHOP"]}]),
])
def test_a_key_the_build_would_drop_is_caught(notes, rules, recipes, names):
    assert len(key_problems(notes, rules, recipes, names)) == 1


def test_every_name_and_menu_word_in_the_texts_is_real(names):
    assert [p for label, ops, param, text in note_texts()
            for p in text_problems(label, ops, text, names, param=param)] == []


def test_the_allow_list_holds_nothing_unused(names):
    needed = " ".join(p for label, ops, param, text in note_texts()
                      for p in text_problems(label, ops, text, names, frozenset(), param))
    assert [w for words in NOT_NAMES.values() for w in words.split()
            if f"`{w}`" not in needed] == []


@pytest.mark.parametrize("op, text, wrong", [
    # name='word': the name, then the word
    ("Lookup CHOP", "Set cycle='no'.", "cycle"),
    ("Lookup CHOP", "Set Cyclic='no'.", "Cyclic"),
    ("Lookup CHOP", "Set cyclic='never'.", "never"),
    ("Null CHOP", "With cooktype='sometimes' it cooks.", "sometimes"),
    ("Null CHOP", "With cooktype=selectiv it cooks.", "selectiv"),
    ("Null CHOP", "Set cooktype=1.", "1"),
    # a quoted word on its own
    ("Math Combine POP", "Operations 'abs' and 'ifelze' help.", "ifelze"),
    ("Null CHOP", "Set `cooktipe` first.", "cooktipe"),
    ("Null CHOP", 'Set "cooktipe" first.', "cooktipe"),
    # a bare word: a digit, an underscore, or one letter from a parameter
    ("Lookup CHOP", "index9 sets the range.", "index9"),
    ("Math Combine POP", "comb0resultz names it.", "comb0resultz"),
    ("Null CHOP", "Set cook_type first.", "cook_type"),
    ("Math CHOP", "Add preoffs first.", "preoffs"),
    ("Math CHOP", "Add peroff first.", "peroff"),
    ("Timer CHOP", "Keep defrpars on.", "defrpars"),
    # the parameters of an operator the text names in full count, others do not
    ("Null CHOP", "Its chanop='len' adds.", "chanop"),
    ("Environment Light COMP", "Turn 'attenuated' on.", "attenuated"),
    # with no operator named, a quoted word must be allowed by name
    (None, "Give 'cooktype' a word.", "cooktype"),
    # a menu word written bare (ticket 131): one letter from a menu word, wherever it stands
    ("Timer CHOP", "At the end it does restartnoinnit.", "restartnoinnit"),
    ("Timer CHOP", "The donothng choice stops it there.", "donothng"),
    ("Feedback TOP", "Keep the loop at rgba16flaot.", "rgba16flaot"),
    # in a list of the words of a menu the sentence names, however short or far off
    ("Timer CHOP", "ondone is one of these: donothing, reinti, restart or restartnoinit.", "reinti"),
    ("Composite TOP", "The operand menu selects the mode (over, ad, multiply).", "ad"),
    ("Composite TOP", "The operand menu selects the mode (over, darker, multiply).", "darker"),
    # a quoted word beside the name of a menu, but of another menu of the operator
    ("Timer CHOP", "Give ondone the word 'sequential'.", "sequential"),
    # a menu that keeps any word silences its own sentence, not the next one
    ("Camera COMP", "Set lookup first. Then give it 'anything'.", "anything"),
])
def test_a_wrong_name_or_menu_word_is_caught(op, text, wrong, names):
    problems = text_problems("made up", [op] if op else [], text, names)
    assert len(problems) == 1 and f"`{wrong}`" in problems[0]


@pytest.mark.parametrize("op, text", [
    ("Lookup CHOP", "index1 and index2 set the range; cyclic='no'."),
    ("Null CHOP", "Set `cooktype` to 'selective', or cooktype=selective."),
    ("Null CHOP", "Wire a Math CHOP first: chanop='len', then preoff."),
    ("GLSL TOP", "vec0name and vec7name name uniforms."),           # any block of a sequence
    ("Geometry COMP", "Set material='./mat1' and call onInitialize()."),    # not a menu
    ("Timer CHOP", "ondone is one of these: donothing, reinit, restart or restartnoinit."),
    ("Timer CHOP", "Of ondone, reinit, restart and reset one is no word of the menu."),
    ("Timer CHOP", "A sample in one frame, two samples in two frames."),    # one or many
    # two operators have a menu of that name: a word of either will do
    ("Delete CHOP", "Its discard takes 'scoped', that of a Trim CHOP 'interior'."),
    # an old word TouchDesigner still accepts, and a label
    ("Render TOP", "For antialias the old word 'aa8mid' still loads."),
    ("LFO CHOP", "Its wavetype 'sine' swings."),
    # a menu that keeps any word, and one TouchDesigner fills from the machine
    ("Evaluate DAT", "Set output='anything'."),
    ("Evaluate DAT", "Its output may be 'anything'."),
    ("Camera COMP", "The lookup menu takes 'anything' and perspectiv."),
    ("Text TOP", "Its font may be 'anything'."),
])
def test_a_right_text_passes(op, text, names):
    assert text_problems("made up", [op], text, names) == []


def test_a_wrong_word_is_reported_with_the_closest_listed_one(names):
    """A text with a parameter beside it is keyed to that one, as a rule in PARAM_RULES is."""
    for text, param, problem in [
            ("Set ondone='reinti'.", None, "is no menu word of ondone; closest: reinit"),
            ("Give ondone the word 'reinti'.", None,
             "is no menu word of Timer CHOP ondone; closest: reinit"),
            ("Give it 'reinti'.", "ondone",
             "is no menu word of Timer CHOP ondone; closest: reinit"),
            ("Of restart, reinti and donothing take one.", "ondone",
             "is listed with words of Timer CHOP ondone and is none; closest: reinit"),
            ("It does a reinti.", None, "is one letter from the menu word reinit")]:
        assert text_problems("made up", ["Timer CHOP"], text, names, param=param) == [
            f"made up: `reinti` {problem}"]


# --- the notes reach get_operator_info and get_parameter_detail --------------------
@pytest.fixture(scope="module")
def ask(tmp_path_factory):
    """Call an MCP lookup over a registry the build's own function wrote its notes to."""
    import mcp_server as srv
    import unified_graph_query as ugq

    params: dict[tuple[str, str], set[str]] = {k: set() for k in C.OP_SUMMARY_NOTES}
    for fam, name, code in C.PARAM_RULES:
        params.setdefault((fam, name), set()).add(code)
    ops = [{"name": name, "family": fam, "summary": f"What the {name} does.",
            "parameters": [{"code": c, "type": "string", "description": "Its help text."}
                           for c in sorted(codes)]}
           for (fam, name), codes in params.items()]
    C.enrich_param_rules(ops)
    folder = tmp_path_factory.mktemp("registry")
    (folder / "operators.json").write_text(json.dumps({"operators": ops}), encoding="utf-8")
    # A graph file without a receipt loads as an empty graph: only the documentation
    # lookup is under test.
    (folder / "graph.gpickle").write_bytes(b"no receipt")
    with contextlib.redirect_stdout(io.StringIO()):
        kg = ugq.UnifiedGraphQuery(graphrag_json_path=str(folder / "none.json"),
                                   enhanced_graph_path=str(folder / "graph.gpickle"),
                                   enriched_wiki_path=str(folder / "operators.json"))

    def call(tool, **args):
        with pytest.MonkeyPatch.context() as mp, contextlib.redirect_stdout(io.StringIO()):
            mp.setattr(srv, "knowledge_graph", kg)
            return json.loads(asyncio.run(srv._dispatch_tool(tool, args))[0].text)
    return call


@pytest.mark.parametrize("fam, name", C.OP_SUMMARY_NOTES)
def test_a_note_is_in_the_operators_answer(ask, fam, name):
    summary = ask("get_operator_info", operator_name=name)["summary"]
    assert summary == f"What the {name} does. {C.OP_SUMMARY_NOTES[(fam, name)]}"


@pytest.mark.parametrize("fam, name, code", C.PARAM_RULES)
def test_a_rule_is_in_the_parameters_answer(ask, fam, name, code):
    detail = ask("get_parameter_detail", operator_name=name, parameter_name=code)
    assert detail["description"] == f"Its help text. {C.PARAM_RULES[(fam, name, code)]}"


# --- which facts, so none is lost in a later edit ----------------------------------
@pytest.mark.parametrize("name, parts", [
    ("Lookup CHOP", ["index1 and index2", "cyclic='no'"]),
    ("Math CHOP", ["(input + preoff) * gain + postoff", "chanop='len'"]),
    ("Function CHOP", ["Input 0 is the y value (atan2) or the base (pow)"]),
    ("Expression CHOP", ["every sample in Python"]),
    ("Timer CHOP", ["segdat", "deferpars", "ondone", "onInitialize", "pulsing the next one's start"]),
    ("Feedback CHOP", ["no channels", "seed the loop"]),
    ("GLSL TOP", ["sTD3DInputs", "not by wire number", "TDImageStoreOutput()"]),
    ("GLSL Multi TOP", ["sTD3DInputs", "not by wire number", "TDImageStoreOutput()"]),
    ("GLSL MAT", ["need no declaration", "uTDMats[]", "TDEnvLightingPBR()"]),
    ("PBR MAT", ["Never pulse outputshader from a script"]),
    ("Phong MAT", ["Never pulse outputshader from a script"]),
    ("Script TOP", ["copyNumpyArray()", "locked", "modoutsidecook"]),
    ("Annotate COMP", ["nodeWidth", "findChildren(includeUtility=True)"]),
    ("Geometry COMP", ["torus1", "a Torus POP on 2025.33550", "render and display off"]),
    # tickets 42 to 47
    ("Timer CHOP", ["already ready before any pulse", "second input", "lastCycle() is a method",
                    "goTo(fraction=0.5) acts inside the same script"]),
    ("GLSL MAT", ["TDTexCoord(0) gives no texture coordinates", "TDTexAttrib_Tex(0)", "<name>_vertex"]),
    ("PBR MAT", ["almost black", "Set metallic to 0 for a non-metal", "a third as bright as a Phong MAT"]),
    ("Delete POP", ["attr0func='lt'", "x below 0"]),
    ("Particle POP", ["PartVel and PartForce (float3)", "stands still and reports nothing"]),
    ("Feedback POP", ["stands still and reports nothing", "one removed stays"]),
    ("GLSL POP", ["a stub that writes nothing", "no attribute appears and the writes are lost"]),
    ("GLSL POP", ["P is a float3", "no TDTime and no TDNumPts()", "count with TDNumElements()",
                 "cannot change previously set size"]),  # ticket 94
    ("GLSL TOP", ["its own out vec4 fragColor; line", "undeclared identifier"]),  # ticket 94
    ("Point Sprite MAT", ["point primitives of a POP", "PointScale"]),
    ("Depth MAT", ["hides only what is drawn after it", "larger draws earlier"]),
    ("Render TOP", ["no tone mapping or exposure parameter"]),
])
def test_the_operator_facts(ask, name, parts):
    summary = ask("get_operator_info", operator_name=name)["summary"]
    assert [p for p in parts if p not in summary] == []


@pytest.mark.parametrize("name, code, part", [
    ("Shuffle CHOP", "method", "even and odd samples"),
    ("POP to CHOP", "downloadtype", "The POP itself (points(), bounds(), numPoints()) is never behind"),
    ("Null CHOP", "cooktype", "The chain above it still cooks"),
    ("Feedback TOP", "format", "clamps without a warning"),
    ("GLSL Multi TOP", "npasses", "previous output as input 0"),
    ("GLSL POP", "npasses", "with prevpassoutput on and also off"),
    ("PBR MAT", "outputshader", "Never pulse"),
    ("Phong MAT", "outputshader", "Never pulse"),
    *((m, c, "only with blending on") for m, c in [
        ("Constant MAT", "alpha"), ("Point Sprite MAT", "alpha"), ("Wireframe MAT", "alpha"),
        ("PBR MAT", "alphafront"), ("Phong MAT", "alphafront")]),
    ("Text DAT", "language", "starts at language='text'"),
    ("CHOP Execute DAT", "fromop", "that is chop. fromop and executeloc affect Tscript only"),
    ("DAT Execute DAT", "fromop", "that is dat. fromop and executeloc affect Tscript only"),
    ("OP Execute DAT", "fromop", "that is op. fromop and executeloc affect Tscript only"),
    ("Parameter Execute DAT", "fromop", "that is op. fromop and executeloc affect Tscript only"),
    ("Panel Execute DAT", "fromop", "that is panels. fromop and executeloc affect Tscript only"),
    ("Execute DAT", "fromop", "fromop and executeloc affect Tscript only"),
    # ticket 42
    ("Geometry COMP", "instanceop", "Correction: not only a CHOP or DAT."),
    ("Geometry COMP", "instanceop", "one copy is drawn and nothing is reported"),
    ("Geometry COMP", "instancetx", "sits at the origin, with no warning"),
    ("Geometry COMP", "instancefirstrow", "the header row counts as data"),
    ("Geometry COMP", "instancecountmode", "must have the same length"),
    ("Geometry COMP", "numinstances", "Above it the COMP errors and draws nothing"),
    ("Geometry COMP", "instancecolormode", "with 'replace' too (seen with a Constant MAT)"),
    ("LFO CHOP", "timeslice", "it gives one sample"),
    ("Noise CHOP", "channelname", "10 seconds long (600 samples at 60 fps)"),
    # ticket 43
    ("GLSL POP", "outputattrs", "Create Attributes page can be written without being listed here"),
    ("GLSL POP", "outputattrs", "Selecting a name does not make the attribute"),  # ticket 94
    ("GLSL POP", "initoutputattrs", "keeps what its buffer held"),
    ("GLSL POP", "const0value", "recompiles the shader"),
    ("GLSL Copy POP", "ptcomputedat", "TDCopyIndex() still counts"),
    ("Sphere POP", "texture", "puts Tex on the vertices"),
    ("Point Generator POP", "createpointprim", "its own point primitive"),
    ("Particle POP", "birthrate", "where particles start, not how many are born"),
    ("Particle POP", "maxparticles", "A hard limit without a warning"),
    ("Particle POP", "initializepulse", "holds 0 points and waits for startpulse"),
    ("Feedback POP", "initializepulse", "its output is its input"),
    ("Force Radial POP", "radial", "already pushes particles away"),
    ("Force Radial POP", "globforcemult", "0 by default"),
    ("Force Radial POP", "windspeedmult", "0 by default"),
    ("Attribute POP", "notificationifexists", "warns every frame"),
    ("Math Mix POP", "comb0oper", "the order of setting them does not matter"),
    ("Math Combine POP", "comb0oper", "the order of setting them does not matter"),
    ("Rectangle POP", "sizeu", "old name sizex still sets it from a script on 2025.33550"),
    # ticket 44
    ("PBR MAT", "normalmap", "the Render TOP, not this MAT, shows a warning"),
    ("Environment Light COMP", "envlightmap", "adds nothing at all (seen with a PBR MAT)"),
    ("Light COMP", "attenuated", "turning it on was not tried"),
    ("GLSL MAT", "vec0name", "an undefined value, not 0"),
    ("GLSL MAT", "sampler0name", "Declare it in the shader too"),
    # ticket 45
    ("Timer CHOP", "initialize", "called again that many frames later"),
    ("Timer CHOP", "start", "on the frame onInitialize returns 0 the order is"),
    ("Timer CHOP", "start", "From ready it does not call onInitialize, so a reset placed there"),
    ("Timer CHOP", "callbacks", "once per elapsed frame"),
    ("Timer CHOP", "delay", "whileTimerActive is not called"),
    ("Timer CHOP", "outtimerpulse", "not at the end of the length"),
    ("Timer CHOP", "outcycle", "leaves cycles at 0"),
    ("Timer CHOP", "gotodone", "On a timer that does not cycle"),
    ("Timer CHOP", "cycle", "onCycleStart is never called for the first cycle"),
    ("Timer CHOP", "cycleendalert", "alertDone is True only"),
    ("Timer CHOP", "ondone", "loops every 11 frames"),
    ("Timer CHOP", "deferpars", "calls onInitialize although the run goes on"),
    ("Timer CHOP", "play", "only the running count"),
    ("Timer CHOP", "channelcolumns", "segment.custom gives 0.0"),
    ("Timer CHOP", "segmethod", "ends in the segment's index"),
    ("Timer CHOP", "lengthtype", "Only gotodone ends the timer"),
    # ticket 46
    *((comp, code, part) for comp in ("Base COMP", "Container COMP", "Geometry COMP", "Widget COMP")
      for code, part in [("ext0object", "Keep this parameter in constant mode"),
                         ("reinitextensions", "everything kept on self is lost"),
                         ("iop0op", "write './name' for an operator inside")]),
])
def test_the_parameter_facts(ask, name, code, part):
    assert part in ask("get_parameter_detail", operator_name=name, parameter_name=code)["description"]


def test_the_delete_pop_is_not_blamed_for_stale_reads():
    """Ticket 43 F9: its counts are right in the same script; the POP to CHOP lags."""
    assert "stale" not in C.OP_SUMMARY_NOTES.get(("POP", "Delete POP"), "")


@pytest.mark.parametrize("fam, name, wiki, right", [  # ticket 44 F7, F8
    ("SOP", "Material SOP",
     "Note: The Material parameter in Object Components will override material attributes "
     "assigned to geometry using the Material SOP .", "the Material SOP wins"),
    ("TOP", "Render TOP", "The Geometry object needs to have a Material assigned to it.",
     "drawn with a built-in lit white one"),
    ("COMP", "Geometry COMP",
     "Every Geometry component needs a Material ( MAT ) operator to apply to the surface.",
     "with none it is drawn with a built-in lit white one"),
])
def test_a_wrong_sentence_about_materials_is_replaced(fam, name, wiki, right):
    ops = [{"family": fam, "name": name, "summary": wiki}]
    C.enrich_param_rules(ops)
    assert right in ops[0]["summary"]
    assert not re.search(r"\bneeds\b|will override", ops[0]["summary"])


def test_the_corpus_callback_that_never_fires_is_corrected():
    """Ticket 46 F25: TouchDesigner does not call an extension's onParValueChange."""
    corpus = {"onParValueChange": {"description": "Fires when Extension parameter changes.",
                                   "signature": "onParValueChange(par, prev)"},
              "onPulse": {"description": "Fires on a pulse."}}
    rows = {r["meta"]["callback"]: r["text"] for r in ingest_python.callback_rows(corpus)}
    assert "Fires when" not in rows["onParValueChange"]
    assert "Parameter Execute DAT inside the component" in rows["onParValueChange"]
    assert rows["onPulse"] == "Callback onPulse: Fires on a pulse."
    with pytest.raises(ValueError, match="onParValueChange"):
        ingest_python.callback_rows({"onPulse": {}})


def test_an_empty_callback_corpus(monkeypatch):
    """It gives no rows, as before; while a correction waits for its callback it stops the
    build, or the correction would be dropped without a word."""
    with pytest.raises(ValueError, match="onParValueChange"):
        ingest_python.callback_rows({})
    monkeypatch.setattr(ingest_python, "CALLBACK_FIXES", {})
    assert ingest_python.callback_rows({}) == []


# --- recipes and concepts: the row's text is what search embeds and indexes --------
@pytest.mark.parametrize("rid, job, parts", [
    ("render_pop_in_geometry", "Render a POP in a Geometry COMP",
     ["render flag", "render and display off", "material='./mat'"]),
    ("instance_from_pop", "Instance geometry straight from a POP",
     ["instanceop at the Null POP", "'P(0)'", "'P(1)'", "'P(2)'"]),
    ("component_inputs", "Give a component inputs",
     ["no input connectors until an In operator", "connectorder", "nothing is wired from outside"]),
    ("feedback_loop_3d", "Feedback loop on a 3D texture",
     ["outputs 2D", "Wire the 3D source into the Feedback TOP"]),
    ("glsl_mat_one_dat", "Write a GLSL Material in one DAT",
     ["TD_VERTEX_SHADER", "TD_PIXEL_SHADER", "both vdat and pdat"]),
    ("pop_motion_math_combine", "Move POP points without a shader",
     ["'abs'", "'sign'", "'ifelse'", "_StepSeconds"]),
    # tickets 42 to 47
    ("instance_sources", "What can drive instancing",
     ["header words", "r g b a", "'P(0)'", "all sources must then have the same length"]),
    ("instance_from_top", "Drive instances from a TOP", ["format='rgba32float'", "clamps to 0 to 1"]),
    ("instance_textures", "Give each instance its own texture", ["instancetexs", "instancetexindex"]),
    ("instance_custom_data_glsl", "Send custom per-instance data",
     ["instance0customx", "TDInstanceCustomAttrib0()", "TDInstanceID()"]),
    ("particle_pop_system", "Particle system with a Particle POP",
     ["targetpop", "notificationifexists='ignore'", "only while something cooks the Null"]),
    ("feedback_pop_loop", "Move points step by step", ["targetpop", "0.01 per frame"]),
    ("render_pop_points", "Render the points of a POP",
     ["points without any draw nothing", "surftype='points'", "PointScale"]),
    ("lit_pbr_scene", "Light a scene with PBR materials", ["envlightmap", "Even at metallic 0", "dimmer"]),
    ("black_render_causes", "Black or empty render", ["No light", "Render flag off", "no primitives"]),
    ("texture_a_pop", "Put a texture on a POP",
     ["Tex need not move to the vertices", "tang='alwayscompute'", "TDTexAttrib_Tex(0)"]),
    ("additive_blending", "Additive blending on a material", ["turn blending on", "destblend='one'"]),
    ("cast_shadows", "Cast shadows in a Render TOP", ["shadowtype='hard2d'", "shadowcasters"]),
    ("glsl_material_pbr", "Write a GLSL Material (GLSL MAT) with PBR lighting",
     ["TD_NUM_LIGHTS", "TD_NUM_ENV_LIGHTS", "camInverse[3].xyz"]),
    ("render_pop_in_geometry", "Render a POP in a Geometry COMP", ["There is no Material POP"]),
    ("timed_sequence_table", "A timed sequence from a table",
     ["segmethod='serial'", "channelcolumns", "onTimerPulse at the end of that delay"]),
    ("extension_component", "A component driven by an extension",
     ["op('./MyExt').module.MyExt(me)", "Parameter Execute DAT", "scriptErrors()"]),
    ("list_ui_which_component", "List or table UI", ["loadTox(app.paletteFolder", "loadTox gives a Base COMP", "no extension"]),
    ("lister_data", "Feed rows to a Lister",
     ["inside the loaded Base COMP", "Rawdata", "onGetRawData(info)", "case counts", "justify CENTERLEFT or CENTER"]),
    ("lister_sort_filter_select", "Sort, filter and select in a Lister",
     ["inside the loaded Base COMP", "column numbers from 0", "A column name does nothing",
      "float not tried"]),
    ("lister_callbacks_and_edits", "Lister callbacks", ["inside the loaded Base COMP", "Advancedcallbacks", "Autosyncinputtable"]),
    ("tree_lister", "Show a table as a tree", ["lowercase path column", "on the inner treeLister Container COMP", "OpenToPath(path)"]),
    ("tree_lister_json", "Show JSON as a tree",
     ["set Inputmode to JSON", "Callbacks_Only", "a tuple with one key per level", "ExpandAll() raised KeyError"]),
    # ticket 25's salvaged line, its KB home (ticket 133, item 7)
    ("speed_control_smooth", "A speed control that changes smoothly",
     ["uTime * uSpeed", "jumps whenever the control moves", "nothing reports it",
      "Feed the control into a Speed CHOP", "use its output"]),
])
def test_a_recipe_becomes_a_searchable_row(rid, job, parts):
    row = {r["id"]: r for r in ingest_recipes.build(None)}[f"recipe:{rid}"]
    assert (row["chunk_type"], row["meta"]["__source_store"]) == ("recipe", C.STORE_RECIPE)
    assert row["text"].startswith(f"RECIPE — {job}")
    assert [p for p in parts if p not in row["text"]] == []


def _concept_rows(monkeypatch, tmp_path, terms):
    (tmp_path / "concept_semantic_descriptions.yaml").write_text(
        "".join(f"{t}: What it means.\n" for t in terms), encoding="utf-8")
    monkeypatch.setattr(C, "HAIKU", tmp_path)
    return {r["meta"]["term"]: r["text"]
            for r in ingest_concepts.build(types.SimpleNamespace(operators=[]))}


def test_concept_notes_are_in_the_concepts_row(monkeypatch, tmp_path):
    rows = _concept_rows(monkeypatch, tmp_path, [*ingest_concepts.CONCEPT_NOTES, "Bloom"])
    end = ""          # a term that is no page points nowhere (ticket 56)
    for term, note in ingest_concepts.CONCEPT_NOTES.items():
        assert rows[term] == f"CONCEPT: {term} — What it means. {note}{end}"
    assert rows["Bloom"] == f"CONCEPT: Bloom — What it means.{end}"
    assert "nothing pulls does not cook" in rows["Cook"]
    assert "about 2x in an Expression CHOP" in rows["Optimized Python Expressions"]
    assert "~ to exclude" in rows["Pattern Matching"]
    assert "raises no error and picks the first entry" in rows["Parameter"]
    assert "more than four extensions" in rows["Extensions"]
    assert "./internalCallbacks" in rows["lister COMP"] and "Sizablecols" in rows["lister COMP"]
    assert "treeListerConfig" in rows["Palette:treeLister"] and "Alphabetizetree" in rows["Palette:treeLister"]


def test_a_concept_note_without_its_concept_stops_the_build(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="Pattern Matching"):
        _concept_rows(monkeypatch, tmp_path, ["Cook", "Optimized Python Expressions"])
