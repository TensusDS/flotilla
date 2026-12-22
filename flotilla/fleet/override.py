"""The fleet's work on a model other than its default, noticed (fleet model design 5.5, scenario C).

Claude Code's `/model` saves its choice as the default every later session starts on, so a switch made for one task
quietly becomes the model the person's sessions - the orchestrator's among them - run on. flotilla reads and never
writes: the `model` key of Claude Code's user settings, and the model the orchestrator runs on, as its hooks last
told it - at its start, at the end of each turn, and when the model is switched (issue #7: with the start alone, a
switch back never ended the note) - or as it said itself (`flotilla fleet model --running <name>`). While a session
of the orchestrator post lives and one of them is not what it should be (the fleet's default; the orchestrator
post's own model, when it names one), the orchestrator is told at most once an hour, and the person's line carries
it - shown, like the rest of that line, on a prompt a person typed. The ways out fit the cause: make it the default,
mute the note, or switch back. A mute lasts its hours, or until the models that differ change; once nothing differs,
it is gone. A seat on a borrowed model (5.3) is not an override: it is counted, not noted.

The same hooks tell, for every session, the Claude Code version it runs on and whether background tasks still ran
when its last turn ended (model version design, part 1). They are kept in the same record.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
from dataclasses import dataclass
from pathlib import Path

from flotilla.fleet import model as fleet_model

FILE, LOCK = "override.json", "override.lock"
EVERY = dt.timedelta(hours=1)
KEPT_SESSIONS = 1000   # the newest session models kept; resume, /clear and compaction write a session's again
#: Words Claude Code's settings may hold that name no model of their own (an alias that moves with Claude Code).
NOT_A_MODEL = ("default",)


@dataclass(frozen=True)
class Notice:
    text: str = ""   # what is said; "" when nothing differs or no lead lives
    what: str = ""   # the models that differ, as a mute and the hourly clock compare them
    lead: bool = False   # a lead was found and compared: only then does "nothing differs" end a mute


def _model_word(value) -> str:
    value = value.strip() if isinstance(value, str) else ""
    return value if fleet_model.valid(value) and value.lower() not in NOT_A_MODEL else ""


def settings_model(env=os.environ, home: Path | None = None) -> str:
    """The `model` Claude Code's user settings name, or "" - on any error too. Read only, never written."""
    from flotilla.core.claude_state import config_dir
    try:
        data = json.loads((config_dir(env, home) / "settings.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return ""
    return _model_word(data.get("model")) if isinstance(data, dict) else ""


def _load(state: Path) -> dict:
    try:
        data = json.loads((Path(state) / FILE).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


#: How long a writer waits for another's lock before giving up: a hook must answer within its budget.
LOCK_WAIT = 2.0


class Busy(RuntimeError):
    """The file stayed locked past LOCK_WAIT; nothing was read or written."""


def _prune(data: dict) -> None:
    repos = data.get("repos")
    if isinstance(repos, dict):
        for key in [key for key, value in repos.items() if not value]:
            repos.pop(key)
    for key in [key for key in ("repos", "sessions") if not data.get(key)]:
        data.pop(key, None)


@contextlib.contextmanager
def _edit(state: Path):
    """The file, read and written back under a lock - hooks of many sessions write it at once - and written only
    when it changed. A lock held past LOCK_WAIT raises Busy rather than hold a hook past its budget."""
    import fcntl
    import time
    Path(state).mkdir(parents=True, exist_ok=True)
    with open(Path(state) / LOCK, "a+", encoding="utf-8") as lock:
        deadline = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise Busy(f"{Path(state) / FILE} stayed locked for {LOCK_WAIT:g} s") from None
                time.sleep(0.02)
        data = _load(state)
        before = json.dumps(data, sort_keys=True)
        yield data
        _prune(data)
        if json.dumps(data, sort_keys=True) == before:
            return
        path = Path(state) / FILE
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, path)


def _table(data: dict, key: str) -> dict:
    found = data.get(key)
    if not isinstance(found, dict):
        found = {}
        data[key] = found
    return found


#: "Nothing said about this": the recorded value stays, where None or "" says it is not known any more.
KEEP = object()


def _entry(found) -> dict:
    """One session's record as it can be used: a field of another shape, or with nothing in it, is not there."""
    from flotilla.fleet import version
    if not isinstance(found, dict):
        return {}
    usable = {"model": _model_word(found.get("model")),
              "version": found.get("version") if version.number(found.get("version")) else None,
              "tasks": found.get("tasks") if isinstance(found.get("tasks"), bool) else None,
              "by": found.get("by") if isinstance(found.get("by"), str) else None,
              "at": found.get("at") if isinstance(found.get("at"), str) else None}
    return {key: value for key, value in usable.items() if value not in (None, "")}


def _merged(old: dict, *, by: str, model: str, version, tasks) -> dict:
    """The record with what was just told, without its time. A model told under one Claude Code version is not
    carried over to another: what its alias gives there is not known until Claude Code says it. Nor is one an
    earlier release recorded without a version, once a new process starts."""
    new = {key: value for key, value in old.items() if key != "at"}
    if version is not KEEP:
        if version and version != new.get("version", version if by != "start" else None):
            new.pop("model", None)
            new.pop("by", None)
        new["version"] = version
    if tasks is not KEEP:
        new["tasks"] = tasks
    if model:
        new.update(model=model, by=by)
    return _entry(new)


def record_session(state: Path, session_id: str, *, by: str, now: dt.datetime, model=None, version=KEEP,
                   tasks=KEEP, still=None) -> None:
    """What a session last told of itself: the model it runs on, its Claude Code version, and whether background
    tasks ran when its last turn ended. The latest wins, so a switch back clears the note (re-review of 781fde3:
    keeping both left a switched-back orchestrator noted for life); `by` says which told the model: `start` (or a
    resume, `/clear` or compaction), `stop`, `switch`, or `word`, the session's own. Every turn of every seat passes
    here, so a record that would not change takes no lock and writes nothing. `still` is asked under the lock: when it
    says no, what the caller knew is out of date, and nothing is written."""
    if not session_id:
        return

    def changed(sessions) -> dict | None:
        old = _entry(sessions.get(session_id)) if isinstance(sessions, dict) else {}
        new = _merged(old, by=by, model=_model_word(model), version=version, tasks=tasks)
        return None if new == {key: value for key, value in old.items() if key != "at"} else new
    if changed(_load(state).get("sessions")) is None:
        return
    with _edit(state) as data:
        sessions = _table(data, "sessions")
        new = changed(sessions)
        if new is None or (still is not None and not still()):   # another hook of the same session was first
            return
        sessions[session_id] = {**new, "at": now.isoformat(timespec="seconds")}
        if len(sessions) > KEPT_SESSIONS:
            newest = sorted(sessions.items(), key=lambda item: _entry(item[1]).get("at", ""))[-KEPT_SESSIONS:]
            data["sessions"] = dict(newest)


def record_session_model(state: Path, session_id: str, model, *, now: dt.datetime, said: bool = False) -> None:
    """The model alone, from a session's start or - `said` - its own word."""
    record_session(state, session_id, by="word" if said else "start", now=now, model=model)


def sessions(state: Path) -> dict[str, dict]:
    """Every session's record by its id: `model`, `by`, `version`, `tasks`, `at`, each only when it is known."""
    found = _load(state).get("sessions")
    if not isinstance(found, dict):
        return {}
    return {key: _entry(value) for key, value in found.items() if isinstance(value, dict)}


def session_models(state: Path, session_id: str) -> list[str]:
    """The model a session last told it runs on, as a list ([] when none was told)."""
    word = sessions(state).get(session_id, {}).get("model")
    return [word] if word else []


def note_installed(state: Path, version: str) -> None:
    """The Claude Code version `claude --version` named, kept for the hooks, which do not ask for it. No answer is
    no news, and the same answer writes nothing."""
    from flotilla.fleet import version as claude_code
    if claude_code.number(version) is None or version == installed(state):
        return
    with _edit(state) as data:
        data["installed"] = version


def installed(state: Path) -> str:
    """The installed Claude Code version as last asked, or ""."""
    from flotilla.fleet import version
    found = _load(state).get("installed")
    return found if version.number(found) is not None else ""


def keep_restart(state: Path, repo: str, version: str, left) -> None:
    """The seats the person's yes to a restart onto Claude Code `version` still covers (model version design, part
    4); none left ends the record."""
    with _edit(state) as data:
        mine = _table(_table(data, "repos"), repo)
        if left:
            mine["restart"] = {"version": version, "left": sorted(left)}
        else:
            mine.pop("restart", None)


def drop_restart(state: Path, repo: str, kept: dict) -> None:
    """End the yes `kept`, as it was read - unless another has taken its place since."""
    with _edit(state) as data:
        if _restart(data, repo) == kept:
            _table(_table(data, "repos"), repo).pop("restart", None)


#: What passed about an update: the orchestrator was told that seats are behind, and the person said no to it.
TOLD, NO = "told", "no"


def update_word(state: Path, repo: str, version: str) -> dict:
    """When each of TOLD and NO was first said of the update to Claude Code `version`; {} for another version: a new
    update is a new question."""
    return _update(_load(state), repo, version)


def _update(data: dict, repo: str, version: str) -> dict:
    repos = data.get("repos")
    mine = repos.get(repo) if isinstance(repos, dict) else None
    found = mine.get("update") if isinstance(mine, dict) else None
    if not isinstance(found, dict) or found.get("version") != version:
        return {}
    return {word: found[word] for word in (TOLD, NO) if _when(found.get(word)) is not None}


def note_update(state: Path, repo: str, version: str, word: str, *, now: dt.datetime) -> None:
    """Keep that `word` was said of the update to `version`; what was said of another version goes, and a word
    already kept stays as it was first said. A no ends the yes before it."""
    if word in update_word(state, repo, version) and not (word == NO and restart_left(state, repo)):
        return
    with _edit(state) as data:
        mine = _table(_table(data, "repos"), repo)
        mine["update"] = {word: now.isoformat(timespec="seconds"), **_update(data, repo, version), "version": version}
        if word == NO:
            mine.pop("restart", None)


def drop_update(state: Path, repo: str, word: str) -> None:
    """Take `word` back: a yes after a no, or a question to be asked again."""
    with _edit(state) as data:
        found = _table(_table(data, "repos"), repo).get("update")
        if isinstance(found, dict):
            found.pop(word, None)


def moment(at: str) -> str:
    """A kept time as a line shows it: `2026-12-22 12:00 UTC`."""
    when = _when(at)
    return f"{when.astimezone(dt.timezone.utc):%Y-%m-%d %H:%M} UTC" if when is not None else "an unknown time"


def restart_left(state: Path, repo: str) -> dict:
    """`{"version": ..., "left": [names]}` while a yes still covers seats, else {}."""
    return _restart(_load(state), repo)


def _restart(data: dict, repo: str) -> dict:
    repos = data.get("repos")
    mine = repos.get(repo) if isinstance(repos, dict) else None
    found = mine.get("restart") if isinstance(mine, dict) else None
    if not isinstance(found, dict) or not isinstance(found.get("version"), str) \
            or not isinstance(found.get("left"), list):
        return {}
    return {"version": found["version"], "left": [name for name in found["left"] if isinstance(name, str)]}


def _visible(text: str) -> str:
    from flotilla.core.text import visible
    return visible(text)


def check(default: str, *, lead_live: bool, settings_model: str = "", lead_models=(), lead_name: str = "",
          lead_expected: str = "") -> Notice:
    """What to say, when anything differs and a lead lives. `lead_expected` is the model the orchestrator post runs
    on (its own, else the default); `lead_models` what its session started on or said."""
    if not lead_live or not default:
        return Notice()
    expected = lead_expected or default
    if isinstance(lead_models, str):
        lead_models = [lead_models] if lead_models else []
    settings_off = settings_model if settings_model and not fleet_model.same(settings_model, default) else ""
    lead_off = next((name for name in lead_models if name and not fleet_model.same(name, expected)), "")
    if not (settings_off or lead_off):
        return Notice(lead=True)
    who = _visible(lead_name) or "the orchestrator"
    where, back = [], []
    if settings_off:
        where.append(f"Claude Code's own setting (`model` in its settings.json) is {settings_off}, so every new "
                     "session starts on it")
        back.append(f"type `/model {_visible(default)}` in any session - Claude Code saves it as its default again")
    if lead_off:
        where.append(f"{who} runs on {lead_off}")
        back.append(f"type `/model {_visible(expected)}` in {who}'s session (press `s` in the picker to keep it to "
                    "that session)")
    other = settings_off or lead_off
    what = ",".join(sorted({fleet_model.family(name) for name in (settings_off, lead_off) if name}))
    text = (f"the fleet's default model is {_visible(default)}; {'; '.join(where)}. Ways out: make it the default "
            f"(`! flotilla fleet model {other}`); mute this note (`! flotilla fleet model --mute <hours>`); or switch "
            f"back - {'; and '.join(back)}.")
    return Notice(text, what, True)


def _when(value) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(value) if isinstance(value, str) and value else None
    except ValueError:
        return None


def observe(state: Path, repo: str, what: str, *, now: dt.datetime, note: bool,
            settled: bool | None = None) -> tuple[bool, bool]:
    """(muted, the orchestrator's note due now) for the models that differ. Nothing differing while a lead was
    compared (`settled`, by default: nothing differs) ends a mute and the clock - a gap with no lead leaves them be
    (re-review of 781fde3, B); another set of models differing ends a mute at once. The note is recorded as said
    when due."""
    settled = (not what) if settled is None else settled
    with _edit(state) as data:
        mine = _table(_table(data, "repos"), repo)
        if not what:
            if settled:
                mine.pop("mute", None)
                mine.pop("note", None)
            return False, False
        mute = mine.get("mute") if isinstance(mine.get("mute"), dict) else {}
        until = _when(mute.get("until"))
        muted = until is not None and now < until and mute.get("what") == what
        if mute and not muted:
            mine.pop("mute", None)
        if not note or muted:
            return muted, False
        said = mine.get("note") if isinstance(mine.get("note"), dict) else {}
        last = _when(said.get("at"))
        if last is not None and now - last < EVERY and said.get("what") == what:
            return muted, False
        mine["note"] = {"at": now.isoformat(timespec="seconds"), "what": what}
        return muted, True


def short(notice: Notice) -> str:
    """What the person's line carries between full notices: the models, and where the ways out are."""
    return f"the fleet's work runs on {notice.what}, not its default - `flotilla fleet model` gives the ways out"


def mute(state: Path, repo: str, what: str, *, hours: int, now: dt.datetime) -> dt.datetime:
    """The person's move: nothing said about these same models for `hours`."""
    until = now + dt.timedelta(hours=hours)
    with _edit(state) as data:
        _table(_table(data, "repos"), repo)["mute"] = {"until": until.isoformat(timespec="seconds"), "what": what}
    return until


def leads(ledger, sessions, *, rows: dict | None = None, members: list | None = None) -> list:
    """This project's live sessions of the orchestrator post. `rows` and `members` spare a hook what it already
    read."""
    from flotilla.ledger import project
    from flotilla.posts import PostError, post_for_session

    def leading(name: str) -> bool:
        try:
            found = post_for_session(ledger.posts, name)
        except PostError:
            return False
        return found is not None and found.name == "orchestrator"
    if members is None:
        members = project.members(list(sessions or []), rows if rows is not None else ledger.rows(),
                                  project.roots(ledger.root, run=ledger.run))
    return [item for item in members if item.name and leading(item.name)]


def current(ledger, sessions, *, rows: dict | None = None, members: list | None = None, env=os.environ,
            home: Path | None = None) -> Notice:
    """The notice for this project now: its default, its live leads (sessions of the orchestrator post), the models
    they started on or said, and Claude Code's setting. Empty when nothing differs, no lead lives, or the default
    is not named (spawn asks for it then). `rows` and `members` spare a hook what it already read."""
    from flotilla.core import paths
    from flotilla.fleet import launch
    post = ledger.posts.get("orchestrator")
    if post is None:
        return Notice()
    try:
        main = launch.main_checkout(ledger.root, run=ledger.run)
        resolved = fleet_model.resolved(ledger.profile, state=paths.state_dir(), main=main)
    except launch.LaunchError:   # ModelUnnamed among them
        return Notice()
    default = str(resolved["fleet"]["model"])
    state = paths.state_dir()
    setting = settings_model(env, home)
    found = [check(default, lead_live=True, settings_model=setting, lead_models=session_models(state, item.session_id),
                   lead_name=item.name, lead_expected=launch.model_for(resolved, post))
             for item in leads(ledger, sessions, rows=rows, members=members)]
    return next((notice for notice in found if notice.what), found[0] if found else Notice())
