"""Ticket 87: a type written as TouchDesigner's own type name gets the KB's build token.

A design may name an operator's type three ways: the short name with a family
(``"type": "audiospectrum", "family": "CHOP"``), the family as a prefix
(``"CHOP:audiospectrum"``), or TouchDesigner's own type name, the family as a suffix
(``"audiospectrumCHOP"``). The first two were looked up in the KB (``KB/operators.json``,
``build_token``) and gave the token TouchDesigner writes itself, ``CHOP:audiospect``. The
third was never looked up: the suffix was cut off and the rest written as the token,
``CHOP:audiospectrum``. For 69 of the KB's 647 operators that is another word than
TouchDesigner's, and TouchDesigner 2025.33550 loads a Base COMP in its place, with a
warning on the component it is loaded into and none on the operator (measured, see the
changelog entry). ``td_validate`` called the design valid and the build answered
SUCCESS.

``core/op_types.grounded_token`` now reads the family from the suffix when a type names
no family, and looks the rest up as it does for the other two spellings.

The same loss by another road: a bare name the hand-written alias table places
(``"camera"`` -> ``COMP:camera``, ``"threshold"`` -> ``TOP:threshold``; the KB says
``COMP:cam``, ``TOP:thresh``). ``core/op_types.resolve`` now asks the KB once more with
the family the table or the TOP default chose. (The component's name chose a family too;
since ticket 257 it decides nothing, and a word one family has is that family's.)

KB-free unless marked: the first part gives the resolver a KB of nine operators.
"""
import copy
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design as reader  # noqa: E402
from core import op_types  # noqa: E402

# (FAMILY, name as a design may give it) -> the token TouchDesigner writes
_SMALL_KB = {
    ("COMP", "geometry"): "COMP:geo", ("COMP", "geo"): "COMP:geo",
    ("COMP", "base"): "COMP:base",
    ("COMP", "camera"): "COMP:cam", ("COMP", "cam"): "COMP:cam",
    ("CHOP", "audiospectrum"): "CHOP:audiospect", ("CHOP", "audiospect"): "CHOP:audiospect",
    ("TOP", "threshold"): "TOP:thresh", ("TOP", "thresh"): "TOP:thresh",
    ("TOP", "noise"): "TOP:noise", ("CHOP", "noise"): "CHOP:noise",
    ("DAT", "evaluate"): "DAT:eval", ("DAT", "eval"): "DAT:eval",
    ("CHOP", "audiostreamin"): "CHOP:audiostrin", ("CHOP", "audiostrin"): "CHOP:audiostrin",
}
# TouchDesigner's own type name -> the KB's token; the three that were tried in TouchDesigner
MEASURED = [("geometryCOMP", "COMP:geo"), ("audiospectrumCHOP", "CHOP:audiospect"),
            ("thresholdTOP", "TOP:thresh")]


@pytest.fixture
def small_kb(monkeypatch):
    monkeypatch.setattr(op_types, "_BUILD_TOKEN_INDEX", dict(_SMALL_KB))


@pytest.fixture
def no_kb(monkeypatch):
    monkeypatch.setattr(op_types, "load_build_token_index", lambda: {})


# ---------------------------------------------------------------------------
# The resolver
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("type_name, token", MEASURED + [("evaluateDAT", "DAT:eval")])
def test_a_type_name_gets_the_kb_token(small_kb, type_name, token):
    assert op_types.resolve(type_name) == token
    assert op_types.grounded_token(type_name) == token


@pytest.mark.parametrize("type_name, token", MEASURED)
def test_the_three_spellings_of_a_type_give_one_token(small_kb, type_name, token):
    family = token.split(":")[0]
    stem = type_name[:-len(family)]
    assert op_types.resolve(stem, "", family) == token          # the family as a field
    assert op_types.resolve(f"{family}:{stem}") == token        # as a prefix
    assert op_types.resolve(type_name) == token                 # as a suffix
    assert op_types.resolve(type_name, "", family) == token     # as a suffix and a field


