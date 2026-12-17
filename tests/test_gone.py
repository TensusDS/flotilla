"""Why a seat is gone (seat keep-alive design, part 2): the seat's last session in `claude agents --json --all`, its
last `bg retire` line in Claude Code's daemon log, and the plain words `fleet`, `status` and the watch say."""

import datetime as dt
import io
import subprocess
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

import pytest

from flotilla.core.census import CensusUnavailable, Session
from flotilla.fleet import gone

REAL_STOPPED_SESSIONS = gone.stopped_sessions   # tests/conftest.py stubs it for every other test
NOW = dt.datetime(2026, 12, 17, 12, 0, tzinfo=dt.timezone.utc)
SETTLED = "[2026-12-17T07:09:12.947Z] [bg] bg retire f0654558: settled, idle 8h"
PROMPT = "[2026-12-16T23:40:01.002Z] [bg] bg retire f0654558: idle-prompt, idle 8h"
LOW = "[2026-09-30T22:33:08.973Z] [bg] bg retire ca50b121: idle-prompt, idle 2m [low memory]"
WORKER = "[2026-12-01T10:00:00.000Z] [bg] bg retire 1bc0d8fa: idle-prompt, idle 60m, worker 2.1.322 (daemon 2.1.323)"


def stopped(name, short_id, cwd, started=None):
    return Session(name=name, session_id=f"sid-{short_id}", kind="background", pid=None, short_id=short_id,
                   status=None, state=None, cwd=str(cwd), started_at_ms=started)


# --- the log


@pytest.mark.parametrize("line, short_id, how, idle, low", [
    (SETTLED, "f0654558", "settled", "8h", False),
    (PROMPT, "f0654558", "idle-prompt", "8h", False),
    (LOW, "ca50b121", "idle-prompt", "2m", True),
    (WORKER, "1bc0d8fa", "idle-prompt", "60m", False),
    ("[2026-12-17T07:09:12Z] bg retire abc12345: settled, idle 1h30m", "abc12345", "settled", "1h30m", False),
    ("[2026-12-17T07:09:12Z] bg retire abc12345: stale-spare", "abc12345", "stale-spare", "", False),
])
def test_the_retire_lines_claude_code_writes_are_read(line, short_id, how, idle, low):
    found = gone.parse(f"noise\n{line}\n", short_id)
    assert (found.how, found.idle, found.low_memory) == (how, idle, low)
    assert found.at is not None and found.at.tzinfo is not None


def test_the_last_line_for_the_session_is_the_one_read():
    found = gone.parse("\n".join([PROMPT, SETTLED, LOW]), "f0654558")
    assert found.how == "settled" and found.at == dt.datetime(2026, 12, 17, 7, 9, 12, 947000, tzinfo=dt.timezone.utc)


@pytest.mark.parametrize("text", [
    "",
    "[2026-12-17T07:09:12.947Z] [bg] bg retire f0654558aa: settled, idle 8h",   # another id that starts the same
    "[2026-12-17T07:09:12.947Z] [bg] bg adopt: adopted=6 respawned=0 dead=0 f0654558",
    "bg retire f0654558 settled",                                              # no time stamp, no colon
    "\x00\xff garbage f0654558",
])
def test_a_line_for_another_session_or_of_another_shape_is_not_read(text):
    assert gone.parse(text, "f0654558") is None


def test_a_line_with_an_unreadable_time_still_names_the_retirement():
    found = gone.parse("[yesterday] [bg] bg retire f0654558: settled, idle 8h", "f0654558")
    assert found.at is None and found.idle == "8h"
    assert gone.reason("main session 1", found, NOW).startswith("retired by the Claude Code daemon after 8 h idle;")


def test_only_the_tail_of_the_log_is_read(tmp_path):
    log = tmp_path / "daemon.log"
    log.write_text("x" * 50 + "\nfirst whole line\n" + "y" * 10 + "\nlast\n", encoding="utf-8")
    assert gone.read_tail(log, limit=30).splitlines() == ["y" * 10, "last"]
    assert gone.read_tail(log, limit=10_000).startswith("x" * 50)
    assert gone.read_tail(tmp_path / "missing.log") == ""


def test_the_log_is_claude_codes_config_dir():
    assert gone.log_path({"CLAUDE_CONFIG_DIR": "/somewhere/claude"}) == Path("/somewhere/claude/daemon.log")
    assert gone.log_path({}) == Path.home() / ".claude" / "daemon.log"


# --- the words


def test_a_retirement_is_said_plainly_with_the_way_back():
    said = gone.reason("main session 1", gone.parse(SETTLED, "f0654558"), NOW)
    assert said == ("retired by the Claude Code daemon after 8 h idle at 07:09 UTC; `flotilla revive 'main session "
                    "1'` brings it back with its context")


