import subprocess

import pytest

from flotilla.core.storage import LocalLogStore
from flotilla.fleet import spawn
from fleetkit import FakeClaude, session
from ledgerkit import PROFILE, commit, git, make_ledger, repo_with_origin

CALLER = "spawn by main-control 1"


@pytest.fixture(autouse=True)
def ready_checkout(monkeypatch):
    """The fake world has no `claude plugin list` and no ~/.claude.json of its own; setup checks are tested in
    test_claude_state.py and by the tests below that replace this answer."""
    from flotilla.core import claude_state
    monkeypatch.setattr(claude_state, "setup_problems", lambda main, **kw: ([], []))


def world(tmp_path, fake, profile=None):
    root = repo_with_origin(tmp_path)
    ledger = make_ledger(root, tmp_path / "state", profile=profile or {**PROFILE, "permissions": {"mode": "auto"}},
                         run=fake, census=fake.census)
    return root, ledger, LocalLogStore(tmp_path / "state" / "fleet")


def run(ledger, store, fake, counts, **more):
    return spawn.spawn(ledger, counts, census=fake.census, store=store, caller=CALLER, wait=0.2, poll=0.05,
                       sleep=lambda seconds: None, **more)


def test_spawn_raises_acceptors_first_each_in_its_own_tree(tmp_path):
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    raised, warnings = run(ledger, store, fake, {"main": 1, "review": 1})
    assert [item.seat.name for item in raised] == ["review session 1", "main session 1"]
    assert all(item.short_id for item in raised) and warnings == []
    for item in raised:
        assert item.seat.tree.is_dir()
        assert git(root, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert [cmd[3] for cmd in fake.launched] == ["review session 1", "main session 1"]


def test_each_seat_gets_a_post_row_recorded_by_the_spawner(tmp_path):
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    raised, _ = run(ledger, store, fake, {"main": 1})
    row = next(iter(ledger.rows().values()))
    assert (row.state, row.owner, row.branch, row.tree) == ("reserved", "main session 1", "fleet/main-1",
                                                           str(raised[0].seat.tree))
    event = ledger.store.read(ledger.repo_key).records[-1]
    assert (event["by"], event["via"], event["caller"]) == ("main session 1", "spawn", CALLER)


def test_the_tree_is_locked_while_the_session_lives(tmp_path):
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    raised, _ = run(ledger, store, fake, {"main": 1})
    listing = git(root, "worktree", "list", "--porcelain")
    assert f"worktree {raised[0].seat.tree}" in listing and "locked flotilla: main session 1" in listing


def test_names_skip_live_sessions_and_ledger_names(tmp_path):
    fake = FakeClaude([session("main session 4", "aaaaaa")])
    root, ledger, store = world(tmp_path, fake)
    raised, _ = run(ledger, store, fake, {"main": 1})
    assert raised[0].seat.name == "main session 5"


def test_a_second_sender_is_refused_naming_the_live_one(tmp_path):
    fake = FakeClaude([session("sender 1", "aaaaaa", cwd=tmp_path / "app")])   # a sender of this project (W10)
    root, ledger, store = world(tmp_path, fake)
    with pytest.raises(spawn.SpawnRefused, match="one-copy"):
        run(ledger, store, fake, {"sender": 1})
    assert fake.launched == []


def test_a_failed_launch_takes_back_the_tree_the_branch_and_the_row(tmp_path):
    fake = FakeClaude(fail_launch=True)
    root, ledger, store = world(tmp_path, fake)
    with pytest.raises(spawn.SpawnRefused, match="not logged in"):
        run(ledger, store, fake, {"main": 1})
    assert not (tmp_path / "app-main-1").exists()
    assert git(root, "branch", "--list", "fleet/main-1") == ""
    assert [row.state for row in ledger.rows().values()] == ["released"]


def test_a_session_not_yet_in_the_census_is_reported_not_retried(tmp_path):
    fake = FakeClaude(appear=False)
    root, ledger, store = world(tmp_path, fake)
    raised, _ = run(ledger, store, fake, {"main": 1})
    assert raised[0].short_id is None and "do not launch it again" in raised[0].note
    assert raised[0].seat.tree.is_dir() and len(fake.launched) == 1
    assert [row.state for row in ledger.rows().values()] == ["reserved"]


def test_spawn_refuses_without_the_census(tmp_path):
    fake = FakeClaude(reachable=False)
    root, ledger, store = world(tmp_path, fake)
    with pytest.raises(spawn.SpawnRefused, match="census"):
        run(ledger, store, fake, {"main": 1})
    assert fake.launched == []


def test_a_dry_run_plans_names_and_changes_nothing(tmp_path):
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    seats, _ = spawn.plan(ledger, {"main": 2}, census=fake.census, store=store, reserve=False)
    assert [seat.name for seat in seats] == ["main session 1", "main session 2"]
    assert fake.launched == [] and ledger.rows() == {} and not seats[0].tree.exists()
    seats, _ = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)
    assert seats[0].name == "main session 1"


