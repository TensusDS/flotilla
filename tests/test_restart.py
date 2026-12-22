"""`flotilla restart` (model version design, part 3): who is free, what a pass does and in what order, what stops it."""

import dataclasses
import datetime as dt
import io
import json
import subprocess
from contextlib import redirect_stdout
from types import SimpleNamespace

import pytest

from flotilla.core import paths
from flotilla.core.census import CensusUnavailable, Session
from flotilla.fleet import gone, override, version
from flotilla.fleet import restart as restarting
from flotilla.ledger.errors import MoveRefused
from flotilla.watch import fired

NOW = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc)
OLD, NEW = "2.1.353", "2.1.354"
RAISED = {"move": "reserve", "evidence": {"model": "opus"}}


class World:
    """A project of seats, each idle on the old Claude Code after a turn that ended; `claude respawn` gives a seat a
    new process. `done` holds what happened, in order."""

    def __init__(self, tmp_path, *names):
        from watchkit import posts
        self.root = tmp_path / "app"
        self.root.mkdir(parents=True, exist_ok=True)
        self.live, self.found, self.done, self.comes_back, self.code = [], {}, [], set(), 0
        self.before_look = None
        self.ledger = SimpleNamespace(posts=posts(tmp_path), root=self.root, rows=lambda: self.found, repo_key="app",
                                      state_dir=tmp_path / "ledger-state", profile={})
        for number, name in enumerate(names, 1):
            self.seat(name, number)

    def seat(self, name, number, *, on=OLD, model="claude-opus-5-5", kind="background"):
        from watchkit import row
        sid = f"sid-{number}"
        if kind == "background":
            self.found[f"r{number}"] = row(id=f"r{number}", branch=f"fleet/{number}", owner=name, state="reserved",
                                           session_id=sid, history=[RAISED])
        self.live.append(Session(name=name, session_id=sid, kind=kind, pid=100 + number, short_id=f"short{number}",
                                 status="idle", state="working", cwd=str(self.root), started_at_ms=1))
        self.comes_back.add(f"short{number}")
        override.record_session(paths.state_dir(), sid, by="stop", now=NOW, model=model, version=on, tasks=False)
        self.trace(sid, "prompt", "2026-12-22T11:00:00+00:00")
        self.trace(sid, "stop", "2026-12-22T11:05:00+00:00")
        return self

    def trace(self, sid, event, at):
        fired.record(paths.state_dir(), sid, event, root=self.root, at=at)

    def forget(self, sid, on=""):
        """Raised by a release that recorded no version and no tasks; `on` is what its process says."""
        override.record_session(paths.state_dir(), sid, by="stop", now=NOW, version="", tasks=None)
        if on:
            self.process(next(item.pid for item in self.live if item.session_id == sid), on)

    def process(self, pid, on):
        found = version.PROC / str(pid)
        found.mkdir(parents=True, exist_ok=True)
        (found / "exe").symlink_to(f"/opt/claude/versions/{on}")

    def change(self, sid, **fields):
        self.live = [dataclasses.replace(item, **fields) if item.session_id == sid else item for item in self.live]

    def census(self):
        self.done.append("census")
        return list(self.live)

    def look(self, me=None, installed=NEW):
        self.done.append("look")
        if self.before_look:
            self.before_look(self.done.count("look"))
        return restarting.look(self.ledger, self.live, installed=installed, me=me,
                               places=gone.Places(roots=(self.root,), ids={"main session 1": {"sid-1"}}))

    def run(self, cmd, **kwargs):
        assert cmd[:2] == ["claude", "respawn"], cmd
        self.done.append(f"respawn {cmd[2]}")
        if cmd[2] in self.comes_back:
            self.live = [dataclasses.replace(item, pid=item.pid + 1000) if item.short_id == cmd[2] else item
                         for item in self.live]
        return subprocess.CompletedProcess(cmd, self.code, "", "no such job")

    def respawned(self):
        return [what.split()[1] for what in self.done if what.startswith("respawn")]

    def left(self):
        return override.restart_left(paths.state_dir(), "app")

    def fleet(self, me=None):
        return self._call(restarting.fleet, me=me)

    def one(self, name, me=None, asked=False):
        return self._call(restarting.one, name, me=me, asked=asked)

    def _call(self, move, *args, me=None, **said_too):
        said, clock = [], iter(range(0, 10_000, 2))
        ok = move(self.ledger, *args, look_again=lambda: self.look(me), census=self.census, say=said.append,
                  run=self.run, sleep=lambda seconds: self.done.append("sleep"), clock=lambda: next(clock),
                  **said_too)
        return ok, "\n".join(said)


ONE = "main session 1"


def why(world, name=ONE):
    return world.look().seat(name).why


def test_an_idle_seat_whose_turn_ended_is_free_whatever_rows_it_holds(tmp_path):
    from watchkit import row
    world = World(tmp_path, ONE)
    world.found["r9"] = row(id="r9", owner=ONE, state="fixing")
    assert why(world) == ()


def book_lane(who="main session 1", project="app", state="held"):
    from flotilla.core.storage import LocalLogStore
    from flotilla.lane import book
    LocalLogStore(paths.state_dir() / "lane").append(book.KEY, {
        "at": NOW.isoformat(), "booking": "b1", "state": state, "who": who, "project": project, "note": "tests"})


def ask_permission(world, session="main session 1", sid="sid-1"):
    import os
    from flotilla.broker import queue
    queue.ask(world.ledger.state_dir, "app", session=session, session_id=sid, tool="Bash", tool_input={},
              suggestions=[], wait=600, pid=os.getpid())


def record(sid="sid-1", **fields):
    override.record_session(paths.state_dir(), sid, by="stop", now=NOW, **fields)


