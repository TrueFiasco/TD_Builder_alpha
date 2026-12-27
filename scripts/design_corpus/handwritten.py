"""Hand-written designs for the design corpus (``collect.py`` adds them).

They exercise what a reader of a design has to get right: every child spelling, every
parameter spelling, every way to spell a type, nesting, the "parent" form, docked DATs,
palette components, external .tox references and file links, with and without positions,
and the shapes td_validate and the build once read differently. Add a design here when a
fix or a refactor meets a shape no test builds.
"""

FRAG = "out vec4 fragColor;\nvoid main(){ fragColor = vec4(1.0); }\n"


def _null(name, family="TOP", **kw):
    return {"name": name, "type": "null", "family": family, **kw}


def _glsl(name, **kw):
    return {"name": name, "type": "glsl", "family": "TOP", "shader": FRAG, **kw}


def designs() -> dict:
    """{label: design}, the label saying what the design is there for."""
    out = {}
    # --- child spellings -------------------------------------------------------------
    inner = [{"name": "noise1", "type": "noise", "family": "TOP", "parameters": {"period": 2}},
             _null("out1")]
    wires = [{"from": "noise1", "to": "out1"}]
    out["children/container.operators"] = {"containers": [
        {"name": "c1", "operators": inner, "connections": wires}]}
    out["children/container.network"] = {"containers": [
        {"name": "c1", "network": {"operators": inner, "connections": wires}}]}
    out["children/container.children"] = {"containers": [
        {"name": "c1", "children": inner, "connections": wires}]}
    out["children/comp.operators"] = {"operators": [
        {"name": "c1", "type": "base", "family": "COMP", "operators": inner, "connections": wires}]}
    out["children/comp.children"] = {"operators": [
        {"name": "c1", "type": "container", "family": "COMP", "children": inner,
         "connections": wires}]}
    out["children/comp.network"] = {"operators": [
        {"name": "c1", "type": "geo", "family": "COMP",
         "network": {"operators": inner, "connections": wires}}]}
    out["children/parent form"] = {"operators": [
        {"name": "c1", "type": "base", "family": "COMP"},
        dict(inner[0], parent="c1"), dict(inner[1], parent="c1")], "connections": wires}
    out["children/parent form implicit"] = {"operators": [
        dict(inner[0], parent="made_up"), dict(inner[1], parent="/p/made_up")],
        "connections": wires}
    out["children/parent form with positions"] = {"operators": [
        _null("a", position=[0, 0]), {"name": "geo1", "type": "geo", "family": "COMP",
                                      "position": [300, 0]},
        {"name": "in1", "type": "in", "family": "SOP", "parent": "geo1", "position": [0, 0]}]}
    out["children/operators and children both"] = {"operators": [
        {"name": "c1", "type": "base", "family": "COMP", "operators": [_null("a")],
         "children": [_null("b")]}]}
    out["children/nested three deep"] = {"containers": [
        {"name": "outer", "operators": [_null("x"), _glsl("g0")],
         "containers": [{"name": "inner", "operators": [_glsl("g1"), _glsl("g2")],
                         "connections": [{"from": "g1", "to": "g2"}],
                         "containers": [{"name": "deep", "children": [
                             {"name": "n", "type": "noise", "family": "CHOP",
                              "params": {"period": 3}}]}]},
                        {"name": "inner2", "operators": [_null("y")]}]}],
        "operators": [_null("a"), _glsl("b", position=[100, 40])]}
    out["children/comp in comp"] = {"operators": [
        {"name": "outer", "type": "base", "family": "COMP", "operators": [
            {"name": "mid", "type": "container", "family": "COMP", "children": [
                {"name": "in1", "type": "in", "family": "TOP"},
                {"name": "lvl", "type": "level", "family": "TOP", "parameters": {"opacity": 0.5}},
                {"name": "out1", "type": "out", "family": "TOP"}],
             "connections": [{"from": "in1", "to": "lvl"}, {"from": "lvl", "to": "out1"}]},
            {"name": "n1", "type": "noise", "family": "TOP"},
            {"name": "out1", "type": "out", "family": "TOP"}],
         "connections": [{"from": "n1", "to": "mid/in1"}, {"from": "mid/out1", "to": "out1"}]},
        _null("after")], "connections": [{"from": "outer/out1", "to": "after"}]}
    # --- parameter spellings ---------------------------------------------------------
    for key in ("parameters", "params"):
        out[f"params/{key}"] = {"operators": [
            {"name": "n1", "type": "noise", "family": "TOP", key: {"period": 4, "amp": 0.5}}]}
    out["params/expressions dict"] = {"operators": [
        {"name": "n1", "type": "noise", "family": "TOP", "parameters": {"period": 4},
         "expressions": {"period": "absTime.seconds", "amp": "me.digits"}}]}
    out["params/expressions list on op"] = {"operators": [
        {"name": "n1", "type": "noise", "family": "TOP",
         "expressions": [{"param": "period", "expression": "me.digits"}]}]}
    out["params/listed at design level"] = {"operators": [
        {"name": "n1", "type": "noise", "family": "TOP", "parameters": {"period": 3}}],
        "expressions": [{"operator": "n1", "param": "period", "expression": "me.digits"},
                        {"parameter": "n1/amp", "expression": "absTime.seconds"}]}
    out["params/listed on container"] = {"containers": [
        {"name": "viz", "operators": [{"name": "level1", "type": "level", "family": "TOP"}],
         "expressions": [{"operator": "level1", "param": "opacity",
                          "expression": "op('ctl')['v']"}]}],
        "expressions": {"viz/level1/brightness1": "absTime.seconds"}}
    out["params/all four at once"] = {"operators": [
        {"name": "n1", "type": "noise", "family": "TOP", "params": {"period": 1, "amp": 0.1},
         "parameters": {"period": 2, "harmon": 3}, "expressions": {"amp": "me.digits"}}],
        "expressions": [{"operator": "n1", "param": "harmon", "expression": "me.digits + 1"}]}
    out["params/value objects"] = {"operators": [
        {"name": "n1", "type": "noise", "family": "TOP", "parameters": {
            "period": {"value": 5, "mode": "constant"},
            "amp": {"expr": "me.digits", "value": 2},
            "offset": {"value": "absTime.seconds", "mode": "expression"},
            "t": [1, {"expr": "me.digits"}, "op('a')['x']"], "resolution": [320, 240]}}]}
    out["params/menu words"] = {"operators": [
        {"name": "comp1", "type": "composite", "family": "TOP",
         "parameters": {"operand": "multiply"}},
        {"name": "comp2", "type": "comp", "family": "TOP", "parameters": {"operand": "over"}},
        {"name": "m1", "type": "math", "family": "CHOP", "parameters": {"chopop": "Add"}}]}
    out["params/labels and unknown names"] = {"operators": [
        {"name": "n1", "type": "noise", "family": "TOP",
         "parameters": {"Period": 4, "nosuchparam": 1, "Not A Label": 2}}]}
    out["params/nested parameters spelling"] = {"containers": [
        {"name": "c1", "type": "geometry", "family": "COMP",
         "parameters": {"instancing": True, "instanceop": "grid1", "nosuchparam": 3},
         "operators": [{"name": "s1", "type": "sphere", "family": "SOP",
                        "parameters": {"rad": [1, 2, 3], "nosuchparam": 1},
                        "params": {"type": "poly"}}]}]}
    # --- types -----------------------------------------------------------------------
    out["types/every spelling"] = {"operators": [
        {"name": "a", "type": "TOP:noise"}, {"name": "b", "type": "noiseTOP"},
        {"name": "c", "type": "noise", "family": "top"}, {"name": "d", "type": "Noise", "family": "CHOP"},
        {"name": "e", "type": "pointgenerator", "family": "POP"},
        {"name": "f", "type": "geometry", "family": "COMP"},
        {"name": "g", "type": "Audio Device In", "family": "CHOP"},
        {"name": "h", "type": "composite", "family": "TOP"}]}
    for spelling in ("glsl_top", "glslTOP", "glsltop", "glslTop", "glsl", "TOP:glsl",
                     "glslmulti", "glsl_mat", "glslPOP"):
        out[f"types/no family {spelling}"] = {"operators": [
            {"name": "g1", "type": spelling}, {"name": "g2", "type": spelling}],
            "connections": [{"from": "g1", "to": "g2"}]}
        out[f"types/no family nested {spelling}"] = {"operators": [
            {"name": "c1", "type": "base", "family": "COMP", "operators": [
                {"name": "g1", "type": spelling}, {"name": "g2", "type": spelling}],
             "connections": [{"from": "g1", "to": "g2"}]}]}
    out["types/glsl with family"] = {"operators": [_glsl("g1"), _glsl("g2")],
                                     "connections": [{"from": "g1", "to": "g2"}]}
    out["types/glsl 150 apart"] = {"operators": [_glsl("g1", position=[0, 0]),
                                                 _glsl("g2", position=[150, 0])]}
    out["types/audio container infers CHOP"] = {"containers": [
        {"name": "audio_in", "operators": [{"name": "a", "type": "timer"},
                                           {"name": "b", "type": "limit"}]}]}
    # --- TouchDesigner's own type names, and bare names the alias table places (ticket 87) --
    six = ("geometryCOMP", "audiospectrumCHOP", "thresholdTOP", "evaluateDAT",
           "pointgeneratorPOP", "wireframeSOP")

    def named(names=six, prefix="n"):
        return [{"name": f"{prefix}{i}", "type": t} for i, t in enumerate(names)]

    def inside(kids, key="operators"):
        return {"name": "c", "type": "base", "family": "COMP",
                key: {"operators": kids} if key == "network" else kids}

    out["type name/at the top level"] = {"operators": named()}
    out["type name/at the top level of a design in network_design"] = {
        "network_design": {"operators": named()}}
    for key in ("operators", "children", "network"):
        out[f"type name/a child of a component ({key})"] = {"operators": [inside(named(), key)]}
    out["type name/a grandchild"] = {"operators": [inside([dict(inside(named()), name="d")])]}
    out["type name/in a containers entry"] = {"containers": [{"name": "k", "operators": named()}]}
    out["type name/the component itself, an operator with children"] = {"operators": [
        {"name": "g", "type": "geometryCOMP", "operators": [
            {"name": "s", "type": "sphere", "family": "SOP"}]}]}
    out["type name/the component itself, a containers entry"] = {"containers": [
        {"name": "g", "type": "geometryCOMP", "operators": [
            {"name": "s", "type": "sphere", "family": "SOP"}]}]}
    out["type name/lower case"] = {"operators": named([t.lower() for t in six])}
    out["type name/the name the wiki shows"] = {"operators": named([
        "Geometry COMP", "Audio Spectrum CHOP", "Threshold TOP", "Evaluate DAT",
        "Point Generator POP", "Wireframe SOP"])}
    out["type name/snake case"] = {"operators": named([
        "geometry_comp", "audio_spectrum_chop", "threshold_top", "evaluate_dat",
        "point_generator_pop", "wireframe_sop"])}
    out["type name/and the family field"] = {"operators": [
        {"name": f"n{i}", "type": t, "family": t[-4:] if t.endswith(("COMP", "CHOP")) else t[-3:]}
        for i, t in enumerate(six)]}
    out["type name/with parameters"] = {"operators": [
        {"name": "t", "type": "thresholdTOP", "params": {"threshold": 0.4}},
        {"name": "r", "type": "resolutionTOP", "params": {"resolutionw": 320, "resolutionh": 200}},
        {"name": "g", "type": "geometryCOMP", "params": {"instancing": True}},
        {"name": "i", "type": "interpolateCHOP", "params": {"nosuchpar": 1}}]}
    out["type name/wired"] = {"operators": [
        {"name": "osc", "type": "audiooscillatorCHOP"},
        {"name": "spec", "type": "audiospectrumCHOP"},
        {"name": "mono", "type": "monochromeTOP"}, {"name": "thr", "type": "thresholdTOP"},
        {"name": "ev", "type": "evaluateDAT"}, {"name": "tbl", "type": "table", "family": "DAT"}],
        "connections": [{"from": "osc", "to": "spec"}, {"from": "mono", "to": "thr"},
                        {"from": "tbl", "to": "ev"}]}
    out["type name/the execute DATs"] = {"operators": [
        {"name": "c1", "type": "constant", "family": "CHOP"},
        {"name": "x1", "type": "chopexecuteDAT", "parameters": {"chop": "c1"}},
        {"name": "x2", "type": "datexecuteDAT"}, {"name": "x3", "type": "parameterexecuteDAT"},
        {"name": "x4", "type": "opexecuteDAT"}, {"name": "x5", "type": "panelexecuteDAT"}]}
    # every type name whose word is not TouchDesigner's token (69 in the KB of 2025.33550)
    every = {
        "CHOP": "abletonlink audiobandeq audiodeviceout audiodynamics audiooscillator audioparaeq "
                "audiospectrum audiostreamin audiostreamout bulletsolver composite expression "
                "interpolate leuzerod4 parameter",
        "COMP": "ambientlight bulletsolver camerablend camera environmentlight geometry "
                "nvidiaflexsolver nvidiaflowemitter",
        "DAT": "audiodevices chopexecute datexecute evaluate multitouchin opexecute panelexecute "
               "pargroupexecute parameterexecute videodevices",
        "POP": "attributecombine attributeconvert glsladvanced lookupattribute lookupchannel "
               "lookuptexture pointgenerator",
        "SOP": "attributecreate captureregion isosurface sequenceblend wireframe",
        "TOP": "channelmix chromakey cornerpin difference hsvadjust hsvtorgb monochrome normalmap "
               "nvidiabackground nvidiadenoise nvidiaflex nvidiaflow nvidiaupscaler opviewer "
               "opencolorio rgbtohsv resolution substanceselect subtract texture3d threshold "
               "timemachine videodevicein videodeviceout",
    }
    for family, words in every.items():
        out[f"type name/every {family} whose word is not the token"] = {
            "operators": named([w + family for w in words.split()], prefix=family.lower())}
    bare = ("camera", "threshold", "resolution", "audiobandeq", "audiodynamics", "audioparaeq",
            "render_pass")
    out["bare name/the alias table's own words, in a component"] = {
        "operators": [inside(named(bare))]}
    out["bare name/the alias table's own words, in a containers entry"] = {
        "containers": [{"name": "k", "operators": named(bare)}]}
    out["bare name/the alias table's own words, at the top level"] = {"operators": named(bare)}
    out["bare name/placed by an audio container"] = {"containers": [
        {"name": "audio_in", "operators": named(("audiostreamin", "abletonlink", "interpolate"))}]}
    out["bare name/placed by default"] = {"operators": [inside(named(
        ("hsvadjust", "chromakey", "monochrome", "opviewer")))]}
    # a type that names its family twice; the first three have no build token in KB 0.2.2
    twice = ("buttonCOMP", "sliderCOMP", "annotateCOMP", "forcePOP", "layerTOP", "scanCHOP",
             "webDAT", "fontSOP", "geometryCOMP", "thresholdTOP")

    def fam(t):
        return t[-4:] if t.endswith(("COMP", "CHOP")) else t[-3:]

    out["family twice/type name and the family field"] = {"operators": [
        {"name": f"n{i}", "type": t, "family": fam(t)} for i, t in enumerate(twice)]}
    out["family twice/prefix and type name"] = {"operators": [
        {"name": f"n{i}", "type": f"{fam(t)}:{t}"} for i, t in enumerate(twice)]}
    out["family twice/lower case and the family field"] = {"operators": [
        {"name": f"n{i}", "type": t.lower(), "family": fam(t)} for i, t in enumerate(twice)]}
    out["family twice/in a component and a containers entry"] = {
        "operators": [inside([{"name": f"n{i}", "type": t, "family": fam(t)}
                              for i, t in enumerate(twice)])],
        "containers": [{"name": "k", "operators": [
            {"name": f"n{i}", "type": f"{fam(t)}:{t}"} for i, t in enumerate(twice)]}]}
    out["family twice/a button with children"] = {"operators": [
        {"name": "b1", "type": "buttonCOMP", "family": "COMP", "operators": [
            {"name": "bg", "type": "constant", "family": "TOP"}]},
        {"name": "b2", "type": "button", "family": "COMP", "operators": [
            {"name": "bg", "type": "constant", "family": "TOP"}]}]}
    out["family twice/two families"] = {"operators": [
        {"name": "n", "type": "noiseCHOP", "family": "TOP"}]}
    out["family twice/an alias written with its family"] = {"operators": [
        {"name": "n", "type": "null_chop", "family": "CHOP"},
        {"name": "m", "type": "midiinCHOP", "family": "CHOP"}]}
    # --- a design inside a wrapper (ticket 151) ---------------------------------------
    def top(name, kind="noise", **kw):
        return {"name": name, "type": kind, "family": "TOP", **kw}

    table = {"name": "t", "type": "table", "family": "DAT"}
    sound = {"operators": [top("a"), top("b", "level")],
             "connections": [{"from": "a", "to": "b"}]}
    rows = {
        "a sound design": sound,
        "a wire to an operator that does not exist":
            {"operators": [top("a")], "connections": [{"from": "a", "to": "nosuch"}]},
        "rows given twice":
            {"operators": [dict(table, rows=[["a"]])], "table_data": {"t": [["b"]]}},
        "two operators of one name": {"operators": [top("a"), top("a")]},
        "a wire into a component with two In ops":
            {"operators": [top("a"), {"name": "b", "type": "base", "family": "COMP",
                                      "operators": [top("in1", "in"), top("in2", "in")]}],
             "connections": [{"from": "a", "to": "b"}]},
        "an operator with no name": {"operators": [{"type": "noise", "family": "TOP"}]},
        "a made-up type": {"operators": [top("a", "nosuch")]},
        "a made-up parameter": {"operators": [top("a", params={"nosuchpar": 1})]},
        "a parameter the KB lacks": {"operators": [top("a", params={"pageindex": 1})]},
        "a table with its rows in table_data":
            {"operators": [table], "table_data": {"t": [["a", "b"], ["1", "2"]]}},
        "a component with children":
            {"operators": [{"name": "c", "type": "base", "family": "COMP",
                            "operators": [top("n1"), top("n2", "level")],
                            "connections": [{"from": "n1", "to": "n2"}]}]},
        "the parent form":
            {"operators": [{"name": "c", "type": "base", "family": "COMP"},
                           top("n", parent="c")]},
    }
    for label, design in rows.items():
        out[f"wrapper/in network_design/{label}"] = {"network_design": design}
        out[f"wrapper/in network_design twice/{label}"] = \
            {"network_design": {"network_design": design}}
    out["wrapper/in network_design beside notes"] = {"network_design": sound, "notes": "why"}
    out["wrapper/in network_design beside meta"] = \
        {"network_design": rows["the parent form"], "meta": {"mode": "tox"}}
    out["wrapper/in network_design beside a project name"] = \
        {"network_design": sound, "project": "named_outside"}
    out["wrapper/in network_design beside standalone"] = \
        {"network_design": sound, "standalone": False}
    for key in ("network", "design", "td_network"):
        out[f"wrapper/in a key no tool reads/{key}"] = {key: sound}
    out["wrapper/in a key no tool reads/inside network_design"] = \
        {"network_design": {"network": sound}}
    beside = {
        "operators": [top("z", "null")],
        "containers": [{"name": "box", "operators": [top("z", "null")]}],
        "connections": [{"from": "a", "to": "b"}],
        "table_data": {"t": [["a", "b"]]},
        "expressions": [{"operator": "a", "parameter": "seed", "expression": "absTime.frame"}],
    }
    for key, value in beside.items():
        out[f"wrapper/a part beside network_design/{key}"] = \
            {"network_design": {"operators": [top("a"), top("b", "level"), table]}, key: value}
    for label, value in (("a list", [top("a")]), ("text", "noise"), ("a number", 5),
                         ("null", None)):
        out[f"wrapper/network_design is no object/{label}"] = {"network_design": value}
    # --- a key at the top that nothing reads (ticket 164) -----------------------------
    ops, wires = sound["operators"], sound["connections"]
    box = [{"name": "box", "operators": [top("n1")]}]
    empty = {"operators": [], "containers": [], "connections": []}
    for key, value in (("operator", ops), ("Operators", ops), ("container", box),
                       ("connection", wires), ("children", ops), ("links", wires),
                       ("network", sound), ("design", sound)):
        if key not in ("network", "design"):    # these two are among ticket 151's
            out[f"unread key/alone/{key}"] = {key: value}
        out[f"unread key/beside empty lists/{key}"] = {**empty, key: value}
        out[f"unread key/beside operators/{key}"] = {"operators": [top("c"), top("d")], key: value}
    out["unread key/beside wires/operator"] = {"operator": ops, "connections": wires}
    out["unread key/beside containers/operator"] = {"containers": box, "operator": ops}
    out["unread key/beside empty connections/network"] = {"connections": [], "network": sound}
    out["unread key/beside empty containers/children"] = {"containers": [], "children": ops}
    out["unread key/inside network_design/operator"] = \
        {"network_design": {"operators": [], "operator": ops}}
    out["unread key/beside network_design/connection"] = \
        {"network_design": {"operators": ops}, "connection": wires}
    out["unread key/a wire into what it holds"] = \
        {**sound, "container": box, "connections": [{"from": "a", "to": "box"}]}
    out["unread key/a setting of another tool"] = {**sound, "mode": "toe", "project_name": "p"}
    for key, value in (("meta", {"project_name": "p"}), ("description", "nothing yet"),
                       ("project", "p"), ("_source", {"operators": ops})):
        out[f"unread key/none, an empty design beside {key}"] = {"operators": [], key: value}
    out["wrapper/lists nothing/only a project name"] = {"project": "p"}
    out["wrapper/lists nothing/only meta"] = {"meta": {"project_name": "p"}}
    out["wrapper/lists nothing/only table_data"] = {"table_data": {"t": [["a"]]}}
    out["wrapper/lists nothing/an empty object"] = {}
    out["wrapper/lists nothing/an empty object in network_design"] = {"network_design": {}}
    out["wrapper/empty and meant/operators"] = {"operators": []}
    out["wrapper/empty and meant/containers"] = {"containers": []}
    out["wrapper/empty and meant/connections"] = {"connections": []}
    out["wrapper/empty and meant/in network_design"] = {"network_design": {"operators": []}}
    # --- a node whose type nobody judged, and flags (tickets 143 and 145) --------------
    ok = {"name": "n1", "type": "TOP:noise"}

    def base(*ops, **kw):
        return {"name": "c", "type": "base", "family": "COMP", "operators": list(ops), **kw}

    unjudged = {
        "no type": {"name": "x"},
        "type is null": {"name": "x", "type": None},
        "type is empty": {"name": "x", "type": ""},
        "a family and no type": {"name": "x", "family": "CHOP"},
        "a family and spaces": {"name": "x", "type": " ", "family": "TOP"},
        "a colon and nothing after it": {"name": "x", "type": "TOP:"},
        "a family that is none": {"name": "x", "type": "noise", "family": "TOPS"},
        "a prefix that is none": {"name": "x", "type": "XYZ:noise"},
        "an empty family": {"name": "x", "type": "noise", "family": ""},
        "no name and a made-up type": {"type": "TOP:zzmade"},
        "no name and no family": {"type": "noise"},
        "no name": {"type": "TOP:noise"},
    }
    for label, node in unjudged.items():
        out[f"unjudged/at the top/{label}"] = {"operators": [ok, node]}
        out[f"unjudged/in a component/{label}"] = {"operators": [base(ok, node)]}
        out[f"unjudged/two levels down/{label}"] = {"operators": [ok, base(base(node))]}
        out[f"unjudged/in a containers entry/{label}"] = {
            "containers": [{"name": "k", "operators": [node]}]}
        out[f"unjudged/a containers entry/{label}"] = {
            "containers": [{"operators": [ok], **node}]}
    for root in (None, 5, ["a"], "", "other"):
        for word in ("zzmade", "noise"):
            out[f"unjudged/root_comp {root!r}/{word}"] = {
                "meta": {"root_comp": root},
                "operators": [base({"name": "x", "type": f"TOP:{word}"})]}
    for label, parent in (("an In SOP", {"type": "inSOP"}), ("a Noise TOP", {"type": "TOP:noise"}),
                          ("a base COMP", {"type": "baseCOMP"})):
        out[f"unjudged/a parent that is {label}"] = {"operators": [
            {"name": "p", **parent}, {"name": "n", "type": "TOP:noise", "parent": "p"}]}
    for label, value in (("a list", ["viewer"]), ("an empty list", []), ("text", "viewer"),
                         ("null", None), ("a number", 1), ("an object", {"viewer": True})):
        flagged = {"name": "x", "type": "TOP:noise", "flags": value}
        out[f"flags/at the top/{label}"] = {"operators": [flagged]}
        out[f"flags/in a component/{label}"] = {"operators": [base(flagged)]}
        out[f"flags/a component with children/{label}"] = {"operators": [base(ok, flags=value)]}
        out[f"flags/a containers entry/{label}"] = {
            "containers": [{"name": "k", "operators": [ok], "flags": value}]}
    for word in ("audioosc", "audiooscillator", "blend_top", "level_chop", "math_sop",
                 "cache_chop", "copy_dat", "convert_chop", "line_chop", "clip_top",
                 "cross_sop", "grid_top", "pattern_top", "slope_sop", "blend_mat",
                 "particlesgpu", "forcegpu", "pointrender"):
        out[f"alias/{word} in a component"] = {"operators": [base({"name": "x", "type": word})]}
    # --- wires to nowhere, no name, table_data (ticket 153) ------------------------------
    def null(name, **kw):
        return {"name": name, "type": "TOP:null", **kw}

    def box(name, *ops, **kw):
        return {"name": name, "type": "base", "family": "COMP", "operators": list(ops), **kw}

    def top_in(*names):
        return [{"name": n, "type": "TOP:in"} for n in names]

    wires_153 = {
        "target": ("a", "zzz"), "source": ("zzz", "b"), "both ends": ("yyy", "zzz"),
        "a target with an In op": ("a", "zzz/in1"), "inside an operator": ("a", "b/x"),
        "from inside an operator": ("a/x", "b"), "deep inside an operator": ("a", "b/x/y"),
        "right, with the root": ("/project1/a", "project1/b"), "right": ("a", "b"),
        "right, connectors": ("a/out1", "b/in1"),
    }
    for label, (src, dst) in wires_153.items():
        wire = [{"from": src, "to": dst}]
        out[f"nowhere/top/{label}"] = {"operators": [null("a"), null("b")], "connections": wire}
        out[f"nowhere/nested/{label}"] = {
            "operators": [box("c", null("a"), null("b"), connections=wire)]}
        out[f"nowhere/two levels down/{label}"] = {
            "operators": [box("c", box("d", null("a"), null("b"), connections=wire))]}
        out[f"nowhere/parent form/{label}"] = {
            "operators": [box("p"), null("a", parent="p"), null("b", parent="p")],
            "connections": wire}
    for label, src, dst in (("inside the parent", "p/a", "p/b"), ("a missing one", "p/a", "p/z"),
                            ("from the parent", "p", "b"), ("into the parent", "a", "p")):
        for described in (True, False):
            out[f"nowhere/parent/{label}/{'described' if described else 'only named'}"] = {
                "operators": [*([box("p")] if described else []), null("a", parent="p"),
                              null("b", parent="p")],
                "connections": [{"from": src, "to": dst}]}
    out["nowhere/inputs"] = {"operators": [null("a", inputs=["zzz"])]}
    out["nowhere/inputs, nested"] = {"operators": [box("c", null("a", inputs=["zzz"]))]}
    out["nowhere/from a helper DAT"] = {
        "operators": [{"name": "g", "type": "TOP:glsl"}, {"name": "m", "type": "DAT:null"}],
        "connections": [{"from": "g_info", "to": "m"}]}
    for label, name in (("no key", {}), ("empty", {"name": ""}), ("null", {"name": None}),
                        ("a number", {"name": 5}), ("spaces", {"name": " "})):
        for kind, node in (("operator", {"type": "TOP:noise"}),
                           ("component", {"type": "base", "family": "COMP",
                                          "operators": [null("a")]}),
                           ("palette", {"palette": "bloom"})):
            out[f"no name/top/{kind}/{label}"] = {"operators": [{**node, **name}]}
            out[f"no name/nested/{kind}/{label}"] = {"operators": [box("c", {**node, **name})]}
        out[f"no name/containers entry/{label}"] = {
            "containers": [{"operators": [null("a")], **name}]}
    for label, comp, wire in (
            ("no In ops", box("d", null("x")), {"to": "d"}),
            ("no In ops, a number", box("d", null("x")), {"to": "d", "to_input": 0}),
            ("a number too high", box("d", *top_in("in1")), {"to": "d", "to_input": 4}),
            ("a name and a number", box("d", *top_in("in1", "in2")), {"to": "d/in1", "to_input": 1})):
        out[f"path/{label}/nested"] = {
            "operators": [box("c", comp, null("n"), connections=[{"from": "n", **wire}])]}
        out[f"path/{label}/top"] = {"operators": [comp, null("n")],
                                    "connections": [{"from": "n", **wire}]}
    for label, rows in (("a list", [["a", 1]]), ("text", "a b"), ("an empty list", []),
                        ("null", None), ("right", {"t": [["a", 1]]}),
                        ("JSON as text", '{"t": [["a"]]}'), ("a number as rows", {"t": 5}),
                        ("zero as rows", {"t": 0}), ("true as rows", {"t": True}),
                        ("an object as rows", {"t": {"a": 1}}), ("null rows", {"t": None}),
                        ("no rows", {"t": []}), ("an empty object as rows", {"t": {}})):
        out[f"table_data/{label}"] = {"operators": [{"name": "t", "type": "DAT:table"}],
                                      "table_data": rows}
    # rows of a table that are null or text (ticket 215), alone and beside rows of its own
    for label, rows in (("null", None), ("an empty text", ""), ("tab-separated text", "a\tb")):
        for own in ({}, {"rows": [["a", "b"]]}):
            beside = " beside rows of its own" if own else ""
            table = {"name": "t", "type": "table", "family": "DAT", **own}
            out[f"table_data/rows as {label}{beside}"] = {
                "operators": [table], "table_data": {"t": rows}}
            out[f"table_data/rows as {label}{beside}, one level down"] = {
                "operators": [box("c", table)], "table_data": {"t": rows}}
    out["table_data/rows as null for a name no operator has"] = {
        "operators": [{"name": "t", "type": "table", "family": "DAT"}],
        "table_data": {"nope": None}}
    # --- docked DATs -----------------------------------------------------------------
    out["docked/glsl top with uniforms"] = {"operators": [
        _glsl("g1", uniforms={"uTime": {"expr": "absTime.seconds"}, "uCol": [1, 0.5, 0, 1]},
              parameters={"outputresolution": "custom", "resolutionw": 640})]}
    out["docked/glsl points at its own dat"] = {"operators": [
        {"name": "mine", "type": "text", "family": "DAT", "text": FRAG, "position": [0, -200]},
        _glsl("g1", parameters={"pixeldat": "mine"}, position=[0, 0]),
        _glsl("g2", position=[150, 0])]}
    out["docked/design writes the helper itself"] = {"operators": [
        {"name": "g1_pixel", "type": "text", "family": "DAT", "text": FRAG}, _glsl("g1")]}
    out["docked/glsl pop"] = {"operators": [
        {"name": "grid1", "type": "grid", "family": "POP"},
        {"name": "p1", "type": "glsl", "family": "POP", "compute_shader": "void main(){}\n",
         "uniforms": [{"name": "uAmp", "type": "float", "value": 0.5}]}],
        "connections": [{"from": "grid1", "to": "p1"}]}
    out["docked/glsl mat"] = {"operators": [
        {"name": "m1", "type": "glsl", "family": "MAT", "vertex_shader": "void main(){}\n",
         "pixel_shader": FRAG}]}
    out["docked/chop execute and script"] = {"operators": [
        {"name": "t1", "type": "timer", "family": "CHOP", "callbacks": "def onDone(*a):\n\treturn\n"},
        {"name": "s1", "type": "script", "family": "CHOP"},
        {"name": "r1", "type": "ramp", "family": "TOP"}]}
    out["docked/standalone toe"] = {"standalone": True, "operators": [_glsl("g1")]}
    out["docked/linked tox"] = {"standalone": False, "operators": [_glsl("g1")]}
    # --- the type check td_build_project makes before it builds (ticket 84) -----------
    def in_base(*kids, name="c"):
        return {"operators": [{"name": name, "type": "base", "family": "COMP",
                               "operators": list(kids)}]}

    def in_entry(*kids, name="box"):
        return {"containers": [{"name": name, "operators": list(kids)}]}

    twice = [{"name": "a", "type": "glsl_top"}, {"name": "b", "type": "glsl_top"}]
    spelled = [{"name": "a", "type": "glsltop"}, {"name": "b", "type": "glslTop"},
               {"name": "m", "type": "glslmulti"}]
    clock = [{"name": "t", "type": "timer"}, {"name": "m", "type": "math"}]
    # the rows of the review (range 4, finding 23)
    out["type check/two glsl_top in a containers entry"] = in_entry(*twice)
    out["type check/two glsl_top in a base COMP"] = in_base(*twice)
    out["type check/glsltop glslTop glslmulti in a containers entry"] = in_entry(*spelled)
    out["type check/glsltop glslTop glslmulti in a base COMP"] = in_base(*spelled)
    out["type check/timer and math in a container named audio_in"] = in_entry(
        *clock, name="audio_in")
    out["type check/timer and math in a base COMP named audio_in"] = in_base(
        *clock, name="audio_in")
    out["type check/the design of a test of ticket 59"] = {"operators": [
        {"name": "c", "type": "base", "family": "COMP", "operators": [
            {"name": "n1", "type": "noise", "family": "TOP"}, {"name": "g", "type": "glsl_top"},
            {"name": "deep", "type": "container", "children": [
                {"name": "m", "type": "mathCHOP"}]}]}],
        "containers": [{"name": "box", "operators": [{"name": "l", "type": "POP:line"}]}]}
    out["type check/made up under the children of a null TOP"] = {"operators": [
        _null("n", children=[{"name": "x", "type": "TOP:madeup"}])]}
    out["type check/made up inside a baseCOMP"] = {"operators": [
        {"name": "c", "type": "baseCOMP", "operators": [{"name": "x", "type": "TOP:madeup"}]}]}
    out["type check/two glsl in a base COMP"] = in_base(
        {"name": "a", "type": "glsl"}, {"name": "b", "type": "glsl"})
    # a type with no family that the builder places on an operator that does not exist
    out["type check/timer in a base COMP"] = in_base({"name": "t", "type": "timer"},
                                                    name="logic")
    out["type check/timer in a containers entry"] = in_entry({"name": "t", "type": "timer"})
    out["type check/made-up word in a base COMP"] = in_base({"name": "x", "type": "foo"})
    out["type check/made-up word in a containers entry"] = in_entry({"name": "x", "type": "foo"})
    out["type check/lower-case type name in a base COMP"] = in_base(
        {"name": "x", "type": "noisechop"}, {"name": "c2", "type": "basecomp",
                                            "operators": [_null("deep")]})
    # a component's own type
    out["type check/a containers entry of a made-up type"] = {"containers": [
        {"name": "box", "type": "nosuchcomp", "operators": []}]}
    out["type check/a containers entry of a type with no family"] = {"containers": [
        {"name": "box", "type": "geo", "operators": [_null("s", "SOP")]}]}
    # no type at all
    out["type check/top level, a family and no type"] = {"operators": [
        {"name": "g", "family": "TOP"}]}
    out["type check/top level, no type and no family"] = {"operators": [{"name": "g"}]}
    out["type check/no type inside a base COMP"] = in_base(
        {"name": "a", "family": "TOP"}, {"name": "b"})
    # the forms td_validate cannot read, at the top level and below
    unreadable = [{"name": "g", "type": "noise"}, {"name": "h", "type": "XYZ:noise"},
                  {"name": "i", "type": "CHOP:noise", "family": "TOP"},
                  {"name": "j", "type": "TOP:sparkle"},
                  {"name": "k", "type": "glslMulti", "family": "TOP"}]
    for node in unreadable:
        out[f"type check/top level {node['type']}" + (" family TOP" if "family" in node else "")
            ] = {"operators": [node]}
        out[f"type check/in a base COMP {node['type']}"
            + (" family TOP" if "family" in node else "")] = in_base(node)
    out["type check/three refused types in one design"] = {"operators": [
        {"name": "a", "type": "TOP:sparkle"}, {"name": "b", "type": "noise"},
        {"name": "c", "type": "base", "family": "COMP",
         "operators": [{"name": "x", "type": "CHOP:madeup"}]}]}
    out["type check/a made-up type beside a part no build writes"] = {"operators": [
        _null("a", children=[_null("never")]),
        {"name": "c", "type": "base", "family": "COMP",
         "operators": [{"name": "x", "type": "TOP:madeup"}]}]}
    out["type check/the parent form, a child with no family"] = {"operators": [
        {"name": "geo1", "type": "geo", "family": "COMP"},
        {"name": "s", "type": "sphere", "parent": "geo1"}]}
    out["type check/a palette and an external tox with a made-up type"] = {"operators": [
        {"name": "glow", "palette": "bloom", "type": "nosuchthing"},
        {"name": "c", "type": "base", "family": "COMP", "operators": [
            {"name": "e", "external_tox": "x.tox", "type": "TOP:madeup"}]}]}
    # a type or family that is not text, below the top level
    for label, node in (("true", {"name": "x", "type": True}),
                        ("a list", {"name": "x", "type": ["noise"]}),
                        ("true with a family", {"name": "x", "type": True, "family": "TOP"}),
                        ("a family that is a number",
                         {"name": "x", "type": "noise", "family": 3})):
        out[f"type check/not text in a base COMP, {label}"] = in_base(node)
    out["type check/not text in a containers entry, a number"] = {"containers": [
        {"name": "c", "operators": [{"name": "x", "type": 5}]}]}
    out["type check/not text two levels down"] = in_base(
        {"name": "d", "type": "base", "family": "COMP",
         "operators": [{"name": "x", "type": {"a": 1}}]})
    out["type check/not text, the type of a containers entry"] = {"containers": [
        {"name": "c", "type": 5, "operators": [{"name": "x", "type": "TOP:noise"}]}]}
    out["type check/not text on a palette component in a base COMP"] = in_base(
        {"name": "glow", "palette": "bloom", "type": 5})
    # --- file links ------------------------------------------------------------------
    out["files/dat file sync"] = {"operators": [
        {"name": "d1", "type": "text", "family": "DAT", "file": "scripts/d1.py", "sync": True,
         "text": "print('hi')\n"},
        {"name": "d2", "type": "table", "family": "DAT", "file": "data/t.tsv",
         "rows": [["a", "b"], [1, 2]]},
        {"name": "d3", "type": "text", "family": "DAT",
         "parameters": {"file": "scripts/d3.txt", "syncfile": True}}]}
    out["files/refused path"] = {"operators": [
        {"name": "d1", "type": "text", "family": "DAT", "file": "../outside.py"}]}
    # a file and no text in the design (ticket 237): no such file is in the output folder
    dat = {"name": "d1", "type": "text", "family": "DAT"}
    left = {"text": dict(dat, file="shaders/a.glsl"),
            "text, under parameters": dict(dat, parameters={"file": "shaders/a.glsl"}),
            "table": dict(dat, type="table", file="data/a.csv"),
            "execute": dict(dat, type="execute", file="scripts/a.py", sync=True)}
    for label, one in left.items():
        out[f"files/no text, {label}"] = {"operators": [one]}
        out[f"files/no text, {label}, linked"] = {"operators": [one], "standalone": False}
    out["files/no text, the shader of a GLSL TOP"] = {"operators": [
        left["text"], {"name": "g1", "type": "glsl", "family": "TOP",
                       "parameters": {"pixeldat": "d1"}}]}
    out["files/rows in table_data, linked"] = {
        "operators": [dict(left["table"], sync=True)], "standalone": False,
        "table_data": {"d1": [["k", "v"], ["a", "1"]]}}
    for label, rows in (("one number", [1]), ("one word", ["key"]), ("two words", ["key", "v"])):
        for standalone in (True, False):    # a list with no list in it: one row of cells
            out[f"files/{label} in table_data" + ", linked" * (not standalone)] = {
                "operators": [left["table"]], "standalone": standalone,
                "table_data": {"d1": rows}}
    for label, file in (("an address", "https://example.com/a.glsl"), ("a folder", "shaders/"),
                        ("a drive", "C:/a.glsl"), ("an absolute path", "/shaders/a.glsl"),
                        ("a path out of the folder", "../a.glsl"), ("a question mark", "a?.glsl")):
        for standalone in (True, False):
            out[f"files/{label}" + ", linked" * (not standalone)] = {
                "operators": [dict(left["text"], file=file)], "standalone": standalone}
        out[f"files/{label}, text"] = {"operators": [dict(left["text"], file=file, text="x")]}
    for kind, family in (("glsl", "TOP"), ("script", "CHOP"), ("script", "DAT"), ("ramp", "TOP"),
                         ("moviefileout", "TOP"), ("null", "DAT")):
        out[f"files/file beside name on {family}:{kind}"] = {"operators": [
            {"name": "x1", "type": kind, "family": family, "file": "a.txt"}]}
    for label, link in (("a path", "../d1"), ("an expression", {"expr": "op('../d1')"})):
        out[f"files/file beside name, its DAT linked by {label}"] = {"operators": [
            dict(left["text"], text="x"), {"name": "c1", "type": "base", "family": "COMP",
                                           "operators": [
                {"name": "x1", "type": "script", "family": "CHOP", "file": "a.py",
                 "parameters": {"callbacks": link}}]}]}
    out["files/a .tox beside name of a component with an inside"] = {"operators": [
        {"name": "c1", "type": "base", "family": "COMP", "file": "a.tox", "operators": [
            {"name": "n1", "type": "null", "family": "DAT"}]}]}
    cells = [["name", "text"], ["a, b", 'say "x"'], ["", "1"]]
    for standalone in (True, False):            # what a table's file brings (ticket 265)
        end = "" if standalone else ", linked"
        for label, more in (("rows, .csv", {"file": "t.csv", "rows": cells}),
                            ("commas as text, .csv", {"file": "t.csv", "text": "a,b\n1,2"}),
                            ("tabs as text, .csv", {"file": "t.csv", "text": "a\tb\n1\t2"}),
                            ("semicolons as text, .csv", {"file": "t.csv", "text": "a;b\n1;2"}),
                            ("tabs in cells, .csv", {"file": "t.csv", "text": "a,b\n1\t2,3\n"}),
                            ("tabs and commas, .csv", {"file": "t.csv", "text": "a\tb,c\n1\t2,3"}),
                            ("commas in cells, .csv", {"file": "t.csv", "text": "a, b\tc\n1\t2"}),
                            ("an expression", {"file": {"expr": "me.name + '.csv'"}}),
                            ("rows, .dat", {"file": "t.dat", "rows": cells})):
            out[f"files/{label}{end}"] = {"standalone": standalone, "operators": [
                {"name": "t1", "type": "table", "family": "DAT", **more}]}
    for label, more in (("loadonstart alone", {"loadonstart": True}),
                        ("syncfile without loadonstart", {"syncfile": True, "loadonstart": False}),
                        ("syncfile as an object that is off", {"syncfile": {"value": False}})):
        out[f"files/{label}, linked"] = {"standalone": False, "operators": [
            dict(left["text"], text="x", parameters={"file": "a.txt", **more})]}
    for label, more in (("nothing else", {}), ("loadonstart off", {"loadonstart": False}),
                        ("syncfile off", {"syncfile": False})):
        out[f"files/{label} beside a linked file and no text"] = {
            "standalone": False,
            "operators": [dict(left["text"], parameters={"file": "a.txt", **more})]}
    for label, path in (("an address", "https://a.b/c"), ("a drive", "C:/x/a.txt")):
        out[f"files/{label} as an object"] = {"operators": [
            dict(left["text"], file={"value": path}, text="x")]}
    out["files/two on one file, linked"] = {"standalone": False, "operators": [
        dict(left["text"], text="void main(){}"), dict(left["text"], name="d2")]}
    for kind in ("text", "filein"):
        for label, value in (("expression", {"expr": "app.name"}), ("value", {"value": "a.txt"}),
                             ("raw", {"raw": "a.txt"}), ("no value", {"foo": 1})):
            out[f"files/{kind}, file beside name as {label}"] = {
                "operators": [dict(dat, type=kind, file=value)]}
    out["files/file given twice"] = {"operators": [
        dict(dat, file="a.txt", text="x", parameters={"file": "b.txt"})]}
    out["files/file beside name on a TOP"] = {"operators": [
        {"name": "m1", "type": "moviefilein", "family": "TOP", "file": "media/a.mov"}]}
    out["files/table data"] = {"operators": [{"name": "t1", "type": "table", "family": "DAT"}],
                               "table_data": {"t1": [["k", "v"], ["a", "1"]]}}
    # --- components ------------------------------------------------------------------
    out["components/palette op"] = {"operators": [
        {"name": "n1", "type": "noise", "family": "TOP"},
        {"name": "fx", "palette": "bloom", "parameters": {"Threshold": 0.5}},
        _null("o1")], "connections": [{"from": "n1", "to": "fx"}, {"from": "fx", "to": "o1"}]}
    out["components/palette container"] = {"containers": [
        {"name": "audio", "palette": "audioAnalysis"}],
        "operators": [{"name": "n", "type": "null", "family": "CHOP"}],
        "connections": [{"from": "audio", "to": "n"}]}
    out["components/unknown palette"] = {"operators": [{"name": "fx", "palette": "noSuchThing"}]}
    out["components/external tox"] = {"operators": [
        {"name": "comp1", "external_tox": "comps/thing.tox",
         "parameters": {"subcompname": "inner"}},
        {"name": "list1", "type": "list", "family": "COMP", "externaltox": "comps/list.tox"}]}
    out["components/custom pars"] = {"operators": [
        {"name": "c1", "type": "base", "family": "COMP",
         "customPars": [{"name": "Speed", "type": "float", "default": 1.0, "page": "Controls"}],
         "parameters": {"Speed": 2.5}}]}
    # --- wires -----------------------------------------------------------------------
    out["wires/in and out order"] = {"operators": [
        {"name": "B", "type": "base", "family": "COMP", "operators": [
            {"name": "in10", "type": "in", "family": "TOP"},
            {"name": "in2", "type": "in", "family": "TOP"},
            {"name": "zin", "type": "in", "family": "TOP", "parameters": {"connectorder": -1}},
            {"name": "out1", "type": "out", "family": "TOP"}]},
        _null("s1"), _null("s2"), _null("s3")],
        "connections": [{"from": "s1", "to": "B", "to_input": 0},
                        {"from": "s2", "to": "B", "to_input": 1},
                        {"from": "s3", "to": "B/in10"}]}
    out["wires/inputs lists and numbers"] = {"operators": [
        _null("a"), _null("b"),
        {"name": "c", "type": "composite", "family": "TOP", "inputs": ["a", None, "b"]},
        {"name": "d", "type": "composite", "family": "TOP",
         "inputs": [{"src": "a", "index": 1}]}],
        "connections": [{"source": "b", "target": "d", "target_input": 0}]}
    out["wires/too many inputs"] = {"operators": [
        _null("a"), _null("b"), _null("c")],
        "connections": [{"from": "a", "to": "c"}, {"from": "b", "to": "c"}]}
    out["wires/reference named in expressions"] = {"operators": [
        {"name": "geo1", "type": "geo", "family": "COMP"},
        {"name": "cam1", "type": "cam", "family": "COMP"},
        {"name": "r1", "type": "render", "family": "TOP",
         "expressions": {"geometry": "op('geo1')"}}],
        "connections": [{"from": "geo1", "to": "r1"}]}
    out["wires/conversion op"] = {"operators": [
        {"name": "s1", "type": "sphere", "family": "SOP"},
        {"name": "c1", "type": "sopto", "family": "CHOP"}],
        "connections": [{"from": "s1", "to": "c1"}]}
    # --- item lists / POPs -----------------------------------------------------------
    out["items/point pop nested"] = {"containers": [{"name": "c", "operators": [
        {"name": "pt", "type": "point", "family": "POP",
         "parameters": {"pt0pos": [0, 0, 0], "pt1pos": [1, 1, 1]}}],
        "children": [{"name": "ignored", "type": "null", "family": "POP"}]}]}
    # --- odd shapes ------------------------------------------------------------------
    out["odd/not objects"] = {"operators": [7, "x", {"name": "a", "type": "null", "family": "TOP"}],
                              "containers": [None]}
    out["odd/unread keys"] = {"operators": [
        {"name": "a", "type": "null", "family": "TOP", "paramters": {"x": 1}, "custom": 1}]}
    out["odd/positions"] = {"operators": [
        _null("a", position={"x": 10, "y": 20}), _null("b", position={"tile": [30, 40, 130, 90]}),
        _null("c", position="left"), _null("d", position=["100", "50"]),
        _null("e", position={"tile": None, "viewport": [0, 0, 1]})]}
    out["odd/duplicate names"] = {"operators": [_null("a"), _null("a")]}
    out["odd/network_design wrapper"] = {"network_design": {"operators": [_null("a")]}}
    out["odd/flags"] = {"operators": [
        {"name": "geo1", "type": "geo", "family": "COMP",
         "flags": {"render": True, "display": True}, "operators": [
             {"name": "s", "type": "sphere", "family": "SOP",
              "flags": {"render": True, "display": True}}]}]}
    out["odd/meta tox mode"] = {"meta": {"mode": "tox", "project_name": "widget"},
                                "operators": [_null("a"), _null("b", parent="g")]}
    # --- component types (ticket 74) --------------------------------------------------
    # every way to say "a component" the token resolver reads, each with a child under
    # each of the three child keys
    for spelling, family in (("base", "COMP"), ("COMP:base", None), ("base", None),
                             ("baseCOMP", None), ("basecomp", None), ("baseComp", None),
                             ("containerCOMP", None), ("geometryCOMP", None),
                             ("geoCOMP", None), ("cameraCOMP", None), ("nullCOMP", None),
                             ("replicatorCOMP", None)):
        def comp(name, key, kids=None, **kw):
            kids = kids or [_null("inside")]
            node = {"name": name, "type": spelling, **kw}
            if family:
                node["family"] = family
            node[key] = {"operators": kids} if key == "network" else kids
            return node
        tag = f"{spelling}+{family}" if family else spelling
        out[f"comp types/{tag} child keys"] = {"operators": [
            _null("a"), comp("c1", "operators"), comp("c2", "network"), comp("c3", "children")]}
        out[f"comp types/{tag} wired and nested"] = {
            "operators": [
                _null("a"),
                comp("c", "operators", kids=[
                    {"name": "in1", "type": "in", "family": "TOP"},
                    comp("deep", "children", kids=[
                        {"name": "n", "type": "noise", "family": "TOP",
                         "parameters": {"period": 2}}]),
                    {"name": "out1", "type": "out", "family": "TOP"}],
                    connections=[{"from": "in1", "to": "out1"}]),
                _null("z")],
            "containers": [{"name": "box", "operators": [comp("c", "network")]}],
            "connections": [{"from": "a", "to": "c"}, {"from": "c", "to": "z"}]}
    # --- a wire into a component with no In ops ---------------------------------------
    no_in = {"name": "c", "type": "base", "family": "COMP", "operators": [_null("x")]}
    wire = [{"from": "a", "to": "c"}]
    out["comp wires/no In ops, top level"] = {"operators": [_null("a"), no_in],
                                              "connections": wire}
    out["comp wires/no In ops, in a container"] = {"containers": [
        {"name": "box", "operators": [_null("a"), no_in], "connections": wire}]}
    out["comp wires/no In ops, in a component"] = {"operators": [
        {"name": "box", "type": "base", "family": "COMP", "operators": [_null("a"), no_in],
         "connections": wire}]}
    out["comp wires/no In ops, numbered"] = {"containers": [
        {"name": "box", "operators": [_null("a"), no_in],
         "connections": [{"from": "a", "to": "c", "to_input": 0}]}]}
    out["comp wires/names an In op that is not there"] = {"containers": [
        {"name": "box", "operators": [_null("a"), {
            "name": "c", "type": "base", "family": "COMP",
            "operators": [{"name": "in1", "type": "in", "family": "TOP"}]}],
         "connections": [{"from": "a", "to": "c/in9"}]}]}
    # --- a component with no name, no family -------------------------------------------
    out["comp odd/no name"] = {"operators": [
        _null("a"), _null("b"),
        {"type": "base", "family": "COMP", "operators": [_null("x")]}, _null("d")]}
    out["comp odd/no name, in a container"] = {"containers": [{"name": "box", "operators": [
        _null("a"), {"type": "base", "family": "COMP", "operators": [_null("x")]}]}]}
    out["comp odd/no family, type container"] = {"operators": [
        {"name": "c", "type": "container", "network": {"operators": [_null("x")]}}]}
    out["comp odd/no family, nested"] = {"containers": [{"name": "box", "operators": [
        {"name": "c", "type": "container", "children": [_null("x")]}]}]}
    # --- a wire that repeats a reference ------------------------------------------------
    out["wires/render names its geometry and is wired from it"] = {"operators": [
        {"name": "geo1", "type": "geo", "family": "COMP"},
        {"name": "cam1", "type": "camera", "family": "COMP"},
        {"name": "r", "type": "render", "family": "TOP",
         "parameters": {"geometry": "geo1", "camera": "cam1"}}],
        "connections": [{"from": "geo1", "to": "r"}]}
    out["wires/chopto names its chop and is wired from it"] = {"operators": [
        {"name": "ch", "type": "noise", "family": "CHOP"},
        {"name": "t", "type": "chopto", "family": "TOP", "parameters": {"chop": "ch"}}],
        "connections": [{"from": "ch", "to": "t"}]}
    # --- ticket 78: a component described twice ------------------------------------------
    chop = {"name": "chop1", "type": "noise", "family": "CHOP"}
    geo = {"name": "geo1", "type": "geo", "family": "COMP", "position": [400, 0],
           "parameters": {"instancing": "on", "instanceop": "chop1"}}
    sphere = [{"name": "sphere1", "type": "sphere", "family": "SOP"}]

    def twice(entry, op=None, **more):
        return {"operators": [chop, dict(geo, **(op or {}))],
                "containers": [dict({"name": "geo1"}, **entry)], **more}

    out["twice/an operator and a containers entry"] = twice({"operators": sphere})
    out["twice/the entry holds wires"] = twice({"operators": sphere + [
        {"name": "out1", "type": "out", "family": "SOP"}],
        "connections": [{"from": "sphere1", "to": "out1"}]})
    out["twice/the entry lists under network"] = twice({"network": {"operators": sphere}})
    out["twice/the entry repeats the type"] = twice(
        {"type": "geo", "family": "COMP", "operators": sphere})
    out["twice/the entry spells the type geometryCOMP"] = twice(
        {"type": "geometryCOMP", "operators": sphere})
    out["twice/the entry gives another type"] = twice(
        {"type": "base", "family": "COMP", "operators": sphere})
    out["twice/parameters in both"] = twice(
        {"operators": sphere, "parameters": {"tx": 1}})
    out["twice/one parameter, two values"] = twice(
        {"operators": sphere, "parameters": {"instanceop": "other"}})
    out["twice/two positions"] = twice({"operators": sphere, "position": [0, 0]})
    out["twice/both list an inside"] = twice({"operators": sphere}, op={"operators": [
        {"name": "box1", "type": "box", "family": "SOP"}]})
    out["twice/the operator is no component"] = {
        "operators": [_null("x")], "containers": [{"name": "x", "operators": sphere}]}
    out["twice/the operator loads a file"] = {
        "operators": [{"name": "x", "external_tox": "a.tox"}],
        "containers": [{"name": "x", "operators": sphere}]}
    out["twice/below the top level"] = {"containers": [{"name": "rig", "operators": [chop, geo],
                                                        "containers": [{"name": "geo1",
                                                                        "operators": sphere}]}]}
    out["twice/wired from beside it"] = twice(
        {"operators": [{"name": "in1", "type": "in", "family": "SOP"}]},
        operators=[{"name": "box1", "type": "box", "family": "SOP"}, chop, geo],
        connections=[{"from": "box1", "to": "geo1"}])
    out["twice/two containers of one name"] = {"containers": [
        {"name": "c", "operators": [_null("a")]}, {"name": "c", "operators": [_null("b")]}]}
    # --- ticket 78: an operator listed where no build reads it -----------------------------
    out["unread/inside an operator that is no component"] = {"operators": [
        dict(_null("x"), operators=[_null("b")])]}
    out["unread/inside a component that loads a file"] = {"operators": [
        {"name": "e", "external_tox": "a.tox", "operators": [_null("b")]}]}
    out["unread/under operators and under network"] = {"operators": [
        {"name": "c", "type": "base", "family": "COMP", "operators": [_null("a")],
         "network": {"operators": [_null("b")]}}]}
    out["unread/children given as an object"] = {"operators": [chop], "containers": [
        {"name": "geo1", "type": "geometry", "family": "COMP",
         "children": {"operators": sphere}}]}
    out["unread/operators given as an object"] = {"containers": [
        {"name": "box", "operators": {"a": _null("a")}}]}
    # --- ticket 78: a text beside a link, a text with no DAT ----------------------------
    def text_dat(name, **kw):
        return {"name": name, "type": "text", "family": "DAT", **kw}

    def linked(*beside, link="glsl1_pixel", **kw):
        return {"operators": [dict({"name": "glsl1", "type": "glsl", "family": "TOP",
                                    "pixel_shader": FRAG, "parameters": {"pixeldat": link}},
                                   **kw), *beside]}

    out["text link/a pixel shader and pixeldat"] = linked()
    out["text link/a pixel shader and pixeldat, linked build"] = dict(
        linked(), standalone=False)
    out["text link/a link of another name"] = linked(link="my_shader")
    out["text link/a compute shader and computedat"] = {"operators": [
        {"name": "glsl1", "type": "glsl", "family": "POP", "shader": "void main(){}\n",
         "parameters": {"computedat": "glsl1_compute"}}]}
    out["text link/the DAT is in the design, without text"] = linked(
        text_dat("my_shader"), link="my_shader")
    out["text link/the DAT is in the design, same text"] = linked(
        text_dat("my_shader", content=FRAG), link="my_shader")
    out["text link/the DAT is in the design, another text"] = linked(
        text_dat("my_shader", content="// another\n"), link="my_shader")
    out["text link/the link names an operator that is no DAT"] = linked(
        _null("in1"), link="in1")
    out["text link/the link is a path"] = linked(link="../my_shader")
    out["text link/a link and no text"] = {"operators": [
        {"name": "glsl1", "type": "glsl", "family": "TOP",
         "parameters": {"pixeldat": "my_shader"}}, text_dat("my_shader", content=FRAG)]}
    out["text link/callbacks and a link, in a container"] = {"containers": [{
        "name": "box", "operators": [
            {"name": "s", "type": "script", "family": "CHOP", "callbacks": "def onCook(o):\n\treturn\n",
             "parameters": {"callbacks": "s_code"}}]}]}
    out["text/one text in two fields"] = {"operators": [
        {"name": "glsl1", "type": "glsl", "family": "TOP", "shader": FRAG,
         "pixel_shader": "// another\n"}]}
    out["text/the same text in two fields"] = {"operators": [
        {"name": "glsl1", "type": "glsl", "family": "TOP", "shader": FRAG, "pixel_shader": FRAG}]}
    out["text/on an operator with no DAT for it"] = {"operators": [
        {"name": "n", "type": "noise", "family": "CHOP", "content": "hello"}]}
    out["text/on a component written with operators inside"] = {"operators": [
        {"name": "c", "type": "base", "family": "COMP", "script": "print(1)",
         "operators": [_null("a")]}]}
    out["text/a DAT's text in two fields"] = {"operators": [
        text_dat("t", script="one", content="two")]}
    table = {"name": "t", "type": "table", "family": "DAT"}
    rows = [["name", "value"], ["a", "1"]]
    out["rows/table_data for a table"] = {"operators": [table], "table_data": {"t": rows}}
    out["rows/table_data for a table in a container"] = {
        "containers": [{"name": "c", "operators": [table]}], "table_data": {"t": rows}}
    out["rows/table_data for a name no operator has"] = {
        "operators": [table], "table_data": {"nope": rows}}
    out["rows/table_data for an operator that is no DAT"] = {
        "operators": [_null("a")], "table_data": {"a": rows}}
    out["rows/in the table and other rows in table_data"] = {
        "operators": [dict(table, rows=rows)], "table_data": {"t": [["x"], ["9"]]}}
    out["rows/in the table and the same rows in table_data"] = {
        "operators": [dict(table, rows=rows)], "table_data": {"t": rows}}

    # --- ticket 83: a parameter name under "params", by where the node stands -----------
    # the rows of the push review's finding 22, and a component's own custom parameters
    def noise(**kw):
        return {"name": "n1", "type": "noise", "family": "TOP", **kw}

    def base(name="b", **kw):
        return {"name": name, "type": "base", "family": "COMP", **kw}
    speed = [{"name": "Speed", "type": "float", "default": 1}]
    for word in ("nosuchpar", "pageindex"):
        par = {word: 1}
        out[f"param name/{word} in a containers entry"] = {
            "containers": [{"name": "box", "operators": [noise(params=par)]}]}
        out[f"param name/{word} on a child of a component"] = {
            "operators": [base(operators=[noise(params=par)])]}
        out[f"param name/{word} on a grandchild"] = {
            "operators": [base(operators=[base("c", operators=[noise(params=par)])])]}
        out[f"param name/{word} on a containers entry itself"] = {
            "containers": [{"name": "box", "params": par, "operators": [noise()]}]}
        out[f"param name/{word} at the top of a design in network_design"] = {
            "network_design": {"operators": [noise(params=par)]}}
        out[f"param name/{word} at the top level"] = {"operators": [noise(params=par)]}
        out[f"param name/{word} under parameters, nested"] = {
            "operators": [base(operators=[noise(parameters=par)])]}
        out[f"param name/{word} under parameters, top level"] = {
            "operators": [noise(parameters=par)]}
    out["param name/a declared custom parameter, nested, params"] = {
        "operators": [base(operators=[base("b2", customPars=speed, params={"Speed": 2})])]}
    out["param name/a declared custom parameter, nested, parameters"] = {
        "operators": [base(operators=[base("b2", customPars=speed,
                                           parameters={"Speed": 2})])]}
    out["param name/a declared custom parameter, top level, params"] = {
        "operators": [base("b2", customPars=speed, params={"Speed": 2})]}
    out["param name/a declared custom parameter, top level, parameters"] = {
        "operators": [base("b2", customPars=speed, parameters={"Speed": 2})]}
    out["param name/each value of a declared rgb parameter"] = {
        "operators": [base("b2", customPars=[{"name": "Tint", "type": "rgb"}],
                           params={"Tintr": 0.5, "Tintb": 1})]}
    out["param name/a name the component does not declare"] = {
        "operators": [base("b2", customPars=speed, params={"Speed": 2, "Gain": 1})]}
    out["param name/a bad value of a declared custom parameter"] = {
        "operators": [base("b2", customPars=speed, params={"Speed": "fast"})]}
    out["param name/custom parameters on an operator that is no component"] = {
        "operators": [noise(customPars=speed, params={"Speed": 2})]}
    # --- ticket 104: what reaches the parameter writer, and what it does with each -------
    # Everything the build takes out of a node's parameters before it writes them, the
    # values it sets itself, and each way a parameter goes on its way into the file.
    align = [{"name": "Align", "type": "menu", "menuNames": ["left", "right"],
              "menuLabels": ["Left", "Right"], "default": "left"},
             {"name": "Tint", "type": "rgb"}]

    def op(name, kind, family, **kw):
        return {"name": name, "type": kind, "family": family, **kw}

    out["writer/a container's own menu named like a built-in parameter"] = {"containers": [
        {"name": "c1", "customPars": align, "parameters": {"Align": "left", "w": 300}}]}
    out["writer/a component's own menu and one of its rgb values"] = {"operators": [
        op("c1", "container", "COMP", customPars=align,
           parameters={"Align": "right", "Tintr": 0.5, "w": 300, "h": {"expr": "me.digits"}})]}
    out["writer/the built-in parameter by its label, nothing declared"] = {"operators": [
        op("c1", "container", "COMP", parameters={"Align": "horizlr", "w": 300})]}
    out["writer/a component with children and its own menu"] = {"operators": [
        op("c1", "container", "COMP", customPars=align, parameters={"Align": "left", "w": 300},
           operators=[_null("in1")])]}
    out["writer/parent form, the parent's own menu"] = {"operators": [
        {"name": "c1", "type": "container", "customPars": align,
         "parameters": {"Align": "right", "w": 300}},
        op("n1", "noise", "TOP", parent="c1", parameters={"period": 2})]}
    out["writer/a palette component with parameters"] = {"operators": [
        {"name": "a1", "palette": "audioAnalysis", "parameters": {"Gain": 2, "w": 300}}]}
    out["writer/subcompname given twice on an external component"] = {"operators": [
        {"name": "c1", "external_tox": "comps/x.tox",
         "parameters": {"opviewer": "a", "SubCompName": "inner", "subcompname": "second"}}]}
    out["writer/subcompname on a component that loads no file"] = {"operators": [
        op("c1", "base", "COMP", parameters={"subcompname": "inner"})]}
    for label, more in (("a file link in the parameters", {}),
                        ("a file link in the parameters, linked build", {"standalone": False})):
        out[f"writer/{label}"] = {"operators": [
            op("d1", "text", "DAT", parameters={"File": "scripts/a.txt", "syncfile": True,
                                                 "language": "glsl", "wordwrap": True})], **more}
    out["writer/a file field and loadonstart in the parameters"] = {"operators": [
        op("d1", "text", "DAT", file="scripts/b.txt",
           parameters={"LoadOnStart": 1, "language": "glsl"})]}
    out["writer/a DAT's file as an expression"] = {"operators": [
        op("d1", "text", "DAT", parameters={"File": {"expr": "me.digits"}, "language": "glsl"})]}
    out["writer/syncfile on a DAT that names no file"] = {"operators": [
        op("d1", "text", "DAT", parameters={"SyncFile": True, "language": "glsl"})]}
    out["writer/the file parameter of an operator that is no DAT"] = {"operators": [
        op("m1", "moviefilein", "TOP", parameters={"file": "a.mov", "play": False})]}
    # --- ticket 156: a parameter named in another letter case, or given twice -----------
    for kind, family, name, value in (
            ("webserver", "DAT", "MinProtocol", "tls13"), ("sopto", "POP", "Polygons", "ignore"),
            ("alembicin", "POP", "LoadType", "immediate"),
            ("texturemap", "POP", "Outsidenearfaru", 0.5),
            ("noise", "TOP", "PERIOD", 2), ("sopto", "CHOP", "AttribScope", "N"),
            ("glsl", "POP", "OutputAttrs", "N"), ("glsl", "TOP", "PixelDat", "own1"),
            ("script", "CHOP", "Callbacks", "own1"), ("line", "POP", "PT0POSX", 2)):
        out[f"letter case/{name} of a {kind} {family}"] = {"operators": [
            op("n1", kind, family, parameters={name: value}),
            op("own1", "text", "DAT", text="# x")]}
    out["letter case/a GLSL TOP with uniforms and its own pixel DAT"] = {"operators": [
        op("n1", "glsl", "TOP", parameters={"PixelDat": "own1", "ComputeDat": ""},
           uniforms=[{"name": "uTime", "type": "float", "value": 1.0}]),
        op("own1", "text", "DAT", text="// x")]}
    out["letter case/a component's own parameter named like a built-in one"] = {"operators": [
        op("c1", "container", "COMP", customPars=[{"name": "Opacity", "type": "float"}],
           parameters={"Opacity": 0.3, "opacity": 0.7, "Display": False})]}
    out["letter case/one parameter given twice"] = {"operators": [
        op("n1", "noise", "TOP", parameters={"Period": 5, "period": 3, "t": [1, 2, 3], "tx": 9}),
        op("w1", "webserver", "DAT", parameters={"minprotocol": "tls13", "MinProtocol": "tls11"})]}
    out["letter case/an empty link to a helper DAT"] = {"operators": [
        op("g1", "glsl", "TOP", parameters={"pixeldat": ""})]}
    # a note: the inside TouchDesigner clones into it, and its size (ticket 282)
    said = {"Titletext": "Audio part", "Bodytext": "Reads the microphone"}
    clone = {"expr": "op.TDAnnotate.op('annotate', includeUtility=True)"}
    for what, more in {
            "nothing": {}, "title and text": {"parameters": said}, "params": {"params": said},
            "a mode and a colour": {"parameters": {"Mode": "networkbox", "Backcolorr": 0.2}},
            "TouchDesigner's own clone": {"parameters": {"clone": clone, **said}},
            "declared parameters": {"parameters": said, "customPars": [
                {"name": "Titletext", "style": "Str"}, {"name": "Bodytext", "style": "Str"}]},
            "its clone switched off": {"parameters": {"enablecloning": False, **said}},
            "a size": {"position": [0, 0, 600, 400]},
            "a size in tile": {"position": {"tile": [0, 0, 600, 400]}},
            "a size of nothing": {"position": [0, 0, 0, 0]},
            "operators inside": {"position": [0, 0, 600, 400], "parameters": said,
                                 "operators": [op("t1", "text", "DAT", content="x")]}}.items():
        note = op("a1", "annotate", "COMP", **more)
        out[f"a note/{what}"] = {"operators": [note, op("n1", "noise", "TOP", position=[50, 50])]}
        out[f"a note/{what}, in a component"] = {"operators": [
            op("box", "base", "COMP", operators=[note])]}
    out["a note/round two nodes that overlap"] = {"operators": [
        op("a1", "annotate", "COMP", position=[0, 0, 600, 400]),
        op("n1", "noise", "TOP", position=[50, 50]), op("n2", "noise", "TOP", position=[60, 60])]}
    out["a note/a parent of the parent form"] = {"operators": [
        op("a1", "annotate", "COMP", position=[0, 0, 600, 400], parameters=said),
        op("n1", "noise", "TOP", parent="a1")]}
    out["letter case/the two viewers of an Annotate COMP"] = {"operators": [
        op("a1", "annotate", "COMP", parameters={"opviewer": "a", "Opviewer": "b"})]}
    # --- ticket 163: what a point holds that the design gives no value for ----------------
    named = {"pt0pos": [0, 0, 0], "pt1pos": [1, 0, 0]}
    for kind in ("line", "point", "primitive"):
        for name in ("color", "n", "pointscale"):
            out[f"point defaults/{name} of a {kind} POP"] = {"operators": [
                op("l1", kind, "POP", parameters={"attr0name": name, **named})]}
    out["point defaults/a line coloured by its attribute"] = {"operators": [
        op("l1", "line", "POP", parameters={
            "attr0name": "color", "attr0value0": 1, "attr0value1": 0.5, "attr0value3": 0.5, **named})]}
    out["point defaults/four components of its own"] = {"operators": [
        op("l1", "line", "POP", parameters={"attr0customname": "foo", "attr0numcomps": "4", **named})]}
    # The flags a new operator has on (ticket 212), and a Geometry COMP with nothing to draw
    on, ball = {"render": True, "display": True}, {"name": "sphere1", "type": "SOP:sphere"}
    scene = [op("cam1", "cam", "COMP"), op("light1", "light", "COMP"),
             op("render1", "render", "TOP", parameters={"geometry": "geo1", "camera": "cam1",
                                                        "lights": "light1"})]
    for name, geo in {
            "a scene without flags": {"operators": [ball]},
            "a scene whose sphere is on": {"operators": [dict(ball, flags=on)]},
            "a scene switched off": {"operators": [dict(ball, flags=on)],
                                     "flags": {"render": False}},
            "one flag given": {"operators": [dict(ball, flags=on)], "flags": {"viewer": True}},
            "nothing inside": {}, "words for on and off": {"flags": {"render": "off"}},
            "no value of a flag": {"flags": {"render": "banana", "display": 2}},
            "not picked and not shown": {"flags": {"pickable": False, "expose": False}}}.items():
        out[f"operator flags/{name}"] = {"operators": [op("geo1", "geo", "COMP", **geo), *scene]}
    out["operator flags/inside a component"] = {"operators": [
        op("outer", "base", "COMP", operators=[op("geo1", "geo", "COMP", operators=[ball])])]}
    out["operator flags/the parent form"] = {"operators": [
        op("geo1", "geo", "COMP"), dict(ball, parent="geo1", flags=on)]}
    out["operator flags/on what is loaded from a file"] = {"operators": [
        {"name": "t1", "palette": "teapotExample", "flags": {"render": False}},
        op("x1", "base", "COMP", external_tox="x.tox", flags={"viewer": True})]}
    out["operator flags/every component type"] = {"operators": [
        op(f"{kind}1", kind, "COMP") for kind in (
            "actor annotate base blend bone bulletsolver button camera camerablend container "
            "environmentlight fbx geotext gltfin gltfout handle light null slider usd").split()]}
    # The components TouchDesigner fills when it makes one, and a build leaves empty (ticket 249)
    for kind in ("button", "slider", "field", "table", "animation", "time"):
        empty, null = op("c", kind, "COMP"), op("n", "null", "DAT" if kind == "field" else "CHOP")
        for name, design in {
                "alone": {"operators": [empty]}, "in containers": {"containers": [empty]},
                "inside a component": {"operators": [op("ui", "container", "COMP", operators=[empty])]},
                "with something inside": {"operators": [op("c", kind, "COMP", operators=[null])]},
                "with a clone": {"operators": [
                    op("c", kind, "COMP", parameters={"clone": f"/sys/TDTox/defaultCOMPs/{kind}"})]},
                "wired": {"operators": [empty, null], "connections": [{"from": "c/out1", "to": "n"}]},
                "wired in containers": {"operators": [null], "containers": [empty],
                                        "connections": [{"from": "c/out1", "to": "n"}]}}.items():
            out[f"built empty/{kind} {name}"] = design
    out["writer/list items beside another parameter"] = {"operators": [
        op("l1", "line", "POP", parameters={"pt0pos": [1, 2, 3], "pt1posx": 4, "numpts": 2})]}
    out["writer/a list field by its label"] = {"operators": [
        op("l1", "line", "POP", parameters={"Position": [1, 2, 3], "numpts": 2})]}
    out["writer/a layer of a Layer Mix TOP beside another parameter"] = {"operators": [
        op("m1", "layermix", "TOP", parameters={"lay0opacity": 0.5, "resmult": True})]}
    out["writer/list item names on an operator with no list"] = {"operators": [
        op("n1", "noise", "TOP", parameters={"pt0posx": 4, "period": 2})]}

    def shader(**kw):
        return _glsl("g1", uniforms={"uScale": 1.5}, **kw)

    out["writer/a GLSL TOP with uniforms, links left out"] = {"operators": [
        shader(parameters={"outputresolution": "custom", "resolution": [64, 64]})]}
    out["writer/a GLSL TOP with uniforms and an empty link"] = {"operators": [
        shader(parameters={"computedat": "", "outputresolution": "custom"})]}
    out["writer/a GLSL TOP with uniforms and its pixel DAT named"] = {"operators": [
        {"name": "g1", "type": "glsl", "family": "TOP", "uniforms": {"uScale": 1.5},
         "parameters": {"pixeldat": "my_pixel", "outputresolution": "custom"}},
        op("my_pixel", "text", "DAT", text=FRAG)]}
    out["writer/a GLSL TOP with uniforms and a compute DAT of its own"] = {"operators": [
        shader(parameters={"computedat": "my_compute", "seed": 1}),
        op("my_compute", "text", "DAT", text="void main(){}\n")]}
    out["writer/a GLSL TOP with uniforms and shader_dat"] = {"operators": [
        {"name": "g1", "type": "glsl", "family": "TOP", "uniforms": {"uScale": 1.5},
         "parameters": {"shader_dat": "my_pixel", "inputfiltertype": "nearest"}},
        op("my_pixel", "text", "DAT", text=FRAG)]}
    out["writer/a GLSL TOP without uniforms and an empty link"] = {"operators": [
        _glsl("g1", parameters={"computedat": "", "outputresolution": "custom"})]}
    out["writer/a design DAT of the helper's name before the GLSL TOP"] = {"operators": [
        op("g1_compute", "text", "DAT", text="void main(){}\n"),
        shader(parameters={"computedat": "", "outputresolution": "custom"})]}
    # a link set by the label in one word (ticket 172)
    mine = {"name": "mine", "type": "text", "family": "DAT", "text": "# mine"}
    for label, host in {
            "a Script CHOP": {"type": "CHOP:script", "parameters": {"callbacksdat": "mine"}},
            "an Ableton Link CHOP": {"type": "CHOP:ableton",
                                     "parameters": {"callbacksdat": "mine"}},
            "a GLSL TOP": {"type": "TOP:glsl", "parameters": {"pixelshader": "mine"}},
            "a GLSL TOP with uniforms": {
                "type": "TOP:glsl", "parameters": {"PixelShader": "mine"},
                "uniforms": [{"name": "uA", "type": "float", "value": 1.0}]},
            "an empty link": {"type": "CHOP:ableton", "parameters": {"callbacksdat": ""}},
            "the name beside it": {"type": "CHOP:script", "parameters": {
                "callbacks": "mine", "callbacksdat": "mine"}}}.items():
        out[f"writer/a helper link by its label, {label}"] = {
            "operators": [mine, {"name": "cb", **host}]}
    out["writer/an operator of the helper's name that is no DAT, before the GLSL TOP"] = {
        "operators": [op("g1_compute", "null", "TOP"),
                      shader(parameters={"computedat": "", "outputresolution": "custom"})]}
    box = op("box1", "box", "SOP")
    out["writer/SOP to CHOP, source from its wire"] = {
        "operators": [box, op("s1", "sopto", "CHOP")],
        "connections": [{"from": "box1", "to": "s1"}]}
    out["writer/SOP to CHOP, source and scope given"] = {
        "operators": [box, op("s1", "sopto", "CHOP", parameters={"sop": "box1",
                                                                  "attribscope": "P N"})],
        "connections": [{"from": "box1", "to": "s1"}]}
    out["writer/SOP to CHOP, the source in another case"] = {
        "operators": [box, op("s1", "sopto", "CHOP", parameters={"SOP": "box1"})],
        "connections": [{"from": "box1", "to": "s1"}]}
    out["writer/SOP to CHOP, the scope under its old name"] = {"operators": [
        box, op("s1", "sopto", "CHOP", parameters={"sop": "box1", "attscope": "N"})]}
    out["writer/SOP to CHOP in a component, source from its wire"] = {"containers": [
        {"name": "c1", "operators": [box, op("s1", "sopto", "CHOP")],
         "connections": [{"from": "box1", "to": "s1"}]}]}
    out["writer/a GLSL POP with and without outputattrs"] = {"operators": [
        op("p1", "glsl", "POP", parameters={"seed": 1}),
        op("p2", "glsl", "POP", parameters={"outputattrs": "P Color"})]}
    out["writer/an alias beside the name it lands on"] = {"operators": [
        op("l1", "lfo", "CHOP", parameters={"type": "Sine", "wavetype": "ramp"}),
        op("n1", "noise", "TOP", parameters={"Monochrome": True, "mono": False}),
        op("g1", "group", "POP", parameters={"group": "a", "grname": "b"})]}
    out["writer/an alias, a label and a menu word of the two maps"] = {"operators": [
        op("l1", "lfo", "CHOP", parameters={"freq": 2, "type": "Sine"}),
        op("c1", "composite", "TOP", parameters={"Operation": "multiply"}),
        op("n1", "noise", "TOP", parameters={"Monochrome": True, "type": "Sparse"}),
        op("b1", "blur", "TOP", parameters={"FilterSize": 4})]}
    out["writer/every way to write a value"] = {"operators": [
        op("n1", "noise", "TOP", parameters={
            "type": {"value": "Sparse"}, "period": {"value": 7, "mode": "constant"},
            "amp": {"expr": "absTime.seconds"}, "harmon": "me.digits",
            "seed": {"value": "me.digits", "mode": "constant"},
            "rough": {"value": "me.digits", "mode": "expression"},
            "offset": {"expression": "op('l1')[0]", "value": 0.5}, "mono": True})]}
    out["writer/the list forms"] = {"operators": [
        op("n1", "noise", "TOP", parameters={
            "resolution": [1280, 720], "t": [1, {"expr": "me.digits"}, "op('a')[0]"],
            "Translate": {"value": [4, 5]}, "period": [1, 2]}),
        op("m1", "math", "CHOP", parameters={"fromrange": [0, 1],
                                             "torange": [{"value": 2}, "me.digits"]})]}
    # ticket 213: too few values, no expression, an entry that is no object, an empty cell
    out["writer/a vector with one value"] = {"operators": [
        op("n1", "noise", "TOP", parameters={"size": [9]})]}
    out["writer/an expression that is null"] = {"operators": [
        op("n1", "noise", "TOP", expressions={"period": None})]}
    out["writer/an expression that is null beside a value"] = {"operators": [
        op("n1", "noise", "TOP", parameters={"period": 3}, expressions={"period": None})]}
    out["writer/an operator inside a component that is null"] = {"operators": [
        op("b1", "base", "COMP", operators=[op("n1", "noise", "TOP"), None])]}
    out["writer/table cells and a row that are null"] = {"operators": [
        op("t1", "table", "DAT", rows=[["a", None, "c"], None, [None, 1]])]}
    out["writer/names that are no parameter names"] = {"operators": [
        op("n1", "noise", "TOP", parameters={"No Such Label": 3, "t ": [1, 2], "mono": True}),
        op("g1", "group", "POP", parameters={"Group Name": "a"})]}
    out["writer/a file path that looks like an expression"] = {"operators": [
        op("b1", "base", "COMP", parameters={"externaltox": "me.tox",
                                             "file": "ext.assets/x.tox"})]}
    out["writer/a value that is no value"] = {"operators": [
        op("n1", "noise", "TOP", parameters={"type": "sparse", "period": {"x": 1}})]}
    out["writer/a value that is null"] = {"operators": [
        op("n1", "noise", "TOP", parameters={"period": None, "type": "sparse"})]}
    out.update(_component_wire_shapes())
    out.update(_raw_values())
    out.update(_object_values())
    out.update(_one_meaning())
    out.update(_two_spellings())
    out.update(_scripts_for_a_callbacks_dat())
    out.update(_helpers_of_the_right_kind())
    return out