def test_a_number_whose_tree_an_earlier_fleet_left_is_skipped(tmp_path):
    """alpha, 2026-10-03: spawn stopped on `alpha-main-3`, a tree an older fleet left with no branch beside it -
    numbering stepped over branches (W11) but not over trees. A number whose tree is already there is skipped, the
    plan says why, and what was left is never touched."""
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    (tmp_path / "app-main-1").mkdir()
    (tmp_path / "app-main-1" / "draft.txt").write_text("an older fleet's\n", encoding="utf-8")
    seats, notes = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)
    assert [seat.name for seat in seats] == ["main session 2"]
    said = "\n".join(notes)
    assert "main session 1" in said and "app-main-1" in said and "fleet clean" in said
    run(ledger, store, fake, {"main": 1})
    assert [cmd[3] for cmd in fake.launched] == ["main session 2"]
    assert (tmp_path / "app-main-1" / "draft.txt").read_text(encoding="utf-8") == "an older fleet's\n"
    seats, _ = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)
    assert [seat.name for seat in seats] == ["main session 3"]   # the skipped number is never issued later


def test_a_branch_made_after_the_plan_is_never_deleted(tmp_path):
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    seats, _ = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=True)
    git(root, "checkout", "-q", "-b", "fleet/main-1")
    kept = commit(root, "a person's work", "mine.txt")
    git(root, "checkout", "-q", "main")
    with pytest.raises(spawn.SpawnRefused, match="fleet/main-1"):
        spawn.raise_seat(ledger, seats[0], caller=CALLER, census=fake.census, wait=0.1, poll=0.05,
                         sleep=lambda seconds: None)
    assert git(root, "rev-parse", "fleet/main-1") == kept


def test_a_tree_made_after_the_plan_is_never_removed(tmp_path):
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    seats, _ = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=True)
    seats[0].tree.mkdir()
    (seats[0].tree / "draft.txt").write_text("unsaved\n", encoding="utf-8")
    with pytest.raises(spawn.SpawnRefused, match="already exists"):
        spawn.raise_seat(ledger, seats[0], caller=CALLER, census=fake.census, wait=0.1, poll=0.05,
                         sleep=lambda seconds: None)
    assert (seats[0].tree / "draft.txt").read_text(encoding="utf-8") == "unsaved\n"


def test_a_launch_that_times_out_but_started_is_kept(tmp_path):
    fake = FakeClaude(timeout=True)
    root, ledger, store = world(tmp_path, fake)
    raised, _ = run(ledger, store, fake, {"main": 1})
    assert raised[0].short_id and raised[0].seat.tree.is_dir() and "timed out" in raised[0].note
    assert [row.state for row in ledger.rows().values()] == ["reserved"]


