"""`flotilla restart`: move the seats an update of Claude Code left behind over to the installed version (model version
design, part 3).

`claude respawn <short id>` starts a running background session again under the same short id, name and `sessionId`,
with its context and its scheduled tasks (measured on 2.1.354), and the new process runs on the installed Claude Code.
In the middle of a turn it cuts the turn: the running command is killed and the turn does not go on. So a seat is
restarted only when a restart cuts nothing, and only what flotilla can see decides that: no seat is asked by letter,
which would wake it to re-read its whole context and say it is idle. Whatever cannot be told counts as busy, and the
line says what it was. An open ledger row does not: the seat keeps its context, tree and rows.

One thing only the seat can tell: a seat raised by a flotilla that did not record background tasks keeps its old hooks,
so whether something of its still runs was never recorded. The orchestrator asks that seat by letter, once, and
`--asked` says it answered that nothing does; it lifts what was not recorded, and no other reason. After the restart
the seat's own hooks record.

`--fleet` lists and changes nothing; `--fleet --yes` is the person's yes, asked for by the orchestrator. That yes
covers the update: the seats left busy are recorded with the version, so `flotilla watch` names each once it is free
and nobody asks twice. A seat that does not come back ends the pass and the yes with it. `--fleet --no` keeps the
person's no to this version: the watch says nothing of it until another is installed.
"""

from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass, field

from flotilla.core import paths
from flotilla.core.census import CensusUnavailable
from flotilla.fleet import override, version
from flotilla.fleet import revive as reviving
from flotilla.ledger.errors import MoveRefused

#: What `--asked` lifts: no hook recorded it, and the seat answered for itself.
NO_TASKS = "whether it runs background tasks was not recorded"
NO_VERSION = "its Claude Code version is not known: no turn of its recorded one, and its process does not say"
NOT_RECORDED = frozenset((NO_TASKS, NO_VERSION))
#: Posts whose seats may restart another: the orchestrator's move (the person's too, from a session holding no post).
MAY_RESTART = reviving.MAY_REVIVE
#: Seconds to wait for the census to show a seat's new process, and between looks.
WAIT, POLL = reviving.WAIT, reviving.POLL
COST = ("A restart keeps a seat's context, tree and rows. A model has a prompt cache of its own, so the seat's next "
        "turn reads its context uncached; a seat idle for longer than the cache lives pays that anyway.")


class RestartRefused(MoveRefused):
    """The fleet, or a seat, cannot be restarted as asked; the message says why."""


@dataclass(frozen=True)
class Seat:
    """A running seat on an older Claude Code than the installed one."""
    name: str
    raised: str        # the model it was raised on
    session: object    # its census entry
    record: dict       # what its hooks last told (`override.sessions`)
    gives: str = ""    # the model a restart is expected to give, when a session showed it
    why: tuple = ()    # what it is busy with, or what could not be told; empty: a restart cuts nothing
    own: bool = False  # it runs this command
    asks: bool = False # something only the seat can tell was not recorded, whatever else it is busy with
    ended: str = ""    # when its last turn ended, as this was read

    @property
    def idle(self) -> bool:
        """Free, or busy with nothing but what was not recorded."""
        return NOT_RECORDED.issuperset(self.why)


@dataclass
class Look:
    """The fleet's running seats against the installed Claude Code version."""
    installed: str
    older: list[Seat] = field(default_factory=list)
    current: list[str] = field(default_factory=list)   # on the installed version, or a later one
    unknown: list[Seat] = field(default_factory=list)  # no hook and no process says their version
    persons: list[tuple[str, str]] = field(default_factory=list)   # (name, version) of interactive sessions, older

    def seat(self, name: str) -> Seat | None:
        """A seat not known to run on the installed version."""
        return next((seat for seat in self.older + self.unknown if seat.name == name), None)


