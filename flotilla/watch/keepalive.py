"""The seat keep-alive (seat keep-alive design, part 1).

The Claude Code daemon retires a background session that has stood idle for hours, and a seat spends most of its
life waiting; a retired seat loses its context. A pending session-scoped scheduled task keeps the daemon away and
costs nothing until it fires (measured on Claude Code 2.1.350-2.1.351). So a background seat with open work holds
one keep-alive task: a one-shot `CronCreate` job whose prompt starts with MARKER. The Stop hook decides, from the
`session_crons` its input lists, and names the one call the seat makes; the seat decides nothing.

- open work and no scheduled task at all (any pending task keeps the daemon away): `CronCreate(...)`, due at the
  fire time worked out here, in the machine's local time (the hook is the session's child and shares its zone);
- no open work and flotilla's task still pending: `CronDelete(id=...)`, so a seat with nothing to do may be retired;
  the seat's own tasks are never named;
- anything it cannot tell - no `session_crons`, the census or the ledger unreadable - asks for nothing.

Open work: for a seat, an open row other than a post row that it owns, reads (handed or returned for fixes),
holds the move on, or whose recorded wait names it (a builder waits on it for an answer), waits included; for the
orchestrator, any open row other than a post row, or a question that waits on the person in the broker's queue.

With `keep_alive_hours = N` the seat is retired about N hours after its last real turn: the last task fires at
last turn + N - DAEMON_IDLE, and the daemon's own idle clock runs from that firing. A limit of DAEMON_IDLE (8 h) or
less asks for no task: the daemon's own clock already retires the seat by then.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path

from flotilla.ledger import views

MARKER = "flotilla keep-alive:"
#: How far ahead a keep-alive task is set. A seat holding a task due six days ahead was measured to be kept past
#: the daemon's 8 h (2026-12-17/18). One place to change it if a later measurement says otherwise.
HORIZON = dt.timedelta(days=6)
#: How long the Claude Code daemon lets a background session stand idle before it retires it: 8 h, measured on
#: 2.1.350 (hundreds of `bg retire <id>: settled, idle 8h` lines). A fired keep-alive task is itself a turn, and the
#: daemon's idle clock starts again after it; so a seat kept at most N hours after its last real turn has its last
#: task fire at N - DAEMON_IDLE, and a limit of DAEMON_IDLE or less needs no task at all.
DAEMON_IDLE = dt.timedelta(hours=8)
WORK, OFF = "work", "off"
MODES = (WORK, OFF)
#: A keep-alive task already pending may fire this much later than a limit allows before it is replaced: the hook's
#: own minute rounding, and a stop a little after the last.
LATE_SLACK = dt.timedelta(minutes=5)
#: Minutes a fire time never falls on: most scheduled jobs on a machine start there.
CROWDED_MINUTES = (0, 30)
#: What the task's firing says to the seat: a turn that does nothing and ends at once.
PROMPT = (f"{MARKER} this turn is flotilla's keep-alive for this background seat, scheduled only so the Claude Code "
          "daemon does not retire it while its work is open. There is nothing to do: end this turn at once, with no "
          "tool call and no text.")
#: The last real turns, one record per session, in the machine's fleet state directory.
TURNS_DIRECTORY = "fleet"
TURNS_KEY = "turns"
#: A record of a turn older than this is dropped at the next write: no limit reaches back so far (MOST_HOURS).
TURNS_KEPT = dt.timedelta(days=30)
TURNS_MOST = 500
#: The longest limit read as written: as long as a turn's record is kept, so a limit never outlives the record it
#: is measured from (and far larger values overflow the date arithmetic). A larger one reads as this, with a note.
MOST_HOURS = int(TURNS_KEPT.total_seconds() // 3600)


@dataclass(frozen=True)
class Settings:
    mode: str = WORK
    hours: int = 0
    notes: tuple = ()


def settings(profile: dict) -> Settings:
    """`[watch] keep_alive` and `keep_alive_hours`, each falling back to its default with a note."""
    from flotilla.core.config import whole_number
    watch = profile.get("watch") if isinstance(profile.get("watch"), dict) else {}
    notes = []
    mode = watch.get("keep_alive", WORK)
    if isinstance(mode, bool):   # `keep_alive = false`, as `stop_guard = false` is written beside it
        mode = WORK if mode else OFF
    if mode not in MODES:
        notes.append(f"`[watch] keep_alive` = {mode!r} is not \"work\" or \"off\"; \"work\" is used")
        mode = WORK
    hours, note = whole_number(watch.get("keep_alive_hours", 0), 0, "[watch] keep_alive_hours", unit="hours")
    if note:
        notes.append(note)
    if hours > MOST_HOURS:
        notes.append(f"`[watch] keep_alive_hours` = {hours} is more than the most, 30 days; {MOST_HOURS} is used")
        hours = MOST_HOURS
    return Settings(mode=mode, hours=hours, notes=tuple(notes))


def marked(job) -> bool:
    """Whether a `session_crons` entry is flotilla's keep-alive task: its prompt starts with the marker."""
    prompt = job.get("prompt") if isinstance(job, dict) else None
    return isinstance(prompt, str) and prompt.lstrip().startswith(MARKER)