def _object_values():
    """Ticket 166: each way to write a parameter value as an object, under both keys."""
    expr, wrong = {"expr": "me.digits"}, {"x": 1}
    out = {}
    for key in ("params", "parameters"):
        for label, kind, params in (
                ("read", ("noise", "TOP"), {
                    "period": expr, "seed": {"value": 2}, "mono": {"value": True},
                    "amp": {"expression": "me.digits"}, "t": [1, expr, {"value": 0}],
                    "gain": {"value": 2, "mode": "constant"}}),
                ("a resolution", ("noise", "TOP"), {"resolution": [expr, {"value": 32}]}),
                ("an indexed list", ("math", "CHOP"), {"fromrange": [0, expr]}),
                ("no build reads it", ("noise", "TOP"), {"period": wrong}),
                ("no build reads a component", ("noise", "TOP"), {"t": [1, wrong, 0]}),
                ("in a list that is not split", ("noise", "TOP"), {"period": [1, expr]})):
            out[f"object/{label}, under {key}"] = {"operators": [
                {"name": "n1", "type": kind[0], "family": kind[1], key: params}]}
    return out


def _one_meaning():
    """Ticket 97: what a table's rows are, a design that says a thing twice, a name in a
    text field, two names that are one file, and the "parent" form beside another one."""
    out = {}

    def op(name, kind, **kw):
        family, _, type_ = kind.partition(":")
        return {"name": name, "type": type_, "family": family, **kw}
    table, ramp = op("t", "DAT:table"), op("ramp1", "TOP:ramp")
    base, a, b = op("g", "COMP:base"), op("a", "TOP:noise"), op("b", "TOP:null")
    text = "name\tvalue\na\t1\nb\t2"
    shapes = {"a flat list": ["a", "b", "c"], "a flat list of one": ["a"],
              "a flat list of numbers": [1, 2.5, 3], "a list of rows": [["a", "b"], ["1", "2"]],
              "one row": [["a", "b", "c"]], "one column": [["a"], ["b"], ["c"]],
              "rows of unequal length": [["a", "b", "c"], ["1"]],
              "among rows, one that is not a list": [["a", "b"], "cd"],
              "text": text, "text with Windows line ends": text.replace("\n", "\r\n"),
              "text with old Mac line ends": text.replace("\n", "\r"),
              "a cell of 300 bytes": [["k", "x" * 300]],
              "300 rows": [[str(i), "v"] for i in range(300)],
              "objects": [{"name": "a", "value": 1}]}
    for label, value in shapes.items():
        out[f"row shapes/{label}"] = {"operators": [{**table, "rows": value},
                                                    {**ramp, "keys": value}]}
        out[f"row shapes/{label}, linked"] = {"standalone": False, "operators": [
            {**table, "rows": value, "file": "tables/t.tsv"}, {**ramp, "keys": value}]}
    flat = shapes["a flat list"]
    for field in ("data", "tableData", "content"):
        out[f"row shapes/a flat list, in \"{field}\""] = {"operators": [{**table, field: flat}]}
    out["row shapes/a flat list, in table_data"] = {
        "operators": [table], "table_data": {"t": flat}}
    out["row shapes/a flat list, in a component"] = {
        "operators": [{**base, "operators": [{**table, "rows": flat}]}]}
    out["row shapes/a flat list and its one row, given twice"] = {
        "operators": [{**table, "rows": ["a", "b"]}], "table_data": {"t": [["a", "b"]]}}
    out["row shapes/a flat list and a column, given twice"] = {
        "operators": [{**table, "rows": ["a", "b"]}], "table_data": {"t": [["a"], ["b"]]}}
    out["row shapes/a flat list beside the same row as text"] = {
        "operators": [{**table, "rows": ["a", "b"], "content": "a\tb"}]}
    out["row shapes/table_data under the name of a docked table"] = {
        "operators": [ramp], "table_data": {"ramp1_keys": [["pos"], ["0"]]}}

    def two(first, second, **more):
        return {**more, "containers": [
            {"name": "c1", "operators": [op("glsl1", "TOP:glsl", **first)]},
            {"name": "c2", "operators": [op("glsl1", "TOP:glsl", **second)]}]}
    other = FRAG.replace("1.0", "0.5")
    for label, second in (("two shaders", {"shader": other}), ("one shader", {"shader": FRAG}),
                          ("a shader and none", {})):
        out[f"one file/{label} for one name"] = two({"shader": FRAG}, second)
        out[f"one file/{label} for one name, linked"] = two({"shader": FRAG}, second,
                                                            standalone=False)
    for label, second in (("one text", "x"), ("two texts", "y")):
        out[f"one file/{label} for one file of two DATs"] = {"standalone": False, "operators": [
            op("t1", "DAT:text", content="x", file="scripts/a.txt"),
            op("t2", "DAT:text", content=second, file="scripts/a.txt")]}
    out["one file/two operators, other capitals"] = {
        "operators": [op("Noise1", "TOP:noise"), op("noise1", "CHOP:noise")]}
    out["one file/two containers, other capitals"] = {"containers": [
        {"name": "Box", "operators": [a]}, {"name": "box", "operators": [b]}]}
    out["one file/an operator and a helper DAT, other capitals"] = {
        "operators": [_glsl("g"), op("G_Pixel", "TOP:noise")]}

    out["a name/a DAT in a shader field"] = {"operators": [
        op("g", "TOP:glsl", pixel_shader="frag"), op("frag", "DAT:text", content=FRAG)]}
    out["a name/a DAT in a callbacks field"] = {"operators": [
        op("timer1", "CHOP:timer", callbacks="cb"), op("cb", "DAT:text", content="x = 1")]}
    out["a name/the operator itself as its link"] = {"operators": [
        op("g", "TOP:glsl", pixel_shader=FRAG, parameters={"pixeldat": "g"})]}
    out["a name/children given as names"] = {
        "operators": [{**base, "children": ["a", "b"]}, a, b]}

    inner = [{"name": "inner", "operators": [a]}]
    out["said twice/one list under two keys"] = {
        "operators": [{**base, "operators": [a, b], "children": [dict(a), dict(b)]}]}
    out["said twice/an operator whose inside is containers"] = {
        "operators": [{**base, "containers": inner}]}
    out["said twice/an operator and an entry that holds containers"] = {
        "operators": [base], "containers": [{"name": "g", "containers": inner}]}
    out["external/a containers entry"] = {"containers": [{"name": "e", "external_tox": "x.tox"}]}
    out["external/a containers entry with operators"] = {"containers": [
        {"name": "e", "external_tox": "x.tox", "operators": [a]}]}

    def inside(node, parent="g"):
        return {**node, "parent": parent}
    wire = [{"from": "a", "to": "b"}]
    out["parent/the root"] = {"operators": [inside(a, "/project1"), inside(b, "project1")],
                              "connections": wire}
    out["parent/a chain"] = {"operators": [op("o", "COMP:base"), inside(base, "o"), inside(a)]}
    out["parent/beside an entry"] = {
        "operators": [inside(a)], "containers": [{"name": "g", "operators": [b]}]}
    out["parent/beside a list of its own"] = {
        "operators": [{**base, "operators": [b]}, inside(a)]}
    out["parent/an entry that names the root"] = {"operators": [base, inside(a)], "containers": [
        {"name": "g", "parent": "/project1", "operators": [b]}]}
    out["parent/a wire out"] = {"operators": [base, inside(a), b], "connections": wire}
    out["parent/a wire in"] = {"operators": [base, a, inside(b)], "connections": wire}
    out["parent/no component"] = {"operators": [b, inside(a, "b")]}
    out["parent/below the top level"] = {"operators": [
        {**base, "operators": [inside(a, "h")]}, op("h", "COMP:base")]}
    out["parent/one name in two components"] = {"operators": [
        base, op("h", "COMP:base"), inside(a), inside(b), inside(a, "h"), inside(b, "h")],
        "connections": wire}
    return out