def test_a_launch_that_exits_non_zero_but_started_is_kept(tmp_path):
    fake = FakeClaude(appear_then_fail=True)
    root, ledger, store = world(tmp_path, fake)
    raised, _ = run(ledger, store, fake, {"main": 1})
    assert raised[0].short_id and "not logged in" in raised[0].note
    assert [row.state for row in ledger.rows().values()] == ["reserved"]


def test_a_refused_post_row_takes_back_the_tree_and_the_branch(tmp_path):
    import sys
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    ledger.events = {"pre-reserved": (f"#!{sys.executable}\nimport sys; print('no posts today'); sys.exit(2)\n"
                                      .encode(), True)}
    with pytest.raises(spawn.SpawnRefused, match="no posts today"):
        run(ledger, store, fake, {"main": 1})
    assert not (tmp_path / "app-main-1").exists() and git(root, "branch", "--list", "fleet/main-1") == ""
    assert ledger.rows() == {} and fake.launched == []


def test_a_refused_release_still_takes_back_git_and_keeps_the_first_cause(tmp_path):
    import sys
    fake = FakeClaude(fail_launch=True)
    root, ledger, store = world(tmp_path, fake)
    ledger.events = {"pre-released": (f"#!{sys.executable}\nimport sys; sys.exit(2)\n".encode(), True)}
    with pytest.raises(spawn.SpawnRefused, match="not logged in.*could not be released"):
        run(ledger, store, fake, {"main": 1})
    assert not (tmp_path / "app-main-1").exists() and git(root, "branch", "--list", "fleet/main-1") == ""


def test_a_spawn_that_stops_partway_names_the_sessions_already_raised(tmp_path, capsys):
    from flotilla.fleet.commands import _print_raised
    fake = FakeClaude(fail_on={"main session 1"})
    root, ledger, store = world(tmp_path, fake)
    with pytest.raises(spawn.SpawnStopped) as stopped:
        run(ledger, store, fake, {"main": 1, "review": 1})
    assert [item.seat.name for item in stopped.value.raised] == ["review session 1"]
    assert "not logged in" in str(stopped.value)
    _print_raised(stopped.value.raised)
    table = capsys.readouterr().out
    assert "review session 1" in table and "compacts near 200k" in table and "main session 1" not in table


def test_spawn_refuses_when_the_main_checkout_is_not_ready(tmp_path, monkeypatch):
    from flotilla.core import claude_state
    monkeypatch.setattr(claude_state, "setup_problems",
                        lambda main, **kw: ([f"flotilla is not enabled in {main}: run ..."], []))
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    with pytest.raises(spawn.SpawnRefused, match="not enabled"):
        spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)
    assert fake.launched == []


def test_a_dry_run_lists_what_spawn_would_refuse_as_warnings(tmp_path, monkeypatch):
    from flotilla.core import claude_state
    monkeypatch.setattr(claude_state, "setup_problems", lambda main, **kw: (["not trusted"], ["unknown plugin"]))
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    seats, warnings = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False, strict=False)
    assert len(seats) == 1 and "not trusted" in warnings and "unknown plugin" in warnings


def test_a_required_judge_with_no_judge_in_the_fleet_is_warned(tmp_path):
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake, profile={**PROFILE, "permissions": {"mode": "auto"},
                                                          "judge": {"required": True}})
    seats, warnings = spawn.plan(ledger, {"main": 1, "review": 1}, census=fake.census, store=store, reserve=False)
    assert any("judge" in line and "shipped rows" in line for line in warnings)
    seats, warnings = spawn.plan(ledger, {"main": 1, "judge": 1}, census=fake.census, store=store, reserve=False)
    assert not any("shipped rows" in line for line in warnings)


def test_a_seat_whose_turn_is_done_still_holds_its_one_copy_post(tmp_path):
    fake = FakeClaude([session("sender 1", "aaa111", state="done", cwd=tmp_path / "app")])
    root, ledger, store = world(tmp_path, fake)
    with pytest.raises(spawn.SpawnRefused, match="one-copy"):
        spawn.plan(ledger, {"sender": 1}, census=fake.census, store=store, reserve=False)


