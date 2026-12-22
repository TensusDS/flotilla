"""The Claude Code version a session runs on, the one installed, and which seats an update left behind (model version
design, parts 1 and 2).

What an alias (`opus`) means is fixed inside each Claude Code version: a session keeps the version it was started on
for as long as its process lives, whatever is installed meanwhile. So a seat's version is read from its own hooks'
environment, and the installed one from `claude --version` - which no hook calls for this: it costs a process on
every turn of every seat. A seat raised by a flotilla that recorded no version keeps its old hooks for as long as it
runs, so where nothing was recorded its process is read: with the native install its program is the version's own
file.

A seat is `older` when its version is lower than the installed one, and `behind` when, besides, a session of its
family has answered on the installed version with a higher model. flotilla keeps no table of what an alias means where:
it would be wrong after every release, and the first session to answer is the evidence. The project's own seats raised
on the alias are the better evidence: another session may run on a full id somebody typed.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
from pathlib import Path

#: `claude-code_2-1-354_harness` in a hook, `claude-code_2-1-354_agent` in a tool call (measured on 2.1.354).
_AGENT = re.compile(r"claude-code_(\d+)-(\d+)-(\d+)(?:_|$)")
#: `.../versions/2.1.354`, the native install's program. Anchored at the end: other tools keep
#: their versions in directories of that name too (`pyenv/versions/3.11.4/bin/...`).
_PROGRAM = re.compile(r"/versions/(\d+)\.(\d+)\.(\d+)/?$")
#: How `claude --version` is asked, and where a process says what it runs (Linux); the tests replace both.
RUN = subprocess.run
PROC = Path("/proc")
TIMEOUT = 30.0


def of_session(env=os.environ) -> str:
    """The version of the session this process was started by, or "" when its environment does not say."""
    found = _AGENT.match(env.get("AI_AGENT") or "") or _PROGRAM.search(env.get("CLAUDE_CODE_EXECPATH") or "")
    return ".".join(found.groups()) if found else ""


def of_process(pid) -> str:
    """The version a running session's process was started from, or "" when it does not say: another install, a
    process of another user, or a system without /proc. Read only."""
    try:
        program = os.readlink(PROC / str(pid) / "exe") if pid else ""
    except OSError:
        return ""
    found = _PROGRAM.search(program.removesuffix(" (deleted)"))   # a version pruned while a session still runs on it
    return ".".join(found.groups()) if found else ""


def _told_since(session, record: dict) -> bool:
    """The record was written after the session's process started, in whole seconds as records keep them."""
    try:
        at = dt.datetime.fromisoformat(record.get("at") or "").timestamp()
    except ValueError:
        return False
    return session.started_at_ms is not None and at >= session.started_at_ms // 1000


def known(session, record: dict) -> dict:
    """A live session's record, with the version its process names where its hooks recorded none. A model told before
    that process started is marked `earlier`: a revived session names none, so it is the last word on the seat's own
    model, but it says nothing of what an alias gives on the version of this process."""
    found = "" if "version" in record else of_process(session.pid)
    if not found:
        return record
    earlier = {"earlier": True} if "model" in record and not _told_since(session, record) else {}
    return {**record, "version": found, **earlier}


def number(version) -> tuple[int, ...] | None:
    """`2.1.354` as numbers to compare, or None for anything else."""
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        return None
    return tuple(int(part) for part in version.split("."))


def installed(run=None, *, timeout: float = TIMEOUT) -> str:
    """The Claude Code version a session started now would run on, or "" when `claude --version` does not say."""
    from flotilla.doctor import parse_version
    try:
        done = (run or RUN)(["claude", "--version"], capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    found = parse_version(done.stdout or "") if done.returncode == 0 else None
    return ".".join(map(str, found)) if found else ""


def model(name) -> tuple[str, tuple[int, ...]] | None:
    """A full model id as its family and its version: `claude-opus-5-6[1m]` -> ("opus", (5, 6)). None for an alias
    and for an id of any other shape: what cannot be read is compared with nothing."""
    if not isinstance(name, str):
        return None
    parts = plain(name.strip().lower()).split("-")
    words = [part for part in parts[1:] if not part.isdecimal()]
    numbers = [int(part) for part in parts[1:] if part.isdecimal() and len(part) < 6]   # a longer one is a date
    if parts[0] != "claude" or len(words) != 1 or not words[0].isalpha() or not numbers:
        return None
    while len(numbers) > 1 and not numbers[-1]:   # `5-0` is `5`
        numbers.pop()
    return words[0], tuple(numbers)


def plain(name: str) -> str:
    """A model's name without its variant: `claude-opus-5-6[1m]` -> `claude-opus-5-6`."""
    return re.sub(r"\[[^\]]*\]$", "", name)


def older(record: dict, installed: str) -> bool:
    """The session's process was started by a lower Claude Code version than the installed one."""
    mine, now = number(record.get("version")), number(installed)
    return mine is not None and now is not None and mine < now


def _alias_of(raised: str, family: str) -> bool:
    """The model a seat was raised on names the family, not a version of it."""
    from flotilla.fleet import model as fleet_model
    return "claude-" not in raised.lower() and fleet_model.family(raised) == family


def gives(raised: str, record: dict, installed: str, sessions: dict[str, dict], seats=()) -> str:
    """The model a restart is expected to give a seat that is behind, or "" when it is not. `raised` is the model it
    was raised on: a full id asked for that version, and a restart keeps it. `seats` are this project's running seats,
    each the model it was raised on and its record: when some raised on an alias of the family have answered on the
    installed version, the newest word among them counts, and nothing else does. With none, the highest model of the
    family in `sessions`, every session's record, under the installed version."""
    mine = model(record.get("model"))
    if not older(record, installed) or mine is None or not _alias_of(raised, mine[0]):
        return ""

    def answered(item: dict):
        found = model(item.get("model")) if item.get("version") == installed and not item.get("earlier") else None
        return found[1] if found and found[0] == mine[0] else None
    own = [item for on, item in seats if _alias_of(on, mine[0]) and answered(item)]
    found = max(own, key=lambda item: item.get("at", ""), default=None) or \
        max((item for item in sessions.values() if answered(item)), key=answered, default=None)
    return plain(str(found["model"])) if found and answered(found) > mine[1] else ""