def _two_spellings():
    """Ticket 211: one parameter given twice, as a conversion operator's source beside a
    wire and as any other parameter."""
    expr, out = {"expr": "me.digits"}, {}
    for label, given in (("the wire's own last", {"SOP": "s2", "sop": "s"}),
                         ("another last", {"SOP": "s", "sop": "s2"}),
                         ("another last, an expression", {"SOP": "s", "sop": {"expr": "op('s2')"}}),
                         ("an empty one last", {"SOP": "s2", "sop": ""})):
        out[f"two spellings/a source, {label}"] = {
            "operators": [{"name": "s", "type": "box", "family": "SOP"},
                          {"name": "s2", "type": "box", "family": "SOP"},
                          {"name": "x", "type": "sopto", "family": "CHOP", "parameters": given}],
            "connections": [{"from": "s", "to": "x"}]}
    for label, given in (("a number", {"Period": 5, "period": 3}),
                         ("a menu", {"type": "sparse", "Type": "random"}),
                         ("a toggle", {"Mono": True, "mono": False}),
                         ("a value, then an expression", {"Period": 5, "period": expr}),
                         ("an expression, then a value", {"Period": expr, "period": 5}),
                         ("two lists", {"T": [1, 2, 3], "t": [4, 5, 6]}),
                         ("a list and a component of it", {"t": [1, 2, 3], "tx": expr})):
        out[f"two spellings/{label}"] = {"operators": [
            {"name": "n1", "type": "noise", "family": "TOP", "parameters": given}]}
    out["two spellings/a value, and its expression apart"] = {"operators": [
        {"name": "n1", "type": "noise", "family": "TOP", "parameters": {"Period": 5},
         "expressions": {"period": "me.digits"}}]}
    return out


