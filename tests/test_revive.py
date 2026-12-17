"""`flotilla revive <seat>` (seat keep-alive design, part 3): refusals, `claude respawn <short id>`, the bounded wait
for the census, and where the orchestrator is told of it."""

import io
import subprocess
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

import pytest

from flotilla.core.census import CensusUnavailable, Session
from flotilla.fleet import revive as reviving
from flotilla.ledger.errors import MoveRefused

ROOT = Path(__file__).resolve().parent.parent


def stopped(name, short_id, cwd, started=1):
    return Session(name=name, session_id=f"sid-{short_id}", kind="background", pid=None, short_id=short_id,
                   status=None, state=None, cwd=str(cwd), started_at_ms=started)


def alive(name, short_id):
    return Session(name=name, session_id=f"sid-{short_id}", kind="background", pid=4242, short_id=short_id,
                   status=None, state="blocked", cwd="/", started_at_ms=1)


class World:
    """A fake Claude Code: a census, the stopped sessions `--all` lists, and `claude respawn` that brings one back."""

    def __init__(self, tmp_path, *, live=(), every=None, comes_back=True, respawn_code=0, respawn_raises=None):
        self.root = tmp_path / "app"
        self.live = list(live)
        self.every = every if every is not None else [stopped("main session 1", "f0654558", self.root)]
        self.comes_back = comes_back
        self.respawn_code = respawn_code
        self.respawn_raises = respawn_raises
        self.ran = []
        self.slept = []

    def census(self):
        return list(self.live)

    def stopped(self):
        return list(self.every)

    def run(self, cmd, **kwargs):
        self.ran.append(cmd)
        assert cmd[:2] == ["claude", "respawn"], cmd
        if self.respawn_raises is not None:
            raise self.respawn_raises
        if self.respawn_code:
            return subprocess.CompletedProcess(cmd, self.respawn_code, "", "no such job")
        if self.comes_back:
            found = next(item for item in self.every if item.short_id == cmd[2])
            self.live.append(alive(found.name, found.short_id))
        return subprocess.CompletedProcess(cmd, 0, "respawned", "")


def ledger_of(tmp_path):
    from watchkit import posts
    return SimpleNamespace(posts=posts(tmp_path), root=tmp_path / "app")


def call(tmp_path, world, name="main session 1", **kw):
    clock = iter(range(0, 10_000, 2))
    return reviving.revive(ledger_of(tmp_path), name, census=world.census, stopped=world.stopped,
                           roots=[world.root], run=world.run, sleep=world.slept.append,
                           clock=lambda: next(clock), **kw)


def test_a_retired_seat_is_respawned_and_seen_alive_again(tmp_path):
    world = World(tmp_path)
    ok, lines = call(tmp_path, world)
    assert ok and world.ran == [["claude", "respawn", "f0654558"]]
    assert lines == ["revived main session 1 (f0654558) with its context: `claude respawn f0654558`; its first stop "
                     "asks for the keep-alive again"]


def test_the_seats_latest_session_in_this_project_is_the_one_respawned(tmp_path):
    root = tmp_path / "app"
    world = World(tmp_path, every=[stopped("main session 1", "aaaa0001", root, started=1),
                                   stopped("main session 1", "aaaa0002", root.parent / "app-main-1", started=5),
                                   stopped("main session 1", "aaaa0003", tmp_path / "other", started=9)])
    ok, _ = reviving.revive(ledger_of(tmp_path), "main session 1", census=world.census, stopped=world.stopped,
                            roots=[root, root.parent / "app-main-1"], run=world.run, sleep=lambda seconds: None)
    assert ok and world.ran == [["claude", "respawn", "aaaa0002"]]


def test_a_seat_that_does_not_come_back_is_said_with_what_the_census_saw(tmp_path):
    world = World(tmp_path, comes_back=False)
    ok, lines = call(tmp_path, world, wait=10, poll=2)
    assert not ok and world.ran == [["claude", "respawn", "f0654558"]]
    assert lines[0].startswith("ran `claude respawn f0654558` for main session 1, but after 10 s the census does not "
                               "show it alive: it lists no session named `main session 1`")
    assert world.slept and all(seconds == 2 for seconds in world.slept)


