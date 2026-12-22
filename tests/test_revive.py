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


def alive(name, short_id, cwd="/"):
    return Session(name=name, session_id=f"sid-{short_id}", kind="background", pid=4242, short_id=short_id,
                   status=None, state="blocked", cwd=str(cwd), started_at_ms=1)


class World:
    """A fake Claude Code: a census, the stopped sessions `--all` lists, and `claude respawn` that brings one back."""

    def __init__(self, tmp_path, *, live=(), every=None, comes_back=True, respawn_code=0, respawn_raises=None):
        self.root = tmp_path / "app"
        self.root.mkdir(parents=True, exist_ok=True)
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


def ledger_of(tmp_path, seats=("main session 1",), **fields):
    """A ledger whose post rows hold `seats` (with `fields`, such as the `tree` spawn records): a seat retired on
    purpose has its post released and no row here."""
    from watchkit import posts, row
    found = {f"r{index}": row(id=f"r{index}", branch=f"post/{index}", owner=name, state="reserved", **fields)
             for index, name in enumerate(seats)}
    return SimpleNamespace(posts=posts(tmp_path), root=tmp_path / "app", rows=lambda: found)


def call(tmp_path, world, name="main session 1", ledger=None, places=None, **kw):
    clock = iter(range(0, 10_000, 2))
    return reviving.revive(ledger or ledger_of(tmp_path), name, census=world.census, stopped=world.stopped,
                           places=places or [world.root], run=world.run, sleep=world.slept.append,
                           clock=lambda: next(clock), **kw)


def test_a_retired_seat_is_respawned_and_seen_alive_again(tmp_path):
    world = World(tmp_path)
    ok, lines = call(tmp_path, world)
    assert ok and world.ran == [["claude", "respawn", "f0654558"]]
    assert lines == ["revived main session 1 (f0654558) with its context (`claude respawn f0654558`). It runs no "
                     "turn until it gets a message: send it a letter saying what to resume - if it has open work, "
                     "that turn's stop also sets its keep-alive."]


def test_a_revived_seat_is_recorded_on_the_version_it_came_back_on(tmp_path, monkeypatch):
    """It runs no turn until it gets a message, so its record would name the version it was retired on."""
    import datetime as dt
    from flotilla.core import paths
    from flotilla.fleet import override, version
    from flotilla.watch import fired
    state, sid = paths.state_dir(), "sid-f0654558"

    def retired():
        override.record_session(state, sid, by="stop", now=dt.datetime(2026, 12, 22, tzinfo=dt.timezone.utc),
                                model="claude-opus-5-5", version="2.1.353", tasks=False)
    retired()
    assert call(tmp_path, World(tmp_path), installed=lambda: "2.1.354")[0]
    assert override.sessions(state)[sid]["version"] == "2.1.354" and "model" not in override.sessions(state)[sid]
    retired()
    assert call(tmp_path, World(tmp_path), installed=lambda: "")[0]   # no answer: nothing is recorded
    assert override.sessions(state)[sid]["version"] == "2.1.353"
    retired()
    fired.record(state, sid, "session-start", root=tmp_path,   # its own start hook spoke: that stands
                 at=(dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=5)).isoformat(timespec="seconds"))
    assert call(tmp_path, World(tmp_path), installed=lambda: "2.1.354")[0]
    assert override.sessions(state)[sid]["version"] == "2.1.353"
    fired.record(state, sid, "session-start", root=tmp_path, at="2026-12-22T00:00:00+00:00")
    (version.PROC / "4242").mkdir(parents=True)
    (version.PROC / "4242" / "exe").symlink_to("/opt/claude/versions/2.1.355")

    def asked():
        raise AssertionError("`claude --version` was asked though the process says it")
    assert call(tmp_path, World(tmp_path), installed=asked)[0]
    assert override.sessions(state)[sid]["version"] == "2.1.355"


def test_a_record_that_cannot_be_kept_costs_the_revive_nothing(tmp_path, monkeypatch):
    from flotilla.fleet import override

    def busy(*args, **kwargs):
        raise override.Busy("locked")
    monkeypatch.setattr(override, "record_session", busy)
    assert call(tmp_path, World(tmp_path), installed=lambda: "2.1.354")[0]


def test_the_seats_latest_session_in_this_project_is_the_one_respawned(tmp_path):
    root = tmp_path / "app"
    (root.parent / "app-main-1").mkdir(parents=True)
    world = World(tmp_path, every=[stopped("main session 1", "aaaa0001", root, started=1),
                                   stopped("main session 1", "aaaa0002", root.parent / "app-main-1", started=5),
                                   stopped("main session 1", "aaaa0003", tmp_path / "other", started=9)])
    ok, _ = reviving.revive(ledger_of(tmp_path), "main session 1", census=world.census, stopped=world.stopped,
                            places=[root, root.parent / "app-main-1"], run=world.run, sleep=lambda seconds: None)
    assert ok and world.ran == [["claude", "respawn", "aaaa0002"]]


