"""The orchestrator is told of an update once, and of each seat a yes covers when it is free (model version design,
part 4)."""

import argparse
import dataclasses
import datetime as dt
import io
import json
import subprocess

import pytest

from flotilla import hooks
from flotilla.core import paths
from flotilla.core.census import Session
from flotilla.fleet import gone, override, version
from flotilla.fleet import restart as restarting
from flotilla.watch import render
from flotilla.watch.commands import run_watch_command
from flotilla.watch.context import Context
from test_restart import NEW, NOW, OLD, ONE, World
from watchkit import onboarded, roomy

TWO = "main session 2"


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Two seats left on the old Claude Code, a session that answered on the installed one, and an orchestrator."""
    world = World(tmp_path, ONE, TWO)
    onboarded(world.root)
    monkeypatch.setattr(gone, "places_of", lambda ledger: gone.Places(roots=(world.root,)))
    override.record_session(paths.state_dir(), "sid-new", by="stop", now=NOW, model="claude-opus-5-6", version=NEW)
    override.note_installed(paths.state_dir(), NEW)
    world.orchestrator = Session(name="orchestrator 1", session_id="sid-lead", kind="interactive", pid=1,
                                 short_id="lead", status="busy", state=None, cwd=str(world.root), started_at_ms=1)
    return world


def context(world):
    from flotilla.gc import due
    due.passed(world.ledger.state_dir, "app", now=10 ** 12)   # the collector's own item is not this test's
    world.ledger.events, world.ledger.run = {}, subprocess.run
    return Context(root=world.root, session_id="sid-lead", sessions=[world.orchestrator, *world.live],
                   me=world.orchestrator, ledger=world.ledger, rows=world.found, disk_usage=roomy)


def items(world):
    return [item for item in context(world).fleet() if item.kind in ("behind", "free")]


def keys(world):
    return [(item.kind, item.who) for item in items(world)]


def test_seats_behind_are_one_item_per_installed_version(world):
    [item] = items(world)
    assert (item.kind, item.branch, item.who, item.since) == ("behind", "", NEW, "")
    assert item.text == ("run `flotilla restart --fleet`, then ask the person once: 2 seat(s) run on "
                         "claude-opus-5-5, and Claude Code 2.1.354 is expected to give claude-opus-5-6: "
                         f"{ONE}, {TWO}")
    world.seat("main session 3", 3, on="2.1.352")
    assert keys(world) == [("behind", NEW)]   # another seat is no other item
    override.record_session(paths.state_dir(), "sid-new", by="stop", now=NOW, model="claude-opus-5-7",
                            version="2.1.360")
    override.note_installed(paths.state_dir(), "2.1.360")
    assert keys(world) == [("behind", "2.1.360")]


def test_a_model_told_under_an_earlier_process_is_said_to_be_the_last_known(world):
    from types import SimpleNamespace
    from flotilla.watch.fleet import behind_items
    seats = [SimpleNamespace(name=name, gives="claude-opus-5-6", record={"model": "claude-opus-5-5", **more})
             for name, more in (("main session 1", {}), ("main session 2", {"earlier": True}))]
    assert "1 seat(s) run on claude-opus-5-5, and" in behind_items("2.1.354", seats[:1], [])[0].text
    assert "2 seat(s) were last known on claude-opus-5-5, and" in behind_items("2.1.354", seats, [])[0].text


def test_the_command_to_run_is_seen_however_many_seats_there_are(world):
    for number in range(3, 20):
        world.seat(f"main session {number}", number, model=f"claude-opus-4-{number}[1m]")
    [line] = render.lines(items(world), NOW)
    assert len(line) <= render.LINE_CHARS and "`flotilla restart --fleet`" in line and "ask the person once" in line


@pytest.mark.parametrize("make", [
    lambda: override.record_session(paths.state_dir(), "sid-new", by="stop", now=NOW, model="claude-opus-5-5"),
    lambda: override.note_installed(paths.state_dir(), OLD),
    lambda: (paths.state_dir() / override.FILE).unlink(),
], ids=["older, with nobody's answer on the new version yet", "the seats run on the installed version", "no record"])
def test_no_seat_behind_is_no_item(world, make):
    make()
    assert items(world) == []


def test_a_seat_the_yes_covers_is_named_once_it_is_free(world):
    override.keep_restart(paths.state_dir(), "app", NEW, [ONE, TWO])
    world.change("sid-1", status="busy")
    world.change("sid-2", status="busy")
    assert items(world) == []   # the person was asked: nothing to do until one is free
    world.change("sid-2", status="idle")
    [item] = items(world)
    assert (item.kind, item.who) == ("free", f"{NEW} {TWO}")
    assert item.text == (f"{TWO} is free now, and the person's yes to Claude Code 2.1.354 covers it: run `flotilla "
                         f"restart \"{TWO}\"`, no need to ask again")
    assert world.one(TWO)[0]
    assert items(world) == [] and world.left()["left"] == [ONE]


def test_a_covered_seat_nothing_was_recorded_of_is_named_with_the_way_to_ask_it(world):
    """Its tasks stay unrecorded for as long as it runs its old hooks: it would never read as free."""
    override.keep_restart(paths.state_dir(), "app", NEW, [ONE, TWO])
    world.forget("sid-1", on=OLD)
    world.forget("sid-2")
    world.change("sid-2", status="busy")
    [item] = items(world)
    assert (item.kind, item.who) == ("free", f"{NEW} {ONE}")
    assert item.text == (f"run `flotilla restart \"{ONE}\" --asked` once {ONE} has answered by letter that nothing of "
                         "its runs in the background (ask it once: that was not recorded); the person's yes to Claude "
                         "Code 2.1.354 covers it")
    assert world.left()["left"] == [ONE, TWO]   # one whose version is not known is not known to be done


def test_a_yes_that_covers_only_a_seat_whose_version_is_not_known_stands(world):
    override.keep_restart(paths.state_dir(), "app", NEW, [TWO])
    world.forget("sid-2")
    assert keys(world) == [("behind", NEW), ("free", f"{NEW} {TWO}")] and world.left()["left"] == [TWO]


def test_a_seat_the_yes_does_not_cover_is_still_behind(world):
    override.keep_restart(paths.state_dir(), "app", NEW, [ONE])
    world.change("sid-1", status="busy")
    [item] = items(world)
    assert item.kind == "behind" and "1 seat(s)" in item.text and item.text.endswith(f": {TWO}")


def test_the_yes_covers_nobody_under_another_version_and_goes_with_the_last_older_seat(world):
    override.keep_restart(paths.state_dir(), "app", NEW, [ONE, TWO])
    override.note_installed(paths.state_dir(), "2.1.360")
    assert items(world) == []   # nobody has answered on 2.1.360, and the yes was to 2.1.354
    # kept, though it covers nobody: a seat the watch named under it a moment ago is refused with the reason
    assert world.left() == {"version": NEW, "left": [ONE, TWO]}
    override.keep_restart(paths.state_dir(), "app", NEW, [ONE])
    override.note_installed(paths.state_dir(), NEW)
    world.live = []   # retired: a revived seat runs on the installed version anyway
    assert items(world) == [] and world.left() == {}


def test_a_yes_recorded_while_the_watch_looked_is_not_dropped(world, monkeypatch):
    """A pass that began between the watch's reading of the old yes and its dropping it."""
    override.keep_restart(paths.state_dir(), "app", "2.1.352", ["main session 9"])
    real = restarting.look

    def look(*args, **kwargs):
        override.keep_restart(paths.state_dir(), "app", NEW, [ONE])
        return real(*args, **kwargs)
    monkeypatch.setattr(restarting, "look", look)
    restarting.watched(world.ledger, world.live, places=lambda: gone.places_of(None))
    assert world.left() == {"version": NEW, "left": [ONE]}