def is_marker_prompt(prompt) -> bool:
    return isinstance(prompt, str) and prompt.lstrip().startswith(MARKER)


def open_work(ctx, name: str, post) -> bool | None:
    """Whether the session holding `post` under `name` has open work; None when it cannot be told."""
    rows = ctx.rows
    work = [row for row in rows.values() if row.is_open and row.state != "reserved"]   # a post row is no work
    if post.name == "orchestrator":
        if work:
            return True
        from flotilla.broker import queue
        try:
            return bool(queue.live(ctx.ledger.state_dir, ctx.ledger.repo_key))
        except Exception:  # noqa: BLE001 - a queue that cannot be read tells nothing
            return None
    from flotilla.watch.whose import holds_move
    for row in work:
        if row.owner == name or (row.reader == name and row.state in views.READING) \
                or row.waiting_on.strip() == name or holds_move(row, ctx.profile, name, post.name, rows):
            return True
    return False


def fire_at(now: dt.datetime, hours: int, last_turn: dt.datetime | None) -> dt.datetime | None:
    """When the keep-alive task fires, in local time to the minute: now + HORIZON, or with a limit the last real
    turn + `hours` - DAEMON_IDLE, capped at the horizon, since the daemon's idle clock runs from that firing; never at
    a crowded minute. None when no task is needed: the window is over, or the limit is no longer than DAEMON_IDLE."""
    target = now + HORIZON
    if hours:
        limit = dt.timedelta(hours=hours)
        if last_turn is None or limit <= DAEMON_IDLE:
            return None
        target = min(target, last_turn + limit - DAEMON_IDLE)
    target = target.astimezone(dt.timezone.utc).replace(second=0, microsecond=0)
    if target.astimezone().minute in CROWDED_MINUTES:
        target -= dt.timedelta(minutes=1)
    if target <= now:
        return None
    return target.astimezone()


def cron_of(moment: dt.datetime) -> str:
    """A one-shot cron expression for `moment`, read in the machine's local time."""
    local = moment.astimezone()
    return f"{local.minute} {local.hour} {local.day} {local.month} *"


def create_call(moment: dt.datetime) -> str:
    return f"CronCreate(cron={json.dumps(cron_of(moment))}, recurring=false, prompt={json.dumps(PROMPT)})"


def fires_later(job: dict, moment: dt.datetime | None) -> bool:
    """Whether a pending task fires later than `moment` allows (any time, when no task is allowed). A task whose
    next firing cannot be read is let be."""
    at = job.get("next_fire_at")
    if isinstance(at, bool) or not isinstance(at, (int, float)):
        return False
    return moment is None or at / 1000 > (moment + LATE_SLACK).timestamp()


