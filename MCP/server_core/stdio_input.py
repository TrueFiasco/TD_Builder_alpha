"""Give the MCP protocol a private handle on standard input (Windows).

The server spends its life waiting to read the client's next message. On Windows
that waiting read holds the pipe: any other thread that asks for the position of
standard input, and any child program that inherits it, waits as well, until the
client happens to send something. Importing numpy asks exactly that, so the
knowledge base stopped loading whenever the client went quiet, and moved on a
little with each message.

``take_stdin`` moves the pipe to a handle only the protocol reads and leaves an
empty input in its place, so nothing else can meet the waiting read.
"""
from __future__ import annotations

import io
import os
import sys
from typing import Optional, TextIO


def take_stdin() -> Optional[TextIO]:
    """Return the client's input as UTF-8 text, or None to keep the default.

    Call it once, before anything has read from standard input. None on other
    systems (a waiting read blocks nobody there) and when standard input cannot be
    moved; the server then reads it directly, as it did before.
    """
    if sys.platform != "win32":
        return None
    try:
        private = os.dup(0)
    except OSError:
        return None
    try:
        empty = os.open(os.devnull, os.O_RDONLY)
        try:
            os.dup2(empty, 0)  # also what child programs inherit from now on
        finally:
            os.close(empty)
    except OSError:
        os.close(private)
        return None
    return io.TextIOWrapper(os.fdopen(private, "rb"), encoding="utf-8")