def test_a_seat_older_by_its_process_alone_is_seen(world):
    """What it answered on was recorded at its start by an earlier release, which kept no version."""
    world.forget("sid-1", on=OLD)
    record_model = override.sessions(paths.state_dir())["sid-1"]
    assert record_model["model"] == "claude-opus-5-5" and "version" not in record_model
    world.live = world.live[:1]
    [item] = items(world)
    assert item.kind == "behind" and item.text.endswith(f": {ONE}")


def test_while_nobody_is_older_git_is_not_asked(world, monkeypatch):
    """The prompt hook passes here at every prompt of the orchestrator."""
    override.note_installed(paths.state_dir(), OLD)

    def asked(ledger):
        raise AssertionError("git was asked where the project works")
    monkeypatch.setattr(gone, "places_of", asked)
    assert restarting.watched(world.ledger, world.live, places=lambda: asked(None)) == (OLD, [], [])


def test_what_cannot_be_worked_out_costs_the_view_nothing(world, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("no")
    monkeypatch.setattr(restarting, "watched", broken)
    world.change("sid-1", status="waiting", state="blocked")
    found = context(world).fleet()
    assert found and not [item for item in found if item.kind in ("behind", "free")]


def test_the_prompt_hook_tells_the_orchestrator_once_and_never_asks_claude(world, monkeypatch):
    def asked(*args, **kwargs):
        raise AssertionError("a hook asked `claude --version`")
    monkeypatch.setattr(version, "RUN", asked)

    def prompt():
        out = io.StringIO()
        payload = {"cwd": str(world.root), "session_id": "sid-lead", "prompt": "go on"}
        hooks.run_hook("prompt", io.StringIO(json.dumps(payload)), out=out, now=NOW,
                       gather=lambda root, sid: context(world))
        return out.getvalue()
    assert "2 seat(s) run on claude-opus-5-5" in prompt()
    world.seat("main session 3", 3)
    assert "claude-opus-5-6" not in prompt()   # the same update: said before


def hook(world, event, sid="sid-lead", now=NOW, **payload):
    out = io.StringIO()
    data = {"cwd": str(world.root), "session_id": sid, **payload}
    hooks.run_hook(event, io.StringIO(json.dumps(data)), out=out, now=now,
                   gather=lambda root, sid: dataclasses.replace(context(world), session_id=sid))
    return out.getvalue()


ASKS = "then ask the person once"
SAID = "said on 2026-12-22 12:00 UTC; if the person has answered, do not ask again. If not, run `flotilla restart --fleet`"


@pytest.fixture
def no_checks(monkeypatch):
    from flotilla import doctor
    monkeypatch.setattr(doctor, "collect", lambda **kw: [])


def test_a_later_full_list_says_the_person_may_have_answered(world, no_checks):
    """After a compaction, or in a new orchestrator, the item is printed again: the question is not to be."""
    later = NOW + dt.timedelta(hours=3)
    assert ASKS in hook(world, "prompt", prompt="go on")
    compacted = hook(world, "session-start", source="compact", now=later)
    assert SAID in compacted and ASKS not in compacted
    assert SAID in hook(world, "prompt", sid="sid-another-lead", prompt="hello", now=later)
    [item] = items(world)
    assert item.who == NEW and len(render.lines([item], NOW)[0]) <= render.LINE_CHARS
    override.record_session(paths.state_dir(), "sid-new", by="stop", now=NOW, model="claude-opus-5-7",
                            version="2.1.360")
    override.note_installed(paths.state_dir(), "2.1.360")
    assert ASKS in items(world)[0].text   # another update is another question


@pytest.mark.parametrize("tell", ["start", "renamed", "wait", "once"])
def test_every_way_the_orchestrator_is_told_counts(world, no_checks, capsys, monkeypatch, tell):
    if tell == "start":
        assert ASKS in hook(world, "session-start", source="startup")
    elif tell == "renamed":   # the prompt that also gives the session its name prints the list its own way
        monkeypatch.setattr("flotilla.fleet.lead.due", lambda *args, **kwargs: "orchestrator 2")
        shown = json.loads(hook(world, "prompt", prompt="go on"))["hookSpecificOutput"]
        assert shown["sessionTitle"] == "orchestrator 2" and ASKS in shown["additionalContext"]
    elif tell == "once":
        run_watch_command(argparse.Namespace(once=True, wait=0.0, interval=20.0, confirm=5.0, root=str(world.root)),
                          gather=lambda root, sid: context(world), now=NOW, sleep=lambda s: None)
        assert ASKS in capsys.readouterr().out
    else:
        looks, clock = [], iter(range(0, 10_000, 20))
        seats, world.live = world.live, []

        def gather(root, sid):
            looks.append(sid)
            if len(looks) == 3:
                world.live = seats
            return context(world)
        run_watch_command(wait_args(world, 200.0), gather=gather, now=NOW, sleep=lambda s: None,
                          clock=lambda: next(clock))
        assert ASKS in capsys.readouterr().out
    assert items(world)[0].text.startswith(SAID)


def test_what_nobody_was_told_is_not_said_to_have_been(world, no_checks, capsys):
    run_watch_command(wait_args(world, 40.0), gather=lambda root, sid: context(world), now=NOW, sleep=lambda s: None,
                      clock=iter(range(0, 10_000, 20)).__next__)
    assert "nothing new" in capsys.readouterr().out   # a wait says nothing of what stood when it began
    world.orchestrator = dataclasses.replace(world.orchestrator, name="main session 9")   # a seat's own look
    run_watch_command(argparse.Namespace(once=True, wait=0.0, interval=20.0, confirm=5.0, root=str(world.root)),
                      gather=lambda root, sid: context(world), now=NOW, sleep=lambda s: None)
    assert ASKS in items(world)[0].text


def test_a_telling_that_cannot_be_recorded_costs_nothing(world, monkeypatch):
    def busy(*args, **kwargs):
        raise override.Busy("locked")
    monkeypatch.setattr(override, "note_update", busy)
    assert ASKS in hook(world, "prompt", prompt="go on")


def test_a_no_keeps_the_item_quiet_until_another_version(world):
    override.keep_restart(paths.state_dir(), "app", NEW, [ONE])
    restarting.declined(world.ledger, NEW, now=NOW)
    assert items(world) == [] and world.left() == {}   # it ends an earlier yes
    override.record_session(paths.state_dir(), "sid-new", by="stop", now=NOW, model="claude-opus-5-7",
                            version="2.1.360")
    override.note_installed(paths.state_dir(), "2.1.360")
    assert keys(world) == [("behind", "2.1.360")]


def test_a_failed_pass_has_the_person_asked_again(world):
    override.note_update(paths.state_dir(), "app", NEW, "told", now=NOW)
    world.comes_back.clear()
    assert not world.fleet()[0]
    assert ASKS in items(world)[0].text
    override.note_update(paths.state_dir(), "app", NEW, "told", now=NOW)
    assert not world.one(ONE)[0]
    assert ASKS in items(world)[0].text


def wait_args(world, seconds):
    return argparse.Namespace(once=False, wait=seconds, interval=20.0, confirm=5.0, root=str(world.root))


def test_the_wait_wakes_when_a_covered_seat_is_free(world, capsys):
    override.keep_restart(paths.state_dir(), "app", NEW, [ONE, TWO])
    world.change("sid-1", status="busy")
    world.change("sid-2", status="busy")
    looks, clock = [], iter(range(0, 10_000, 20))

    def gather(root, sid):
        looks.append(sid)
        if len(looks) == 3:
            world.change("sid-1", status="idle")
        return context(world)
    code = run_watch_command(wait_args(world, 200.0), gather=gather, now=NOW, sleep=lambda s: None,
                             clock=lambda: next(clock))
    assert code == 0 and f"{ONE} is free now" in capsys.readouterr().out and len(looks) == 3


def test_the_watch_asks_the_installed_version_now_and_then(world, monkeypatch, capsys):
    """An update installed while the orchestrator waits is seen, without a process at every look."""
    asked, clock = [], iter(range(0, 100_000, 20))

    def run(cmd, **kwargs):
        asked.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "2.1.360 (Claude Code)", "")
    monkeypatch.setattr(version, "RUN", run)
    world.live = []
    run_watch_command(wait_args(world, 600.0), gather=lambda root, sid: context(world), now=NOW,
                      sleep=lambda s: None, clock=lambda: next(clock))
    assert override.installed(paths.state_dir()) == "2.1.360" and len(asked) == 2   # 30 looks, 15 to five minutes


