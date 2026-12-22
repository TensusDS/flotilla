"""`flotilla revive <seat>`: bring back a seat Claude Code's daemon retired, with its context (seat keep-alive
design, part 3).

`claude respawn <short id>` resumes a stopped background session under the same short id, name and `sessionId`, with
its context (measured on 2.1.351). The seat's last session in this project is found as `flotilla.fleet.gone` finds
it, and judged by its own ids, never by its name alone: the census is machine-wide, and another project's seat may
carry the same name. Refused, saying why, when the name belongs to no post of this fleet, when its post was released
(retired on purpose: `flotilla retire`, `fleet down`), when that session runs (or is held at start on a question),
when a live session of that name already works in this project or is one the ledger names for the seat (its post
row's recorded session, the person's session leading under that name), when no stopped session of that name belongs
to this project, or when the tree its post row records is gone (a row that records none is not judged). After the
respawn the census is asked, for a bounded time, until it lists that same session alive; what it saw instead is
said.

A respawned session runs no turn until it is sent a message, so it has no Stop and no keep-alive yet: the report
tells the orchestrator to send it a letter saying what to resume, and that turn's stop asks for the keep-alive
if the seat has open work.
"""

from __future__ import annotations

import datetime as dt
import subprocess
import time
from pathlib import Path

from flotilla.core.census import CensusUnavailable
from flotilla.ledger.errors import MoveRefused
from flotilla.posts import PostError, post_for_session

#: Seconds `claude respawn` may take before it is given up on.
RESPAWN_TIMEOUT = 60
#: Seconds to wait for the census to list the revived seat, and between looks.
WAIT, POLL = 60.0, 2.0
#: How `claude respawn` is run, and how the wait sleeps; a test puts its own in their place.
RESPAWN = subprocess.run
SLEEP = time.sleep
#: Posts whose seats may revive another: the orchestrator's move (the person's too, from a session holding no post).
MAY_REVIVE = ("orchestrator",)
NEW_SEAT = "raise a new seat (`flotilla spawn --fill`) and hand its work over (`flotilla work adopt`)"


class ReviveRefused(MoveRefused):
    """A seat cannot be revived as asked; the message says why."""


def same_session(item, found) -> bool:
    """The census entry is the found session itself: the same sessionId, or the same short id."""
    return bool((found.session_id and item.session_id == found.session_id)
                or (found.short_id and item.short_id == found.short_id))


def respawn(short: str, *, run=None, claude: str = "claude") -> str:
    """Run `claude respawn <short id>`: "" when it answered well, else what went wrong."""
    try:
        done = (run or RESPAWN)([claude, "respawn", short], capture_output=True, text=True, timeout=RESPAWN_TIMEOUT,
                                check=False)
    except FileNotFoundError:
        return f"`{claude}` is not on PATH"
    except OSError as err:
        return f"`{claude} respawn {short}` could not be run: {err}"
    except subprocess.TimeoutExpired:
        return (f"`{claude} respawn {short}` did not answer within {RESPAWN_TIMEOUT} s; `flotilla fleet` says whether "
                "the seat came back")
    if done.returncode != 0:
        said = " ".join(((done.stderr or "") + " " + (done.stdout or "")).split())[:300] or "no message"
        return f"`{claude} respawn {short}` exited {done.returncode}: {said}"
    return ""


def came_back(session, installed, *, since: dt.datetime) -> str:
    """The Claude Code version a respawned session runs on, recorded for it: a seat runs no turn until it is sent a
    message, so its record would go on naming the version it was on before. Its new process says it, else it is the
    installed one (`installed()`); "" when neither is known. Its own start hook knows better, when it ran since."""
    from flotilla.core import paths
    from flotilla.fleet import override, version
    from flotilla.watch import fired
    state, on = paths.state_dir(), version.of_process(session.pid) or installed()
    if on and fired.read(state, session.session_id).get("session-start", "") < since.isoformat(timespec="seconds"):
        try:
            override.record_session(state, session.session_id, by="start", version=on,
                                    now=dt.datetime.now(dt.timezone.utc))
        except (override.Busy, OSError):   # its next turn records it
            pass
    return on