def ask(ctx, payload: dict, now: dt.datetime, last_turn=None) -> str:
    """What the keep-alive asks of this stop, as the block's text; "" for nothing. `last_turn` gives the session's
    last real turn (a callable, asked only when a limit is set). With a limit, a keep-alive task pending later than
    the limit allows - one set before the limit was - is replaced in the same block."""
    if payload.get("stop_hook_active"):
        return ""   # a second stop in a row is let through; the next stop asks again
    if ctx.me is None or ctx.ledger is None or ctx.sessions is None or ctx.me.kind != "background":
        return ""
    post = ctx.post(ctx.me.name)
    if post is None:
        return ""
    chosen = settings(ctx.profile)
    if chosen.mode == OFF:
        return ""   # and a task already there stays: the person may have set it by hand
    crons, tasks = payload.get("session_crons"), payload.get("background_tasks")
    if not isinstance(crons, list):
        return ""
    work = open_work(ctx, ctx.me.name, post)
    if work is None:
        return ""
    if work:
        idle = isinstance(tasks, list) and not tasks
        last = (last_turn() if callable(last_turn) else last_turn) if chosen.hours else None
        # with no recorded turn the end of a longer limit cannot be told; a limit within the daemon's idle time
        # allows no task whatever the last turn was
        known = last is not None or dt.timedelta(hours=chosen.hours) <= DAEMON_IDLE
        if chosen.hours and known and any(marked(job) for job in crons):
            moment = fire_at(now, chosen.hours, last)
            late = [str(job.get("id")) for job in crons
                    if marked(job) and job.get("id") and fires_later(job, moment)]
            if late:
                stays = [job for job in crons if str(job.get("id")) not in late]
                calls = [f"  CronDelete(id={json.dumps(found)})" for found in late]
                if moment is not None and idle and not stays:
                    calls.append(f"  {create_call(moment)}")
                return ("flotilla keep-alive: your keep-alive task fires later than this project's "
                        "`keep_alive_hours` allows. Make exactly these calls, then end your turn:\n"
                        + "\n".join(calls))
        if crons or not idle:
            return ""   # a pending task keeps the daemon away, flotilla's or the seat's own
        moment = fire_at(now, chosen.hours, last)
        if moment is None:
            return ""   # the window is over: the daemon's own idle clock runs from here
        return ("flotilla keep-alive: you have open work in the ledger and nothing scheduled, so the Claude Code "
                "daemon would retire this session after hours idle and its context would be lost. Make exactly "
                "this one call, then end your turn:\n"
                f"  {create_call(moment)}\n"
                "It costs nothing until it fires; flotilla asks you to delete it once your work is done.")
    ours = [str(job.get("id")) for job in crons if marked(job) and job.get("id")]
    if not ours:
        return ""
    calls = "\n".join(f"  CronDelete(id={json.dumps(found)})" for found in ours)
    return ("flotilla keep-alive: you have no open work left, so the keep-alive task is no longer needed and the "
            f"daemon may retire this session when it is idle. Make exactly this call, then end your turn:\n{calls}")


def _store(state: Path):
    from flotilla.core.storage import LocalLogStore
    return LocalLogStore(Path(state) / TURNS_DIRECTORY)


def record_turn(state: Path, session_id: str, at: dt.datetime) -> None:
    """The session's last real turn started at `at`; older records past TURNS_KEPT, and past the newest
    TURNS_MOST, go. A damaged record is written anew: it is a hint."""
    from flotilla.core.storage import StorageCorrupt
    if not session_id:
        return
    with _store(state).transaction(TURNS_KEY) as tx:
        try:
            records = tx.read().records
        except StorageCorrupt:
            records = []
        kept = {}
        for found in records:
            when = _moment(found.get("at")) if isinstance(found, dict) else None
            if when is not None and isinstance(found.get("session_id"), str) and at - when <= TURNS_KEPT:
                kept[found["session_id"]] = found
        kept.pop(session_id, None)
        kept[session_id] = {"session_id": session_id, "at": at.isoformat(timespec="seconds")}
        tx.replace(list(kept.values())[-TURNS_MOST:])


def last_turn(state: Path, session_id: str) -> dt.datetime | None:
    """When the session's last real turn started, or None when no record says."""
    from flotilla.core.storage import StorageCorrupt
    try:
        records = _store(state).read(TURNS_KEY).records
    except (StorageCorrupt, OSError):
        return None
    found = [record for record in records if isinstance(record, dict) and record.get("session_id") == session_id]
    return _moment(found[-1].get("at")) if found else None


def _moment(value) -> dt.datetime | None:
    try:
        found = dt.datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return found if found is not None and found.tzinfo is not None else None