def test_a_low_memory_stop_is_said_as_one():
    said = gone.reason("review session 2", gone.parse(LOW, "ca50b121"), NOW)
    assert said.startswith("stopped by the Claude Code daemon for low memory after 2 min idle at 2026-09-30 22:33 UTC;")


@pytest.mark.parametrize("idle, said", [("8h", "8 h"), ("19m", "19 min"), ("1h30m", "1 h 30 min"), ("2d", "2 d"),
                                        ("8 hours", "8 hours"), ("soon", "soon")])
def test_an_idle_time_reads_as_words(idle, said):
    assert gone.duration(idle) == said


# --- the census of stopped sessions


def test_stopped_sessions_are_asked_with_all(tmp_path):
    asked = []

    def run(cmd, **kwargs):
        asked.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, '[{"id": "f0654558", "name": "main session 1", "sessionId": "s1",'
                                                   ' "kind": "background", "cwd": "/x", "startedAt": 5}]', "")
    found = REAL_STOPPED_SESSIONS(run=run)
    assert asked == [["claude", "agents", "--json", "--all"]]
    assert [(item.name, item.short_id, item.pid, item.started_at_ms) for item in found] == [
        ("main session 1", "f0654558", None, 5)]


@pytest.mark.parametrize("outcome", [subprocess.CompletedProcess([], 1, "", "boom"), FileNotFoundError(),
                                     subprocess.TimeoutExpired("claude", 20)])
def test_stopped_sessions_that_cannot_be_asked_say_so(outcome):
    def run(cmd, **kwargs):
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome
    with pytest.raises(CensusUnavailable):
        REAL_STOPPED_SESSIONS(run=run)


def test_the_seats_last_session_in_this_project_is_found(tmp_path):
    here, elsewhere = tmp_path / "app", tmp_path / "other"
    sessions = [stopped("main session 1", "aaaa0001", here / "..", started=1),   # outside: the parent
                stopped("main session 1", "aaaa0002", here, started=2),
                stopped("main session 1", "aaaa0003", here.parent / "app-main-1", started=3),
                stopped("main session 1", "aaaa0004", elsewhere, started=9),
                stopped("main session 2", "aaaa0005", here, started=8)]
    roots = [here, here.parent / "app-main-1"]
    assert gone.last_session(sessions, "main session 1", roots).short_id == "aaaa0003"
    assert gone.last_session(sessions, "review session 1", roots) is None


def explainer(tmp_path, sessions, log):
    return gone.Explainer([tmp_path], now=NOW, sessions=sessions, log=log)


def test_the_explainer_names_the_daemons_reason(tmp_path):
    why = explainer(tmp_path, [stopped("main session 1", "f0654558", tmp_path, started=1)], SETTLED)
    assert why("main session 1").startswith("retired by the Claude Code daemon after 8 h idle at 07:09 UTC")
    assert why("main session 2") == ""


def test_a_retirement_from_before_the_last_session_started_is_not_its_reason(tmp_path):
    started = int(dt.datetime(2026, 12, 17, 8, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)
    why = explainer(tmp_path, [stopped("main session 1", "f0654558", tmp_path, started=started)], SETTLED)
    assert why("main session 1") == ""


def test_a_missing_log_or_census_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "no-such-dir"))
    assert gone.Explainer([tmp_path], now=NOW, sessions=[stopped("main session 1", "f0654558", tmp_path)])(
        "main session 1") == ""

    def broken(**kw):
        raise CensusUnavailable("down")
    monkeypatch.setattr(gone, "stopped_sessions", broken)
    assert gone.Explainer([tmp_path], now=NOW, log=SETTLED)("main session 1") == ""


def test_a_seat_whose_tree_was_removed_is_said_to_have_lost_it(tmp_path):
    """What spawn really makes: the session runs in the main checkout, its tree beside it is recorded on the post
    row. Whether the tree is gone is judged by that tree - or `launch.seat_for`'s when the row records none - never
    by the session's directory (second review of a056ca0, A)."""
    from watchkit import posts
    main = tmp_path / "app"
    main.mkdir()
    tree = tmp_path / "app-main-1"   # removed: never made here
    in_main = stopped("main session 1", "f0654558", main, started=1)

    def said(places):
        return gone.Explainer(places, now=NOW, sessions=[in_main], log=SETTLED)("main session 1")
    recorded = gone.Places(roots=(main,), trees={"main session 1": str(tree)})
    named = gone.Places(roots=(main,), main=main, posts=posts(tmp_path))
    for places in (recorded, named):
        assert said(places).startswith("retired by the Claude Code daemon after 8 h idle at 07:09 UTC; its tree is "
                                       "gone, so it cannot be revived")
        assert "flotilla revive" not in said(places)
    assert "flotilla revive" in said(gone.Places(roots=(main,)))   # no tree known: nothing said about it
    tree.mkdir()
    assert "flotilla revive" in said(recorded) and "flotilla revive" in said(named)


