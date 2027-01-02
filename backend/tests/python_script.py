"""Head of an executable Python test double that also starts from a path with spaces."""

import shlex
import sys


def python_head(python: str = sys.executable) -> str:
    """The kernel splits a ``#!`` line at spaces, so let ``sh`` start Python (the form that pip writes)."""
    return f"#!/bin/sh\n'''exec' {shlex.quote(python)} \"$0\" \"$@\"\n' '''\n"