def _bookings() -> list | None:
    """The lane's live bookings, held and waiting; None when the lane cannot be read."""
    from flotilla.core.storage import LocalLogStore
    from flotilla.lane import book
    from flotilla.lane.procs import ProcessTable
    try:
        lanes = book.Book(LocalLogStore(paths.state_dir() / "lane"), ProcessTable.for_machine())
        return [item for item in lanes.bookings().values() if item.state in (book.HELD, book.WAITING)
                and lanes.live(item)]
    except Exception:  # noqa: BLE001 - a lane that cannot be read makes the seats busy, never the command fail
        return None


def _questions(ledger) -> list | None:
    """The permission questions waiting in the project's queue; None when it cannot be read."""
    from flotilla.broker import queue
    try:
        return queue.live(ledger.state_dir, ledger.repo_key)
    except Exception:  # noqa: BLE001 - the same
        return None


def _untold(record: dict, traces: dict) -> bool:
    """Whether background tasks still ran at its last turn's end was not recorded: by hooks older than the record, or
    by a stop that could not write it."""
    missed = traces.get("stop-unrecorded", "")
    return not record.get("tasks") and ("tasks" not in record or bool(missed) and missed >= traces.get("stop", ""))


def _turn(session, record: dict, traces: dict) -> list[str]:
    """What the census and the seat's own hooks say of its last turn, when that is not "ended, and nothing runs". The
    word for idle is `status`: an idle seat's `state` reads working, blocked or done (measured on 2.1.354)."""
    if session.held_on is not None:
        return ["Claude Code holds it at start on a question"]
    if session.status == "busy":
        return ["it works in a turn"]
    if session.status == "waiting":
        return ["it waits for an answer at a prompt"]
    if session.status != "idle":
        return [f"the census does not say it is idle ({session.status or 'no status'})"]
    began, ended = traces.get("prompt", ""), traces.get("stop", "")
    if not ended:
        return ["no end of a turn of its is recorded"]
    if began >= ended:   # the same second too: which of the two came last cannot be told
        return ["its last turn is not recorded as ended"]
    if record.get("tasks"):
        return ["it runs background tasks"]
    return [NO_TASKS] if _untold(record, traces) else []


def _busy(ledger, name: str, session, record: dict, traces: dict, namesakes: int, bookings, questions) -> tuple:
    why = _turn(session, record, traces)
    if namesakes > 1:
        why.append(f"{namesakes} live sessions of this project carry its name")
    if session.pid is None and session.held_on is None:   # a new process could not be told from this one
        why.append("the census does not name its process")
    if not session.short_id:   # `claude respawn` takes nothing else
        why.append("the census gives it no short id")
    if bookings is None:
        why.append("the lane could not be read")
    for item in bookings or []:
        if item.who == name and item.project in ("", ledger.repo_key):
            why.append(f"it {'holds' if item.state == 'held' else 'waits for'} the lane ({item.id})")
    if questions is None:
        why.append("its permission questions could not be read")
    elif any(asked.session == name or (asked.session_id and asked.session_id == session.session_id)
             for asked in questions):
        why.append("a permission question of its waits for an answer")
    if "version" not in record:
        why.append(NO_VERSION)
    return tuple(why)


