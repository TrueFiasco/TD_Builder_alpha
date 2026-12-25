"""Every module of ``MCP/engine/core`` can be the first one a program imports.

Some of them ask each other. ``from .operator_flags import _listed`` in a module that
``operator_flags`` itself needs works as long as another one comes first, and ends the
program when ``operator_flags`` does (ticket 267).
"""
import subprocess
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[2] / "MCP" / "engine"
CODE = """
import importlib, sys
for name in sys.argv[1:]:
    for loaded in [m for m in sys.modules if m.split(".")[0] == "core"]:
        del sys.modules[loaded]
    try:
        importlib.import_module(name)
    except ImportError as e:
        print(name, "-", e)
"""


def test_each_one_can_be_imported_first():
    names = sorted(f"core.{path.stem}" for path in (ENGINE / "core").glob("[!_]*.py"))
    assert "core.operator_flags" in names
    said = subprocess.run([sys.executable, "-c", CODE, *names], cwd=ENGINE, text=True,
                          capture_output=True, stdin=subprocess.DEVNULL, timeout=300)
    assert (said.stdout, said.returncode) == ("", 0), said.stderr[-2000:]