def test_a_seat_tree_beside_the_checkout_is_this_projects_but_a_nested_repository_or_a_wide_record_is_not(
        tmp_path):
    """A session in a removed seat tree still counts by its name; a repository nested inside the checkout does not
    (as `project._inside`), and a row's free-text tree widens nothing unless it is seat-tree shaped (second review
    of a056ca0, D)."""
    from watchkit import posts
    main = tmp_path / "app"
    (main / "vendor" / "lib" / ".git").mkdir(parents=True)
    places = gone.Places(roots=(main,), main=main, posts=posts(tmp_path))
    assert gone.in_project(stopped("main session 1", "x", tmp_path / "app-main-1" / "src"), places)
    assert not gone.in_project(stopped("main session 1", "x", tmp_path / "app-main-1"), [main])
    assert not gone.in_project(stopped("main session 1", "x", tmp_path / "app-review-1"), places)   # not its post's
    assert not gone.in_project(stopped("main session 1", "x", tmp_path / "app-main-12"), places)
    assert gone.in_project(stopped("main session 1", "x", main / "vendor"), places)
    assert not gone.in_project(stopped("main session 1", "x", main / "vendor" / "lib" / "src"), places)
    for wide in ("/", str(tmp_path), str(tmp_path / "elsewhere")):
        recorded = gone.Places(roots=(main,), main=main, posts=posts(tmp_path), trees={"main session 1": wide})
        assert not gone.in_project(stopped("main session 1", "x", tmp_path / "elsewhere"), recorded), wide
    shaped = gone.Places(roots=(main,), main=main, posts=posts(tmp_path),
                         trees={"main session 1": str(tmp_path / "app-main-7")})
    assert gone.in_project(stopped("main session 1", "x", tmp_path / "app-main-7"), shaped)
    astray = tmp_path / "other" / "app-main-7"   # the seat-tree name, but not beside this checkout
    misplaced = gone.Places(roots=(main,), main=main, posts=posts(tmp_path), trees={"main session 1": str(astray)})
    assert not gone.in_project(stopped("main session 1", "x", astray), misplaced)


def test_the_places_name_the_post_rows_tree_and_sessions_and_the_leads_record(tmp_path):
    """What revive reads of the ledger: the open post row's tree and recorded session, and the person's session
    recorded as leading under a seat's name (`flotilla spawn --lead`)."""
    import subprocess
    from types import SimpleNamespace
    from flotilla.core import paths
    from flotilla.core.storage import LocalLogStore
    from flotilla.fleet import lead
    from watchkit import posts, row
    lead.record(LocalLogStore(paths.state_dir() / "fleet"), "sid-lead1", "orchestrator 1", now="2026-12-17T10:00:00Z")
    rows = {"r1": row(id="r1", branch="post/1", owner="main session 1", state="reserved",
                      tree=str(tmp_path / "app-main-1"), session_id="sid-seat1"),
            "r2": row(id="r2", branch="post/2", owner="main session 2", state="closed", tree="/x", session_id="s2")}
    ledger = SimpleNamespace(root=tmp_path, posts=posts(tmp_path), rows=lambda: rows,
                             run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "no git here"))
    places = gone.places_of(ledger)
    assert places.trees == {"main session 1": str(tmp_path / "app-main-1")}
    assert places.named_ids("main session 1") == {"sid-seat1"} and places.named_ids("orchestrator 1") == {"sid-lead1"}
    assert places.named_ids("main session 2") == set()