@pytest.mark.parametrize("spelling", [
    "geometrycomp", "geometryComp", "GeometryCOMP", "geometry_comp", "geometry_COMP",
    "Geometry COMP", "geoCOMP", "geocomp", "geo_comp"])
def test_the_suffix_is_read_in_any_case_and_with_a_separator(small_kb, spelling):
    assert op_types.resolve(spelling) == "COMP:geo"


def test_the_suffix_names_the_family_of_a_name_two_families_have(small_kb):
    assert op_types.resolve("noiseCHOP") == "CHOP:noise"
    assert op_types.resolve("noiseTOP") == "TOP:noise"
    assert op_types.resolve("noisechop") == "CHOP:noise"


def test_the_container_plays_no_part(small_kb):
    for path in ("", "project1", "project1/audio", "project1/particle_core/visual"):
        assert op_types.resolve("thresholdTOP", path) == "TOP:thresh"
        assert op_types.resolve("audiospectrumCHOP", path) == "CHOP:audiospect"


def test_a_name_the_kb_does_not_have_is_read_as_before(small_kb):
    """The suffix is cut off and the rest is the token: what the type check then refuses,
    or what a KB that is older than the operator leaves to the builder."""
    assert op_types.grounded_token("nosuchthingCHOP") is None
    assert op_types.resolve("nosuchthingCHOP") == "CHOP:nosuchthing"
    assert op_types.grounded_token("nosuchthing") is None
    assert op_types.grounded_token("CHOP") is None          # a family alone names no type
    assert op_types.grounded_token("comp") is None


def test_a_prefix_that_is_no_family_is_not_looked_past(small_kb):
    """``XYZ:noise`` names no family. It is not read as the Noise TOP: it stays a type no
    operator has, and the type check refuses it."""
    assert op_types.grounded_token("XYZ:noise") is None
    assert op_types.resolve("XYZ:noise") == "TOP:XYZ:noise"
    assert op_types.resolve("XYZ:noise", "project1/audio_in") == "TOP:XYZ:noise"   # 257


def test_a_short_name_with_no_family_is_read_as_before(small_kb):
    """Only a name that ends in a family is looked up this way: ``noise`` alone still goes
    to the alias table, which says TOP."""
    assert op_types.grounded_token("noise") is None
    assert op_types.resolve("noise") == "TOP:noise"
    assert op_types.grounded_token("geometry") is None
    assert op_types.resolve("geometry") == "COMP:geo"       # the alias table's own entry


def test_without_the_kb_the_rest_of_the_name_is_the_token(no_kb):
    """No KB, no lookup: the builder has nothing better than the name it was given, or what
    the alias table says of it (ticket 215: also when the name carries its family)."""
    assert op_types.grounded_token("wireframeSOP") is None
    assert op_types.resolve("wireframeSOP") == "SOP:wireframe"
    assert op_types.resolve("evaluateDAT") == "DAT:evaluate"
    assert op_types.resolve("camera") == op_types.resolve("cameraCOMP") == "COMP:camera"
    assert op_types.resolve("geometry") == op_types.resolve("geometryCOMP") == "COMP:geo"
    assert op_types.resolve("audiospectrumCHOP") == "CHOP:audiospect"


# ---------------------------------------------------------------------------
# A type the design gives no family: the KB's one family, the alias table, TOP by default
# ---------------------------------------------------------------------------
def test_the_alias_table_names_what_it_says_the_two_entries_are():
    """The two entries the next tests lean on. When the table is corrected by hand they
    go, and those tests with them."""
    assert op_types.OP_TYPE_MAP["camera"] == "COMP:camera"
    assert op_types.OP_TYPE_MAP["threshold"] == "TOP:threshold"


def test_a_name_the_alias_table_places_gets_the_kb_token(small_kb):
    assert op_types.resolve("camera") == "COMP:cam"
    assert op_types.resolve("threshold") == "TOP:thresh"
    assert op_types.resolve("Camera") == "COMP:cam"


