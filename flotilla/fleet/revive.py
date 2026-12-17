"""`flotilla revive <seat>`: bring back a seat Claude Code's daemon retired, with its context (seat keep-alive
design, part 3).

`claude respawn <short id>` resumes a stopped background session under the same short id, name and `sessionId`,
with its context (measured on 2.1.351). The seat's last session in this project is found as `flotilla.fleet.gone`
finds it. Refused, saying why, when the name belongs to no post of this fleet, when a session of that name runs
(or is held at start on a question), or when no stopped session of that name belongs to this project. After the
respawn the census is asked, for a bounded time, until it lists the seat alive; what it saw instead is said. The
revived seat starts with no scheduled task, so its first stop asks for the keep-alive again.
"""

from __future__ import annotations

import subprocess
import time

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


class ReviveRefused(MoveRefused):
    """A seat cannot be revived as asked; the message says why."""


def revive(ledger, name: str, *, census, stopped, roots, caller_post: str | None = None, look=None,
           run=None, claude: str = "claude", wait: float = WAIT, poll: float = POLL, sleep=None,
           clock=time.monotonic) -> tuple[bool, list[str]]:
    """(whether the census shows the seat alive again, the lines to print). `census` lists the live sessions, held
    ones included; `look` is the census asked while waiting (`census` when None); `stopped` lists every session
    Claude Code lists, stopped ones too; `roots` gives this repository's roots."""
    from flotilla.fleet import gone
    run, sleep = run or RESPAWN, sleep or SLEEP
    if caller_post and caller_post not in MAY_REVIVE:
        raise ReviveRefused(f"reviving a seat is the orchestrator's move, or the person's; a {caller_post} seat "
                            "asks the orchestrator")
    try:
        post = post_for_session(ledger.posts, name)
    except PostError as err:
        raise ReviveRefused(str(err)) from err
    if post is None:
        raise ReviveRefused(f"`{name}` names no post in this fleet; `flotilla fleet` lists its seats")
    try:
        listed = [item for item in census() if item.name == name]
    except CensusUnavailable as err:
        raise ReviveRefused(f"cannot tell whether `{name}` runs: the census could not be asked ({err})") from err
    held = [item for item in listed if getattr(item, "held_on", None) is not None]
    if held:
        raise ReviveRefused(f"`{name}` is not stopped: Claude Code holds it at start on a question; `flotilla fleet` "
                            "names it")
    if listed:
        ids = ", ".join(item.short_id or "(no id)" for item in listed)
        raise ReviveRefused(f"`{name}` is running ({ids}); there is nothing to revive")
    try:
        every = stopped()
    except CensusUnavailable as err:
        raise ReviveRefused(f"cannot find `{name}`'s stopped session: {err}") from err
    found = gone.last_session(every, name, roots() if callable(roots) else roots)
    if found is None:
        raise ReviveRefused(f"no stopped session named `{name}` belongs to this project, so there is no context to "
                            "bring back; raise a new seat (`flotilla spawn --fill`) and hand its work over "
                            "(`flotilla work adopt`)")
    short = found.short_id
    try:
        done = run([claude, "respawn", short], capture_output=True, text=True, timeout=RESPAWN_TIMEOUT, check=False)
    except FileNotFoundError as err:
        raise ReviveRefused(f"`{claude}` is not on PATH") from err
    except OSError as err:
        raise ReviveRefused(f"`{claude} respawn {short}` could not be run: {err}") from err
    except subprocess.TimeoutExpired as err:
        raise ReviveRefused(f"`{claude} respawn {short}` did not answer within {RESPAWN_TIMEOUT} s; "
                            "`flotilla fleet` says whether the seat came back") from err
    if done.returncode != 0:
        said = " ".join(((done.stderr or "") + " " + (done.stdout or "")).split())[:300] or "no message"
        raise ReviveRefused(f"`{claude} respawn {short}` exited {done.returncode}: {said}")
    deadline, seen = clock() + wait, ""
    while True:
        try:
            alive = [item for item in (look or census)() if item.name == name]
            seen = (f"it lists {len(alive)} session(s) named `{name}`" if alive
                    else f"it lists no session named `{name}`")
        except CensusUnavailable as err:
            alive, seen = [], f"the census could not be asked ({err})"
        if alive:
            ids = ", ".join(item.short_id or "(no id)" for item in alive)
            return True, [f"revived {name} ({ids}) with its context: `claude respawn {short}`; its first stop asks "
                          "for the keep-alive again"]
        if clock() >= deadline:
            break
        sleep(poll)
    return False, [f"ran `claude respawn {short}` for {name}, but after {wait:g} s the census does not show it "
                   f"alive: {seen}; `flotilla fleet` says how it stands"]
