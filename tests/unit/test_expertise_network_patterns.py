"""Shader text in Agents/expertise/td_network_patterns.yaml (ticket 54).

TouchDesigner declares vUV as a vec3 in a GLSL TOP, so
texture(sTD2DInputs[0], vUV) has no matching overload and the shader does not
compile; vUV.st does (seen live on 2025.33550). The same check for
td_glsl.yaml lives in test_expertise_glsl_and_parameters.py.

The loader cuts each file at 16,000 characters (mcp_server._load_expert_expertise),
so since ticket 130 the subject is four files that each arrive whole:
td_network_patterns.yaml and the three td_design_patterns_*.yaml files. Every check
here reads all four.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="pyyaml is in requirements-light")
from expertise_files import paths  # noqa: E402  (after the yaml skip)

REPO = Path(__file__).resolve().parents[2]
PATTERN_FILES = paths("td_network_patterns")
PER_FILE_CAP = 16000  # _load_expert_expertise(per_file_cap=16000)

CODE_KEYS = {"code", "template", "shader_code", "snippet", "vertex", "pixel"}
BARE_VUV = re.compile(r"\bvUV\b(?!\s*\.)")
DECLARED_VUV = re.compile(r"\bin\s+vec[234]\s+vUV\b")


def _code_part(line: str) -> str:
    return line.split("//", 1)[0]


def _shaders(text: str):
    """(yaml path, code) for every shader string in the file."""
    found = []

    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, str) and k in CODE_KEYS and "main(" in v:
                    found.append((f"{path}.{k}", v))
                else:
                    walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")

    walk(yaml.safe_load(text), "$")
    return found


def bare_vuv_lines(text: str) -> list[str]:
    return [f"{path}: {line.strip()}"
            for path, code in _shaders(text)
            for line in code.splitlines()
            if BARE_VUV.search(_code_part(line))]


def _all_shaders():
    return [(f"{p.name}:{path}", code) for p in PATTERN_FILES
            for path, code in _shaders(p.read_text(encoding="utf-8"))]


def test_the_shaders_are_found():
    # A guard against the sweep going quiet: six shaders in glsl_templates today.
    assert len(_all_shaders()) >= 6


def test_vuv_is_always_swizzled():
    """texture(sTD2DInputs[0], vUV) fails live with
    "'texture' : no matching overloaded function found"."""
    bad = [x for p in PATTERN_FILES for x in bare_vuv_lines(p.read_text(encoding="utf-8"))]
    assert bad == [], "use vUV.st (vUV is a vec3):\n  " + "\n  ".join(bad)


def test_the_check_catches_the_old_text():
    old = ("t:\n  code: |\n    out vec4 fragColor;\n    void main() {\n"
           "        fragColor = texture(sTD2DInputs[0], vUV);\n    }\n")
    assert bare_vuv_lines(old) != []
    assert bare_vuv_lines(old.replace("vUV)", "vUV.st)")) == []


def test_no_shader_redeclares_vuv_or_writes_a_version_line():
    bad = [f"{path}: {line.strip()}"
           for path, code in _all_shaders()
           for line in code.splitlines()
           if _code_part(line).strip().startswith("#version")
           or DECLARED_VUV.search(_code_part(line))]
    assert bad == [], "TouchDesigner declares these itself:\n  " + "\n  ".join(bad)


@pytest.mark.parametrize("path", PATTERN_FILES, ids=lambda p: p.name)
def test_each_file_arrives_whole(path):
    """Under the loader's cut, so every shader in it reaches the expert (ticket 130)."""
    assert len(path.read_text(encoding="utf-8")) < PER_FILE_CAP, (
        f"{path.name} is past the {PER_FILE_CAP}-character cut: split it again")