def test_a_seat_that_does_not_come_back_is_said_with_what_the_census_saw(tmp_path):
    world = World(tmp_path, comes_back=False)
    ok, lines = call(tmp_path, world, wait=10, poll=2)
    assert not ok and world.ran == [["claude", "respawn", "f0654558"]]
    assert lines[0].startswith("ran `claude respawn f0654558` for main session 1, but after 10 s the census does not "
                               "show it alive: it does not list session f0654558")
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
                        places=[world.root], run=world.run)
    assert world.ran == []


def test_another_projects_live_seat_of_the_same_name_is_neither_a_refusal_nor_the_revived_one(tmp_path):
    """The census is machine-wide: a seat of another repository may carry the same name (review of a056ca0, 2)."""
    other = alive("main session 1", "0ther001", tmp_path / "other")
    world = World(tmp_path, live=[other])
    assert call(tmp_path, world)[0] and world.ran == [["claude", "respawn", "f0654558"]]
    world = World(tmp_path, live=[other], comes_back=False)
    ok, lines = call(tmp_path, world, wait=4, poll=2)
    assert not ok and "it does not list session f0654558" in lines[0]


def test_a_live_session_of_the_same_name_in_this_project_is_refused(tmp_path):
    world = World(tmp_path, live=[alive("main session 1", "abc00002", tmp_path / "app")])
    with pytest.raises(reviving.ReviveRefused, match="already runs \\(abc00002\\)"):
        call(tmp_path, world)
    assert world.ran == []


def test_a_seat_retired_on_purpose_is_not_revived(tmp_path):
    world = World(tmp_path)
    with pytest.raises(reviving.ReviveRefused, match="holds no open post seat") as refused:
        call(tmp_path, world, ledger=ledger_of(tmp_path, seats=()))
    said = str(refused.value)   # never raised, released on purpose, or a helper still running after `helper done`
    assert "never raised" in said and "flotilla retire" in said and "helper done" in said
    assert "nothing to revive" in said
    assert "flotilla spawn --fill" in str(refused.value) and "flotilla work adopt" in str(refused.value)
    assert world.ran == []


def test_a_seat_whose_tree_is_gone_is_not_respawned(tmp_path):
    """What spawn really makes: the session runs in the main checkout (`cwd=str(main)`), and its tree, beside it,
    is recorded on the post row. Once that tree is removed, revive says so (second review of a056ca0, A)."""
    from flotilla.fleet import gone
    from watchkit import posts
    main = tmp_path / "app"
    tree = tmp_path / "app-main-1"   # removed: never made here
    world = World(tmp_path)          # its stopped session ran in the main checkout
    with pytest.raises(reviving.ReviveRefused, match="tree .*app-main-1 is gone") as refused:
        call(tmp_path, world, ledger=ledger_of(tmp_path, tree=str(tree)))
    assert "flotilla spawn --fill" in str(refused.value) and world.ran == []
    tree.mkdir()
    assert call(tmp_path, World(tmp_path), ledger=ledger_of(tmp_path, tree=str(tree)))[0]


def test_a_post_row_that_records_no_tree_is_not_judged_by_one(tmp_path):
    """A row reserved by hand records no tree; the one `launch.seat_for` would name may never have existed, so
    revive neither refuses for it nor checks it (third review of a056ca0, 2)."""
    from flotilla.fleet import gone
    from watchkit import posts
    main = tmp_path / "app"
    named = gone.Places(roots=(main,), main=main, posts=posts(tmp_path))   # app-main-1 was never made
    world = World(tmp_path)
    assert call(tmp_path, world, places=named)[0] and world.ran == [["claude", "respawn", "f0654558"]]


def test_a_live_session_the_ledger_names_for_the_seat_is_refused_wherever_it_runs(tmp_path):
    """A session started outside the repository - the person's own, leading - is not found by its directory; the
    post row's recorded session, or the lead's record, still names it (second review of a056ca0, B)."""
    from flotilla.fleet import gone
    elsewhere = alive("main session 1", "11ead001", tmp_path / "home")
    recorded = ledger_of(tmp_path, session_id="sid-11ead001")
    world = World(tmp_path, live=[elsewhere])
    with pytest.raises(reviving.ReviveRefused, match="already runs .*11ead001"):
        call(tmp_path, world, ledger=recorded)
    led = gone.Places(roots=(world.root,), ids={"main session 1": {"sid-11ead001"}})
    with pytest.raises(reviving.ReviveRefused, match="already runs .*11ead001"):
        call(tmp_path, World(tmp_path, live=[elsewhere]), places=led)
    assert world.ran == []
    assert call(tmp_path, World(tmp_path, live=[elsewhere]))[0]   # named by nothing here: another project's