def test_the_designs_own_word_is_asked_when_the_tables_word_is_not_the_kbs(monkeypatch):
    """The table's word for ``audiooscillator`` was ``audioosc``, which the KB does not
    have; it has the operator under the design's own word. (Ticket 143 corrected that
    entry; the rule still holds for the next wrong one.)"""
    monkeypatch.setitem(op_types.OP_TYPE_MAP, "audiooscillator", "CHOP:audioosc")
    monkeypatch.setattr(op_types, "_BUILD_TOKEN_INDEX", {
        ("CHOP", "audiooscillator"): "CHOP:audioosci", ("CHOP", "audioosci"): "CHOP:audioosci"})
    assert op_types.resolve("audiooscillator") == "CHOP:audioosci"
    assert op_types.resolve("audioosc") == "CHOP:audioosci"     # by its own entry


def test_a_name_one_family_has_gets_the_kb_token_in_any_component(small_kb):
    """A type the alias table does not place was a CHOP in a container named for audio, and
    a TOP no KB has anywhere else. Since ticket 257 the KB's one family decides, and the
    component's name nothing."""
    assert "audiostreamin" not in op_types.OP_TYPE_MAP
    assert op_types.resolve("audiostreamin", "project1/audio_in") == "CHOP:audiostrin"
    assert op_types.resolve("audiostreamin", "project1/other") == "CHOP:audiostrin"


def test_a_name_placed_by_default_gets_the_kb_token(monkeypatch):
    """Nothing names a family and the word is two families': TOP is assumed, the caller is
    told, and the KB's word for that TOP is the token."""
    assert "thresh" not in op_types.OP_TYPE_MAP
    monkeypatch.setattr(op_types, "_BUILD_TOKEN_INDEX", {
        ("TOP", "thresh"): "TOP:thresh", ("CHOP", "thresh"): "CHOP:thresh"})
    told = []
    got = op_types.resolve("thresh ", "", None, None, lambda kind, name: told.append(kind))
    assert got == "TOP:thresh" and told == ["thresh "]


def test_a_name_one_family_has_is_no_default(small_kb):
    """The KB has the word in TOP only: that is no assumption, and nobody is told one was
    made (ticket 257)."""
    told = []
    got = op_types.resolve("thresh ", "", None, None, lambda kind, name: told.append(kind))
    assert got == "TOP:thresh" and told == []


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_the_build_writes_the_kb_token_for_a_bare_name_in_a_component(small_kb, tmp_path, tox):
    design = {"operators": [{"name": "c", "type": "base", "family": "COMP", "operators": [
        {"name": "n0", "type": "camera"}, {"name": "n1", "type": "threshold"}]}]}
    tokens = _tokens(tmp_path, design, tox)
    assert (tokens["n0"], tokens["n1"]) == ("COMP:cam", "TOP:thresh")


# ---------------------------------------------------------------------------
# The design reader and the two builds
# ---------------------------------------------------------------------------
def _three(prefix="n"):
    return [{"name": f"{prefix}{i}", "type": t} for i, (t, _tok) in enumerate(MEASURED)]


# Every place a design can hold an operator, each with the three type names.
PLACES = {
    "at the top level": {"operators": _three()},
    "at the top level of a design in network_design": {"network_design": {"operators": _three()}},
    "a child of a component (operators)": {"operators": [
        {"name": "c", "type": "base", "family": "COMP", "operators": _three()}]},
    "a child of a component (children)": {"operators": [
        {"name": "c", "type": "base", "family": "COMP", "children": _three()}]},
    "a child of a component (network)": {"operators": [
        {"name": "c", "type": "base", "family": "COMP", "network": {"operators": _three()}}]},
    "a grandchild": {"operators": [{"name": "c", "type": "base", "family": "COMP", "operators": [
        {"name": "d", "type": "base", "family": "COMP", "operators": _three()}]}]},
    "in a containers entry": {"containers": [{"name": "k", "operators": _three()}]},
}


