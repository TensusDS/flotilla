"""The Claude Code version a session runs on, and the one installed (model version design).

What an alias (`opus`) means is fixed inside each Claude Code version: a session keeps the version it was started on
for as long as its process lives, whatever is installed meanwhile. So a seat's version is read from its own hooks'
environment, and the installed one from `claude --version` - which no hook calls for this: it costs a process on
every turn of every seat.
"""

from __future__ import annotations

import os
import re
import subprocess

#: `claude-code_2-1-354_harness` in a hook, `claude-code_2-1-354_agent` in a tool call (measured on 2.1.354).
_AGENT = re.compile(r"claude-code_(\d+)-(\d+)-(\d+)(?:_|$)")
#: `.../versions/2.1.354`, the native install's program. Anchored at the end: a Node.js under `versions/node/v22.1.0/`
#: is no Claude Code.
_PROGRAM = re.compile(r"/versions/(\d+)\.(\d+)\.(\d+)/?$")
#: How `claude --version` is asked; the tests replace it.
RUN = subprocess.run
TIMEOUT = 30.0


def of_session(env=os.environ) -> str:
    """The version of the session this process was started by, or "" when its environment does not say."""
    found = _AGENT.match(env.get("AI_AGENT") or "") or _PROGRAM.search(env.get("CLAUDE_CODE_EXECPATH") or "")
    return ".".join(found.groups()) if found else ""


def number(version) -> tuple[int, ...] | None:
    """`2.1.354` as numbers to compare, or None for anything else."""
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        return None
    return tuple(int(part) for part in version.split("."))