def test_the_explainer_asks_once_and_only_when_asked(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(gone, "stopped_sessions", lambda **kw: calls.append(1) or [])
    why = gone.Explainer(lambda: calls.append("roots") or [tmp_path], now=NOW, log="")
    assert calls == []
    why("a")
    why("b")
    assert calls == ["roots", 1]


def test_no_census_asks_no_stopped_sessions(tmp_path, monkeypatch):
    def refuse(**kw):
        raise AssertionError("asked")
    monkeypatch.setattr(gone, "stopped_sessions", refuse)
    assert gone.Explainer([tmp_path], now=NOW, log=SETTLED, env={"FLOTILLA_NO_CENSUS": "1"})("main session 1") == ""


# --- where it is said


def test_deviations_say_why_a_mover_or_a_waited_on_session_is_gone():
    from flotilla.ledger import views
    from watchkit import PR, row, rows
    found = views.deviations(rows(row(owner="main session 1"),
                                  row(id="r2", branch="feat/y", owner="main session 2", waiting_on="main session 1",
                                      note="its schema")),
                             PR, live={"main session 2"}, census={"main session 2"},
                             gone_why=lambda name: "retired by X" if name == "main session 1" else "")
    by_kind = {item["kind"]: item["why"] for item in found}
    assert by_kind["mover_gone"].startswith("the move is main session 1's, and that session is not alive: retired by X")
    assert by_kind["wait_gone"].startswith("waits on main session 1, and that session is not alive: retired by X; or "
                                           "ask someone else, or clear the wait")
    plain = views.deviations(rows(row(owner="main session 1")), PR, live={"main session 2"})
    assert plain[0]["why"] == "the move is main session 1's, and that session is not alive"   # as before


def test_the_watch_does_not_ask_why_for_empty_seats_it_folds_into_names(tmp_path):
    """An empty post seat is one name in the watch's line; asking why would cost `claude agents --all` for a text
    nobody sees (review of a056ca0, 8). `status` still says it."""
    from flotilla.ledger import views
    from flotilla.watch import fleet
    from watchkit import PR, row, rows, sess
    asked = []
    post_row = rows(row(branch="post/main", owner="main session 1", state="reserved"))
    fleet.fleet(post_row, PR, [sess("review session 1")], post_of=lambda name: "main",
                gone_why=lambda name: asked.append(name) or "retired by X")
    assert asked == []
    found = views.deviations(post_row, PR, live={"review session 1"}, gone_why=lambda name: "retired by X")
    assert found[0]["why"].endswith("that session is not alive: retired by X")


def test_the_watch_items_carry_the_reason_and_the_hook_context_asks_none(tmp_path):
    from flotilla.watch import context, fleet
    from watchkit import PR, row, rows, sess
    items = fleet.fleet(rows(row(owner="main session 1")), PR, [sess("review session 1")],
                        post_of=lambda name: "main" if name.startswith("main") else "reviewer",
                        gone_why=lambda name: "retired by X")
    assert any("not alive: retired by X" in item.text for item in items)
    assert context.Context(root=tmp_path, session_id="").gone_why is None   # a hook's context: no extra census


def gone_world(tmp_path, monkeypatch, claim=False):
    """A raised seat whose session the daemon retired: the census lists nobody, `--all` lists its stopped session,
    and the log has its line. With `claim`, the seat claimed `feat/x` before it went."""
    from fleetkit import FakeClaude
    from flotilla.ledger import core
    from ledgerkit import actor
    from test_fleet_retire import raised_world
    fake = FakeClaude()
    root, ledger, seat = raised_world(tmp_path, fake)
    if claim:
        core.claim(ledger, actor(ledger, "main session 1"), "feat/x")
    fake.sessions = []
    monkeypatch.setattr(gone, "stopped_sessions", lambda **kw: [stopped("main session 1", seat.short_id,
                                                                        seat.seat.tree, started=1)])
    config = tmp_path / "claude-config"
    config.mkdir(exist_ok=True)
    (config / "daemon.log").write_text(f"[2026-12-17T07:09:12.947Z] [bg] bg retire {seat.short_id}: settled, "
                                       "idle 8h\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    return ledger, fake, seat


def test_fleet_says_why_a_seat_is_not_running(tmp_path, monkeypatch):
    from flotilla.fleet import commands
    ledger, fake, seat = gone_world(tmp_path, monkeypatch)
    monkeypatch.setattr(commands, "census", fake.census)
    out = io.StringIO()
    with redirect_stdout(out):
        commands._fleet(ledger, SimpleNamespace(action=None, name=None, mute=None, running=None))
    line = next(line for line in out.getvalue().splitlines() if line.startswith("main session 1"))
    assert "not running: retired by the Claude Code daemon after 8 h idle at" in line
    assert "`flotilla revive 'main session 1'` brings it back with its context" in line


def test_fleet_says_only_not_running_when_the_log_is_silent(tmp_path, monkeypatch):
    from flotilla.fleet import commands
    ledger, fake, seat = gone_world(tmp_path, monkeypatch)
    (tmp_path / "claude-config" / "daemon.log").write_text("", encoding="utf-8")
    monkeypatch.setattr(commands, "census", fake.census)
    out = io.StringIO()
    with redirect_stdout(out):
        commands._fleet(ledger, SimpleNamespace(action=None, name=None, mute=None, running=None))
    line = next(line for line in out.getvalue().splitlines() if line.startswith("main session 1"))
    assert "not running, model" in line


def test_status_says_why_the_mover_is_gone(tmp_path, monkeypatch):
    from flotilla.ledger import commands as ledger_commands
    ledger, fake, seat = gone_world(tmp_path, monkeypatch, claim=True)
    out = io.StringIO()
    with redirect_stdout(out):
        ledger_commands._status(ledger, SimpleNamespace(stalled=None))
    line = next(line for line in out.getvalue().splitlines() if "mover_gone" in line)
    assert "that session is not alive: retired by the Claude Code daemon after 8 h idle" in line