def _builder(tmp_path, tox):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
    else:
        b = ToeBuilderBridge(str(tmp_path), verbose=False)
        b._collapse = lambda name: None
    return b


def _tokens(tmp_path, design, tox) -> dict:
    """Build ``design`` up to the collapse step: {the node's name: the first line of its
    ``.n`` file}."""
    b = _builder(tmp_path, tox)
    design = copy.deepcopy(design)
    b.build_tox(design, "p") if tox else b.build_from_design(design, "p")
    return {f.stem: f.read_text(encoding="utf-8").split("\n")[0].split()[0]
            for f in Path(b.project_dir).rglob("*.n")}


@pytest.mark.parametrize("place", list(PLACES))
def test_the_reader_gives_the_kb_token_in_every_place(small_kb, place):
    tree = reader.read(copy.deepcopy(PLACES[place]))
    tokens = {n.name: n.token for n in tree.walk()}
    assert [tokens[f"n{i}"] for i in range(3)] == [tok for _t, tok in MEASURED]


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("place", list(PLACES))
def test_the_build_writes_the_kb_token_in_every_place(small_kb, tmp_path, place, tox):
    tokens = _tokens(tmp_path, PLACES[place], tox)
    assert [tokens[f"n{i}"] for i in range(3)] == [tok for _t, tok in MEASURED]


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_a_component_given_by_its_type_name_is_written_with_the_kb_token(small_kb, tmp_path, tox):
    """The component itself, with children, as an operator and as a ``containers`` entry."""
    design = {"operators": [{"name": "g", "type": "geometryCOMP", "operators": [
                  {"name": "inside", "type": "null", "family": "TOP"}]}],
              "containers": [{"name": "k", "type": "geometryCOMP", "operators": [
                  {"name": "inside2", "type": "null", "family": "TOP"}]}]}
    tokens = _tokens(tmp_path, design, tox)
    assert tokens["g"] == "COMP:geo" and tokens["k"] == "COMP:geo"
    assert "inside" in tokens and "inside2" in tokens


def test_a_component_described_twice_is_one_type_in_either_spelling(small_kb):
    """An operator and a ``containers`` entry of one name are one component when their
    types agree. ``geometryCOMP`` and ``geo`` with family COMP are one type."""
    design = {"operators": [{"name": "g", "type": "geometryCOMP"}],
              "containers": [{"name": "g", "type": "geo", "family": "COMP", "operators": [
                  {"name": "inside", "type": "null", "family": "TOP"}]}]}
    tree = reader.read(design)
    assert [n.rel_path for n in tree.walk()] == ["g", "g/inside"]
    assert next(tree.walk()).token == "COMP:geo"


# ---------------------------------------------------------------------------
# A type that names its family twice, for an operator the KB has no token for
# ---------------------------------------------------------------------------
# Button, Slider and Annotate COMP are three of the 22 operators KB 0.2.2 has no build
# token for. ``"type": "buttonCOMP", "family": "COMP"`` was written ``COMP:buttonCOMP``:
# td_validate valid, build SUCCESS, and TouchDesigner loads a Base COMP (found by ticket
# 92's measurement). The KB gives no token, and the resolver's last step for a type with
# a family returned the word as written, before the step that removes the ending.
TWICE = [("buttonCOMP", "COMP", "COMP:button"), ("sliderCOMP", "COMP", "COMP:slider"),
         ("annotateCOMP", "COMP", "COMP:annotate"), ("forcePOP", "POP", "POP:force"),
         ("layerTOP", "TOP", "TOP:layer"), ("scanCHOP", "CHOP", "CHOP:scan"),
         ("webDAT", "DAT", "DAT:web"), ("fontSOP", "SOP", "SOP:font"),
         ("nosuchthingMAT", "MAT", "MAT:nosuchthing")]