def test_spawn_refuses_under_the_memory_floor_and_names_the_numbers(tmp_path, monkeypatch):
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    monkeypatch.setattr(spawn, "available_mb", lambda: 700)
    with pytest.raises(spawn.SpawnRefused, match=r"700 MB.*2000 MB.*retire an idle seat.*--anyway"):
        run(ledger, store, fake, {"main": 1})
    assert fake.launched == []


def test_anyway_raises_under_the_floor_and_a_dry_run_only_warns(tmp_path, monkeypatch):
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    monkeypatch.setattr(spawn, "available_mb", lambda: 700)
    seats, warnings = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False, strict=False)
    assert seats and any("700 MB" in line for line in warnings)
    seats, _ = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False, anyway=True)
    assert seats


def test_the_floor_comes_from_the_profile_and_unknown_memory_does_not_refuse(tmp_path, monkeypatch):
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    ledger.profile = {**ledger.profile, "fleet": {**(ledger.profile.get("fleet") or {}), "memory_floor_mb": 500},
                      "lane": {"memory_floor_mb": 500}}
    monkeypatch.setattr(spawn, "available_mb", lambda: 1400)   # one seat at 800 MB leaves 600, over 500
    assert spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)[0]
    monkeypatch.setattr(spawn, "available_mb", lambda: None)
    ledger.profile = {**ledger.profile, "fleet": {"memory_floor_mb": 99999, "model": "opus"}}
    assert spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)[0]


def test_available_mb_reads_meminfo(tmp_path):
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal:       15978000 kB\nMemAvailable:    1024000 kB\n", encoding="utf-8")
    assert spawn.read_available_mb(meminfo) == 1000
    assert spawn.read_available_mb(tmp_path / "absent") is None
    (tmp_path / "odd").write_text("MemTotal: 1 kB\n", encoding="utf-8")
    assert spawn.read_available_mb(tmp_path / "odd") is None


def mcp_plugin(tmp_path, plugin_id, **more):
    folder = tmp_path / "plugin-cache" / plugin_id.split("@")[0]
    folder.mkdir(parents=True)
    (folder / ".mcp.json").write_text('{"mcpServers": {"s": {"command": "s"}}}', encoding="utf-8")
    return {"id": plugin_id, "scope": "user", "enabled": True, "installPath": str(folder), **more}


def settings_of(command):
    """The plugin narrowing a launch carries: its `--settings` less the compaction window every seat gets (0.34),
    None when nothing else is there."""
    import json
    data = json.loads(command[command.index("--settings") + 1]) if "--settings" in command else {}
    data.pop("autoCompactWindow", None)
    return data or None


def test_each_seat_starts_only_the_mcp_plugins_its_post_declares(tmp_path):
    entries = [mcp_plugin(tmp_path, "playwright@claude-plugins-official"), mcp_plugin(tmp_path, "serena@official"),
               mcp_plugin(tmp_path, "pdf@synced", scope="project", projectPath=str(tmp_path / "app")),
               mcp_plugin(tmp_path, "flotilla@flotilla")]
    fake = FakeClaude(plugin_entries=entries)
    root, ledger, store = world(tmp_path, fake)
    raised, warnings = run(ledger, store, fake, {"review": 1, "judge": 1})
    by_name = {cmd[3]: settings_of(cmd) for cmd in fake.launched}
    assert by_name["review session 1"] == {"enabledPlugins": {
        "pdf@synced": False, "playwright@claude-plugins-official": False, "serena@official": False}}
    assert by_name["acceptance judge 1"] == {"enabledPlugins": {"pdf@synced": False, "serena@official": False}}
    assert fake.plugin_lists == [str(root.resolve())] and warnings == []