def revive(ledger, name: str, *, census, stopped, places, caller_post: str | None = None, look=None,
           installed=lambda: "", run=None, claude: str = "claude", wait: float = WAIT, poll: float = POLL, sleep=None,
           clock=time.monotonic) -> tuple[bool, list[str]]:
    """(whether the census shows the seat alive again, the lines to print). `census` lists the live sessions, held
    ones included; `look` is the census asked while waiting (`census` when None); `stopped` lists every session
    Claude Code lists, stopped ones too; `places` says where this project works (`gone.Places`, or a callable that
    gives it); `installed` gives the installed Claude Code version, asked only when the new process does not say."""
    from flotilla.fleet import gone
    sleep = sleep or SLEEP
    if caller_post and caller_post not in MAY_REVIVE:
        raise ReviveRefused(f"reviving a seat is the orchestrator's move, or the person's; a {caller_post} seat "
                            "asks the orchestrator")
    try:
        post = post_for_session(ledger.posts, name)
    except PostError as err:
        raise ReviveRefused(str(err)) from err
    if post is None:
        raise ReviveRefused(f"`{name}` names no post in this fleet; `flotilla fleet` lists its seats")
    seat = [row for row in ledger.rows().values() if row.is_open and row.state == "reserved" and row.owner == name]
    if not seat:
        raise ReviveRefused(f"`{name}` holds no open post seat in this fleet: it was never raised, or its post was "
                            "released - retired on purpose (`flotilla retire`, `flotilla fleet down`), or a helper's "
                            "`helper done` (a helper still running after that has nothing to revive); "
                            f"{NEW_SEAT}")
    try:
        every = stopped()
    except CensusUnavailable as err:
        raise ReviveRefused(f"cannot find `{name}`'s stopped session: {err}") from err
    places = places() if callable(places) else places
    found = gone.last_session(every, name, places)
    if found is None:
        raise ReviveRefused(f"no stopped session named `{name}` belongs to this project, so there is no context to "
                            f"bring back; {NEW_SEAT}")
    try:
        listed = census()
    except CensusUnavailable as err:
        raise ReviveRefused(f"cannot tell whether `{name}` runs: the census could not be asked ({err})") from err
    named = gone._places(places).named_ids(name) | {row.session_id for row in seat if row.session_id}
    itself = [item for item in listed if same_session(item, found)]
    here = [item for item in listed if not same_session(item, found)
            and ((item.name == name and gone.in_project(item, places)) or item.session_id in named)]
    if any(getattr(item, "held_on", None) is not None for item in itself + here):
        raise ReviveRefused(f"`{name}` is not stopped: Claude Code holds it at start on a question; `flotilla fleet` "
                            "names it")
    if itself:
        raise ReviveRefused(f"`{name}` is running ({found.short_id}); there is nothing to revive")
    if here:
        ids = ", ".join(item.short_id or "(no id)" for item in here)
        raise ReviveRefused(f"a live session this project knows as `{name}` already runs ({ids}); there is nothing "
                            "to revive")
    recorded = next((row.tree for row in reversed(seat) if row.tree), "")   # spawn records it; the session ran in main
    tree = Path(recorded) if recorded else None   # a row reserved by hand records none: nothing to judge
    if tree is not None and not tree.exists():
        raise ReviveRefused(f"`{name}`'s tree {tree} is gone, so its session has nowhere to resume; {NEW_SEAT}")
    short, since = found.short_id, dt.datetime.now(dt.timezone.utc)
    said = respawn(short, run=run, claude=claude)
    if said:
        raise ReviveRefused(said)
    deadline, seen = clock() + wait, ""
    while True:
        try:
            alive = [item for item in (look or census)() if same_session(item, found)]
            seen = "it lists that session alive" if alive else f"it does not list session {short}"
        except CensusUnavailable as err:
            alive, seen = [], f"the census could not be asked ({err})"
        if alive:
            came_back(alive[0], installed, since=since)
            return True, [f"revived {name} ({short}) with its context (`claude respawn {short}`). It runs no turn "
                          "until it gets a message: send it a letter saying what to resume - if it has open work, "
                          "that turn's stop also sets its keep-alive."]
        if clock() >= deadline:
            break
        sleep(poll)
    return False, [f"ran `claude respawn {short}` for {name}, but after {wait:g} s the census does not show it "
                   f"alive: {seen}; `flotilla fleet` says how it stands"]
