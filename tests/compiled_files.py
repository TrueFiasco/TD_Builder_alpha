"""Keeps what Python compiles in a shell of the Claude app too (ticket 178).

Such a shell sets PYTHONDONTWRITEBYTECODE. Each run then compiles all test files again, and each
program a test starts compiles the engine or the server. Collecting all tests took 205 instead
of 146 s on a busy computer, and 52 instead of 20 s of its processor's time. In any other shell
and on GitHub, Python keeps what it has compiled in __pycache__. Git ignores that folder, and a
source that has changed is compiled again.
"""
from __future__ import annotations

import os
import sys


def keep_compiled_files(environ=os.environ):
    """In this process and in the programs it starts. Without the app the switch is somebody's
    own, and stays."""
    if environ.get("CLAUDECODE") and environ.pop("PYTHONDONTWRITEBYTECODE", None):
        sys.dont_write_bytecode = False