def test_a_plugin_list_that_fails_spawns_anyway_without_settings_and_warns(tmp_path):
    fake = FakeClaude(plugin_list_fails=True)
    root, ledger, store = world(tmp_path, fake)
    raised, warnings = run(ledger, store, fake, {"main": 1})
    assert raised[0].short_id and settings_of(fake.launched[0]) is None
    assert any("plugin set not narrowed" in line for line in warnings)


def test_a_declared_plugin_that_is_not_installed_is_warned_at_spawn(tmp_path):
    fake = FakeClaude(plugin_entries=[mcp_plugin(tmp_path, "serena@official")])
    root, ledger, store = world(tmp_path, fake)
    raised, warnings = run(ledger, store, fake, {"judge": 1})
    assert settings_of(fake.launched[0]) == {"enabledPlugins": {"serena@official": False}}
    assert [line for line in warnings if "playwright@claude-plugins-official" in line and "not installed" in line]


def fleet_profile(ledger, **fleet):
    ledger.profile = {**ledger.profile, "fleet": {**(ledger.profile.get("fleet") or {}), **fleet}}


@pytest.mark.parametrize("value", ["lots", True, -1, 1.5])
def test_a_fleet_floor_that_is_not_a_whole_number_falls_back_and_says_so(tmp_path, monkeypatch, value):
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    fleet_profile(ledger, memory_floor_mb=value)
    monkeypatch.setattr(spawn, "available_mb", lambda: 9000)
    seats, warnings = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)
    assert seats and [line for line in warnings if "fleet.memory_floor_mb" in line and "not a whole number" in line
                      and "2000 MB" in line]
    monkeypatch.setattr(spawn, "available_mb", lambda: None)   # memory unknown: still no crash, still said
    seats, warnings = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)
    assert seats and [line for line in warnings if "not a whole number" in line]


def test_the_floor_check_counts_every_seat_about_to_be_raised(tmp_path, monkeypatch):
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    monkeypatch.setattr(spawn, "available_mb", lambda: 4000)
    assert spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)[0]   # 4000 - 800 >= 2000
    with pytest.raises(spawn.SpawnRefused, match=r"4000 MB.*3 seat\(s\).*800 MB.*1600 MB.*2000 MB"):
        spawn.plan(ledger, {"main": 3}, census=fake.census, store=store, reserve=False)
    fleet_profile(ledger, seat_cost_mb=100)
    assert len(spawn.plan(ledger, {"main": 3}, census=fake.census, store=store, reserve=False)[0]) == 3


def test_a_seat_cost_that_is_not_a_whole_number_falls_back_and_says_so(tmp_path, monkeypatch):
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    fleet_profile(ledger, seat_cost_mb="heavy")
    monkeypatch.setattr(spawn, "available_mb", lambda: 9000)
    seats, warnings = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)
    assert seats and [line for line in warnings if "fleet.seat_cost_mb" in line and "800 MB" in line]


def test_a_seat_raised_directly_is_narrowed_too(tmp_path):
    fake = FakeClaude(plugin_entries=[mcp_plugin(tmp_path, "serena@official")])
    root, ledger, store = world(tmp_path, fake)
    seats, _ = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=True)
    spawn.raise_seat(ledger, seats[0], caller=CALLER, census=fake.census, wait=0.2, poll=0.05,
                     sleep=lambda seconds: None)
    assert settings_of(fake.launched[0]) == {"enabledPlugins": {"serena@official": False}}


def test_auto_mode_on_a_model_that_may_not_have_it_is_warned(tmp_path):
    """Auto mode became quick onboarding's answer (decision 199); Claude Code said "auto mode unavailable for this
    model" for Haiku 4.5 in a session measured 2026-10-01. A seat that would run auto on Haiku is warned, not
    refused: the list of models is Claude Code's, and it moves."""
    fake = FakeClaude()
    profile = {**PROFILE, "permissions": {"mode": "auto"}, "fleet": {"model": "claude-haiku-4-5-20251001"}}
    root, ledger, store = world(tmp_path, fake, profile=profile)
    _, warnings = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)
    assert any("auto mode" in line and "haiku" in line.lower() for line in warnings)
    (tmp_path / "b").mkdir()
    root2, ledger2, store2 = world(tmp_path / "b", fake, profile={**profile, "fleet": {"model": "one"}})
    _, warnings = spawn.plan(ledger2, {"main": 1}, census=fake.census, store=store2, reserve=False)
    assert not any("auto mode" in line for line in warnings)