def test_the_fleets_census_asks_after_its_own_held_seat_beside_another_projects_namesake(tmp_path, monkeypatch):
    """The held-at-start probe asked only names the census missed machine-wide: another project's live seat of the
    same name hid this project's held one, which revive would then respawn (second review of a056ca0, C)."""
    import dataclasses
    from fleetkit import FakeClaude
    from flotilla.fleet import commands as fleet_commands
    from test_fleet_retire import raised_world
    fake = FakeClaude(held_on="New MCP server found in this project: mint")
    root, ledger, seat = raised_world(tmp_path, fake)
    ours = next(s for s in fake.sessions if s.name == "main session 1")
    namesake = dataclasses.replace(ours, session_id="sid-other1", short_id="other1", pid=777, held_on=None,
                                   cwd=str(tmp_path / "other-project"))
    stranger = dataclasses.replace(ours, session_id="sid-other2", short_id="other2", cwd=str(tmp_path / "other"))
    asked = []

    def held_at_start(names, **kw):
        asked.append(set(names))
        return [s for s in (ours, stranger) if s.name in names]
    monkeypatch.setattr("flotilla.core.census.held_at_start", held_at_start)
    found = fleet_commands.census_for(ledger, base=lambda: [namesake])()
    assert asked == [{"main session 1"}]
    assert [s.short_id for s in found] == ["other1", ours.short_id]   # not the other project's held one


def test_the_fleets_census_places_a_held_seat_with_no_recorded_session_by_its_directory(tmp_path, monkeypatch):
    """A post row reserved before its session was seen records no session id: the held seat is this project's by
    the directory it runs in, the main checkout, beside another project's live namesake (third review, 3)."""
    import dataclasses
    from fleetkit import FakeClaude
    from flotilla.fleet import commands as fleet_commands
    from flotilla.ledger import core
    from ledgerkit import make_ledger, repo_with_origin
    from ledgerkit import actor as actor_of
    root = repo_with_origin(tmp_path)
    fake = FakeClaude()
    ledger = make_ledger(root, tmp_path / "state", run=fake, census=fake.census)
    core.reserve(ledger, actor_of(ledger, "main session 1"), "fleet/main-1", tree=str(root))
    assert all(not row.session_id for row in ledger.rows().values())
    ours = Session(name="main session 1", session_id="sid-held1", kind="background", pid=None, short_id="held1",
                   status=None, state=None, cwd=str(root), started_at_ms=1, held_on="Trust this folder?")
    namesake = alive("main session 1", "other1", tmp_path / "other-project")
    stranger = dataclasses.replace(ours, session_id="sid-other2", short_id="other2", cwd=str(tmp_path / "other"))
    asked = []

    def held_at_start(names, **kw):
        asked.append(set(names))
        return [s for s in (ours, stranger) if s.name in names]
    monkeypatch.setattr("flotilla.core.census.held_at_start", held_at_start)
    found = fleet_commands.census_for(ledger, base=lambda: [namesake])()
    assert asked == [{"main session 1"}] and [s.short_id for s in found] == ["other1", "held1"]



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
    from flotilla.ledger import core
    from flotilla.ledger.commands import open_ledger
    from ledgerkit import actor
    from test_fleet_cli import onboarded
    root = onboarded(tmp_path, monkeypatch)
    ledger = open_ledger(root)
    core.reserve(ledger, actor(ledger, "main session 1"), "fleet/main-1", tree=str(root))
    monkeypatch.delenv("FLOTILLA_NO_CENSUS")
    world = World(tmp_path)
    world.root = root
    world.every = [stopped("main session 1", "f0654558", root)]
    monkeypatch.setattr(commands, "census", world.census)
    monkeypatch.setattr(gone, "stopped_sessions", world.stopped)
    monkeypatch.setattr(project, "roots", lambda root, run=None: [Path(root).resolve()])
    monkeypatch.setattr(reviving, "RESPAWN", world.run)
    monkeypatch.setattr(reviving, "SLEEP", lambda seconds: None)
    from flotilla.core import paths
    from flotilla.fleet import override, version
    monkeypatch.setattr(version, "RUN", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "2.1.354\n", ""))
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(["revive", "main session 1", "--root", str(root)])
    assert code == 0 and out.getvalue().startswith("revived main session 1 (f0654558)")
    assert override.sessions(paths.state_dir())["sid-f0654558"]["version"] == "2.1.354"   # its process did not say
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
    assert skill.index('flotilla revive "<name>"') < skill.index("flotilla work adopt`, then send it a letter")
    assert fleet.SEATS_HINT.index("flotilla revive") < fleet.SEATS_HINT.index("flotilla spawn --fill")