BUSY = {
    "in a turn": (lambda w: w.change("sid-1", status="busy"), "works in a turn"),
    "at a prompt": (lambda w: w.change("sid-1", status="waiting"), "waits for an answer at a prompt"),
    "held at start": (lambda w: w.change("sid-1", status=None, pid=None, held_on="Trust this folder?"),
                      "holds it at start on a question"),
    "a turn that did not end": (lambda w: w.trace("sid-1", "prompt", "2026-12-22T11:06:00+00:00"),
                                "its last turn is not recorded as ended"),
    "background tasks": (lambda w: record(tasks=True), "it runs background tasks"),
    "holds the lane": (lambda w: book_lane(), "it holds the lane (b1)"),
    "waits for the lane": (lambda w: book_lane(state="waiting"), "it waits for the lane (b1)"),
    "holds the lane from no repository": (lambda w: book_lane(project=""), "it holds the lane (b1)"),
    "a permission question": (lambda w: ask_permission(w), "a permission question of its waits"),
    "a permission question under an older name": (lambda w: ask_permission(w, session="old name"),
                                                  "a permission question of its waits"),
    "a permission question by name alone": (lambda w: ask_permission(w, sid=""), "a permission question of its waits"),
    # what cannot be told
    "no status": (lambda w: w.change("sid-1", status=None), "the census does not say it is idle (no status)"),
    "an unknown status": (lambda w: w.change("sid-1", status="compacting"), "does not say it is idle (compacting)"),
    "no process": (lambda w: w.change("sid-1", pid=None), "the census does not name its process"),
    "no short id": (lambda w: w.change("sid-1", short_id=None), "the census gives it no short id"),
    "no turn's end recorded": (lambda w: (fired._dir(paths.state_dir(), "sid-1") / "stop.at").unlink(),
                               "no end of a turn of its is recorded"),
    "a prompt in the second its turn ended": (lambda w: w.trace("sid-1", "prompt", "2026-12-22T11:05:00+00:00"),
                                              "its last turn is not recorded as ended"),
    "tasks not recorded": (lambda w: record(tasks=None), "whether it runs background tasks was not recorded"),
    "a stop that could not be recorded": (
        lambda w: w.trace("sid-1", "stop-unrecorded", "2026-12-22T11:05:00+00:00"),
        "whether it runs background tasks was not recorded"),
}


@pytest.mark.parametrize("make, said", BUSY.values(), ids=BUSY)
def test_each_reason_alone_makes_a_seat_busy(tmp_path, make, said):
    world = World(tmp_path, ONE)
    make(world)
    found = why(world)
    assert len(found) == 1 and said in found[0]
    ok, out = world.fleet()
    assert ok and world.respawned() == [] and f"left {ONE}: {found[0]}" in out


def test_another_live_session_of_its_name_makes_it_busy(tmp_path):
    world = World(tmp_path, ONE)
    world.live.insert(0, dataclasses.replace(world.live[0], session_id="sid-9", short_id="short9", pid=9))
    assert why(world) == ("2 live sessions of this project carry its name",)
    assert world.look().seat(ONE).session.session_id == "sid-1"   # the one its post row records, not the first listed


def test_a_lane_and_a_queue_that_cannot_be_read_make_it_busy(tmp_path, monkeypatch):
    from flotilla.broker import queue
    from flotilla.lane import procs
    world = World(tmp_path, ONE)

    def unreadable(*args, **kwargs):
        raise OSError("no")
    with monkeypatch.context() as patched:
        patched.setattr(procs.ProcessTable, "for_machine", unreadable)
        assert why(world) == ("the lane could not be read",)
    with monkeypatch.context() as patched:
        patched.setattr(queue, "live", unreadable)
        assert why(world) == ("its permission questions could not be read",)


@pytest.mark.parametrize("make", [
    lambda w: book_lane(who="main session 2"),
    lambda w: book_lane(project="another"),   # a seat of the same name in another project
    lambda w: book_lane(state="released"),
    lambda w: ask_permission(w, session="main session 2", sid="sid-2"),
    lambda w: w.trace("sid-1", "stop-unrecorded", "2026-12-22T10:00:00+00:00"),   # a later stop was recorded
], ids=["another seat's booking", "another project's", "released", "another seat's question", "an earlier stop"])
def test_what_is_not_its_own_leaves_it_free(tmp_path, make):
    world = World(tmp_path, ONE)
    make(world)
    assert why(world) == ()


def test_a_booking_whose_process_is_gone_holds_nobody(tmp_path):
    from flotilla.core.storage import LocalLogStore
    from flotilla.lane import book
    world = World(tmp_path, ONE)
    LocalLogStore(paths.state_dir() / "lane").append(book.KEY, {
        "at": NOW.isoformat(), "booking": "b1", "state": "held", "who": ONE, "project": "app", "pid": 2 ** 22 + 7,
        "mark": "gone"})
    assert why(world) == ()


def test_only_older_seats_of_this_project_are_looked_at(tmp_path):
    world = World(tmp_path, ONE)
    world.seat("main session 2", 2, on=NEW, model="claude-opus-5-6")
    world.seat("main session 3", 3)
    record("sid-3", version="")
    world.seat("main session 4", 4)
    world.live = [item for item in world.live if item.session_id != "sid-4"]   # not running
    world.live.insert(0, dataclasses.replace(world.live[0], session_id="sid-5", short_id="short5", cwd="/elsewhere"))
    found = world.look()
    assert [(seat.name, seat.session.session_id, seat.gives) for seat in found.older] == [
        (ONE, "sid-1", "claude-opus-5-6")]
    assert found.older[0].why == ()   # another project's seat of its name is no second session of it
    assert found.current == ["main session 2"] and [seat.name for seat in found.unknown] == ["main session 3"]


def test_a_session_nothing_was_recorded_of_is_read_from_its_process(tmp_path):
    """The first update after this release: every seat was raised before it, and runs hooks that record no version."""
    world = World(tmp_path, ONE, "main session 2", "main session 3")
    world.seat("orchestrator 1", 4, kind="interactive")
    world.forget("sid-1", on=OLD)
    world.forget("sid-2", on=NEW)
    world.process(103, "2.1.300")   # its hooks have spoken: their word stands
    world.forget("sid-4", on=OLD)
    found = world.look()
    assert [(seat.name, seat.record["version"]) for seat in found.older] == [(ONE, OLD), ("main session 3", OLD)]
    assert found.current == ["main session 2"] and found.unknown == [] and found.persons == [("orchestrator 1", OLD)]
    assert found.older[0].why == ("whether it runs background tasks was not recorded",)


