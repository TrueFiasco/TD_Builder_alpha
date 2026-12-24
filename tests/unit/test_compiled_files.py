"""A shell of the Claude app does not make each run compile everything again
(tests/compiled_files.py, ticket 178)."""
from __future__ import annotations

import os
import sys

import pytest

from compiled_files import keep_compiled_files


def test_a_run_in_such_a_shell_keeps_them():
    assert not (os.environ.get("CLAUDECODE") and sys.dont_write_bytecode)


@pytest.mark.parametrize("shell, kept", [
    ({"CLAUDECODE": "1", "PYTHONDONTWRITEBYTECODE": "1"}, True),
    ({"PYTHONDONTWRITEBYTECODE": "1"}, False),              # somebody's own choice
])
def test_only_the_app_s_switch_is_taken_back(shell, kept, monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    keep_compiled_files(shell)
    assert sys.dont_write_bytecode is not kept
    assert ("PYTHONDONTWRITEBYTECODE" in shell) is not kept      # what a started program gets