def look(ledger, sessions: list, *, installed: str, places, me=None) -> Look:
    """The running seats of this project - the open post rows' sessions, found by name in the project's own places,
    for the census is machine-wide - and the person's interactive sessions, against the installed version."""
    from flotilla.fleet import gone, retire
    from flotilla.watch import fired
    records = override.sessions(paths.state_dir())
    ours = gone.of_project(sessions, places)
    found, asked, seats = Look(installed), None, []
    for row in {row.owner: row for row in retire.post_rows(ledger) if row.owner}.values():
        session = gone.seat_session(row, ours, kind="background")
        if session is not None:
            seats.append((row.owner, session, retire.recorded(row),
                          version.known(session, records.get(session.session_id, {}))))
    evidence = [(raised, record) for _, _, raised, record in seats]
    for name, session, raised, record in seats:
        if "version" in record and not version.older(record, installed):
            found.current.append(name)
            continue
        asked = asked or (_bookings(), _questions(ledger))
        own = me is not None and session.session_id == me.session_id
        namesakes = sum(item.name == name and item.kind == "background" for item in ours)
        traces = fired.read(paths.state_dir(), session.session_id)
        why = ("it runs this command",) if own else _busy(ledger, name, session, record, traces, namesakes, *asked)
        (found.older if "version" in record else found.unknown).append(
            Seat(name, raised, session, record, version.gives(raised, record, installed, records, evidence), why, own,
                 asks="version" not in record or _untold(record, traces), ended=traces.get("stop", "")))
    for item in ours:
        record = version.known(item, records.get(item.session_id, {}))
        if item.kind != "background" and version.older(record, installed):
            found.persons.append((item.name or item.short_id or "an unnamed session", record["version"]))
    return found


def covered_names(ledger, installed: str) -> set[str]:
    """The seats the person's yes to this version still covers."""
    kept = override.restart_left(paths.state_dir(), ledger.repo_key)
    return set(kept["left"]) if kept and kept["version"] == installed else set()


def watched(ledger, sessions: list, *, places) -> tuple[str, list[Seat], list[Seat]]:
    """For the orchestrator's view (part 4): the installed version as last asked, the seats behind that no yes
    covers, and the seats a yes covers that wait for nothing now, but maybe for a letter. The yes goes when every seat
    it covers is known to be on the installed version, or gone. A yes to another version covers nobody and is kept:
    a seat named under it a moment ago is then refused with the reason (`one`). The prompt hook passes here, so while
    nobody is older and no yes stands it costs one file read, and one link per session nothing was recorded of:
    `places`, which asks git where the project works, is not called."""
    state = paths.state_dir()
    installed, records = override.installed(state), override.sessions(state)
    found, kept = Look(installed), override.restart_left(state, ledger.repo_key)
    if kept or any(version.older(version.known(item, records.get(item.session_id, {})), installed)
                   for item in sessions):
        found = look(ledger, sessions, installed=installed, places=places())
    named = [seat for seat in found.older + found.unknown if kept and seat.name in kept["left"]]
    if kept and not named:
        override.drop_restart(state, ledger.repo_key, kept)
    covered = named if kept and kept["version"] == installed else []
    behind = [seat for seat in found.older if seat.gives and seat not in covered]
    if behind and override.NO in override.update_word(state, ledger.repo_key, installed):
        behind = []   # the person was asked, and declined this version
    return installed, behind, [seat for seat in covered if seat.idle]


def may(caller_post: str | None) -> None:
    if caller_post and caller_post not in MAY_RESTART:
        raise RestartRefused(f"restarting a seat is the orchestrator's move, or the person's; a {caller_post} seat "
                             "asks the orchestrator")


def _described(seat: Seat) -> str:
    running = ("last known " if seat.record.get("earlier") else "") + (seat.record.get("model") or "not known")
    gives = f"; a restart is expected to give {seat.gives}" if seat.gives else ""
    on = seat.record.get("version") or "not known"
    return f"model {seat.raised or 'unknown'} ({running}), Claude Code {on}{gives}"


def _not_restarted(found: Look) -> list[str]:
    """The sessions no pass takes, for the person."""
    return [f"  {name}  Claude Code {on}: an interactive session, never restarted by flotilla; the person leaves it "
            "and opens it again with `claude --resume`" for name, on in found.persons]


def _ways(found: Look) -> list[str]:
    """What only a letter can settle, and what the session that runs the command does for itself."""
    lines, asks = [], [seat.name for seat in found.older + found.unknown if seat.asks and not seat.own]
    if asks:
        lines.append(f"not recorded for {', '.join(asks)}: whether anything of theirs runs in the background. With the "
                     "person's yes, ask these seats, and no other, by letter, once each; for one that answers that "
                     "nothing does: `flotilla restart \"<name>\" --asked`")
    return lines + [_own_way(seat) for seat in found.older + found.unknown if seat.own]