def test_the_projects_own_seats_say_what_a_restart_is_expected_to_give(tmp_path):
    world = World(tmp_path, ONE)
    world.seat("main session 2", 2, on=NEW, model="claude-opus-5-6")
    record("sid-another", model="claude-opus-5-7", version=NEW)
    assert world.look().seat(ONE).gives == "claude-opus-5-6"
    assert "; a restart is expected to give claude-opus-5-6" in restarting.listing(world.look())[1]
    world.live = world.live[:1]   # the seat that showed it runs no more: other sessions are asked, as for any fleet
    assert world.look().seat(ONE).gives == "claude-opus-5-7"


def test_the_headline_does_not_claim_what_is_not_known(tmp_path):
    world = World(tmp_path, ONE, "main session 2")
    world.forget("sid-1")
    lines = restarting.listing(world.look())
    assert lines[0] == ("Claude Code 2.1.354 is installed; 1 seat(s) run on an older one, and of 1 seat(s) it could "
                        "not be told:")
    assert (f"  not known  {ONE}  model opus (claude-opus-5-5), Claude Code not known\n"
            "        whether it runs background tasks was not recorded; its Claude Code version is not known: no turn "
            "of its recorded one, and its process does not say") in lines
    record("sid-2", version=NEW)
    out = "\n".join(restarting.listing(world.look()))
    assert out.startswith("no seat is known to run on a Claude Code older than the installed 2.1.354, and of 1 "
                          "seat(s) it could not be told:")
    assert f"not known  {ONE}" in out and "claude update" not in out and "nothing to restart" not in out
    ok, said = world.fleet()
    assert ok and world.respawned() == [] and f"left {ONE}: whether it runs background tasks" in said
    assert "claude update" not in said and "nothing to restart" not in said


def test_a_session_the_ledger_names_for_the_seat_is_its_own_wherever_it_works(tmp_path):
    world = World(tmp_path, ONE, "main session 2")
    world.change("sid-1", cwd="/elsewhere")   # `ids` names sid-1; nothing names sid-2
    world.change("sid-2", cwd="/elsewhere")
    assert [seat.name for seat in world.look().older] == [ONE]


def test_the_list_changes_nothing_and_says_who_is_free_who_is_busy_and_the_cost(tmp_path):
    world = World(tmp_path, ONE, "main session 2")
    world.seat("orchestrator 1", 3, kind="interactive")
    world.change("sid-2", status="busy")
    lines = restarting.listing(world.look())
    assert lines[0] == "Claude Code 2.1.354 is installed; 2 seat(s) run on an older one:"
    assert lines[1] == f"  free  {ONE}  model opus (claude-opus-5-5), Claude Code 2.1.353"
    assert lines[2] == ("  busy  main session 2  model opus (claude-opus-5-5), Claude Code 2.1.353\n"
                        "        it works in a turn")
    assert lines[3].startswith("  orchestrator 1  Claude Code 2.1.353: an interactive session, never restarted")
    assert "reads its context uncached" in lines[4] and "nothing was changed" in lines[5]
    assert world.respawned() == [] and world.left() == {}


def test_the_free_seats_are_restarted_one_after_another_each_checked_and_awaited(tmp_path):
    world = World(tmp_path, ONE, "main session 2", "main session 3")
    world.change("sid-2", status="busy")
    ok, out = world.fleet()
    assert ok and world.done == ["look",
                                 "look", "respawn short1", "census",
                                 "look",
                                 "look", "respawn short3", "census"]
    assert f"restarted {ONE} (short1) onto Claude Code 2.1.354, with its context" in out
    assert "left main session 2: it works in a turn" in out and "covers the seat(s) left (main session 2)" in out
    assert world.left() == {"version": NEW, "left": ["main session 2"]}


def test_a_restarted_seat_is_not_older_any_more_and_its_model_is_not_known(tmp_path):
    """It runs no turn until it is sent a message, so no Stop tells its new version."""
    world = World(tmp_path, ONE)
    override.keep_restart(paths.state_dir(), "app", NEW, [ONE])
    world.fleet()
    assert world.left() == {}
    assert world.look().older == [] and world.look().current == [ONE]
    assert override.session_models(paths.state_dir(), "sid-1") == []


def test_the_new_process_says_which_version_it_runs(tmp_path):
    """Whether a respawn starts the version `claude --version` names is Claude Code's to decide."""
    world = World(tmp_path, ONE)
    world.process(1101, OLD)
    ok, out = world.fleet()
    assert ok and f"restarted {ONE} (short1), but it runs on Claude Code 2.1.353, not on the installed 2.1.354" in out
    assert world.look().seat(ONE) is not None and world.left() == {}


