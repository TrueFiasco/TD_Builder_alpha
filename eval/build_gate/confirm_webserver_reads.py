"""Confirm in TouchDesigner what the webserver component's newer answers rely on.

The webserver reads (MCP API 1.6.0) were written from TouchDesigner's own Python
stubs and help, and tested with stand-ins only. This script checks the parts the
stubs cannot settle. Run its text in TouchDesigner with execute_python_script (or
paste it into the textport). It works only inside one scratch Base COMP it
creates under /project1 (or / when there is no /project1) and destroys at the
end; it opens no dialog, saves nothing and changes nothing else. It prints one
JSON report; read it against the questions below.

1. project: the types of project.name / folder / saveVersion / saveBuild /
   saveTime / modified, and whether ``modified`` turns True after an edit (the
   scratch COMP) -- get_td_info's "Unsaved changes" row.
2. errors: the raw text of errors() for an expression that refers to a missing
   operator -- is the operator path only at the END of the last line, as the
   grouping of lines assumes? And how many root error lines sit under /ui, /sys.
3. wires: for a wire into a COMP, does ``COMP.inputConnectors[i].inOP`` name the
   In TOP inside, and does the In TOP's own input connector list the outside
   operator? For a wire from a COMP's second output, is the connector index 1?
4. read-back: right after ``par.val = ...`` in the same script, does ``par.val``
   already hold the new value? What does a menu label become, is a number
   above the range clamped?
5. engine: the operators docked to a new Engine COMP and the channel names of
   its Info CHOP (initialize_fail / engine_error / component_error present?).

Answers read in TouchDesigner 2025.33070 (MCP API 1.7.0 is built on them):
``project.modified`` is a list of operator paths, not a bool; the Engine COMP's
Info CHOP has engine_launching, engine_running, engine_none, engine_error,
component_loading, component_loaded, component_unloading, component_none,
component_error, crash_reload_count and no initialize_fail; a failed Python
callback leaves errors() and warnings() empty and is only in scriptErrors() of
its DAT (twice, as "Error:" and "Warning:"; ``root.scriptErrors(recurse=True)``
about 3 ms); on a POP computeBounds() is all zeros and bounds() is right;
custom parameter ``style`` is reported by family (RGB -> RGBA, XY/XYZ -> XYZW,
UV -> UVW).
"""
import json

report = {}
host = op('/project1') or op('/')
scratch = None
try:
    # 1. project, before any edit
    def project_state():
        out = {}
        for attr in ("name", "folder", "saveVersion", "saveBuild", "saveTime", "modified"):
            try:
                value = getattr(project, attr)
                out[attr] = {"type": type(value).__name__, "callable": callable(value),
                             "value": repr(value)[:120]}
            except Exception as e:
                out[attr] = {"error": repr(e)}
        return out

    report["project_before"] = project_state()
    scratch = host.create(baseCOMP, "tdb_confirm_scratch")
    report["project_after_edit"] = project_state()

    # 2. errors: an expression referring to an operator that does not exist
    lvl = scratch.create(levelTOP, "lvl")
    lvl.par.opacity.mode = ParMode.EXPRESSION
    lvl.par.opacity.expr = "op('/tdb_no_such_op').par.tx"
    lvl.cook(force=True)
    report["errors_level"] = repr(lvl.errors())
    report["errors_scratch_recurse"] = repr(scratch.errors(recurse=True))
    lines = [ln for ln in (root.errors(recurse=True) or "").splitlines() if ln.strip()]
    report["root_error_lines"] = {
        "total": len(lines),
        "ui_sys": sum(1 for ln in lines if "(/ui" in ln or "(/sys" in ln),
        "no_path_suffix": sum(1 for ln in lines if not ln.rstrip().endswith(")")),
    }

    # 3. wires across a COMP boundary and an output index
    noise = scratch.create(noiseTOP, "src")
    box = scratch.create(baseCOMP, "box")
    inner_in = box.create(inTOP, "in1")
    inner_a = box.create(outTOP, "out1")
    inner_b = box.create(outTOP, "out2")
    inner_in.outputConnectors[0].connect(inner_a)
    inner_in.outputConnectors[0].connect(inner_b)
    noise.outputConnectors[0].connect(box.inputConnectors[0])
    sink = scratch.create(nullTOP, "sink")
    box.outputConnectors[1].connect(sink)
    ic = box.inputConnectors[0]
    report["wires"] = {
        "box_inputs": len(box.inputConnectors),
        "box_outputs": len(box.outputConnectors),
        "box_in0_inOP": getattr(ic.inOP, "path", None),
        "box_in0_from": [(c.owner.path, c.index) for c in ic.connections],
        "in1_inputs": [getattr(o, "path", None) for o in inner_in.inputs],
        "in1_in_connectors": [[(c.owner.path, c.index) for c in k.connections]
                              for k in inner_in.inputConnectors],
        "box_out1_outOP": getattr(box.outputConnectors[1].outOP, "path", None),
        "sink_from": [(c.owner.path, c.index) for c in sink.inputConnectors[0].connections],
        "comp_type_children": [c.OPType for c in scratch.findChildren(type=COMP)],
    }

    # 4. read-back in the same script
    rb = {}
    for par, value in ((noise.par.type, "Harmonic"), (noise.par.type, "random"),
                       (lvl.par.opacity, 5.0), (noise.par.amp, 0.25)):
        try:
            par.val = value
            rb[f"{par.name}={value!r}"] = repr(par.val)
        except Exception as e:
            rb[f"{par.name}={value!r}"] = "raised " + repr(e)
    report["read_back"] = rb

    # 5. Engine COMP (no file loaded)
    eng = scratch.create(engineCOMP, "eng")
    info = [d for d in eng.docked if d.OPType == "infoCHOP"]
    report["engine"] = {
        "docked": [(d.name, d.OPType) for d in eng.docked],
        "info_channels": [c.name for c in info[0].chans()] if info else None,
        "values": {n: (info[0].chan(n).eval() if info and info[0].chan(n) is not None else None)
                   for n in ("initialize_fail", "engine_error", "component_error")},
        "errors": repr(eng.errors()),
    }
except Exception as e:
    report["failed"] = repr(e)
finally:
    if scratch is not None and scratch.valid:
        scratch.destroy()
print(json.dumps(report, indent=1))