def _raw_values():
    """Ticket 105: ``{"raw": X}``, at each place a parameter value is read, and the shapes
    that are refused."""
    def op(name, kind, family, **kw):
        return {"name": name, "type": kind, "family": family, **kw}

    def raw(value):
        return {"raw": value}

    pars = [{"name": "Mode", "type": "menu", "menuNames": ["a", "b"], "menuLabels": ["A", "B"]},
            {"name": "Speed", "type": "float"}, {"name": "Tint", "type": "rgb"}]
    out = {}
    out["raw/a menu word, beside the same word without the form"] = {"operators": [
        op("l1", "lfo", "CHOP", parameters={"wavetype": raw("Sine")}),
        op("l2", "lfo", "CHOP", parameters={"wavetype": "Sine"})]}
    out["raw/a label for the name, a text like an expression, a number"] = {"operators": [
        op("c1", "composite", "TOP", parameters={"Operation": raw("Hard Light")}),
        op("n1", "noise", "TOP", parameters={"period": raw("me.digits"), "seed": raw(3)})]}
    out["raw/under params"] = {"operators": [
        op("n1", "noise", "TOP", params={"type": raw("Sparse"), "period": 2})]}
    out["raw/components of a list"] = {"operators": [
        op("n1", "noise", "TOP", parameters={"t": [raw("Over"), 2, 3],
                                              "resolution": [raw(64), 32]}),
        op("m1", "math", "CHOP", parameters={"fromrange": [raw(0), 1]})]}
    out["raw/a component's own parameters"] = {"operators": [
        op("b1", "base", "COMP", customPars=pars,
           parameters={"Mode": raw("zz"), "Speed": raw(2), "Tint": [raw(1), 0, 0]})]}
    out["raw/a container and the parent form"] = {"operators": [
        {"name": "k1", "type": "container", "parameters": {"align": raw("Left to Right")}},
        op("n1", "null", "TOP", parent="k1", parameters={"cookalways": raw("on")})]}
    out["raw/the order of two In operators"] = {
        "operators": [op("s1", "noise", "TOP"), op("s2", "ramp", "TOP"),
                      op("b1", "base", "COMP", operators=[
                          op("in1", "in", "TOP", parameters={"connectorder": raw(2)}),
                          op("in2", "in", "TOP", parameters={"connectorder": 1})])],
        "connections": [{"from": "s1", "to": "b1", "to_input": 0},
                        {"from": "s2", "to": "b1", "to_input": 1}]}
    out["raw/list items and their count"] = {"operators": [
        op("l1", "line", "POP", parameters={"pt": raw(3), "pt0posx": raw(4)})]}
    out["raw/the DAT a GLSL TOP links, and the text for it"] = {"operators": [
        _glsl("g1", parameters={"pixeldat": raw("my_px")})]}
    out["raw/a GLSL TOP with uniforms and an empty link"] = {"operators": [
        op("g1", "glsl", "TOP", uniforms={"uA": 1}, parameters={"computedat": raw("")})]}
    out["raw/a DAT's file"] = {"operators": [
        op("d1", "text", "DAT", parameters={"file": raw("a.txt"), "syncfile": raw(1)})]}
    out["raw/nine and more places"] = {"operators": [
        op(f"n{i}", "noise", "TOP", parameters={"period": raw(i)}) for i in range(1, 12)]}
    for label, value in (("a truth value", raw(True)), ("a list", raw([1, 2])),
                         ("beside another key", {"raw": 1, "value": 2})):
        out[f"raw/refused: {label}"] = {"operators": [
            op("n1", "noise", "TOP", parameters={"period": value})]}
    return out