@pytest.mark.parametrize("kb", ["no_kb", "small_kb"])
@pytest.mark.parametrize("type_name, family, token", TWICE)
def test_a_type_that_names_its_family_twice_loses_the_ending(request, kb, type_name, family,
                                                             token):
    request.getfixturevalue(kb)
    stem = type_name[:-len(family)]
    twice = [(type_name, family), (type_name, family.lower()), (type_name.lower(), family),
             (f"{family}:{type_name}", None), (f"{family.lower()}:{type_name}", None),
             (f"{family}:{type_name}", family), (f"{stem}_{family.lower()}", family),
             (f"{stem} {family}", family)]
    for spelled, fam in twice:
        assert op_types.resolve(spelled, "project1", fam) == token, (spelled, fam)
    # ... which is what the spellings that name it once always gave
    for spelled, fam in ((type_name, None), (stem, family), (f"{family}:{stem}", None)):
        assert op_types.resolve(spelled, "project1", fam) == token, (spelled, fam)


def test_a_family_named_twice_that_is_two_families_is_left_alone(no_kb):
    """``noiseCHOP`` with ``"family": "TOP"`` names two families. It is no operator, and
    stays the made-up type the type check refuses."""
    assert op_types.resolve("noiseCHOP", "project1", "TOP") == "TOP:noiseCHOP"
    assert op_types.resolve("TOP:noiseCHOP", "project1") == "TOP:noiseCHOP"


def test_an_alias_written_with_its_family_is_still_the_alias(no_kb):
    """The alias table holds words that end in a family (``null_chop``, ``midiinCHOP``,
    ``audiodeviceinchop``): with the family beside them they are looked up whole."""
    assert op_types.resolve("null_chop", "project1", "CHOP") == "CHOP:null"
    assert op_types.resolve("midiinCHOP", "project1", "CHOP") == "CHOP:midiin"
    assert op_types.resolve("audiodeviceinchop", "project1", "CHOP") == "CHOP:audiodevin"


def test_a_family_alone_is_no_type_named_twice(no_kb):
    assert op_types.resolve("COMP", "project1", "COMP") == "COMP:COMP"
    assert op_types.resolve("COMP:COMP", "project1") == "COMP:COMP"


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_the_build_writes_the_button_as_a_button(no_kb, tmp_path, tox):
    """The reported design, with children: one node file, the token without the ending,
    the children inside it."""
    design = {"operators": [
        {"name": "b1", "type": "buttonCOMP", "family": "COMP", "operators": [
            {"name": "inside", "type": "null", "family": "TOP"}]},
        {"name": "s1", "type": "sliderCOMP", "family": "COMP"},
        {"name": "a1", "type": "COMP:annotateCOMP"},
        {"name": "b2", "type": "button", "family": "COMP"}]}
    got = _tokens(tmp_path, design, tox)
    assert got["b1"] == got["b2"] == "COMP:button", got
    assert got["s1"] == "COMP:slider" and got["a1"] == "COMP:annotate", got
    assert got["inside"] == "TOP:null", got     # the child is written, inside b1


# ---------------------------------------------------------------------------
# With the KB: every operator TouchDesigner has
# ---------------------------------------------------------------------------
def _kb_operators():
    from paths import KB_OPERATORS
    with open(KB_OPERATORS, "r", encoding="utf-8") as f:
        data = json.load(f)
    out = []
    for o in data.get("operators", []):
        token, family, cls = o.get("build_token"), o.get("family"), o.get("python_class") or ""
        if token and family and cls.endswith("_Class"):
            out.append((cls[:-len("_Class")], family, token, o.get("name") or ""))
    return out