def test_two_spawns_planning_at_once_raise_one_sender(tmp_path):
    """The one-copy check ran at plan time, against the census; a sender another spawn is still launching is not
    in the census yet, so two spawns at once raised two senders (TODO, spawn and posts final review)."""
    fake = FakeClaude(appear=False)   # a launch the census does not list yet
    root, ledger, store = world(tmp_path, fake)
    first, _ = spawn.plan(ledger, {"sender": 1}, census=fake.census, store=store, reserve=True)
    second, _ = spawn.plan(ledger, {"sender": 1}, census=fake.census, store=store, reserve=True)
    spawn.raise_seat(ledger, first[0], caller=CALLER, census=fake.census, wait=0.1, poll=0.05,
                     sleep=lambda seconds: None)
    with pytest.raises(spawn.SpawnRefused, match="one-copy"):
        spawn.raise_seat(ledger, second[0], caller=CALLER, census=fake.census, wait=0.1, poll=0.05,
                         sleep=lambda seconds: None)
    assert not second[0].tree.exists() and len(fake.launched) == 1


def test_a_sender_row_left_by_a_dead_seat_long_ago_does_not_block_a_new_one(tmp_path):
    import datetime as dt
    fake = FakeClaude(appear=False)
    root, ledger, store = world(tmp_path, fake)
    first, _ = spawn.plan(ledger, {"sender": 1}, census=fake.census, store=store, reserve=True)
    spawn.raise_seat(ledger, first[0], caller=CALLER, census=fake.census, wait=0.1, poll=0.05,
                     sleep=lambda seconds: None)
    later = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)
    ledger.clock = lambda: later
    second, _ = spawn.plan(ledger, {"sender": 1}, census=fake.census, store=store, reserve=True)
    spawn.raise_seat(ledger, second[0], caller=CALLER, census=fake.census, wait=0.1, poll=0.05,
                     sleep=lambda seconds: None)
    assert len(fake.launched) == 2


@pytest.mark.parametrize("census_down", [False, True])
def test_an_old_sender_row_still_blocks_when_its_session_lives_or_cannot_be_ruled_out(tmp_path, census_down):
    import datetime as dt
    fake = FakeClaude(appear=True)   # the first sender shows in the census
    root, ledger, store = world(tmp_path, fake)
    first, _ = spawn.plan(ledger, {"sender": 1}, census=fake.census, store=store, reserve=True)
    spawn.raise_seat(ledger, first[0], caller=CALLER, census=fake.census, wait=0.1, poll=0.05,
                     sleep=lambda seconds: None)
    later = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)
    ledger.clock = lambda: later
    second = spawn.launch.seat_for(spawn.launch.main_checkout(ledger.root), ledger.posts["sender"], "sender 2")
    fake.reachable = not census_down
    with pytest.raises(spawn.SpawnRefused, match="is alive" if not census_down else "cannot be ruled out"):
        spawn.raise_seat(ledger, second, caller=CALLER, census=fake.census, wait=0.1, poll=0.05,
                         sleep=lambda seconds: None)
    assert len(fake.launched) == 1


def seat_row(ledger, name):
    return next(row for row in ledger.rows().values() if row.owner == name and row.state == "reserved")


def test_a_raised_seat_carries_its_session_id(tmp_path):
    """`claude --bg` ignores --session-id (measured on 2.1.289), so the id is learned once the seat shows in the
    census, and kept on its post row: the broker can know a seat with the census down."""
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    raised, _ = run(ledger, store, fake, {"main": 1})
    assert seat_row(ledger, "main session 1").session_id == "sid-" + raised[0].short_id