def _own_way(seat: Seat) -> str:
    """A background orchestrator keeps a watch running, and that is a background task: with it, the line the person
    is given is refused. flotilla's Stop hook asks for no watch: a turn may end without one."""
    asked = " --asked" if seat.asks else ""
    return (f"{seat.name} runs this command, so it is not restarted. To move it over: end its `flotilla watch` "
            "(TaskStop) - while that runs, the seat reads as busy with a background task - tell the person to run "
            f"`flotilla restart \"{seat.name}\"{asked}` from a terminal or, with `!` in front, in a Claude Code "
            "session of their own, and to send it a message after that, and end the turn")


def _headline(found: Look) -> str:
    """What is known, and of how many seats it is not: "nothing is older" is said only when every seat is known."""
    untold = f", and of {len(found.unknown)} seat(s) it could not be told" if found.unknown else ""
    if found.older:
        return f"Claude Code {found.installed} is installed; {len(found.older)} seat(s) run on an older one{untold}:"
    if found.unknown:
        return f"no seat is known to run on a Claude Code older than the installed {found.installed}{untold}:"
    return (f"nothing to restart: no seat runs on a Claude Code older than the installed {found.installed}. A model "
            "released since may need a newer one: `claude update` is the person's to run")


def declined(ledger, installed: str, *, now: dt.datetime) -> str:
    """`flotilla restart --fleet --no`: the person was asked, and does not want this version now."""
    override.note_update(paths.state_dir(), ledger.repo_key, installed, override.NO, now=now)
    return (f"noted: the person does not want the fleet moved to Claude Code {installed}. `flotilla watch` says "
            "nothing of it until another version is installed; `flotilla restart --fleet` still lists the seats, and "
            "`--yes` replaces the no")


def listing(found: Look, passed: dict | None = None) -> list[str]:
    """`flotilla restart --fleet`: every older seat, free or busy and with what, the ones that could not be told,
    and what a restart costs. `passed`: what was said about this update (`override.update_word`)."""
    if not found.older and not found.unknown:
        return [_headline(found), *_not_restarted(found)]
    lines = [_headline(found)]
    for seat in found.older + found.unknown:
        word = "not known" if seat in found.unknown else "busy" if seat.why else "free"
        lines.append(f"  {word}  {seat.name}  {_described(seat)}"
                     + (f"\n        {'; '.join(seat.why)}" if seat.why else ""))
    if (passed or {}).get(override.NO):
        lines.append(f"the person said no to Claude Code {found.installed} on {override.moment(passed[override.NO])}: "
                     "do not ask again unless they raise it")
    return [*lines, *_not_restarted(found), *_ways(found), COST,
            "nothing was changed; with the person's yes, `flotilla restart --fleet --yes` restarts the free ones and "
            "leaves the busy ones"]


def _back(seat: Seat, census, *, wait: float, poll: float, sleep, clock) -> tuple[object | None, str]:
    """The seat's census entry once it names a new process; else None, and what the census showed last."""
    deadline = clock() + wait
    while True:
        try:
            listed = [item for item in census() if reviving.same_session(item, seat.session)]
            back = next((item for item in listed if item.pid is not None and item.pid != seat.session.pid), None)
            if back is not None:
                return back, ""
            seen = "it does not list that session" if not listed else "it still lists the old process" \
                if any(item.pid is not None for item in listed) else "it lists that session without a process"
        except CensusUnavailable as err:
            seen = f"the census could not be asked ({err})"
        if clock() >= deadline:
            return None, seen
        sleep(poll)