def _component_wire_shapes():
    """Ticket 88: the wires into and out of a component the design defines, each at four
    places; the first wire into each conversion operator; a design four levels deep."""
    def op(name, family="TOP", kind="null", **kw):
        return {"name": name, "type": kind, "family": family, **kw}

    def comp(name, kids, wires=()):
        return {"name": name, "type": "base", "family": "COMP", "operators": list(kids),
                "connections": [{"from": a, "to": b} for a, b in wires]}

    def ins(*names):
        return [op(n, kind="in") for n in names]

    def outs(*names):
        return [op(n, kind="out") for n in names]

    shapes = {
        # refused by the wire rules
        "no In op named, two In ops": ([op("a"), comp("b", ins("in1", "in2"))], [("a", "b")]),
        "two wires with no In op named": (
            [op("a"), op("a2"), comp("b", ins("in1"))], [("a", "b"), ("a2", "b")]),
        "the only In op named and left open": (
            [op("a"), op("a2"), comp("b", ins("in1"))], [("a", "b"), ("a2", "b/in1")]),
        "no Out op named, two Out ops": ([comp("b", outs("out1", "out2")), op("z")], [("b", "z")]),
        "no Out op named, no Out ops": ([comp("b", [op("x")]), op("z")], [("b", "z")]),
        "an operator inside that is not an In op": (
            [op("a"), comp("b", ins("in1") + [op("x")])], [("a", "b/x")]),
        "an In op two levels inside": (
            [op("a"), comp("b", [comp("deep", ins("in1"))])], [("a", "b/deep/in1")]),
        "a source inside that is not an Out op": (
            [comp("b", [op("x")] + outs("out1")), op("z")], [("b/x", "z")]),
        "an Out op two levels inside": (
            [comp("b", [comp("deep", outs("out1"))]), op("z")], [("b/deep/out1", "z")]),
        "a component into itself": ([comp("b", ins("in1") + outs("out1"))], [("b", "b")]),
        # valid and built
        "no In op named, one In op": ([op("a"), comp("b", ins("in1"))], [("a", "b")]),
        "no Out op named, one Out op": ([comp("b", outs("out1")), op("z")], [("b", "z")]),
        "In and Out ops named": (
            [op("a"), comp("b", ins("in1", "in2") + outs("out1", "out2")), op("z")],
            [("a", "b/in2"), ("b/out2", "z")]),
        "one component into another": (
            [comp("b", outs("out1")), comp("c", ins("in1"))], [("b", "c")]),
        "an Out op into the In op of its own component": (
            [comp("b", ins("in1") + outs("out1"))], [("b/out1", "b/in1")]),
        "the Out suffix on an ordinary operator": ([op("a"), op("z")], [("a/out1", "z/in1")]),
    }
    out = {}
    for label, (ops, wires) in shapes.items():
        conns = [{"from": a, "to": b} for a, b in wires]
        out[f"comp wires/{label}, top level"] = {"operators": ops, "connections": conns}
        out[f"comp wires/{label}, in a base COMP"] = {"operators": [comp("outer", ops, wires)]}
        out[f"comp wires/{label}, in a containers entry"] = {"containers": [
            {"name": "outer", "operators": ops, "connections": conns}]}
        out[f"comp wires/{label}, two levels down"] = {"containers": [
            {"name": "far", "containers": [
                {"name": "outer", "children": ops, "connections": conns}]}]}
    for family, kind, source in (("CHOP", "sopto", ("SOP", "sphere")),
                                 ("CHOP", "topto", ("TOP", "noise")),
                                 ("CHOP", "datto", ("DAT", "table")),
                                 ("TOP", "chopto", ("CHOP", "noise")),
                                 ("SOP", "chopto", ("CHOP", "noise")),
                                 ("DAT", "chopto", ("CHOP", "noise")),
                                 ("DAT", "sopto", ("SOP", "sphere"))):
        out[f"conversion/first wire into {kind} {family}"] = {
            "operators": [op("src", *source), op("conv", family, kind)],
            "connections": [{"from": "src", "to": "conv"}]}
    # a wire written in the list above the component both its ends are in
    out["comp wires/no Out op named, written from above"] = {
        "operators": [comp("outer", [comp("b", outs("out1", "out2")), op("z")])],
        "connections": [{"from": "outer/b", "to": "outer/z"}]}
    out["comp wires/an Out op named, written from above"] = {
        "operators": [comp("outer", [comp("b", outs("out1", "out2")), op("z")])],
        "connections": [{"from": "outer/b/out1", "to": "outer/z"}]}
    # two faults on one wire: both are said
    out["comp wires/not an Out op, into an operator with no input"] = {
        "operators": [comp("b", [op("x")] + outs("out1")), op("c", "TOP", "moviefilein")],
        "connections": [{"from": "b/x", "to": "c"}]}
    # one wire written twice: one sentence
    out["comp wires/one faulty wire written twice"] = {
        "operators": [comp("b", [op("x")]), op("z")],
        "connections": [{"from": "b/x", "to": "z"}, {"source": "b/x", "target": "z"}]}
    out["conversion/a TOP into sopto CHOP"] = {
        "operators": [op("src", "TOP", "noise"), op("conv", "CHOP", "sopto")],
        "connections": [{"from": "src", "to": "conv"}]}
    out["conversion/two wires into sopto CHOP"] = {
        "operators": [op("s1", "SOP", "sphere"), op("s2", "SOP", "sphere"),
                      op("conv", "CHOP", "sopto")],
        "connections": [{"from": "s1", "to": "conv"}, {"from": "s2", "to": "conv"}]}
    # a component as the source, and a source parameter beside the wire (ticket 168)
    for family, kind, (sf, st) in (("CHOP", "sopto", ("SOP", "sphere")),
                                   ("CHOP", "topto", ("TOP", "noise")),
                                   ("CHOP", "datto", ("DAT", "table")),
                                   ("TOP", "chopto", ("CHOP", "noise")),
                                   ("SOP", "chopto", ("CHOP", "noise")),
                                   ("DAT", "chopto", ("CHOP", "noise")),
                                   ("DAT", "sopto", ("SOP", "sphere"))):
        for src in ("shape", "shape/out1"):
            ops = [comp("shape", [op("gen", sf, st), op("out1", sf, "out")]),
                   op("conv", family, kind)]
            level = {"operators": ops, "connections": [{"from": src, "to": "conv"}]}
            out[f"conversion/{src} into {kind} {family}"] = level
            out[f"conversion/{src} into {kind} {family}, one level down"] = {
                "operators": [dict(comp("x", ops), connections=level["connections"])]}
    for label, value in (("the same operator", "s1"), ("another operator", "s2"),
                         ("another operator, an expression", "op('s2')"),
                         ("an expression that names no one operator", "me.name")):
        out[f"conversion/a wire and a parameter, {label}"] = {
            "operators": [op("s1", "SOP", "sphere"), op("s2", "SOP", "sphere"),
                          op("conv", "CHOP", "sopto", parameters={"sop": value})],
            "connections": [{"from": "s1", "to": "conv"}]}
    out["conversion/a SOP into chopto SOP beside its chop"] = {
        "operators": [op("g", "SOP", "grid"), op("n", "CHOP", "noise"),
                      op("conv", "SOP", "chopto", parameters={"chop": "n"})],
        "connections": [{"from": "g", "to": "conv"}]}
    # the source parameter left empty, and a wire from the operator's own family (ticket 174)
    for family, kind, (sf, st) in (("CHOP", "sopto", ("SOP", "sphere")),
                                   ("CHOP", "topto", ("TOP", "noise")),
                                   ("CHOP", "datto", ("DAT", "table")),
                                   ("TOP", "chopto", ("CHOP", "noise")),
                                   ("SOP", "chopto", ("CHOP", "noise")),
                                   ("DAT", "chopto", ("CHOP", "noise")),
                                   ("DAT", "sopto", ("SOP", "sphere"))):
        for label, given in (("empty", ""), ("empty as raw", {"raw": ""})):
            out[f"conversion/a wire into {kind} {family}, its source {label}"] = {
                "operators": [op("src", sf, st),
                              op("conv", family, kind, parameters={sf.lower(): given})],
                "connections": [{"from": "src", "to": "conv"}]}
        out[f"conversion/a wire of its own family into {kind} {family}"] = {
            "operators": [op("src", family, "null"), op("conv", family, kind)],
            "connections": [{"from": "src", "to": "conv"}]}
        out[f"conversion/{kind} {family} with no source"] = {"operators": [op("conv", family, kind)]}
    # the "parent" form of a .tox: the family is the one of the operator in that parent
    two_parents = [op("out1", "SOP", "out", parent="solid"), op("out1", "CHOP", "out", parent="wave")]
    two_parents += [op("solid", "COMP", "base"), op("wave", "COMP", "base")]
    for src in ("solid", "wave"):
        out[f"conversion/{src}/out1 of the parent form into chopto SOP"] = {
            "operators": [*two_parents, op("conv", "SOP", "chopto")],
            "connections": [{"from": f"{src}/out1", "to": "conv"}]}
    out["conversion/out1 of the same parent into chopto SOP"] = {
        "operators": [*two_parents, op("conv", "SOP", "chopto", parent="wave")],
        "connections": [{"from": "wave/out1", "to": "wave/conv"}]}
    # out of a palette component, beside a source parameter that names another operator, the
    # component's other Out op or the wire's own (ticket 238)
    for key, wires, family, kind, reads, named in (
            ("splitter", ("b", "b/out_source"), "CHOP", "topto", "TOP",
             ("n", "b", "b/out_source", "b/out_uvs")),
            ("sliderVert", ("b", "b/valueOut"), "SOP", "chopto", "CHOP", ("n", "b/valueOut")),
            ("sliderVert", ("b",), "TOP", "chopto", "CHOP", ("n", "b")),
            ("sliderVert", ("b",), "CHOP", "topto", "TOP", ("n",)),
            ("superFormula", ("b",), "SOP", "chopto", "CHOP", ("n",))):
        for wire, given in ((w, g) for w in wires for g in (*named, None)):
            ops = [{"name": "b", "palette": key}, op("n", reads, "noise"),
                   op("conv", family, kind, **({"parameters": {reads.lower(): given}}
                                               if given else {}))]
            level = {"operators": ops, "connections": [{"from": wire, "to": "conv"}]}
            label = (f"conversion/{key} as {wire} into {kind} {family}, "
                     f"{reads.lower()} {given or 'left out'}")
            out[label] = level
            out[f"{label}, one level down"] = {
                "operators": [dict(comp("x", ops), connections=level["connections"])]}
    # numbers into a component whose In ops are listed in another order than TouchDesigner
    # counts them in, by connectorder and then by name (ticket 277)
    def ordered(**order):
        return [op(n, kind="in", parameters={"connectorder": i}) for n, i in order.items()]

    for label, found in (
            ("in1 and in2", ins("in1", "in2")), ("in2 before in1", ins("in2", "in1")),
            ("listed by name", ins("a", "b")), ("another order", ins("program_in", "preview_in")),
            ("numbered names and another", ins("deck1", "deck2", "camera")),
            ("the middle one alike", ins("z", "m", "a")),
            ("connectorder as listed", ordered(program_in=0, preview_in=1)),
            ("connectorder against the list", ordered(program_in=1, preview_in=0)),
            ("one connectorder for both", ordered(program_in=2, preview_in=2))):
        sources = [op(f"s{i}", kind="noise") for i in range(len(found))]
        numbers = [{"from": s["name"], "to": "m", "to_input": i} for i, s in enumerate(sources)]
        m, listed = comp("m", found), [s["name"] for s in sources]
        out[f"numbers into a component/{label}"] = {
            "operators": [*sources, m], "connections": numbers}
        out[f"numbers into a component/{label}, an inputs list"] = {
            "operators": [*sources, dict(m, inputs=listed)]}
        out[f"numbers into a component/{label}, a containers entry"] = {
            "operators": sources, "containers": [m], "connections": numbers}
        out[f"numbers into a component/{label}, one level down"] = {
            "operators": [dict(comp("x", [*sources, m]), connections=numbers)]}
        out[f"numbers into a component/{label}, by name"] = {
            "operators": [*sources, m], "connections": [
                {"from": s, "to": f"m/{i['name']}"} for s, i in zip(listed, found)]}
    # one name on two levels, or the project's own ("p" where a row names no project): each
    # wire belongs to its own level (ticket 173)
    def fed(name, source):
        """A component holding ``source`` wired into ``z``, and ``z`` alone when it is None."""
        inside = [op("z")] if source is None else [source, op("z")]
        return comp(name, inside, [(source["name"], "z")] if source else ())

    box = comp("b", [op("g", kind="noise")] + outs("out1"), [("g", "out1")])
    for label, first, second in (
            ("a source each", op("n", kind="noise"), op("m", kind="noise")),
            ("a wire in one of them", op("n", kind="noise"), None),
            ("a component of one name in each", box, box),
            ("a component in one, an operator of its name in the other", box,
             op("b", kind="noise")),
            ("a palette component of one name in each", {"name": "b", "palette": "noise"},
             {"name": "b", "palette": "noise"})):
        out[f"same name/{label}"] = {
            "operators": [fed("a", first), comp("x", [fed("a", second)])]}
    out["same name/a wire at the top level only"] = {
        "operators": [op("n", kind="noise"), op("z"), fed("a", None)],
        "connections": [{"from": "n", "to": "z"}]}
    for name in ("p", "project1"):
        out[f"same name/a component named {name}"] = {
            "operators": [dict(box, name=name), op("z")],
            "connections": [{"from": name, "to": "z"}]}
    # a node without a name that lists inputs, and a word of the builder's alias table with
    # its family (ticket 215)
    source, level = op("s", kind="noise"), {"type": "level", "family": "TOP", "inputs": ["s"]}
    filled = {"operators": [op("in1", kind="in")], "inputs": ["s"]}
    for label, given in (("no name", {}), ("an empty name", {"name": ""}),
                         ("a number as name", {"name": 5}), ("a list as name", {"name": ["x"]})):
        for what, node, key in (("operator", level, "operators"), ("entry", filled, "containers"),
                                ("palette entry", {"palette": "bloom", "inputs": ["s"]},
                                 "containers")):
            here = {"operators": [source]}
            here[key] = [*here.get(key, []), {**given, **node}]
            out[f"nameless with inputs/{what}, {label}"] = here
            out[f"nameless with inputs/{what}, {label}, one level down"] = {
                "operators": [{"name": "c", "type": "base", "family": "COMP", **here}]}
    for word, family in (("audioosc", "CHOP"), ("glsl_top", "TOP"), ("dattochop", "CHOP"),
                         ("createtable", "DAT"), ("hsvAdjust", "TOP"), ("audioosc", "TOP")):
        for label, node in (("a field", {"type": word, "family": family}),
                            ("a prefix", {"type": f"{family}:{word}"}),
                            ("an ending", {"type": word + family})):
            node = {"name": "a", **node}
            out[f"alias word/{word}, {family} as {label}"] = {"operators": [node]}
            out[f"alias word/{word}, {family} as {label}, one level down"] = {
                "operators": [comp("c", [node])]}
    # one name in two parents of the "parent" form: two operators (tickets 217 and 97)
    two = [{"name": "p", "type": "base", "family": "COMP"},
           {"name": "q", "type": "base", "family": "COMP"}]
    for mode in ("tox", "toe"):
        meta = {"meta": {"mode": mode}} if mode == "toe" else {}
        out[f"parent form/one name in two parents ({mode})"] = {**meta, "operators": two + [
            _null("a", parent="p"), _null("a", parent="q")]}
        out[f"parent form/one name in two made-up parents ({mode})"] = {**meta, "operators": [
            _null("a", parent="p"), _null("a", parent="q")]}
        out[f"parent form/one name at the top level and in a parent ({mode})"] = {
            **meta, "operators": two[:1] + [_null("a"), _null("a", parent="p")]}
        out[f"parent form/custom parameters of one name in two parents ({mode})"] = {
            **meta, "operators": two + [
                {"name": "a", "type": "base", "family": "COMP", "parent": "p",
                 "customPars": [{"name": "Speed"}], "params": {"Speed": 2}},
                {"name": "a", "type": "base", "family": "COMP", "parent": "q",
                 "customPars": [{"name": "Size"}], "params": {"Size": 3}}]}
    out["parent form/one name twice in one parent"] = {"operators": two + [
        _null("a", parent="p"), _null("a", parent="p")]}
    # ... and their wires: each stays in its parent (ticket 235)
    pair = [{"name": "n", "type": "noise", "family": "TOP", "parent": "p"},
            {"name": "m", "type": "composite", "family": "TOP", "parent": "p"},
            {"name": "n", "type": "ramp", "family": "TOP", "parent": "q"},
            {"name": "m", "type": "null", "family": "TOP", "parent": "q"}]
    out["parent form wires/one name in two parents, by path"] = {
        "operators": pair, "connections": [{"from": f"{p}/n", "to": f"{p}/m"} for p in "pq"]}
    out["parent form wires/one name in two parents, by inputs"] = {"operators": [
        dict(o, inputs=["n"]) if o["name"] == "m" else o for o in pair]}
    out["parent form wires/one name in two parents, numbered"] = {
        "operators": pair, "connections": [{"from": f"{p}/n", "to": f"{p}/m", "to_input": 0}
                                           for p in "pq"]}
    out["parent form wires/only one of two lists an input"] = {"operators": [
        dict(o, inputs=["n"]) if o["name"] == "m" and o["parent"] == "q" else o for o in pair]}
    out["parent form wires/a bare wire two parents could mean"] = {
        "operators": pair, "connections": [{"from": "n", "to": "m"}]}
    out["parent form wires/a bare wire its source settles"] = {"operators": [
        pair[0], pair[1], {"name": "m", "type": "null", "family": "TOP"}],
        "connections": [{"from": "n", "to": "m"}]}
    out["parent form wires/one name at the top level and in a parent"] = {"operators": [
        {"name": "n", "type": "noise", "family": "TOP"},
        {"name": "m", "type": "composite", "family": "TOP", "inputs": ["n"]},
        pair[0], dict(pair[1], inputs=["n"])]}
    # a palette reference below the top level: a name nobody registered, and parameter
    # values the build does not apply (ticket 217)
    for label, value in (("an unregistered name", {"palette": "nosuchthing"}),
                         ("parameter values", {"palette": "audioAnalysis",
                                               "parameters": {"Gain": 2}})):
        pal = {"name": "pal", **value}
        out[f"palette below the top/{label}, one level down"] = {"operators": [
            {"name": "c", "type": "base", "family": "COMP", "operators": [pal]}]}
        out[f"palette below the top/{label}, two levels down in containers"] = {
            "containers": [{"name": "box", "containers": [
                {"name": "inner", "operators": [pal]}]}]}
    # an output of a component that lists nothing: one of its parameters fills it, or nothing
    # does (ticket 236)
    master = comp("k", [op("out1", kind="out"), op("out2", kind="out")])
    for label, node in (
            ("externaltox", op("c", "COMP", "base", parameters={"externaltox": "x.tox"})),
            ("clone", op("c", "COMP", "base", parameters={"clone": "k"})),
            ("an Engine COMP's file", op("c", "COMP", "engine", parameters={"file": "x.tox"})),
            ("nothing", op("c", "COMP", "base")), ("nothing, a Camera COMP", op("c", "COMP", "cam")),
            ("nothing, a Slider COMP", op("c", "COMP", "slider"))):
        for wired in (["c/out1"], ["c/out1", "c/out2"], ["c/picOut"], ["c"]):
            ops = [master, node, op("d", kind="composite", inputs=wired)]
            what = f"filled by {label}/{' and '.join(wired)}"
            out[what] = {"operators": ops}
            out[f"{what}, one level down"] = {"operators": [comp("w", ops)]}
        out[f"filled by {label}/../c/out1 into a conversion operator"] = {"operators": [
            master, node, comp("w", [op("s", "CHOP", "sopto", inputs=["../c/out1"])])]}
    # ... into a component that lists no In op, and beside another c in another parent, where
    # the one listed last decided for both
    filled = op("c", "COMP", "base", parameters={"externaltox": "x.tox"})
    plain, empty = op("c"), op("c", "COMP", "base")
    for label, node in (("a filled", dict(filled, name="d")), ("an empty", dict(empty, name="d"))):
        for to in ("d", "d/in1"):
            out[f"filled by externaltox/c/out1 into {label} component as {to}"] = {
                "operators": [filled, node], "connections": [{"from": "c/out1", "to": to}]}
    for label, here, there in (("filled", filled, plain), ("a TOP", plain, filled),
                               ("filled", filled, empty), ("empty", empty, filled)):
        for order in ("first", "last"):
            two = [dict(here, parent="p"), dict(there, parent="q")]
            ops = [dict(empty, name="p"), dict(empty, name="q"), op("d", parent="p"),
                   *(two if order == "first" else two[::-1])]
            beside = there.get("type") + (" that is filled" if there is filled else "")
            for wired in ("c/out1", "c/picOut"):
                out[f"one name in two parents/c {label}, listed {order}, beside a {beside}/{wired}"] = {
                    "operators": ops, "connections": [{"from": f"p/{wired}", "to": "p/d"}]}
    # a "parent" the .tox build cannot follow: a path, an operator that is no component
    # (ticket 241); and the spellings of a parent of the top level it still follows
    nested = {"name": "p", "type": "base", "family": "COMP", "operators": [
        {"name": "q", "type": "base", "family": "COMP", "operators": [_null("k")]}]}
    for value in ("p/q", "/project1/p/q"):
        out[f"parent given as/a path to a component inside another, {value}"] = {
            "operators": [nested, _null("m", parent=value)]}
    out["parent given as/a path to nothing"] = {"operators": [_null("n", parent="a/b")]}
    for kind, family in (("noise", "TOP"), ("wave", "CHOP"), ("text", "DAT")):
        out[f"parent given as/a {kind} {family}"] = {"operators": [
            {"name": "x", "type": kind, "family": family}, _null("n", parent="x")]}
    for value in ("/project1/geo1", "project1/geo1", "/p/geo1", "geo1/"):
        out[f"parent given as/the top level's geo1 as {value}"] = {"operators": [
            {"name": "geo1", "type": "geo", "family": "COMP"}, _null("n", parent=value)]}
    # a component's extension: Python as the text of a parameter (ticket 246)
    call, mod = "op('./MyExt').module.MyExt(me)", "me.mod.MyExt.MyExt(me)"
    held = [{"name": "MyExt", "type": "text", "family": "DAT",
             "text": "class MyExt:\n    def __init__(self, ownerComp):\n        pass\n"}]
    for label, given in (
            ("as the guide writes it", {"ext0object": call, "ext0name": "MyExt",
                                        "ext0promote": True}),
            ("two of them", {"ext0object": call, "ext1object": mod}),
            ("the older name", {"extension1": mod, "promoteextension1": True}),
            ("by its label", {"Object": call}),
            ("a value object", {"ext0object": {"value": call}}),
            ("a constant", {"ext0object": {"value": call, "mode": "constant"}}),
            ("raw", {"ext0object": {"raw": call}}),
            ("asked for as an expression", {"ext0object": {"expr": call}})):
        out[f"extension/{label}"] = {"operators": [
            {"name": "c1", "type": "base", "family": "COMP", "parameters": given,
             "operators": held}]}
    out["extension/a containers entry, params"] = {"containers": [
        {"name": "c1", "params": {"ext0object": call}, "operators": held}]}
    out["extension/two levels down"] = {"operators": [comp("outer", [
        {"name": "c1", "type": "container", "family": "COMP", "parameters": {"ext0object": call},
         "operators": held}])]}
    # texts a parameter file writes in another form: backslashes, quotation marks, letters
    # outside ASCII, two lines (ticket 260); the last stands as a file has it
    out["letters/in parameters"] = {"operators": [
        {"name": "videos", "type": "folder", "family": "DAT",
         "parameters": {"rootfolder": "C:\\My Videos\\", "extensions": "mov mp4"}},
        *({"name": f"t{n}", "type": "text", "family": "TOP",
           "parameters": {"text": text, "fontsizex": 20}} for n, text in enumerate((
               '"Hello World"', '"Hello"', 'say "hi" to me', "10 °C, Größe", "Größe",
               "C:\\media\\new.mov", "Line one\nLine two", {"expr": "'10 °C ' + me.name"},
               {"expr": 'str("a") + "b"'}, {"raw": "C:\\my x\\"},
               '"op(\\"n\\").name + me.name"')))]}
    out["letters/in custom parameters"] = {"operators": [
        {"name": "c1", "type": "base", "family": "COMP", "operators": [op("n")],
         "customPars": [
             {"name": "Title", "type": "str", "label": "Größe", "page": "Übersicht",
              "default": 'C:\\a "b"\\'},
             {"name": "Mode", "type": "menu", "menuNames": ["a", "b"], "page": "Übersicht",
              "menuLabels": ["Größe eins", '"zwei"']}],
         "parameters": {"Title": "10 °C\nzwei"}}]}
    out["count/four levels deep"] = {
        "operators": [op("a"), comp("b", [op("x"), comp("deep", [op("y"), op("z")])])],
        "containers": [{"name": "box", "children": [op("k")], "containers": [
            {"name": "inner", "operators": [op("m"), op("n")]}]}]}

    # --- what td_convert gives back builds the same (ticket 239) -------------------------
    # The root in front of an end, a helper DAT the build docks, a root the design calls by
    # another name, and a "path" that does not say what "name" says.
    a, c = {"name": "a", "type": "TOP:noise"}, {"name": "c", "type": "TOP:composite"}
    glsl, reads = {"name": "g", "type": "TOP:glsl"}, {"name": "s", "type": "DAT:null"}
    top_named = {"name": "project1", "type": "TOP:null"}
    show = {"meta": {"root_comp": "show"}}
    for label, ops, src, dst, more in (
            ("the root at the source", (a, c), "project1/a", "c", {}),
            ("the root at the target", (a, c), "a", "project1/c", {}),
            ("the root at both ends", (a, c), "/project1/a", "project1/c", {}),
            ("the root and connectors", (a, c), "project1/a/out1", "project1/c/in2", {}),
            ("a helper DAT", (glsl, reads), "g_info", "s", {}),
            ("the root and a helper DAT", (glsl, reads), "project1/g_info", "s", {}),
            ("another root", (a, c), "a", "c", show),
            ("another root, the build's in front", (a, c), "project1/a", "project1/c", show),
            ("another root and a helper DAT", (glsl, reads), "g_info", "s", show),
            ("an operator called project1", (top_named, c), "project1", "c", {}),
            ("an operator called project1 and a helper DAT", (top_named, glsl, reads),
             "g_info", "s", {}),
            ("an operator called project1, its connectors", (a, top_named),
             "a", "project1/in1", {})):
        out[f"there and back/{label}"] = {
            **more, "operators": list(ops), "connections": [{"from": src, "to": dst}]}
    comp = {"name": "project1", "type": "COMP:base"}
    for label, ops, src, more in (
            ("a component called project1", (comp, c), "/project1/out1", {}),
            ("a component called project1, no slash in front", (comp, c), "project1/out1", {}),
            ("a component called like the design's root", (dict(comp, name="show"), c),
             "/show/out1", show),
            ("an operator called project1, twice in the wire", (top_named, c),
             "/project1/project1", {})):
        out[f"there and back/{label}"] = {
            **more, "operators": list(ops), "connections": [{"from": src, "to": "c"}]}
    out["there and back/a component called project1, in inputs"] = {
        "operators": [comp, dict(c, inputs=["/project1/out1"])]}
    out["there and back/an operator called project1, another root, and paths"] = {
        **show, "operators": [top_named, dict(a, path="/project1/a"), dict(c, path="/project1/c")],
        "connections": [{"from": "a", "to": "c"}]}
    out["there and back/the root in inputs"] = {
        "operators": [a, dict(c, inputs=["project1/a"])]}
    out["there and back/the root in inputs, both with a path"] = {"operators": [
        dict(a, path="/project1/a"), dict(c, path="/project1/c", inputs=["project1/a"])]}
    out["there and back/another root, the build's in inputs"] = {
        **show, "operators": [a, dict(c, inputs=["project1/a"])]}
    for path in ("/project1/m", "m", "/project1/c", "/project1", "/project1/a/", "/", 5):
        out[f"there and back/the path {path!r} of an operator called a"] = {
            "operators": [dict(a, path=path), c], "connections": [{"from": "a", "to": "c"}]}
    out["there and back/a wire that gives the path, not the name"] = {
        "operators": [dict(a, path="/project1/m"), c], "connections": [{"from": "m", "to": "c"}]}
    out["there and back/two operators, each with the other's path"] = {
        "operators": [dict(a, path="/project1/b"), {"name": "b", "type": "TOP:ramp",
                                                    "path": "/project1/a"}, c],
        "connections": [{"from": "a", "to": "c"}, {"from": "b", "to": "c"}]}
    return out