def test_a_session_id_is_not_recorded_when_the_name_is_not_one_sessions(tmp_path):
    from fleetkit import session
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    original = fake.__call__
    def twin(cmd, **kwargs):   # another session of the machine takes the same name as the seat launches
        done = original(cmd, **kwargs)
        if isinstance(cmd, list) and cmd[:2] == ["claude", "--bg"]:
            fake.sessions.append(session(cmd[cmd.index("-n") + 1], "ffffff"))
        return done
    fake.__call__ = twin
    ledger.run = twin
    run(ledger, store, fake, {"main": 1})
    assert seat_row(ledger, "main session 1").session_id == ""


def test_a_session_id_already_on_another_open_row_is_not_recorded_twice(tmp_path):
    from fleetkit import session
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    run(ledger, store, fake, {"main": 1})
    first = seat_row(ledger, "main session 1").session_id
    original = fake.__call__
    def same_id(cmd, **kwargs):   # the census names the new seat with the first seat's session id
        if isinstance(cmd, list) and cmd[:2] == ["claude", "--bg"]:
            fake.launched.append(list(cmd))
            fake.sessions.append(session(cmd[cmd.index("-n") + 1], first[len("sid-"):]))
            return subprocess.CompletedProcess(cmd, 0, "backgrounded", "")
        return original(cmd, **kwargs)
    ledger.run = same_id
    run(ledger, store, fake, {"main": 1})
    assert seat_row(ledger, "main session 2").session_id == ""


@pytest.mark.parametrize("effort, said", [({"main": "High"}, "fleet.effort.main"),
                                          ({"builder": "max"}, "builder")])
def test_an_effort_the_profile_cannot_mean_raises_no_seat_at_all(tmp_path, effort, said):
    """Review of 0.18.0, I1 and I2: the level was checked as each seat launched, so the reviewer was already up when
    the main seat's typo stopped the spawn as a plain refusal; and a key naming no post was silently ignored."""
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake, {**PROFILE, "permissions": {"mode": "auto"},
                                                 "fleet": {"effort": effort, "model": "opus"}})
    with pytest.raises(spawn.SpawnRefused, match=said) as refused:
        run(ledger, store, fake, {"main": 1, "review": 1})
    assert "nothing was raised" in str(refused.value) and not isinstance(refused.value, spawn.SpawnStopped)
    assert fake.launched == [] and not (tmp_path / "app-reviewer-1").exists()


def test_the_effort_table_takes_the_composition_alias(tmp_path):
    """`[fleet.default] review = 1` stands in the same profile; `review = "max"` beside it means the reviewer."""
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake, {**PROFILE, "permissions": {"mode": "auto"},
                                                 "fleet": {"effort": {"review": "max"}, "model": "opus"}})
    run(ledger, store, fake, {"review": 1})
    launched = fake.launched[0]
    assert launched[launched.index("--effort") + 1] == "max"


def test_a_permission_mode_the_launch_would_refuse_raises_no_seat_at_all(tmp_path):
    """The same class as the effort typo, older: a post asking a mode wider than the profile's was refused at its own
    launch, after the seats raised before it."""
    import dataclasses
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake, {**PROFILE, "permissions": {"mode": "ask"}})
    ledger.posts["main"] = dataclasses.replace(ledger.posts["main"], permission_mode="auto")
    with pytest.raises(spawn.SpawnRefused, match="nothing was raised") as refused:
        run(ledger, store, fake, {"main": 1, "review": 1})
    assert "wider than" in str(refused.value) and fake.launched == []


def test_spawn_with_no_room_raises_nothing_even_anyway(tmp_path, monkeypatch):
    from collections import namedtuple
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    monkeypatch.setattr(spawn, "disk_usage", lambda path: namedtuple("U", "total used free")(2**40, 0, 2**30))
    with pytest.raises(spawn.SpawnRefused, match=r"disk_no_room_mb.*nothing was raised"):
        spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False, anyway=True)
    assert fake.launched == []