def test_the_word_of_its_own_start_hook_stands(tmp_path):
    """The seat came back on another version than `claude --version` named: its hook read it, the restart guesses."""
    world = World(tmp_path, ONE)
    bare = world.run

    def run(cmd, **kwargs):
        world.trace("sid-1", "session-start", dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
        record(version="2.1.352")
        return bare(cmd, **kwargs)
    world.run = run
    world.fleet()
    assert override.sessions(paths.state_dir())["sid-1"]["version"] == "2.1.352"


def test_a_seat_that_became_busy_since_the_list_is_left(tmp_path):
    world = World(tmp_path, ONE, "main session 2")

    def turn_starts(looks):
        if looks == 3:   # the first seat is restarted; the second was free when the pass began
            world.change("sid-2", status="busy")
    world.before_look = turn_starts
    ok, out = world.fleet()
    assert ok and world.respawned() == ["short1"] and "left main session 2: it works in a turn" in out
    assert world.left()["left"] == ["main session 2"]


def test_a_seat_gone_since_the_list_is_neither_restarted_nor_left(tmp_path):
    world = World(tmp_path, ONE, "main session 2")

    def retired(looks):
        if looks == 3:
            world.live = world.live[:1]
    world.before_look = retired
    ok, out = world.fleet()
    assert ok and world.respawned() == ["short1"] and world.left() == {}
    assert "main session 2: no longer a running seat on an older Claude Code" in out


def test_a_census_lost_in_the_pass_leaves_the_seat(tmp_path):
    world = World(tmp_path, ONE, "main session 2")

    def lost(looks):
        if looks == 2:
            raise CensusUnavailable("no answer")
    world.before_look = lost
    ok, out = world.fleet()
    assert ok and world.respawned() == ["short2"] and f"left {ONE}: the census could not be asked (no answer)" in out
    assert world.left()["left"] == [ONE]


@pytest.mark.parametrize("breaks, said", [
    (lambda w: w.comes_back.discard("short1"), "after 60 s the census shows no new process of it: it still lists the "
                                               "old process"),
    (lambda w: setattr(w, "code", 1), "`claude respawn short1` exited 1: no such job"),
], ids=["not back", "respawn failed"])
def test_a_seat_that_does_not_come_back_stops_the_pass_and_ends_the_yes(tmp_path, breaks, said):
    world = World(tmp_path, ONE, "main session 2", "main session 3")
    breaks(world)
    override.keep_restart(paths.state_dir(), "app", NEW, ["main session 3"])   # left by an earlier pass
    ok, out = world.fleet()
    assert not ok and world.respawned() == ["short1"]
    assert f"stopped at {ONE}: " in out and said in out
    assert "Not touched: main session 2, main session 3." in out and "ask again" in out
    assert world.left() == {}
    assert override.sessions(paths.state_dir())["sid-1"]["version"] == OLD


def test_a_session_listed_without_a_process_has_not_come_back(tmp_path):
    world = World(tmp_path, ONE)
    bare = world.run

    def run(cmd, **kwargs):
        done = bare(cmd, **kwargs)
        world.change("sid-1", pid=None)
        return done
    world.run = run
    ok, out = world.fleet()
    assert not ok and f"stopped at {ONE}" in out and "it lists that session without a process" in out


@pytest.mark.parametrize("fields", [{"short_id": "another"}, {"session_id": "sid-another"}],
                         ids=["by its session id", "by its short id"])
def test_the_new_process_is_found_by_either_id(tmp_path, fields):
    world = World(tmp_path, ONE)
    bare = world.run

    def run(cmd, **kwargs):
        done = bare(cmd, **kwargs)
        world.change("sid-1", **fields)
        return done
    world.run = run
    ok, out = world.fleet()
    assert ok and f"restarted {ONE}" in out


def test_another_sessions_process_is_not_the_seats(tmp_path):
    world = World(tmp_path, ONE)
    world.comes_back.clear()
    bare = world.run

    def run(cmd, **kwargs):
        world.live.append(dataclasses.replace(world.live[0], session_id="sid-9", short_id="short9", pid=9))
        return bare(cmd, **kwargs)
    world.run = run
    assert not world.fleet()[0]


@pytest.mark.parametrize("version, kept", [(NEW, [ONE, "main session 3"]), ("2.1.352", [ONE])],
                         ids=["a yes to this version", "a yes to another"])
def test_a_pass_cut_short_keeps_the_seats_it_found_busy(tmp_path, version, kept):
    """The command was killed on its way (a tool call's timeout)."""
    world = World(tmp_path, ONE, "main session 2", "main session 3")
    world.change("sid-1", status="busy")
    override.keep_restart(paths.state_dir(), "app", version, ["main session 3"])   # left by an earlier pass

    def killed(looks):
        if looks == 3:
            raise KeyboardInterrupt
    world.before_look = killed
    with pytest.raises(KeyboardInterrupt):
        world.fleet()
    assert world.left() == {"version": NEW, "left": kept}


def test_a_seat_the_pass_has_not_reached_is_not_named_as_left(tmp_path):
    """The orchestrator's `watch --wait` runs beside the pass: a free seat still to come must not wake it."""
    world, seen = World(tmp_path, ONE, "main session 2"), []
    world.before_look = lambda looks: seen.append(world.left())
    world.fleet()
    assert seen == [{}, {}, {}]


def test_a_no_is_shown_with_the_list_and_a_later_yes_replaces_it(tmp_path):
    world = World(tmp_path, ONE, "main session 2")
    world.change("sid-2", status="busy")
    said = restarting.declined(world.ledger, NEW, now=NOW)
    assert said == ("noted: the person does not want the fleet moved to Claude Code 2.1.354. `flotilla watch` says "
                    "nothing of it until another version is installed; `flotilla restart --fleet` still lists the "
                    "seats, and `--yes` replaces the no")
    word = override.update_word(paths.state_dir(), "app", NEW)
    lines = restarting.listing(world.look(), word)
    assert lines[1].startswith(f"  free  {ONE}")
    assert "the person said no to Claude Code 2.1.354 on 2026-12-22 12:00 UTC: do not ask again unless they raise it" \
        in lines
    assert override.update_word(paths.state_dir(), "app", "2.1.360") == {}
    ok, _ = world.fleet()
    assert ok and world.respawned() == ["short1"] and world.left()["left"] == ["main session 2"]
    assert "no" not in override.update_word(paths.state_dir(), "app", NEW)


def test_what_passed_about_an_update_is_kept_as_it_was_first_said(tmp_path, monkeypatch):
    later = NOW + dt.timedelta(hours=1)
    override.note_update(tmp_path, "app", NEW, "told", now=NOW)
    with monkeypatch.context() as patched:
        patched.setattr(override, "_edit", lambda state: pytest.fail("the lock was taken for a word already kept"))
        override.note_update(tmp_path, "app", NEW, "told", now=later)
    override.note_update(tmp_path, "app", NEW, "no", now=later)
    assert override.update_word(tmp_path, "app", NEW) == {"told": NOW.isoformat(timespec="seconds"),
                                                          "no": later.isoformat(timespec="seconds")}
    override.note_update(tmp_path, "app", "2.1.360", "told", now=later)
    assert override.update_word(tmp_path, "app", "2.1.360") == {"told": later.isoformat(timespec="seconds")}
    assert override.update_word(tmp_path, "app", NEW) == {}
    override.drop_update(tmp_path, "app", "told")
    assert override.update_word(tmp_path, "app", "2.1.360") == {}
    (tmp_path / override.FILE).write_text(json.dumps({"repos": {"app": {"update": {"version": NEW, "no": 5}}}}))
    assert override.update_word(tmp_path, "app", NEW) == {}


def test_a_yes_to_another_version_covers_nobody_here(tmp_path):
    world = World(tmp_path, ONE, "main session 2")
    override.keep_restart(paths.state_dir(), "app", "2.1.352", ["main session 2"])
    world.change("sid-1", status="busy")
    world.fleet()
    assert world.left() == {"version": NEW, "left": [ONE]}


def test_a_yes_to_another_version_is_not_spent_on_this_one(tmp_path):
    """The watch named the seat under the yes to 2.1.354, and 2.1.355 was installed before the command ran."""
    world = World(tmp_path, ONE, "main session 2")
    override.keep_restart(paths.state_dir(), "app", "2.1.352", [ONE, "main session 2"])
    for asked in (False, True):
        with pytest.raises(MoveRefused) as refused:
            world.one(ONE, asked=asked)
        assert str(refused.value) == (
            "the person's yes was to Claude Code 2.1.352, and 2.1.354 is installed now: nothing was restarted, and that "
            "yes is over. Tell them which version a restart gives, and ask again")
        assert world.respawned() == [] and world.left() == {}
        override.keep_restart(paths.state_dir(), "app", "2.1.352", ["main session 2"])   # named in the yes or not
    override.keep_restart(paths.state_dir(), "app", "", [])
    assert world.one(ONE)[0] and world.respawned() == ["short1"]


def test_the_session_that_runs_the_command_and_interactive_ones_are_never_restarted(tmp_path):
    world = World(tmp_path, "orchestrator 1", "main session 2")
    world.seat("main session 3", 3, kind="interactive")
    me = world.live[0]
    ok, out = world.fleet(me=me)
    assert ok and world.respawned() == ["short2"]
    assert "orchestrator 1 runs this command, so it is not restarted" in out
    assert "main session 3  Claude Code 2.1.353: an interactive session" in out
    assert world.left() == {}   # no later pass of its own could take it either
    with pytest.raises(MoveRefused, match="runs this command, so it is not restarted"):
        world.one("orchestrator 1", me=me)
    with pytest.raises(MoveRefused, match="an interactive session, never restarted"):
        world.one("main session 3", me=me)
    assert world.respawned() == ["short2"]


def test_an_interactive_session_in_a_seats_place_is_not_the_seat(tmp_path):
    world = World(tmp_path, ONE)
    world.change("sid-1", kind="interactive")
    assert world.look().older == [] and world.look().persons == [(ONE, OLD)]
    world.seat(ONE, 2)   # nor does the person's session of its name make a seat busy: a restart cuts nothing of it
    assert why(world) == ()


def test_nothing_older_says_so_and_ends_the_yes(tmp_path):
    world = World(tmp_path)
    world.seat(ONE, 1, on=NEW)
    override.keep_restart(paths.state_dir(), "app", NEW, [ONE])
    ok, out = world.fleet()
    assert ok and out.startswith("nothing to restart: no seat runs on a Claude Code older than the installed 2.1.354")
    assert "`claude update` is the person's to run" in out and world.left() == {} and world.respawned() == []
    assert restarting.listing(world.look())[0].startswith("nothing to restart")


def test_one_seat_is_restarted_under_the_same_check(tmp_path):
    world = World(tmp_path, ONE, "main session 2")
    override.keep_restart(paths.state_dir(), "app", NEW, [ONE, "main session 2"])
    world.change("sid-1", status="busy")
    with pytest.raises(MoveRefused, match="is busy: it works in a turn; nothing was changed"):
        world.one(ONE)
    assert world.respawned() == [] and world.left()["left"] == [ONE, "main session 2"]
    world.change("sid-1", status="idle")
    ok, out = world.one(ONE)
    assert ok and world.respawned() == ["short1"] and world.left()["left"] == ["main session 2"]
    ok, out = world.one(ONE)
    assert ok and world.respawned() == ["short1"] and out == f"nothing to restart: {ONE} runs on the installed " \
                                                             "Claude Code 2.1.354"


ASK = ("ask it by letter, once, whether anything of its still runs in the background; when it answers that nothing "
       "does, `flotilla restart \"main session 1\" --asked`")


@pytest.mark.parametrize("on", [OLD, ""], ids=["older by its process", "its version not known"])
def test_a_seat_that_was_asked_is_restarted_though_its_tasks_were_never_recorded(tmp_path, on):
    world = World(tmp_path, ONE)
    world.forget("sid-1", on=on)
    with pytest.raises(MoveRefused) as refused:
        world.one(ONE)
    assert "whether it runs background tasks was not recorded" in str(refused.value) and ASK in str(refused.value)
    assert world.respawned() == []
    ok, out = world.one(ONE, asked=True)
    assert ok and world.respawned() == ["short1"] and f"restarted {ONE}" in out
    assert world.look().current == [ONE]
    assert world.look(installed="2.1.355").seat(ONE).why == ()   # asked once: the next update needs no letter


@pytest.mark.parametrize("since, tasks", [("session-start", False), ("stop", True)],
                         ids=["its start hook ran", "a turn of its ended"])
def test_a_restarted_seat_is_recorded_as_running_nothing_unless_a_turn_since_said_otherwise(tmp_path, since, tasks):
    world = World(tmp_path, ONE)
    world.forget("sid-1", on=OLD)
    run, later = world.run, (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=5)).isoformat(timespec="seconds")

    def respawn(cmd, **kwargs):
        done = run(cmd, **kwargs)
        world.trace("sid-1", since, later)   # the start hook's is compared with the clock, a turn's with the last
        override.record_session(paths.state_dir(), "sid-1", by="start", now=NOW, version=NEW,
                                **({"tasks": True} if since == "stop" else {}))
        return done
    world.run = respawn
    assert world.one(ONE, asked=True)[0]
    assert override.sessions(paths.state_dir())["sid-1"]["tasks"] is tasks