@pytest.mark.requires_kb
def test_every_operator_of_the_kb_gets_its_token_from_its_type_name():
    """The KB's own data, no list written by hand: for every operator, TouchDesigner's
    type name with no family, the same name in lower case, the name the wiki shows, and
    the short name with the family all give the KB's build token."""
    operators = _kb_operators()
    assert len(operators) >= 640, len(operators)
    wrong = []
    for type_name, family, token, shown in operators:
        assert type_name.endswith(family), type_name
        stem = type_name[:-len(family)]
        answers = {
            "type name": op_types.resolve(type_name),
            "lower case": op_types.resolve(type_name.lower()),
            "with the family": op_types.resolve(stem, "", family),
            "family as a prefix": op_types.resolve(f"{family}:{stem}"),
            "type name and family": op_types.resolve(type_name, "", family),
        }
        if shown.endswith(family):
            answers["the name the wiki shows"] = op_types.resolve(shown)
        for how, got in answers.items():
            if got != token:
                wrong.append((type_name, how, got, token))
    assert not wrong, wrong[:10]


def _kb_operators_without_a_token():
    """(the word before the family, FAMILY, the name the wiki shows) of every operator the
    KB gives no build token: the word from its Python class when the KB has one, else
    from the name."""
    from paths import KB_OPERATORS
    with open(KB_OPERATORS, "r", encoding="utf-8") as f:
        data = json.load(f)
    out = []
    for o in data.get("operators", []):
        family, cls, shown = o.get("family"), o.get("python_class") or "", o.get("name") or ""
        if o.get("build_token") or not family:
            continue
        if cls.endswith(family + "_Class"):
            stem = cls[:-len(family + "_Class")]
        else:
            stem = "".join(ch for ch in shown[:-len(family)].lower() if ch.isalnum())
        out.append((stem, family, shown))
    return out


@pytest.mark.requires_kb
def test_every_operator_the_kb_has_no_token_for_is_one_token_in_every_spelling():
    """No list written by hand: for every operator of the KB with no build token, the
    spellings that name the family twice give the token of those that name it once, and
    no token keeps a family at its end."""
    operators = _kb_operators_without_a_token()
    assert operators, "the KB gives every operator a token: this test checks nothing"
    assert {"button", "slider", "annotate"} <= {s for s, f, _n in operators if f == "COMP"}
    wrong = []
    for stem, family, shown in operators:
        token = op_types.resolve(stem, "project1", family)
        assert token == f"{family}:{stem}", (shown, token)
        type_name = stem + family
        answers = {
            "type name": op_types.resolve(type_name, "project1"),
            "type name and family": op_types.resolve(type_name, "project1", family),
            "lower case and family": op_types.resolve(type_name.lower(), "project1", family),
            "prefix and type name": op_types.resolve(f"{family}:{type_name}", "project1"),
            "prefix": op_types.resolve(f"{family}:{stem}", "project1"),
            "the name the wiki shows, and family": op_types.resolve(shown, "project1", family),
        }
        for how, got in answers.items():
            if alnum_lower(got) != alnum_lower(token):
                wrong.append((shown, how, got, token))
            if got.upper().endswith(family) and not stem.upper().endswith(family):
                wrong.append((shown, how, got, "keeps the family at its end"))
    assert not wrong, wrong[:10]


def alnum_lower(token: str) -> str:
    """A token without its case and separators: the name the wiki shows keeps both."""
    family, _, word = token.partition(":")
    return family + ":" + "".join(ch for ch in word.lower() if ch.isalnum())


@pytest.mark.requires_kb
def test_how_many_type_names_the_rest_of_the_name_would_get_wrong():
    """The size of the fault this closes, counted from the KB: the operators whose build
    token is not the type name without its family. When the KB is rebuilt the number may
    move; it must not be zero, or this file tests nothing."""
    differ = [(t, tok) for t, fam, tok, _shown in _kb_operators()
              if f"{fam}:{t[:-len(fam)]}" != tok]
    assert len(differ) >= 50, len(differ)
    assert ("geometryCOMP", "COMP:geo") in differ
    assert ("audiospectrumCHOP", "CHOP:audiospect") in differ
    assert ("thresholdTOP", "TOP:thresh") in differ