def test_a_watch_without_an_answer_keeps_the_version_known(world, monkeypatch, capsys):
    code = run_watch_command(argparse.Namespace(once=True, wait=0.0, interval=20.0, confirm=5.0, root=str(world.root)),
                             gather=lambda root, sid: context(world), now=NOW, sleep=lambda s: None)
    assert code == 1 and "2 seat(s) run on claude-opus-5-5" in capsys.readouterr().out   # conftest: no `claude`
    assert override.installed(paths.state_dir()) == NEW


def test_a_session_start_keeps_the_version_its_check_asked_for(world, monkeypatch):
    from flotilla import doctor
    for status, text, kept in (("ok", "2.1.361", "2.1.361"), ("warn", "version unknown: 'x'", "2.1.361")):
        monkeypatch.setattr(doctor, "collect", lambda **kw: [doctor.Finding(status, "claude", text)])
        payload = {"cwd": str(world.root), "session_id": "sid-lead", "source": "startup"}
        hooks.run_hook("session-start", io.StringIO(json.dumps(payload)), out=io.StringIO(), now=NOW,
                       gather=lambda root, sid: context(world))
        assert override.installed(paths.state_dir()) == kept


def test_the_installed_version_is_written_only_when_it_changed(tmp_path, monkeypatch):
    override.note_installed(tmp_path, NEW)

    def locked(state):
        raise AssertionError("the lock was taken for a version that did not change")
    monkeypatch.setattr(override, "_edit", locked)
    override.note_installed(tmp_path, NEW)
    override.note_installed(tmp_path, "")   # no answer is no news
    assert override.installed(tmp_path) == NEW


def test_a_stranger_named_like_a_seat_is_not_counted(world):
    world.live.append(dataclasses.replace(world.live[0], session_id="sid-7", short_id="short7", cwd="/elsewhere"))
    override.record_session(paths.state_dir(), "sid-7", by="stop", now=NOW, model="claude-opus-5-5", version=OLD)
    assert "2 seat(s)" in items(world)[0].text