def test_a_seat_claude_code_moved_over_by_itself_does_not_hide_the_others(tmp_path):
    """Its record still names the model of the process before, which says nothing of what the alias gives now."""
    world = World(tmp_path, ONE, "main session 2")
    world.forget("sid-1", on=OLD)
    world.forget("sid-2", on=NEW)
    world.change("sid-2", started_at_ms=int((NOW + dt.timedelta(hours=1)).timestamp() * 1000))
    override.record_session(paths.state_dir(), "sid-person", by="stop", now=NOW, model="claude-opus-5-6", version=NEW)
    assert world.look().seat(ONE).gives == "claude-opus-5-6"


def test_a_fleet_revived_since_its_models_were_told_is_still_behind(tmp_path):
    """A session started by `claude respawn` names no model, so the one told before is the last word on it."""
    world = World(tmp_path, ONE, "main session 2")
    for sid in ("sid-1", "sid-2"):
        world.forget(sid, on=OLD)
        world.change(sid, started_at_ms=int((NOW + dt.timedelta(hours=1)).timestamp() * 1000))
    override.record_session(paths.state_dir(), "sid-person", by="stop", now=NOW, model="claude-opus-5-6", version=NEW)
    override.note_installed(paths.state_dir(), NEW)
    _, behind, _ = restarting.watched(world.ledger, world.live, places=lambda: gone.Places(roots=(world.root,)))
    assert [(seat.name, seat.gives) for seat in behind] == [(ONE, "claude-opus-5-6"),
                                                            ("main session 2", "claude-opus-5-6")]
    assert "model opus (last known claude-opus-5-5), Claude Code 2.1.353" in "\n".join(
        restarting.listing(world.look()))