# The kinds of DAT that TouchDesigner runs from the callbacks DAT beside them
# (KB/docked_dats.json: one helper, a text, with the role "callbacks").
CALLBACK_DATS = (
    "audiodevs", "error", "etherdream", "fifo", "folder", "keyboardin", "midievent", "midiin",
    "monitors", "mqttclient", "mtouchin", "ndi", "opfind", "oscin", "perform", "renderpick",
    "script", "serial", "serialdevices", "socketio", "tcpip", "tuioin", "udpin", "videodevs",
    "webclient", "webrtc", "webserver", "websocket")


def _scripts_for_a_callbacks_dat():
    """Ticket 270: a script in a text field of an operator that keeps it in a callbacks DAT,
    a text in the place of the name of a helper DAT, and the operators that have the
    parameter ``callbacks`` and no helper."""
    def op(name, kind, family, **kw):
        return {"name": name, "type": kind, "family": family, **kw}

    script = "def onCook(scriptOp):\n    scriptOp.clear()\n    return\n"
    other = "def onCook(scriptOp):\n    scriptOp.appendRow(['a'])\n"
    out = {}
    for kind in CALLBACK_DATS:
        out[f"callbacks dat/{kind}: the script in content"] = {"operators": [
            op("d1", kind, "DAT", content=script)]}
    for field in ("text", "textContent", "callbacks", "callback", "script"):
        out[f"callbacks dat/a Script DAT, the script in {field}"] = {"operators": [
            op("d1", "script", "DAT", **{field: script})]}
    out["callbacks dat/one level down"] = {"operators": [
        op("b1", "base", "COMP", operators=[op("d1", "webserver", "DAT", content=script)])]}
    out["callbacks dat/in a linked build"] = {"standalone": False, "operators": [
        op("d1", "script", "DAT", content=script)]}
    out["callbacks dat/in a container"] = {"containers": [
        {"name": "c1", "operators": [op("d1", "oscin", "DAT", text=script)]}]}
    for field in ("content", "text", "textContent"):
        out[f"callbacks dat/callbacks and another text in {field}"] = {"operators": [
            op("d1", "script", "DAT", callbacks=script, **{field: other})]}
    out["callbacks dat/the same text in callbacks and content"] = {"operators": [
        op("d1", "script", "DAT", callbacks=script, content=script)]}
    out["callbacks dat/script and another text in content"] = {"operators": [
        op("d1", "script", "DAT", script=script, content=other)]}
    for kind in ("script", "webserver"):       # two scripts, one of which nothing ran
        out[f"callbacks dat/{kind}: script and another text in callbacks"] = {"operators": [
            op("d1", kind, "DAT", script=script, callbacks=other)]}
    out["callbacks dat/the same text in script and callbacks"] = {"operators": [
        op("d1", "script", "DAT", script=script, callbacks=script)]}
    out["callbacks dat/a list in content"] = {"operators": [
        op("d1", "script", "DAT", content=[["a", "b"], ["1", "2"]])]}
    out["callbacks dat/rows beside the script"] = {"operators": [
        op("d1", "script", "DAT", callbacks=script, rows=[["a", "b"], ["1", "2"]])]}
    out["callbacks dat/the design's own callbacks DAT beside the script"] = {"operators": [
        op("d1", "script", "DAT", content=script),
        op("d1_callbacks", "text", "DAT", content=other)]}
    out["callbacks dat/a field nothing reads"] = {"operators": [
        op("d1", "script", "DAT", shader=script)]}
    out["callbacks dat/the DATs that keep their text"] = {"operators": [
        op("t1", "text", "DAT", content=script), op("e1", "execute", "DAT", content=script),
        op("c1", "chopexec", "DAT", text=script), op("p1", "parexec", "DAT", textContent=script)]}

    # a text field on an operator that is no DAT and has a helper DAT for it
    for family in ("CHOP", "TOP", "SOP", "POP"):
        out[f"helper field/a Script {family} with content"] = {"operators": [
            op("s1", "script", family, content=script)]}
    out["helper field/a Timer CHOP with text"] = {"operators": [
        op("t1", "timer", "CHOP", text=script)]}
    out["helper field/a GLSL Copy POP with a shader"] = {"operators": [
        op("g1", "glslcopy", "POP", shader=FRAG)]}
    out["helper field/a Ramp TOP with content"] = {"operators": [
        op("r1", "ramp", "TOP", content="pos\tr\tg\tb\ta\n0\t0\t0\t0\t1\n")]}
    out["helper field/one level down"] = {"operators": [
        op("b1", "base", "COMP", operators=[op("s1", "script", "CHOP", content=script)])]}
    out["helper field/the field that works"] = {"operators": [
        op("s1", "script", "CHOP", callbacks=script), op("s2", "script", "TOP", script=script)]}
    out["helper field/operators with no helper"] = {"operators": [
        op("n1", "noise", "TOP", content=script)]}

    # a text where the name of a helper DAT belongs
    out["link value/a script as the parameter callbacks"] = {"operators": [
        op("s1", "script", "CHOP", parameters={"callbacks": script})]}
    out["link value/a script under params, one level down"] = {"operators": [
        op("b1", "base", "COMP", operators=[
            op("s1", "script", "TOP", params={"callbacks": script})])]}
    out["link value/a shader as pixeldat"] = {"operators": [
        op("g1", "glsl", "TOP", parameters={"pixeldat": FRAG})]}
    out["link value/a shader as computedat"] = {"operators": [
        op("g1", "glsl", "POP", parameters={"computedat": "void main() {\n}\n"})]}
    out["link value/shaders as pdat and vdat"] = {"operators": [
        op("m1", "glsl", "MAT", parameters={"pdat": FRAG, "vdat": "void main() {\n}\n"})]}
    out["link value/the long form of a value"] = {"operators": [
        op("s1", "script", "CHOP", parameters={"callbacks": {"value": script,
                                                             "mode": "constant"}})]}
    out["link value/a name with a line break at its end"] = {"operators": [
        op("cb", "text", "DAT", content=script),
        op("s1", "script", "CHOP", parameters={"callbacks": "cb\n"})]}
    for label, value in (("one line of a shader", "void main(){}"),
                         ("one line of Python", "print('x')"),
                         ("two words", "my shader"), ("two names", "cb1 cb2"),
                         ("a pattern with brackets", "cb[1-3]")):
        out[f"link value/{label}"] = {"operators": [
            op("s1", "script", "CHOP", parameters={"callbacks": value}),
            op("g1", "glsl", "TOP", parameters={"pixeldat": value})]}
    out["link value/names, a path, a pattern and expressions"] = {"operators": [
        op("cb", "text", "DAT", content=script),
        op("s1", "script", "CHOP", parameters={"callbacks": "cb"}),
        op("s2", "script", "CHOP", parameters={"callbacks": "./cb"}),
        op("s3", "script", "CHOP", parameters={"callbacks": "cb*"}),
        op("s4", "script", "CHOP", parameters={"callbacks": "op('cb')"}),
        op("s5", "script", "CHOP", parameters={"callbacks": {"expr": "op('cb')"}}),
        op("s6", "script", "CHOP", parameters={"callbacks": {"raw": "a b"}})]}

    # the parameter callbacks and no helper DAT of the build's
    for kind, family in (("udpout", "DAT"), ("oscout", "DAT"), ("artnet", "DAT"),
                         ("clip", "CHOP"), ("moviefilein", "TOP"), ("pointfilein", "TOP")):
        out[f"no helper/{family}:{kind} with callbacks"] = {"operators": [
            op("u1", kind, family, callbacks=script)]}
    out["no helper/content on a UDP Out DAT"] = {"operators": [
        op("u1", "udpout", "DAT", content=script)]}
    # ... which keep no text of their own at all (ticket 296)
    for kind in ("oscout", "udpout", "artnet"):
        for what, more in (("text", {"text": script}), ("script", {"script": script}),
                           ("rows as text", {"content": "a\tb\n1\t2\n"}),
                           ("rows", {"rows": [["a", "b"], ["1", "2"]]}), ("nothing", {})):
            out[f"keeps no text/{kind} with {what}"] = {"operators": [
                op("u1", kind, "DAT", **more)]}
        out[f"keeps no text/{kind} with content, in a component"] = {"operators": [
            op("box", "base", "COMP", operators=[op("u1", kind, "DAT", content=script)])]}
        out[f"keeps no text/{kind} with rows in table_data"] = {
            "operators": [op("u1", kind, "DAT")], "table_data": {"u1": [["a"], ["1"]]}}
        out[f"keeps no text/{kind} named for a shader"] = {"operators": [
            op("g1", "glsl", "TOP", pixel_shader="void main() {}",
               parameters={"pixeldat": "u1"}), op("u1", kind, "DAT")]}
    out["no helper/content on a Clip CHOP"] = {"operators": [
        op("u1", "clip", "CHOP", content=script)]}
    out["no helper/a Text DAT named in the parameter"] = {"operators": [
        op("cb", "text", "DAT", content=script),
        op("u1", "udpout", "DAT", parameters={"callbacks": "cb"}),
        op("m1", "moviefilein", "TOP", parameters={"callbacks": "cb"})]}

    # an end that names more than an In or Out op of a palette or external_tox component
    # (ticket 294), and the ends beside it that are right
    loads = {"palette": {"name": "st", "palette": "stoner"},
             "external_tox": op("st", "base", "COMP", external_tox="missing/a.tox")}
    for kind, st in loads.items():
        for src, dst in (("st/out1/out2", "x"), ("st/sub/out1", "x"), ("st/out2", "x"),
                         ("st/out1/out2", "c"), ("st/nope", "c"), ("st/out2", "c/in1"),
                         ("n", "st/in1/in2")):
            held = {"operators": [st, op("n", "noise", "TOP"), op("x", "null", "TOP"),
                                  op("c", "base", "COMP", operators=[op("in1", "in", "TOP")])],
                    "connections": [{"from": src, "to": dst}]}
            ends = f"{src} to {dst}".replace("/", ".")     # a label is a file name too
            out[f"loaded end/{kind} {ends}"] = held
            out[f"loaded end/{kind} {ends}, in a component"] = {
                "operators": [op("box", "base", "COMP", **held)]}
            out[f"loaded end/{kind} {ends}, in containers"] = {
                "containers": [{"name": "box", "type": "base", **held}]}
    # ... and into a conversion operator, which reads it by its parameter
    for up, where in (("", "beside it"), ("../", "below it")):
        for named in (None, "noise1", "noise2"):
            x = op("x", "topto", "CHOP", inputs=[f"{up}st/sub/noise1"],
                   **({"parameters": {"top": f"{up}st/sub/{named}"}} if named else {}))
            out[f"loaded end/a conversion operator {where}, top {named}"] = {"operators": [
                loads["external_tox"], op("k", "base", "COMP", operators=[x]) if up else x]}
    return out