def _respawned(seat: Seat, installed: str, *, census, run, wait: float, poll: float, sleep, clock) -> tuple[str, str]:
    """Restart one free seat and wait for its new process: what went wrong ("" when it is back), and the Claude Code
    version it runs on now - recorded, or the seat would read as older and be restarted again."""
    short, since = seat.session.short_id, dt.datetime.now(dt.timezone.utc)
    said = reviving.respawn(short, run=run)
    if said:
        return said, ""
    back, seen = _back(seat, census, wait=wait, poll=poll, sleep=sleep, clock=clock)
    if back is None:
        return (f"ran `claude respawn {short}`, but after {wait:g} s the census shows no new process of it: {seen}; "
                "`flotilla fleet` says how it stands"), ""
    on = reviving.came_back(back, lambda: installed, since=since)
    _nothing_runs(back, on, seat.ended)
    return "", on


def _ended(session) -> str:
    """When the session's last turn ended, as its stop hook left it."""
    from flotilla.watch import fired
    return fired.read(paths.state_dir(), session.session_id).get("stop", "")


def _nothing_runs(session, on: str, ended: str) -> None:
    """A free seat hands nothing over to its new process, so no background task runs there. Recorded, or a seat that
    was asked by letter would be asked again at the next update. A turn that ended since the seat was found free
    (`ended`) has recorded its own. The version goes with it, for the start hook may have run and failed to write: what
    the process says, else `on` where none is recorded. Without it the seat would read as older and be restarted again,
    or a model told before look told since, by the record's new time."""
    from flotilla.watch import fired
    state, sid = paths.state_dir(), session.session_id
    runs = version.of_process(session.pid) or ("" if "version" in override.sessions(state).get(sid, {}) else on)
    told = {"version": runs} if runs else {}
    try:
        override.record_session(state, sid, by="start", tasks=False, now=dt.datetime.now(dt.timezone.utc),
                                still=lambda: _ended(session) == ended, **told)
    except (override.Busy, OSError):   # its next turn records it
        return
    if _ended(session) == ended:
        fired.forget(state, sid, "stop-unrecorded")


def _keep(ledger, installed: str, left, say) -> None:
    """Record the seats the person's yes still covers; none ends it."""
    try:
        override.keep_restart(paths.state_dir(), ledger.repo_key, installed, left)
    except (override.Busy, OSError) as err:
        say(f"note: which seats the yes still covers could not be recorded ({err}); ask again for the ones left")


def _taken_back(ledger, word: str) -> None:
    """A word on the update that holds no more; one that cannot be taken back costs the restart nothing."""
    try:
        override.drop_update(paths.state_dir(), ledger.repo_key, word)
    except (override.Busy, OSError):
        pass


def _stopped(ledger, installed: str, name: str, problem: str, after: list[str], say) -> None:
    """A seat did not come back: the yes ends, and the watch asks for the question anew."""
    _keep(ledger, installed, [], say)
    _taken_back(ledger, override.TOLD)
    untouched = f" Not touched: {', '.join(after)}." if after else ""
    say(f"stopped at {name}: {problem}.{untouched} The person's yes ends here: tell them what happened, and ask again "
        "before any other restart")


def _done(seat: Seat, installed: str, on: str) -> str:
    if on != installed:
        return (f"restarted {seat.name} ({seat.session.short_id}), but it runs on Claude Code {on}, not on the "
                f"installed {installed}; it keeps its context")
    return f"restarted {seat.name} ({seat.session.short_id}) onto Claude Code {installed}, with its context"


def _checked(look_again, name: str) -> tuple[Seat | None, str]:
    """The seat as it is now, and why it is left; (None, "") when it is no running seat on an older version any more."""
    try:
        seat = look_again().seat(name)
    except CensusUnavailable as err:
        return None, f"the census could not be asked ({err})"
    return seat, "; ".join(seat.why) if seat is not None else ""