@pytest.mark.requires_kb
@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_the_type_name_builds_the_files_the_family_spelling_builds(tmp_path, tox):
    """One design with every operator of the KB, spelled two ways: the type name alone, and
    the short name with the family. The two builds write the same files, byte for byte:
    the operator's word, its docked DATs, its tile."""
    operators = _kb_operators()
    spelled = {
        "type name": [{"name": f"op{i}", "type": t} for i, (t, _f, _k, _s) in enumerate(operators)],
        "family": [{"name": f"op{i}", "type": t[:-len(f)], "family": f}
                   for i, (t, f, _k, _s) in enumerate(operators)],
    }
    written = {}
    for how, ops in spelled.items():
        b = _builder(tmp_path / how.replace(" ", "_"), tox)
        b.build_tox({"operators": ops}, "p") if tox else b.build_from_design({"operators": ops}, "p")
        root = Path(b.project_dir)
        written[how] = {f.relative_to(root).as_posix(): f.read_bytes()
                        for f in root.rglob("*") if f.is_file()}
    assert sorted(written["type name"]) == sorted(written["family"])
    assert len(written["type name"]) > 2 * len(operators)
    differ = [f for f, data in written["type name"].items() if data != written["family"][f]]
    assert not differ, differ[:10]


@pytest.mark.requires_kb
def test_no_alias_table_entry_gives_another_word_for_an_operator_the_kb_has():
    """Every entry of the hand-written table, asked with no family: the answer is a KB
    token, or the KB has no such operator in that family at all, under the table's word or
    under the entry's own (the type check refuses those). Eight entries gave a word of
    their own for an operator the KB has."""
    index = op_types.load_build_token_index()
    tokens = set(index.values())
    assert len(op_types.OP_TYPE_MAP) >= 189    # 205 less the 16 that ticket 143 took out
    wrong = []
    for key in op_types.OP_TYPE_MAP:
        got = op_types.resolve(key)
        family, _, word = got.partition(":")
        kb = index.get((family, op_types.alnum(word))) or index.get((family, op_types.alnum(key)))
        if got not in tokens and kb:
            wrong.append((key, got, kb))
    assert not wrong
    for key, token in (("camera", "COMP:cam"), ("threshold", "TOP:thresh"),
                       ("resolution", "TOP:res"), ("audiobandeq", "CHOP:audioband"),
                       ("audiodynamics", "CHOP:audiodyna"), ("audioparaeq", "CHOP:audiopara"),
                       ("render_pass", "TOP:renderpass"), ("audiooscillator", "CHOP:audioosci")):
        assert op_types.resolve(key) == token, key


@pytest.mark.requires_kb
@pytest.mark.parametrize("place", list(PLACES))
def test_td_validate_and_the_build_tool_in_every_place(server, tmp_path, place):
    """Through the two tools: the design is valid, the build answers SUCCESS, and the files
    hold the KB's tokens."""
    import asyncio
    design = copy.deepcopy(PLACES[place])
    route = "network_design" if "network_design" in design or "containers" in design else "design"
    body = design.get("network_design", design)
    answer = json.loads(asyncio.run(server.call_tool("td_validate", {"network": design}))[0].text)
    assert answer["valid"] is True, answer["errors"]
    from meta_agentic.execution.tox_builder import ToxBuilder
    keep = ToxBuilder._collapse_tox

    def no_collapse(self, name):
        path = Path(self.output_dir) / f"{name}.tox"
        path.write_bytes(b"placeholder")
        return path

    ToxBuilder._collapse_tox = no_collapse
    try:
        built = json.loads(asyncio.run(server.call_tool("td_build_project", {
            route: body, "project_name": "p", "output_dir": str(tmp_path), "mode": "tox"}))[0].text)
    finally:
        ToxBuilder._collapse_tox = keep
    assert built["status"] == "SUCCESS", built
    tokens = {f.stem: f.read_text(encoding="utf-8").split("\n")[0].split()[0]
              for f in tmp_path.rglob("*.n")}
    assert [tokens[f"n{i}"] for i in range(3)] == [tok for _t, tok in MEASURED]