# One operator for each parameter that a helper DAT hangs on (KB/docked_dats.json): the
# operator, the parameter, and what the build calls the helper after the operator's name.
LINKED_HELPERS = (
    ("ableton", "CHOP", "callbacks", "_callbacks"),
    ("audiobinaural", "CHOP", "mappingtable", "_mappingtable"),
    ("dmxin", "CHOP", "filterdat", "_filterdat"),
    ("dmxout", "CHOP", "routingtable", "_routingtable"),
    ("sequencer", "CHOP", "datlist", "_list"),
    ("glsl", "COMP", "pixeldat", "_pixel"),
    ("glsl", "MAT", "pdat", "_pixel"), ("glsl", "MAT", "vdat", "_vertex"),
    ("glsl", "POP", "computedat", "_compute"),
    ("glslcopy", "POP", "primcomputedat", "_primCompute"),
    ("glslcopy", "POP", "vertcomputedat", "_vertCompute"),
    ("glslcopy", "POP", "ptcomputedat", "_ptCompute"),
    ("lsystem", "SOP", "rules", "_rules"),
    ("convolve", "TOP", "dat", "_coefficients"),
    ("ndiin", "TOP", "grouptable", "_grouptable"),
    ("glsl", "TOP", "pixeldat", "_pixel"), ("ramp", "TOP", "dat", "_keys"),
    ("timer", "CHOP", "callbacks", "_callbacks"))