@pytest.mark.parametrize("make, why", [
    (lambda tmp_path: World(tmp_path, live=[alive("main session 1", "f0654558")]), "is running (f0654558)"),
    (lambda tmp_path: World(tmp_path, every=[]), "no stopped session named `main session 1` belongs to this project"),
    (lambda tmp_path: World(tmp_path, every=[stopped("main session 1", "f0654558", tmp_path / "other")]),
     "no stopped session named `main session 1` belongs to this project"),
    (lambda tmp_path: World(tmp_path, respawn_code=1), "`claude respawn f0654558` exited 1: no such job"),
    (lambda tmp_path: World(tmp_path, respawn_raises=FileNotFoundError()), "`claude` is not on PATH"),
    (lambda tmp_path: World(tmp_path, respawn_raises=subprocess.TimeoutExpired("claude", 60)), "did not answer"),
], ids=["running", "no stopped session", "another project's", "respawn fails", "no claude", "respawn hangs"])
def test_a_revive_that_cannot_be_made_is_refused_with_why(tmp_path, make, why):
    world = make(tmp_path)
    with pytest.raises(MoveRefused, match=None) as refused:
        call(tmp_path, world)
    assert why in str(refused.value)


def test_a_name_that_belongs_to_no_post_is_refused_before_anything_is_asked(tmp_path):
    world = World(tmp_path)
    with pytest.raises(reviving.ReviveRefused, match="names no post in this fleet"):
        call(tmp_path, world, name="scribe 1")
    assert world.ran == []


def test_a_seat_held_at_start_is_not_respawned(tmp_path):
    import dataclasses
    world = World(tmp_path, live=[dataclasses.replace(stopped("main session 1", "f0654558", tmp_path / "app"),
                                                      held_on="Trust this folder?")])
    with pytest.raises(reviving.ReviveRefused, match="holds it at start on a question"):
        call(tmp_path, world)
    assert world.ran == []


def test_a_census_that_cannot_be_asked_refuses(tmp_path):
    world = World(tmp_path)

    def down():
        raise CensusUnavailable("down")
    with pytest.raises(reviving.ReviveRefused, match="cannot tell whether `main session 1` runs"):
        reviving.revive(ledger_of(tmp_path), "main session 1", census=down, stopped=world.stopped,
                        roots=[world.root], run=world.run)
    assert world.ran == []


def test_a_working_seat_may_not_revive_another(tmp_path):
    world = World(tmp_path)
    with pytest.raises(reviving.ReviveRefused, match="the orchestrator's move, or the person's"):
        call(tmp_path, world, caller_post="main")
    assert world.ran == []
    assert call(tmp_path, World(tmp_path), caller_post="orchestrator")[0]


def test_the_cli_runs_it(tmp_path, monkeypatch):
    """The command line: `flotilla revive <seat>` reaches the move, and its exit code says whether the seat came
    back."""
    from flotilla import cli
    from flotilla.fleet import commands, gone
    from flotilla.ledger import project
    from test_fleet_cli import onboarded
    root = onboarded(tmp_path, monkeypatch)
    monkeypatch.delenv("FLOTILLA_NO_CENSUS")
    world = World(tmp_path)
    world.root = root
    world.every = [stopped("main session 1", "f0654558", root)]
    monkeypatch.setattr(commands, "census", world.census)
    monkeypatch.setattr(gone, "stopped_sessions", world.stopped)
    monkeypatch.setattr(project, "roots", lambda root, run=None: [Path(root).resolve()])
    monkeypatch.setattr(reviving, "RESPAWN", world.run)
    monkeypatch.setattr(reviving, "SLEEP", lambda seconds: None)
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(["revive", "main session 1", "--root", str(root)])
    assert code == 0 and out.getvalue().startswith("revived main session 1 (f0654558)")
    with redirect_stdout(io.StringIO()) as again:
        assert cli.main(["revive", "main session 1", "--root", str(root)]) == 2
    assert "is running" in again.getvalue()


def test_the_orchestrator_and_the_arrangement_name_revive_before_adopt():
    from flotilla.posts import load_post
    from flotilla.watch import fleet
    orchestrator = load_post(ROOT / "templates" / "posts" / "orchestrator.md")
    assert orchestrator.template_version >= 35
    body = orchestrator.body
    assert body.index('flotilla revive "<name>"') < body.index("the adopt move hands it")
    skill = (ROOT / "skills" / "flotilla" / "SKILL.md").read_text(encoding="utf-8")
    assert skill.index('flotilla revive "<name>"') < skill.index("flotilla work adopt`.")
    assert fleet.SEATS_HINT.index("flotilla revive") < fleet.SEATS_HINT.index("flotilla spawn --fill")