@pytest.mark.parametrize("recorded", [False, True], ids=["raised by an earlier release", "its hooks record"])
def test_a_start_hook_that_could_not_write_leaves_no_old_model_beside_the_new_version(tmp_path, recorded):
    world = World(tmp_path, ONE)
    if not recorded:
        world.forget("sid-1", on=OLD)
    world.process(1101, NEW)
    run, later = world.run, (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=5)).isoformat(timespec="seconds")

    def respawn(cmd, **kwargs):
        world.trace("sid-1", "session-start", later)   # it ran, and the record stayed locked
        return run(cmd, **kwargs)
    world.run = respawn
    assert world.one(ONE, asked=True)[0]
    found = override.sessions(paths.state_dir())["sid-1"]
    assert found["version"] == NEW and found["tasks"] is False and "model" not in found
    assert world.look().current == [ONE]   # not older, so not restarted again


def test_a_turn_between_the_look_and_the_restart_keeps_what_it_recorded(tmp_path):
    world = World(tmp_path, ONE)
    bare = world.look

    def look(*args, **kwargs):
        found = bare(*args, **kwargs)
        world.trace("sid-1", "stop", dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
        override.record_session(paths.state_dir(), "sid-1", by="stop", now=NOW, version=OLD, tasks=True)
        return found
    world.look = look
    assert world.one(ONE)[0]
    assert override.sessions(paths.state_dir())["sid-1"]["tasks"] is True


def test_a_turn_that_ends_while_the_restart_waits_for_the_record_is_not_overwritten(tmp_path, monkeypatch):
    import contextlib
    world, edits, bare = World(tmp_path, ONE), [], override._edit
    world.forget("sid-1", on=OLD)

    @contextlib.contextmanager
    def edit(state):
        with bare(state) as data:
            edits.append(1)
            if len(edits) == 2:   # the version is recorded; now the tasks are to be
                for event in ("stop", "stop-unrecorded"):
                    world.trace("sid-1", event, dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
            yield data
    monkeypatch.setattr(override, "_edit", edit)
    assert world.one(ONE, asked=True)[0] and len(edits) >= 2
    assert "tasks" not in override.sessions(paths.state_dir())["sid-1"]
    assert "stop-unrecorded" in fired.read(paths.state_dir(), "sid-1")   # that turn's, not the one asked about


def test_a_seat_asked_because_a_stop_was_not_recorded_is_asked_once(tmp_path):
    world = World(tmp_path, ONE)
    world.trace("sid-1", "stop-unrecorded", "2026-12-22T11:05:00+00:00")
    assert world.one(ONE, asked=True)[0]
    assert world.look(installed="2.1.355").seat(ONE).why == ()


def test_a_record_that_stays_locked_costs_the_restart_nothing(tmp_path, monkeypatch):
    world = World(tmp_path, ONE)
    world.trace("sid-1", "stop-unrecorded", "2026-12-22T11:05:00+00:00")

    def busy(*args, **kwargs):
        raise override.Busy("locked")
    monkeypatch.setattr(override, "record_session", busy)
    ok, out = world.one(ONE, asked=True)
    assert ok and f"restarted {ONE}" in out
    assert "stop-unrecorded" in fired.read(paths.state_dir(), "sid-1")   # nothing took its place


NOT_LIFTED = {name: found for name, found in BUSY.items() if found[1] != "whether it runs background tasks was not "
                                                                         "recorded"}


@pytest.mark.parametrize("make, said", NOT_LIFTED.values(), ids=NOT_LIFTED)
def test_asked_lifts_nothing_but_what_was_not_recorded(tmp_path, make, said):
    world = World(tmp_path, ONE)
    world.forget("sid-1")
    make(world)
    with pytest.raises(MoveRefused) as refused:
        world.one(ONE, asked=True)
    assert said in str(refused.value) and world.respawned() == []
    assert restarting.NO_TASKS not in str(refused.value) and restarting.NO_VERSION not in str(refused.value)


def test_asked_lifts_neither_a_namesake_nor_the_session_that_runs_the_command(tmp_path):
    world = World(tmp_path, ONE)
    world.forget("sid-1", on=OLD)
    with pytest.raises(MoveRefused, match="runs this command, so it is not restarted"):
        world.one(ONE, me=world.live[0], asked=True)
    world.live.append(dataclasses.replace(world.live[0], session_id="sid-9", short_id="short9", pid=9))
    with pytest.raises(MoveRefused, match="2 live sessions of this project carry its name"):
        world.one(ONE, asked=True)
    assert world.respawned() == []


def test_a_task_that_was_recorded_is_not_asked_away_by_a_later_stop_that_was_not(tmp_path):
    world = World(tmp_path, ONE)
    record(tasks=True)
    world.trace("sid-1", "stop-unrecorded", "2026-12-22T11:05:00+00:00")
    assert why(world) == ("it runs background tasks",)
    assert not any("--asked" in line for line in restarting.listing(world.look()))
    with pytest.raises(MoveRefused, match="it runs background tasks"):
        world.one(ONE, asked=True)


def test_the_list_names_the_seats_to_ask_and_no_other(tmp_path):
    world = World(tmp_path, ONE, "main session 2", "main session 3", "main session 4")
    world.forget("sid-1", on=OLD)
    world.forget("sid-2")
    world.change("sid-2", status="busy")   # its answer comes when its turn ends: it is asked too
    record("sid-3", tasks=True)
    [line] = [line for line in restarting.listing(world.look()) if "--asked" in line]
    assert line == (f"not recorded for {ONE}, main session 2: whether anything of theirs runs in the background. With "
                    "the person's yes, ask these seats, and no other, by letter, once each; for one that answers that "
                    "nothing does: `flotilla restart \"<name>\" --asked`")
    assert not any("--asked" in line for line in restarting.listing(World(tmp_path / "b", ONE).look()))


def test_a_pass_leaves_the_seats_nothing_was_recorded_of_and_says_how_to_go_on(tmp_path):
    world = World(tmp_path, ONE, "main session 2", "main session 3")
    world.forget("sid-1", on=OLD)
    world.forget("sid-2")
    ok, out = world.fleet()
    assert ok and world.respawned() == ["short3"]
    assert world.left() == {"version": NEW, "left": [ONE, "main session 2"]}   # the yes was for the fleet
    assert f"not recorded for {ONE}, main session 2: " in out and "ask these seats, and no other, by letter" in out
    world.one("main session 2", asked=True)
    assert world.left() == {"version": NEW, "left": [ONE]}


WAY_OUT = ("orchestrator 1 runs this command, so it is not restarted. To move it over: end its `flotilla watch` "
           "(TaskStop) - while that runs, the seat reads as busy with a background task - tell the person to run "
           "`flotilla restart \"orchestrator 1\"` from a terminal or, with `!` in front, in a Claude Code session of "
           "their own, and to send it a message after that, and end the turn")


def test_the_way_out_of_a_background_orchestrator_begins_with_its_own_watch(tmp_path):
    """Its watch is a background task, so what it told the person to run was always refused."""
    world = World(tmp_path, "orchestrator 1", "main session 2")
    me = world.live[0]
    assert WAY_OUT in restarting.listing(world.look(me=me))
    ok, out = world.fleet(me=me)
    assert ok and out.splitlines()[-1] == WAY_OUT
    with pytest.raises(MoveRefused) as refused:
        world.one("orchestrator 1", me=me)
    assert WAY_OUT in str(refused.value)
    world.forget("sid-1", on=OLD)   # raised before its hooks recorded anything: the person's line says it was asked
    assert any('`flotilla restart "orchestrator 1" --asked` from a terminal' in line
               for line in restarting.listing(world.look(me=me)))
    ok, _ = world.one("orchestrator 1", asked=True)
    assert ok and world.respawned() == ["short2", "short1"]


def test_flotillas_own_stop_hook_lets_the_orchestrator_end_its_turn_without_its_watch(tmp_path, monkeypatch):
    """The way out above needs a turn that ends with no watch running. The hook may ask for a keep-alive or name a
    move, once, and never asks for the watch back."""
    from flotilla import hooks
    from flotilla.watch.context import Context
    from watchkit import onboarded, row
    world = World(tmp_path, "orchestrator 1")
    onboarded(world.root)
    world.found["r9"] = row(id="r9", owner="main session 1", state="fixing")   # open work, and no move of its
    me = world.live[0]

    def stop(**payload):
        ctx = Context(root=world.root, session_id="sid-1", sessions=list(world.live), me=me, ledger=world.ledger,
                      rows=world.found)
        out = io.StringIO()
        data = {"cwd": str(world.root), "session_id": "sid-1", "background_tasks": [], "session_crons": [],
                "model": "claude-opus-5-5", **payload}
        monkeypatch.setenv("AI_AGENT", "claude-code_2-1-353_harness")
        hooks.run_hook("stop", io.StringIO(json.dumps(data)), out=out, now=NOW, gather=lambda root, sid: ctx)
        return out.getvalue()
    said = stop()
    assert "CronCreate(" in said and "flotilla keep-alive" in said
    assert "watch" not in said.replace("CronCreate", "") and "you hold" not in said
    assert stop(stop_hook_active=True) == ""
    assert stop(session_crons=[{"id": "c1", "prompt": "flotilla keep-alive: x"}]) == ""
    assert why(world, "orchestrator 1") == ()   # and the person's line then finds it free


def test_one_seat_that_does_not_come_back_ends_the_yes(tmp_path):
    world = World(tmp_path, ONE, "main session 2")
    override.keep_restart(paths.state_dir(), "app", NEW, [ONE, "main session 2"])
    world.comes_back.clear()
    ok, out = world.one(ONE)
    assert not ok and f"stopped at {ONE}" in out and world.left() == {}


def test_a_seat_nothing_is_recorded_of_or_not_running_is_refused_by_name(tmp_path):
    world = World(tmp_path, ONE)
    record(version="")
    with pytest.raises(MoveRefused, match="its Claude Code version is not known"):
        world.one(ONE)
    with pytest.raises(MoveRefused, match='`flotilla revive "<name>"` brings back one that is not running'):
        world.one("main session 7")
    assert world.respawned() == []


def test_a_yes_that_cannot_be_recorded_is_said_and_the_pass_goes_on(tmp_path, monkeypatch):
    world = World(tmp_path, ONE)
    world.change("sid-1", status="busy")

    def busy(*args, **kwargs):
        raise override.Busy("locked")
    monkeypatch.setattr(override, "keep_restart", busy)
    ok, out = world.fleet()
    assert ok and "which seats the yes still covers could not be recorded (locked)" in out


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """The command line over a real ledger with one older seat; `claude respawn` and the census are doubles."""
    from flotilla import cli
    from flotilla.fleet import commands, version
    from flotilla.fleet import revive as reviving
    from flotilla.ledger import core
    from flotilla.ledger.commands import open_ledger
    from ledgerkit import actor
    from test_fleet_cli import onboarded
    root = onboarded(tmp_path, monkeypatch)
    ledger = open_ledger(root)
    core.reserve(ledger, actor(ledger, ONE), "fleet/main-1", tree=str(root))
    world = World(tmp_path, ONE)
    world.me = None
    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.setattr(commands, "census", world.census)
    monkeypatch.setattr(commands, "calling_session", lambda sessions: world.me)
    monkeypatch.setattr(version, "RUN", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "2.1.354 (Claude Code)",
                                                                                      ""))
    monkeypatch.setattr(reviving, "RESPAWN", lambda cmd, **kw: world.run(cmd, **kw))
    monkeypatch.setattr(reviving, "SLEEP", lambda seconds: None)

    def call(*args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["restart", *args, "--root", str(root)])
        return code, out.getvalue()
    return world, call


def caller(name, kind="background"):
    return Session(name=name, session_id="sid-caller", kind=kind, pid=1, short_id="caller", status="busy", state=None,
                   cwd="", started_at_ms=1)


def test_the_cli_lists_and_with_yes_restarts(machine):
    world, call = machine
    code, out = call("--fleet")
    assert code == 0 and f"free  {ONE}" in out and world.respawned() == []
    code, out = call("--fleet", "--yes")
    assert code == 0 and f"restarted {ONE} (short1)" in out and world.respawned() == ["short1"]
    code, out = call("--fleet", "--yes")
    assert code == 0 and "nothing to restart" in out and world.respawned() == ["short1"]


def test_the_cli_notes_the_installed_version_so_the_yes_it_records_stands(machine):
    """The watch compares the yes with the version last noted: one noted before the update would end it at once."""
    world, call = machine
    override.note_installed(paths.state_dir(), OLD)
    assert call("--fleet")[0] == 0
    assert override.installed(paths.state_dir()) == NEW


def test_the_cli_lists_a_seat_claude_code_holds_at_start(machine, monkeypatch):
    """The plain census misses it: it would be neither older nor busy, and the yes would not cover it."""
    world, call = machine
    [held] = world.live
    world.live = []
    monkeypatch.setattr("flotilla.core.census.held_at_start", lambda names, **kw: [
        dataclasses.replace(held, pid=None, status=None, held_on="Trust this folder?")])
    code, out = call("--fleet", "--yes")
    assert code == 0 and f"left {ONE}: Claude Code holds it at start on a question" in out
    assert world.respawned() == []


def test_the_cli_restarts_one_seat_and_says_by_its_exit_code_whether_it_came_back(machine):
    world, call = machine
    world.code = 1
    assert call(ONE)[0] == 1
    world.code = 0
    code, out = call(ONE)
    assert code == 0 and f"restarted {ONE}" in out


def test_the_cli_takes_asked_with_one_name_alone(machine):
    """It is one seat's answer to one letter: there is none for a fleet."""
    world, call = machine
    world.forget("sid-1", on=OLD)
    for args in (("--fleet", "--asked"), ("--fleet", "--yes", "--asked")):
        code, out = call(*args)
        assert code == 2 and "--asked goes with one seat's name" in out and world.done == []
    assert call(ONE)[0] == 2 and world.respawned() == []
    assert call(ONE, "--asked")[0] == 0 and world.respawned() == ["short1"]


def test_the_cli_records_a_no_for_the_fleet_alone(machine):
    world, call = machine
    for args in ((ONE, "--no"), ("--fleet", "--yes", "--no")):
        code, out = call(*args)
        assert code == 2 and "--no goes with --fleet, without --yes" in out and world.done == []
    code, out = call("--fleet", "--no")
    assert code == 0 and out.startswith("noted: the person does not want the fleet moved") and world.respawned() == []
    code, out = call("--fleet")
    assert code == 0 and "the person said no to Claude Code 2.1.354 on " in out and f"free  {ONE}" in out


@pytest.mark.parametrize("args", [(), ("--yes",), (ONE, "--fleet")])
def test_the_cli_takes_a_name_or_the_fleet(machine, args):
    world, call = machine
    code, out = call(*args)
    assert code == 2 and "takes a seat's name, or --fleet" in out and world.done == []


@pytest.mark.parametrize("args", [("--fleet",), ("--fleet", "--yes"), ("--fleet", "--no"), (ONE,)])
def test_another_seat_may_not_restart_or_ask(machine, args):
    world, call = machine
    world.me = caller("main session 2")
    code, out = call(*args)
    assert code == 2 and "a main seat asks the orchestrator" in out and world.respawned() == []


@pytest.mark.parametrize("me", [caller("orchestrator 1"), caller("", kind="interactive"), None])
def test_the_orchestrator_and_the_person_may(machine, me):
    world, call = machine
    world.me = me
    assert call("--fleet", "--yes")[0] == 0 and world.respawned() == ["short1"]


@pytest.mark.parametrize("args", [("--fleet", "--yes"), (ONE,)])
def test_a_claude_session_the_census_does_not_place_restarts_nothing(machine, monkeypatch, args):
    """It might be the seat itself: restarting it would cut this command."""
    world, call = machine
    monkeypatch.setenv("CLAUDECODE", "1")
    code, out = call(*args)
    assert code == 2 and "cannot tell which session runs this" in out and world.respawned() == []
    assert call("--fleet")[0] == 0   # the list changes nothing


def test_without_the_census_or_the_installed_version_nothing_is_restarted(machine, monkeypatch):
    from flotilla.fleet import commands, version
    world, call = machine
    with monkeypatch.context() as patched:
        patched.setattr(version, "RUN", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "broken"))
        code, out = call("--fleet", "--yes")
        assert code == 2 and "`claude --version` did not say which version is installed" in out

    def lost():
        raise CensusUnavailable("no answer")
    monkeypatch.setattr(commands, "census", lost)
    code, out = call("--fleet", "--yes")
    assert code == 2 and "the census could not be asked (no answer)" in out and world.respawned() == []