def test_a_dry_run_with_no_room_warns(tmp_path, monkeypatch):
    from collections import namedtuple
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    monkeypatch.setattr(spawn, "disk_usage", lambda path: namedtuple("U", "total used free")(2**40, 0, 2**30))
    seats, warnings = spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False, strict=False)
    assert any("disk_no_room_mb" in line for line in warnings), warnings


def test_a_seat_held_on_a_start_up_question_is_reported_with_the_question(tmp_path):
    """Field test 2026-11-07, S3: every seat of the first raise stopped on Claude Code's "New MCP server found"
    question, and spawn said "not yet seen in the census" - nobody was told a question waited."""
    fake = FakeClaude(held_on="New MCP server found in this project: mint")
    root, ledger, store = world(tmp_path, fake)
    raised, _ = run(ledger, store, fake, {"main": 1})
    assert raised[0].short_id == "000001"
    assert raised[0].note == ("Claude Code holds it at start on a question nobody answers in the background - "
                              "«New MCP server found in this project: mint»; answer it with `claude attach 000001`, "
                              "or `flotilla retire \"main session 1\"` stops it")
    assert [row.session_id for row in ledger.rows().values()] == ["sid-000001"]


def test_a_held_seats_note_keeps_the_failed_launchs_text(tmp_path):   # review of 14c5ff8, finding 3
    fake = FakeClaude(held_on="New MCP server found in this project: mint", appear_then_fail=True)
    root, ledger, store = world(tmp_path, fake)
    raised, _ = run(ledger, store, fake, {"main": 1})
    assert "«New MCP server found in this project: mint»" in raised[0].note
    assert "`claude --bg` exited 1" in raised[0].note


def test_spawn_keeps_the_lanes_floor_and_the_handover_runs_room(tmp_path, monkeypatch):
    """Field notes 2026-11-16: a seat raised when memory looked free left the lane no room for the project's runs
    above the line where Claude Code stops idle sessions' runs. The bar is the higher of the two floors, after a
    seat and the handover run's measured peak."""
    from flotilla.lane import machine
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    monkeypatch.setattr(machine, "floor_here", lambda profile: 2150)
    monkeypatch.setattr(spawn, "_run_mb", lambda ledger: 0)
    monkeypatch.setattr(spawn, "available_mb", lambda: 3000)   # 3000 - 800 = 2200: over both floors
    assert spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)[0]
    monkeypatch.setattr(spawn, "available_mb", lambda: 2900)   # 2100: over the fleet's 2000, under the lane's 2150
    with pytest.raises(spawn.SpawnRefused, match=r"2100 MB, under the lane's 2150 MB floor.*Claude Code"):
        spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)
    monkeypatch.setattr(spawn, "_run_mb", lambda ledger: 1500)
    monkeypatch.setattr(spawn, "available_mb", lambda: 4000)   # 4000 - 800 - 1500 = 1700
    with pytest.raises(spawn.SpawnRefused, match=r"handover run at 1500 MB.*1700 MB"):
        spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)
    ledger.profile = {**ledger.profile, "fleet": {**(ledger.profile.get("fleet") or {}), "memory_floor_mb": 0}}
    assert spawn.plan(ledger, {"main": 1}, census=fake.census, store=store, reserve=False)[0]   # 0: not asked


def test_the_handover_runs_peak_is_read_as_the_sizing_reads_it(tmp_path, monkeypatch):
    from flotilla.fleet import sizing
    fake = FakeClaude()
    root, ledger, store = world(tmp_path, fake)
    monkeypatch.setattr(sizing, "handover_cost", lambda *a, **kw: (30.0, 1234, ""))
    assert spawn._run_mb(ledger) == 1234
    monkeypatch.setattr(sizing, "handover_cost", lambda *a, **kw: (None, None, "never"))
    assert spawn._run_mb(ledger) == 0