def fleet(ledger, *, look_again, census, say, run=None, wait: float = WAIT, poll: float = POLL, sleep=None,
          clock=time.monotonic) -> bool:
    """`flotilla restart --fleet --yes`: the free seats, one after another, each checked again right before its
    restart; False when one did not come back. `look_again` looks at the fleet now; `census` is asked while waiting.
    A busy seat is recorded as left when it is met, so a pass cut short keeps what it found."""
    found = look_again()
    _taken_back(ledger, override.NO)
    if not found.older:
        say(_headline(found))
    names = [seat.name for seat in found.older + found.unknown if not seat.own]
    if not names:
        _keep(ledger, found.installed, [], say)
    left = covered_names(ledger, found.installed) & set(names)
    for at, name in enumerate(names):
        seat, why = _checked(look_again, name)
        if why:
            left.add(name)
            say(f"left {name}: {why}")
        elif seat is None:
            left.discard(name)
            say(f"{name}: no longer a running seat on an older Claude Code; nothing to restart")
        else:
            problem, on = _respawned(seat, found.installed, census=census, run=run, wait=wait, poll=poll,
                                     sleep=sleep or reviving.SLEEP, clock=clock)
            if problem:
                _stopped(ledger, found.installed, name, problem, names[at + 1:], say)
                return False
            left.discard(name)
            say(_done(seat, found.installed, on))
        _keep(ledger, found.installed, left, say)
    for line in _not_restarted(found):
        say(line)
    if left:
        say(f"the yes covers the seat(s) left ({', '.join(sorted(left))}): `flotilla watch` names each once it is "
            "free, and the orchestrator restarts it without asking again")
    for line in _ways(found):
        say(line)
    return True


def one(ledger, name: str, *, look_again, census, say, asked: bool = False, run=None, wait: float = WAIT,
        poll: float = POLL, sleep=None, clock=time.monotonic) -> bool:
    """`flotilla restart "<name>"`: one seat, under the same check; False when it did not come back. `asked`: the seat
    was asked by letter, and answered that nothing of its runs in the background."""
    found = look_again()
    seat = found.seat(name)
    if seat is None:
        if name in found.current:
            say(f"nothing to restart: {name} runs on the installed Claude Code {found.installed}")
            return True
        if name in {label for label, _ in found.persons}:
            raise RestartRefused(f"`{name}` is an interactive session, never restarted by flotilla; the person leaves "
                                 "it and opens it again with `claude --resume`")
        raise RestartRefused(f"`{name}` is no running seat of this fleet; `flotilla fleet` lists its seats, and "
                             "`flotilla revive \"<name>\"` brings back one that is not running - on the installed "
                             "version")
    if seat.own:
        raise RestartRefused(_own_way(seat))
    kept = override.restart_left(paths.state_dir(), ledger.repo_key)
    if kept and kept["version"] != found.installed:
        try:
            override.drop_restart(paths.state_dir(), ledger.repo_key, kept)
        except (override.Busy, OSError):   # it covers nobody, and the next call says this again
            pass
        raise RestartRefused(f"the person's yes was to Claude Code {kept['version']}, and {found.installed} is "
                             "installed now: nothing was restarted, and that yes is over. Tell them which version a "
                             "restart gives, and ask again")
    why = [reason for reason in seat.why if not (asked and reason in NOT_RECORDED)]
    if why and seat.idle:
        raise RestartRefused(f"`{name}` was not restarted: {'; '.join(why)}. With the person's yes, ask it by letter, "
                             "once, whether anything of its still runs in the background; when it answers that nothing "
                             f"does, `flotilla restart \"{name}\" --asked`")
    if why:
        raise RestartRefused(f"`{name}` is busy: {'; '.join(why)}; nothing was changed")
    problem, on = _respawned(seat, found.installed, census=census, run=run, wait=wait, poll=poll,
                             sleep=sleep or reviving.SLEEP, clock=clock)
    if problem:
        _stopped(ledger, found.installed, name, problem, [], say)
        return False
    left = covered_names(ledger, found.installed)
    if name in left:
        _keep(ledger, found.installed, left - {name}, say)
    say(_done(seat, found.installed, on))
    return True