@pytest.mark.parametrize("line", ["{cli} restart --fleet", "{cli} restart --fleet --yes",
                                  "{cli} restart \"app-main session 57\"", "{cli} restart --fleet --yes --root .",
                                  "{cli} restart \"app-main session 57\" --asked", "{cli} restart --fleet --no"])
def test_the_guards_let_the_orchestrator_run_it(tmp_path, monkeypatch, line):
    """The person's yes is the orchestrator's to ask for, by its post: no guard stands in the way (design, builder's
    calls) - and `--fleet` is not read as the move that names the fleet's model."""
    from test_fleet_model_cmd import CLI, ask, project
    root = project(tmp_path, monkeypatch)
    assert not ask(root, line.format(cli=CLI), monkeypatch, tmp_path)


def test_the_pass_waits_for_a_new_process_before_the_next_seat(tmp_path):
    world = World(tmp_path, ONE, "main session 2")
    world.comes_back.discard("short1")

    def census():
        world.done.append("census")
        if world.done.count("census") == 3:
            world.change("sid-1", pid=555)
        return list(world.live)
    world.census = census
    ok, _ = world.fleet()
    assert ok and world.done == ["look", "look", "respawn short1", "census", "sleep", "census", "sleep", "census",
                                 "look", "respawn short2", "census"]