def _helpers_of_the_right_kind():
    """Ticket 280: a link that is the helper's own name, and the operators whose helper
    was written as another kind than TouchDesigner makes, or with a parameter the operator
    does not have."""
    def op(name, kind, family, **kw):
        return {"name": name, "type": kind, "family": family, **kw}

    script = "def onDone(timerOp, segment, interrupt):\n    return\n"
    shader = ("void main() {\n\tconst uint id = TDIndex();\n\tif (id >= TDNumElements())\n"
              "\t\treturn;\n\tP[id] = TDIn_P();\n}\n")
    out = {}
    for kind, family, param, suffix in LINKED_HELPERS:
        out[f"own name/{family}:{kind}, {param} names the helper's own name"] = {"operators": [
            op("h1", kind, family, parameters={param: "h1" + suffix})]}
    own = {"callbacks": "timer1_callbacks"}
    out["own name/under params"] = {"operators": [op("timer1", "timer", "CHOP", params=own)]}
    out["own name/one level down"] = {"operators": [op("b1", "base", "COMP", operators=[
        op("timer1", "timer", "CHOP", parameters=own)])]}
    out["own name/in a container"] = {"containers": [{"name": "c1", "operators": [
        op("timer1", "timer", "CHOP", parameters=own)]}]}
    out["own name/in a linked build"] = {"standalone": False, "operators": [
        op("timer1", "timer", "CHOP", parameters=own)]}
    out["own name/both shaders of a GLSL MAT"] = {"operators": [
        op("m1", "glsl", "MAT", parameters={"pdat": "m1_pixel", "vdat": "m1_vertex"})]}
    out["own name/with a node after it"] = {"operators": [
        op("glsl1", "glsl", "TOP", parameters={"pixeldat": "glsl1_pixel",
                                               "computedat": "glsl1_compute"}),
        op("null1", "null", "TOP")], "connections": [{"from": "glsl1", "to": "null1"}]}
    # what was right before and stays
    out["own name/no link at all"] = {"operators": [op("timer1", "timer", "CHOP")]}
    out["own name/the design's own DAT of that name"] = {"operators": [
        op("timer1", "timer", "CHOP", parameters=own),
        op("timer1_callbacks", "text", "DAT", content=script)]}
    out["own name/the text beside the link"] = {"operators": [
        op("timer1", "timer", "CHOP", callbacks=script, parameters=own)]}
    shared = [op("timer1", "timer", "CHOP", parameters=own),
              op("timer2", "timer", "CHOP", callbacks=script, parameters=own)]
    out["own name/shared with an operator that brings the text"] = {"operators": shared}
    out["own name/shared, the operator with the text first"] = {"operators": shared[::-1]}
    out["own name/an operator of that name that is no DAT"] = {"operators": [
        op("timer1", "timer", "CHOP", parameters=own),
        op("timer1_callbacks", "noise", "CHOP")]}
    for label, value in (("another name", "mine"), ("with ./", "./timer1_callbacks"),
                         ("a full path", "/project1/timer1_callbacks"),
                         ("in capitals", "TIMER1_CALLBACKS"),
                         ("an expression", {"expr": "op('timer1_callbacks')"})):
        out[f"own name/a link that is {label}"] = {"operators": [
            op("timer1", "timer", "CHOP", parameters={"callbacks": value})]}

    # A node of the helper's name on another level: the link means that one, the build
    # docks no second DAT, and both tools go on saying which path finds it.
    def timer(**kw):
        return op("timer1", "timer", "CHOP", parameters=dict(own), **kw)

    def dat(**kw):
        return op("timer1_callbacks", "text", "DAT", content=script, **kw)

    def box(name, *ops):
        return op(name, "base", "COMP", operators=list(ops))

    out["own name/elsewhere, one level up"] = {"operators": [box("fx", timer()), dat()]}
    out["own name/elsewhere, one level down"] = {"operators": [timer(), box("fx", dat())]}
    out["own name/elsewhere, two levels up"] = {"operators": [
        box("a", box("b", timer())), dat()]}
    out["own name/elsewhere, out of a container"] = {
        "containers": [{"name": "c1", "operators": [timer()]}], "operators": [dat()]}
    out["own name/elsewhere, parent, the timer inside"] = {"operators": [
        op("fx", "base", "COMP"), timer(parent="fx"), dat()]}
    out["own name/elsewhere, parent, the script inside"] = {"operators": [
        op("fx", "base", "COMP"), timer(), dat(parent="fx")]}
    out["own name/elsewhere, an operator that is no DAT"] = {"operators": [
        box("fx", timer()), op("timer1_callbacks", "noise", "CHOP")]}
    out["own name/elsewhere, in another box"] = {"operators": [
        box("a", timer()), box("b", dat())]}
    # one value written three ways
    for label, value in (("raw", {"raw": "timer1_callbacks"}),
                         ("a value", {"value": "timer1_callbacks"}),
                         ("a constant value", {"value": "timer1_callbacks",
                                               "mode": "constant"}),
                         ("a value that is an expression", {"value": "op('timer1_callbacks')",
                                                            "mode": "expression"})):
        out[f"own name/written as {label}"] = {"operators": [
            op("timer1", "timer", "CHOP", parameters={"callbacks": value})]}
    for label, value in (("a value", {"value": "mine"}), ("raw", {"raw": "mine"}),
                         ("an empty constant", {"value": "", "mode": "constant"})):
        out[f"own name/another name as {label}, beside the text"] = {"operators": [
            op("timer1", "timer", "CHOP", callbacks=script, parameters={"callbacks": value})]}
    out["own name/an empty constant"] = {"operators": [
        op("timer1", "timer", "CHOP",
           parameters={"callbacks": {"value": "", "mode": "constant"}})]}
    out["own name/written as raw, the name elsewhere"] = {"operators": [
        box("fx", op("timer1", "timer", "CHOP",
                     parameters={"callbacks": {"raw": "timer1_callbacks"}})), dat()]}
    out["own name/written as raw beside the text"] = {"operators": [
        op("timer1", "timer", "CHOP", callbacks=script,
           parameters={"callbacks": {"raw": "timer1_callbacks"}})]}
    out["own name/written as a value beside the text"] = {"operators": [
        op("timer1", "timer", "CHOP", callbacks=script,
           parameters={"callbacks": {"value": "timer1_callbacks"}})]}

    out["helper kind/a DMX Out POP"] = {"operators": [op("dmxout1", "dmxout", "POP")]}
    out["helper kind/a DMX Out POP one level down"] = {"operators": [
        op("b1", "base", "COMP", operators=[op("dmxout1", "dmxout", "POP")])]}
    out["helper kind/a DMX Out POP with its own map"] = {"operators": [
        op("dmxout1", "dmxout", "POP"), op("dmxout1_dmxmap", "dmxmap", "DAT")]}
    out["helper kind/a DMX Map POP, which does not exist"] = {"operators": [
        op("x1", "dmxmap", "POP")]}
    out["helper kind/an Engine COMP"] = {"operators": [op("engine1", "engine", "COMP")]}
    out["helper kind/an Engine COMP with its own Info CHOP"] = {"operators": [
        op("engine1", "engine", "COMP"),
        op("engine1_info1", "info", "CHOP", parameters={"op": "engine1",
                                                        "infotype": "enginestatus"})]}
    out["helper kind/a GLSL Select POP"] = {"operators": [
        op("g1", "glsl", "POP", shader=shader), op("sel1", "glslselect", "POP")]}
    # a DAT of another kind under the name of a helper that holds no text
    out["helper kind/an Engine COMP with an Info DAT of that name"] = {"operators": [
        op("engine1", "engine", "COMP"),
        op("engine1_info1", "info", "DAT", parameters={"op": "engine1"})]}
    out["helper kind/an Engine COMP with a Text DAT of that name"] = {"operators": [
        op("engine1", "engine", "COMP"), op("engine1_info1", "text", "DAT", content="x")]}
    out["helper kind/a DMX Out POP with a Text DAT of that name"] = {"operators": [
        op("dmxout1", "dmxout", "POP"), op("dmxout1_dmxmap", "text", "DAT", content="x")]}
    out["helper kind/a Timer CHOP with a palette component of that name"] = {"operators": [
        op("timer1", "timer", "CHOP"),
        {"name": "timer1_callbacks", "palette": "audioAnalysis"}]}
    out["helper kind/an Engine COMP with a palette component of that name"] = {"operators": [
        op("engine1", "engine", "COMP"),
        {"name": "engine1_info1", "palette": "audioAnalysis"}]}
    out["helper kind/a GLSL TOP with a Text DAT named as its Info DAT"] = {"operators": [
        op("g1", "glsl", "TOP"), op("g1_info", "text", "DAT", content="x")]}

    out["glsl pop output/a GLSL Advanced POP"] = {"operators": [op("g1", "glsladv", "POP")]}
    out["glsl pop output/a GLSL Advanced POP with a shader"] = {"operators": [
        op("grid1", "grid", "POP"), op("g1", "glsladvanced", "POP", shader=shader)],
        "connections": [{"from": "grid1", "to": "g1"}]}
    for param in ("ptoutputattrs", "primoutputattrs", "vertoutputattrs", "outputattrs"):
        out[f"glsl pop output/a GLSL Advanced POP with {param}"] = {"operators": [
            op("g1", "glsladv", "POP", parameters={param: "Cd"})]}
    out["glsl pop output/a GLSL POP"] = {"operators": [op("g1", "glsl", "POP")]}
    out["glsl pop output/a GLSL POP with outputattrs"] = {"operators": [
        op("g1", "glsl", "POP", parameters={"outputattrs": "P N"})]}
    out["glsl pop output/a GLSL Copy POP"] = {"operators": [op("g1", "glslcopy", "POP")]}
    for field in ("ptCompute", "vertCompute", "primCompute", "shader", "compute_shader"):
        out[f"glsl pop output/a GLSL Copy POP with {field}"] = {"operators": [
            op("g1", "glslcopy", "POP", **{field: shader})]}
    return out
