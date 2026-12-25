import io
from contextlib import redirect_stdout

import pytest

from flotilla import cli
from flotilla.onboard.tomlw import render_toml
from flotilla.posts import install_templates
from ledgerkit import commit, git, repo_with_origin

PROFILE = {"schema": 1, "trunk": {"branch": "main"}, "flow": {"mode": "pr"}, "review": {"depth": "every"},
           "permissions": {"mode": "auto"}, "fleet": {"default": {"main": 1, "review": 1}, "model": "opus"}}


@pytest.fixture(autouse=True)
def ready_checkout(monkeypatch):
    """Never ask the real `claude plugin list` or read ~/.claude.json here: on a machine where claude never ran,
    that call creates Claude Code's own files. The setup checks are tested in test_claude_state.py."""
    from flotilla.core import claude_state
    from flotilla.fleet import plugins
    monkeypatch.setattr(claude_state, "setup_problems", lambda main, **kw: ([], []))
    monkeypatch.setattr(plugins, "listing", lambda run, cwd, **kw: [])


def run_cli(*args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(list(args))
    return code, out.getvalue()


def onboarded(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOTILLA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FLOTILLA_NO_CENSUS", "1")
    root = repo_with_origin(tmp_path)
    (root / ".flotilla").mkdir()
    (root / ".flotilla" / "project.toml").write_text(render_toml(PROFILE), encoding="utf-8")
    install_templates(root)
    git(root, "add", ".flotilla")
    commit(root, "onboard")
    git(root, "push", "-q", "origin", "main")
    return root


def test_dry_run_without_the_census_warns(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    code, out = run_cli("spawn", "--default", "--dry-run", "--root", str(root))
    assert code == 0
    assert "census: unknown" in out and "names may collide" in out
    assert "review session 1" in out and "main session 1" in out
    assert "--permission-mode auto" in out and "fleet/reviewer-1" in out
    assert not (tmp_path / "app-reviewer-1").exists()


def test_spawn_needs_a_composition_and_refuses_both_kinds_at_once(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    code, out = run_cli("spawn", "--dry-run", "--root", str(root))
    assert code == 2 and "name a composition" in out
    code, out = run_cli("spawn", "--default", "-r", "1", "--dry-run", "--root", str(root))
    assert code == 2 and "either --default, --fill, --recommended or counts" in out


def test_spawn_without_the_census_refuses_to_launch(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    code, out = run_cli("spawn", "-M", "1", "--root", str(root))
    assert code == 2 and "census" in out


def test_the_fleet_is_listed_even_when_the_census_is_unknown(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    code, out = run_cli("fleet", "--root", str(root))
    assert code == 0 and "no post rows" in out


def test_retire_of_an_unknown_name_is_refused(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    code, out = run_cli("retire", "main session 7", "--root", str(root))
    assert code == 2 and "no post row for `main session 7`" in out


def test_a_custom_count_is_given_by_post_name(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    code, out = run_cli("spawn", "--post", "minor=2", "--dry-run", "--root", str(root))
    assert code == 0 and "minor session 1" in out and "minor session 2" in out
    code, out = run_cli("spawn", "--post", "minor", "--dry-run", "--root", str(root))
    assert code == 2 and "NAME=N" in out


def test_fleet_down_without_the_census_refuses_and_stops_nothing(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    code, out = run_cli("fleet", "down", "--root", str(root))
    assert code == 2 and "nothing was stopped or released" in out


def test_fleet_down_inside_an_unidentified_claude_session_refuses(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [])
    code, out = run_cli("fleet", "down", "--root", str(root))
    assert code == 2 and "cannot tell which session runs this" in out


def test_a_dry_run_says_where_the_numbering_continues_from(tmp_path, monkeypatch):
    from flotilla.core import claude_state
    from fleetkit import session
    root = onboarded(tmp_path, monkeypatch)
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [session("review session 37", "abc123")])
    monkeypatch.setattr(claude_state, "setup_problems", lambda main, **kw: ([], []))
    code, out = run_cli("spawn", "--dry-run", "--post", "reviewer=1", "--root", str(root))
    assert code == 0 and "review session 38" in out
    assert "note: reviewer numbering continues after review session 37 (alive on this machine" in out


def plugin_listing(tmp_path, monkeypatch, entries):
    from flotilla.fleet import plugins
    asked = []

    def listing(run, cwd, **kw):
        asked.append(str(cwd))
        return entries
    monkeypatch.setattr(plugins, "listing", listing)
    return asked


def mcp_entry(tmp_path, plugin_id):
    folder = tmp_path / "plugin-cache" / plugin_id.split("@")[0]
    folder.mkdir(parents=True)
    (folder / ".mcp.json").write_text('{"s": {"command": "s"}}', encoding="utf-8")
    return {"id": plugin_id, "scope": "user", "enabled": True, "installPath": str(folder)}


def seat_block(out, name):
    """The lines a dry run prints for one seat: its heading and the indented lines under it."""
    lines = out.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(name + "  "))
    block = [lines[start]]
    for line in lines[start + 1:]:
        if not line.startswith("    "):
            break
        block.append(line)
    return "\n".join(block)


def test_a_dry_run_names_the_plugins_each_seat_turns_off(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    asked = plugin_listing(tmp_path, monkeypatch, [mcp_entry(tmp_path, "playwright@claude-plugins-official"),
                                                   mcp_entry(tmp_path, "serena@official")])
    code, out = run_cli("spawn", "--dry-run", "--post", "reviewer=1", "--post", "judge=1", "--root", str(root))
    assert code == 0, out
    assert "turns off: playwright@claude-plugins-official, serena@official" in seat_block(out, "review session 1")
    assert "turns off: serena@official" in seat_block(out, "acceptance judge 1")
    assert asked == [str(root.resolve())]


def test_a_judge_post_without_plugins_shows_its_browser_turned_off(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    judge = root / ".flotilla" / "posts" / "judge.md"
    judge.write_text(judge.read_text(encoding="utf-8").replace("plugins: [playwright@claude-plugins-official]\n", ""),
                     encoding="utf-8")
    git(root, "add", ".flotilla")
    commit(root, "the judge keeps no plugin")
    git(root, "push", "-q", "origin", "main")   # the rules that count are trunk's
    plugin_listing(tmp_path, monkeypatch, [mcp_entry(tmp_path, "playwright@claude-plugins-official")])
    code, out = run_cli("spawn", "--dry-run", "--post", "judge=1", "--root", str(root))
    assert code == 0, out
    assert "turns off: playwright@claude-plugins-official" in seat_block(out, "acceptance judge 1")


def test_a_dry_run_says_when_the_plugin_set_cannot_be_narrowed(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    plugin_listing(tmp_path, monkeypatch, None)
    code, out = run_cli("spawn", "--dry-run", "--post", "reviewer=1", "--root", str(root))
    assert code == 0, out
    assert "turns off: unknown" in seat_block(out, "review session 1")
    assert "warning:" in out and "plugin set not narrowed" in out


def test_the_fleet_names_a_stranger_in_a_seat_tree(tmp_path, monkeypatch):
    import dataclasses
    from fleetkit import FakeClaude, session
    from flotilla.fleet import spawn
    from flotilla.ledger.commands import open_ledger
    from flotilla.core.storage import LocalLogStore
    root = onboarded(tmp_path, monkeypatch)
    fake = FakeClaude()
    ledger = open_ledger(root)
    ledger.run = fake
    raised, _ = spawn.spawn(ledger, {"main": 1}, census=fake.census, store=LocalLogStore(tmp_path / "names"),
                            caller="test", wait=0.1, poll=0.05, sleep=lambda s: None)
    tree = raised[0].seat.tree
    stranger = dataclasses.replace(session(f"{tree.name}-3", "ffffff"), cwd=str(tree / "src"))
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: fake.census() + [stranger])
    code, out = run_cli("fleet", "--root", str(root))
    assert code == 0, out
    assert f"{tree.name}-3  not a fleet session (started in {tree}): most often a seat's subagent or fork" in out
    assert "nothing to do" in out and "second writer" in out
    assert out.count("main session 1") == 1
    assert "model opus" in out   # fleet model design 5.1: the census of seats names each seat's model


def _a_session(name, cwd):
    from flotilla.core.census import Session
    return Session(name=name, session_id=f"sid-{name}", kind="background", pid=None, short_id=name[-6:], status=None,
                   state="idle", cwd=str(cwd), started_at_ms=None)


def test_lead_reserves_the_orchestrators_name_for_the_persons_session(tmp_path, monkeypatch):
    """Review of 0.5.0, I3: the name the person typed with /rename came from a dry run, which reserves nothing, so a
    later spawn could issue the same `orchestrator N` again and two sessions' records would read as one."""
    root = onboarded(tmp_path, monkeypatch)
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [])
    monkeypatch.setattr("flotilla.core.caller.person_refusal", lambda what: "")
    code, out = run_cli("spawn", "--lead", "--root", str(root))
    assert code == 0 and "/rename orchestrator 1" in out and "spawn --fill" in out
    code, out = run_cli("spawn", "--dry-run", "-o", "1", "--root", str(root))
    assert code == 0 and "orchestrator 2" in out and "orchestrator 1 " not in out


def test_lead_is_the_persons(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [])
    monkeypatch.setattr("flotilla.core.caller.person_refusal",
                        lambda what: f"`main session 2` is a background session; only a person {what}")
    code, out = run_cli("spawn", "--lead", "--root", str(root))
    assert code == 2 and "background session" in out


def test_lead_takes_no_counts(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    monkeypatch.setattr("flotilla.core.caller.person_refusal", lambda what: "")
    code, out = run_cli("spawn", "--lead", "-M", "1", "--root", str(root))
    assert code == 2 and "--lead" in out


def test_fill_counts_only_this_projects_sessions(tmp_path, monkeypatch):
    """Review of 0.5.0, M3: the census is machine-wide, so another project's live reviewer stopped `--fill` from
    raising this project's."""
    root = onboarded(tmp_path, monkeypatch)
    elsewhere = tmp_path / "another-project"
    elsewhere.mkdir()
    monkeypatch.setattr("flotilla.fleet.commands.census",
                        lambda: [_a_session("review session 4", elsewhere), _a_session("main session 3", root)])
    code, out = run_cli("spawn", "--fill", "--dry-run", "--root", str(root))
    assert code == 0 and "(reviewer)" in out and "(main)" not in out


def test_fleet_clean_previews_then_removes_what_is_sure(tmp_path, monkeypatch):
    """Decision 206: a sweep for what forced stops and older fleets left; it shows its plan unless told --yes."""
    root = onboarded(tmp_path, monkeypatch)
    tree = tmp_path / "app-main-9"
    git(root, "worktree", "add", "-q", "-b", "fleet/main-9", str(tree))
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [])
    code, out = run_cli("fleet", "clean", "--root", str(root))
    assert code == 0 and "would remove" in out and "--yes" in out and tree.exists()
    code, out = run_cli("fleet", "clean", "--yes", "--root", str(root))
    assert code == 0 and "removed" in out and not tree.exists()


def test_fleet_clean_needs_the_census(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    code, out = run_cli("fleet", "clean", "--yes", "--root", str(root))
    assert code == 2 and "census" in out


def roomy(monkeypatch):
    from flotilla.core import resources
    monkeypatch.setattr(resources, "memory_mb", lambda **kw: (64_000, ""))
    monkeypatch.setattr(resources, "free_disk_mb", lambda path: 500_000)

    def never(*a, **kw):
        raise AssertionError("fleet size must raise nothing")
    monkeypatch.setattr("flotilla.fleet.spawn.spawn", never)
    monkeypatch.setattr("flotilla.fleet.launch.launch", never, raising=False)


def test_fleet_size_prints_the_recommendation_and_its_cap(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    roomy(monkeypatch)
    code, out = run_cli("fleet", "size", "--root", str(root))
    assert code == 0, out
    assert out.startswith("recommended: orchestrator 1 (who leads is unknown: the census could not be read), main 1")
    assert "limited by backlog" in out and "code: not measured in this version" in out


def test_fleet_size_json_and_named_tasks_move_the_backlog_cap(tmp_path, monkeypatch):
    import json
    root = onboarded(tmp_path, monkeypatch)
    roomy(monkeypatch)
    code, out = run_cli("fleet", "size", "--json", "--tasks", "4", "--root", str(root))
    assert code == 0, out
    data = json.loads(out)
    assert {"counts", "caps", "binding", "authors", "lines", "raise_nothing"} <= set(data)
    assert data["caps"]["backlog"] == 4 and data["counts"]["main"] == 4


def test_fleet_size_reads_a_tasks_file(tmp_path, monkeypatch):
    import json
    root = onboarded(tmp_path, monkeypatch)
    roomy(monkeypatch)
    tasks = tmp_path / "tasks.txt"
    tasks.write_text("one\ntwo\n[minor] three\n")
    code, out = run_cli("fleet", "size", "--json", "--tasks-file", str(tasks), "--root", str(root))
    data = json.loads(out)
    assert (data["counts"]["main"], data["counts"]["minor"]) == (2, 1)


def test_spawn_recommended_plans_the_recommendation_beside_the_posts_held(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    roomy(monkeypatch)
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [])
    code, out = run_cli("spawn", "--recommended", "--tasks", "2", "--dry-run", "--root", str(root))
    assert code == 0, out
    assert "recommended: orchestrator 1 (nobody leads yet" in out and ", main 2," in out
    assert "main session 1" in out and "main session 2" in out and "review session 1" in out
    assert "sender session 1" in out or "sender" in out
    assert "orchestrator session" not in out.split("recommended:")[1].split("\n", 1)[1]
    assert "dry run: 4 session(s) planned" in out


def test_spawn_recommended_takes_no_counts_beside_it(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    roomy(monkeypatch)
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [])   # so only the mix can refuse it
    code, out = run_cli("spawn", "--recommended", "-M", "1", "--dry-run", "--root", str(root))
    assert code == 2 and "--recommended or counts, not more than one" in out


def test_spawn_recommended_without_the_census_refuses(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    roomy(monkeypatch)
    code, out = run_cli("spawn", "--recommended", "--dry-run", "--root", str(root))
    assert code == 2 and "census" in out


def test_spawn_recommended_with_no_room_refuses_unless_anyway(tmp_path, monkeypatch):
    from flotilla.core import resources
    root = onboarded(tmp_path, monkeypatch)
    roomy(monkeypatch)
    monkeypatch.setattr(resources, "memory_mb", lambda **kw: (2100, ""))
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [])
    code, out = run_cli("spawn", "--recommended", "--dry-run", "--root", str(root))
    assert code == 2 and "raise nothing now" in out
    code, out = run_cli("spawn", "--recommended", "--dry-run", "--anyway", "--root", str(root))
    assert code == 0 and "dry run:" in out


def test_spawn_recommended_with_memory_unknown_refuses_unless_anyway(tmp_path, monkeypatch):
    """Review of 0.7.14 (security): with free memory unknown nothing measured the fleet against the machine, and
    the seat-memory check also passes on unknown."""
    from flotilla.core import resources
    root = onboarded(tmp_path, monkeypatch)
    roomy(monkeypatch)
    monkeypatch.setattr(resources, "memory_mb", lambda **kw: (None, ""))
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [])
    code, out = run_cli("spawn", "--recommended", "--dry-run", "--root", str(root))
    assert code == 2 and "free memory" in out and "--anyway" in out
    code, out = run_cli("spawn", "--recommended", "--dry-run", "--anyway", "--root", str(root))
    assert code == 0 and "dry run:" in out


def test_fleet_size_counts_a_background_orchestrator_as_a_seat(tmp_path, monkeypatch):
    import dataclasses
    import json
    root = onboarded(tmp_path, monkeypatch)
    roomy(monkeypatch)
    lead = _a_session("orchestrator 1", root)
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [lead])
    code, out = run_cli("fleet", "size", "--root", str(root))
    assert code == 0 and "orchestrator 1 (background)" in out, out
    person = dataclasses.replace(lead, kind="interactive")
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [person])
    code, out = run_cli("fleet", "size", "--root", str(root))
    assert "orchestrator 1 (this session)" in out, out
    # a running background orchestrator already holds its memory: it counts back in, as every live seat does
    from flotilla.core import resources
    monkeypatch.setattr(resources, "memory_mb", lambda **kw: (9000, ""))
    caps = {}
    for kind in ("interactive", "background"):
        monkeypatch.setattr("flotilla.fleet.commands.census", lambda k=kind: [dataclasses.replace(lead, kind=k)])
        code, out = run_cli("fleet", "size", "--json", "--tasks", "50", "--root", str(root))
        caps[kind] = json.loads(out)["caps"]["memory"]
    assert caps["interactive"] == caps["background"], caps


def test_fleet_size_names_a_container_limit(tmp_path, monkeypatch):
    from flotilla.core import resources
    root = onboarded(tmp_path, monkeypatch)
    roomy(monkeypatch)
    monkeypatch.setattr(resources, "memory_mb", lambda **kw: (3000, "the memory limit of 4096 MB on cgroup /x"))
    code, out = run_cli("fleet", "size", "--root", str(root))
    assert "3000 MB free" in out and "the memory limit of 4096 MB on cgroup /x" in out, out


def _with_effort(root, effort):
    profile = {**PROFILE, "fleet": {**PROFILE["fleet"], "effort": effort}}
    (root / ".flotilla" / "project.toml").write_text(render_toml(profile), encoding="utf-8")
    git(root, "add", ".flotilla")
    commit(root, "efforts")
    git(root, "push", "-q", "origin", "main")   # the rules that count are trunk's


def test_a_dry_run_shows_the_effort_each_seat_runs_at(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    _with_effort(root, {"reviewer": "max"})
    code, out = run_cli("spawn", "--default", "--dry-run", "--root", str(root))
    assert code == 0, out
    assert "--effort max" in seat_block(out, "review session 1")
    assert "--effort" not in seat_block(out, "main session 1")


def test_an_effort_claude_code_does_not_take_is_named_before_any_seat(tmp_path, monkeypatch):
    """A real spawn computes the same command before it cuts a tree (`raise_seat`); the dry run shows the refusal."""
    root = onboarded(tmp_path, monkeypatch)
    _with_effort(root, {"reviewer": "hight"})
    code, out = run_cli("spawn", "--post", "reviewer=1", "--dry-run", "--root", str(root))
    assert code == 2 and "fleet.effort.reviewer" in out
    assert not (tmp_path / "app-reviewer-1").exists()


def held_world(tmp_path, monkeypatch, counts=None):
    """A project with one seat Claude Code holds on a start-up question, where every command's ledger runs the fake
    `claude` (review of bedb2a3: the commands' wiring was guarded only for `fleet`)."""
    from fleetkit import FakeClaude
    from flotilla.core.storage import LocalLogStore
    from flotilla.fleet import spawn
    from flotilla.ledger.commands import open_ledger
    root = onboarded(tmp_path, monkeypatch)
    fake = FakeClaude(held_on="New MCP server found in this project: mint")
    ledger = open_ledger(root)
    ledger.run = fake
    spawn.spawn(ledger, counts or {"main": 1}, census=fake.census, store=LocalLogStore(tmp_path / "names"),
                caller="test", wait=0.1, poll=0.05, sleep=lambda s: None)

    def opened(path, *args, **kwargs):
        found = open_ledger(path, *args, **kwargs)
        found.run = fake
        return found
    monkeypatch.setattr("flotilla.fleet.commands.open_ledger", opened)
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [s for s in fake.sessions if s.held_on is None])
    monkeypatch.setattr("flotilla.core.census.held_at_start",
                        lambda names, **kw: [s for s in fake.sessions if s.held_on is not None and s.name in names])
    monkeypatch.delenv("CLAUDECODE", raising=False)
    return root, fake


@pytest.mark.parametrize("command", [("fleet", "down"), ("retire", "main session 1")])
def test_down_and_retire_stop_a_seat_held_on_a_start_up_question(tmp_path, monkeypatch, command):
    root, fake = held_world(tmp_path, monkeypatch)
    code, out = run_cli(*command, "--root", str(root))
    assert fake.stopped == ["000001"] and "retired main session 1 (stopped 000001)" in out, out


def test_the_fleet_names_a_seat_held_on_a_start_up_question(tmp_path, monkeypatch):   # field test 2026-11-07, S3
    from fleetkit import FakeClaude
    from flotilla.fleet import spawn
    from flotilla.ledger.commands import open_ledger
    from flotilla.core.storage import LocalLogStore
    root = onboarded(tmp_path, monkeypatch)
    fake = FakeClaude(held_on="New MCP server found in this project: mint")
    ledger = open_ledger(root)
    ledger.run = fake
    spawn.spawn(ledger, {"main": 1}, census=fake.census, store=LocalLogStore(tmp_path / "names"), caller="test",
                wait=0.1, poll=0.05, sleep=lambda s: None)
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [])
    monkeypatch.setattr("flotilla.core.census.held_at_start",
                        lambda names, **kw: [s for s in fake.sessions if s.name in names])
    code, out = run_cli("fleet", "--root", str(root))
    assert code == 0, out
    assert ("main session 1  (main)  has not started: Claude Code holds it at start on a question nobody answers in "
            "the background - «New MCP server found in this project: mint»; answer it with `claude attach 000001`, "
            "or `flotilla retire \"main session 1\"` stops it") in out


def test_spawn_says_the_start_up_question_a_new_seat_is_held_on(tmp_path, monkeypatch):   # review of bedb2a3
    root, fake = held_world(tmp_path, monkeypatch)
    code, out = run_cli("spawn", "-M", "1", "--root", str(root))
    assert "main session 2" in out and "Claude Code holds it at start on a question nobody answers in the " \
           "background - «New MCP server found in this project: mint»" in out, out


def test_fill_counts_a_seat_held_on_a_start_up_question_as_raised(tmp_path, monkeypatch):
    """Review of 14c5ff8, finding 1: `--fill` read the held `main session 1` as missing and raised `main session 2`
    beside it - in the field every seat was held, so each --fill would have added more held seats."""
    root, fake = held_world(tmp_path, monkeypatch)
    code, out = run_cli("spawn", "--fill", "--dry-run", "--root", str(root))
    assert code == 0, out
    assert "review session 1" in out and "main session 2" not in out, out


def test_lead_names_a_held_orchestrator_and_how_to_answer_it(tmp_path, monkeypatch):   # review of 3f5bd79
    root, fake = held_world(tmp_path, monkeypatch, counts={"orchestrator": 1})
    monkeypatch.setattr("flotilla.core.caller.person_refusal", lambda what: "")
    code, out = run_cli("spawn", "--lead", "--root", str(root))
    assert code == 2 and "orchestrator 1 already leads" in out and "`claude attach 000001` answers it" in out, out


def test_a_dry_run_reads_a_held_sender_as_holding_its_one_copy(tmp_path, monkeypatch):   # review of 3f5bd79
    """The dry run planned a second sender beside a held one, which the real spawn refuses."""
    root, fake = held_world(tmp_path, monkeypatch, counts={"sender": 1})
    code, out = run_cli("spawn", "-s", "1", "--dry-run", "--root", str(root))
    assert code == 2 and "writes one-copy resources" in out and "alive here: sender 1" in out, out


def _with_model(root, value):
    profile = {**PROFILE, "fleet": {**PROFILE["fleet"], "model": value}}
    (root / ".flotilla" / "project.toml").write_text(render_toml(profile), encoding="utf-8")
    git(root, "add", ".flotilla")
    commit(root, "model")
    git(root, "push", "-q", "origin", "main")


@pytest.mark.parametrize("word", ["one", "reviewer-strongest", ""])
def test_spawn_refuses_while_the_fleets_model_is_not_named(tmp_path, monkeypatch, word):
    """Fleet model design 5.1: a fleet once ran for hours on a model Claude Code had saved for one task."""
    root = onboarded(tmp_path, monkeypatch)
    _with_model(root, word)
    code, out = run_cli("spawn", "--default", "--dry-run", "--root", str(root))
    assert code == 2 and "! flotilla fleet model <name>" in out, out
    assert "no longer lets the fleet inherit" in out   # the owed decision's own words (fleet model design 5.2)
    assert "main session 1" not in out


def test_a_dry_run_prints_the_launch_with_its_model(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch)
    code, out = run_cli("spawn", "--default", "--dry-run", "--root", str(root))
    assert code == 0, out
    assert "model: opus (from profile)" in out
    block = seat_block(out, "main session 1")
    assert "--model opus" in block and "--append-system-prompt '<...>'" in block


def test_the_persons_note_answers_until_trunk_names_a_model(tmp_path, monkeypatch):
    import datetime as dt
    from flotilla.fleet import model
    root = onboarded(tmp_path, monkeypatch)
    _with_model(root, "one")
    model.write_note(tmp_path / "state", root, "sonnet", replaced="one", now=dt.datetime.now(dt.timezone.utc))
    code, out = run_cli("spawn", "--default", "--dry-run", "--root", str(root))
    assert code == 0, out
    assert "model: sonnet (from local note (not on trunk yet))" in out
    assert "--model sonnet" in seat_block(out, "main session 1")


def _limited_world(tmp_path, monkeypatch, scope):
    """A live seat whose `StopFailure` hook recorded a usage limit of `scope`; the fleet runs on opus."""
    from flotilla.core import paths
    from flotilla.fleet import limits
    root = onboarded(tmp_path, monkeypatch)
    seat = _a_session("review session 1", root)
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [seat])
    limits.record(paths.state_dir(), limits.Limit(seat.session_id, "2026-11-13T17:05:00+00:00",
                                                  "2099-11-18T18:00:00+00:00", scope, "2099-11-18T18:00:00+00:00"))
    return root


def test_spawn_refused_on_limited_model(tmp_path, monkeypatch):
    """Fleet model design 5.6: the 2026-11-13 orchestrator replaced limited seats on the same model, and the new
    seats stopped at once. A seat on the limited model is refused, with the ways past it named."""
    root = _limited_world(tmp_path, monkeypatch, "model:opus")
    code, out = run_cli("spawn", "-M", "1", "--root", str(root))
    assert code == 2 and "review session 1 stopped on the opus model's limit" in out, out
    assert "it lifts at 2099-11-18 18:00 UTC" in out and "`! flotilla fleet model <name>`" in out
    assert "message it" in out and not (tmp_path / "app-main-1").exists()
    code, out = run_cli("spawn", "-M", "1", "--dry-run", "--root", str(root))
    assert code == 0 and "warning: a launch now is refused: review session 1 stopped on the opus" in out


def test_a_limit_on_another_model_refuses_nothing(tmp_path, monkeypatch):
    root = _limited_world(tmp_path, monkeypatch, "model:fable")
    code, out = run_cli("spawn", "-M", "1", "--dry-run", "--root", str(root))
    assert code == 0 and "refused" not in out and "stopped on" not in out, out


def test_spawn_refused_on_account_limit(tmp_path, monkeypatch):
    root = _limited_world(tmp_path, monkeypatch, "account")
    code, out = run_cli("spawn", "-M", "1", "--root", str(root))
    assert code == 2 and "the account's session or weekly limit, every model" in out, out
    assert "would stop at once on any model" in out and "`--anyway` raises the seat all the same" in out
    assert not (tmp_path / "app-main-1").exists()


def test_spawn_anyway_passes_a_limit_and_says_so(tmp_path, monkeypatch):
    from flotilla.fleet import spawn
    root = _limited_world(tmp_path, monkeypatch, "account")
    raised = []

    def raise_seat(ledger, seat, **kwargs):
        raised.append(seat.name)
        raise spawn.SpawnRefused("a double: nothing is launched")
    monkeypatch.setattr(spawn, "raise_seat", raise_seat)
    code, out = run_cli("spawn", "-M", "1", "--anyway", "--root", str(root))
    assert "warning: raised under --anyway: review session 1 stopped on the account's" in out, out
    assert raised == ["main session 1"], out   # past the limit, as far as the launch


def test_spawn_warns_on_unknown_scope(tmp_path, monkeypatch):
    root = _limited_world(tmp_path, monkeypatch, "unknown")
    code, out = run_cli("spawn", "-M", "1", "--dry-run", "--root", str(root))
    assert code == 0 and "warning: review session 1 stopped on a rate limit Claude Code did not name" in out, out
    assert "refused" not in out


def _borrow_world(tmp_path, monkeypatch, caller_name="orchestrator 1", person=""):
    """A fleet on opus; the call comes from `caller_name` (None: no session), and the person check answers
    `person` ("" for a person)."""
    root = onboarded(tmp_path, monkeypatch)
    me = _a_session(caller_name, root) if caller_name else None
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [me] if me else [])
    monkeypatch.setattr("flotilla.fleet.commands.calling_session", lambda sessions: me)
    monkeypatch.setattr("flotilla.core.caller.person_refusal", lambda what: person and f"{person}; only a person {what}")
    monkeypatch.setattr("flotilla.fleet.borrow.cap_warning", lambda run: "")   # asks the installed Claude Code
    return root


def test_model_needs_for(tmp_path, monkeypatch):
    """Fleet model design 5.3: a costlier model is lent to one task, named."""
    root = _borrow_world(tmp_path, monkeypatch)
    code, out = run_cli("spawn", "main", "--model", "fable", "--task", "look", "--dry-run", "--root", str(root))
    assert code == 2 and "name it with --for" in out, out
    code, out = run_cli("spawn", "--model", "fable", "--for", "q", "--task", "look", "--root", str(root))
    assert code == 2 and "one at a time" in out, out
    code, out = run_cli("spawn", "main", "-M", "1", "--model", "fable", "--for", "q", "--task", "l", "--root", str(root))
    assert code == 2 and "raised alone" in out, out


def test_borrow_refused_to_non_orchestrator(tmp_path, monkeypatch):
    root = _borrow_world(tmp_path, monkeypatch, caller_name="main session 2",
                         person="`main session 2` is a background session")
    code, out = run_cli("spawn", "main", "--model", "fable", "--for", "q", "--task", "look", "--dry-run",
                        "--root", str(root))
    assert code == 2 and "the orchestrator's move, or the person's" in out and "background session" in out, out


def test_the_person_and_the_orchestrator_may_borrow(tmp_path, monkeypatch):
    root = _borrow_world(tmp_path, monkeypatch, caller_name=None)
    code, out = run_cli("spawn", "main", "--model", "fable", "--for", "why the cache misses", "--task", "look",
                        "--dry-run", "--root", str(root))
    assert code == 0 and "raised by the person" in out, out
    block = seat_block(out, "main session 1")
    assert "cut from trunk" in block and "--model fable" in block and "--settings '<...>'" in block


def test_a_borrow_on_a_limited_model_is_refused(tmp_path, monkeypatch):
    from flotilla.core import paths
    from flotilla.fleet import limits
    root = _borrow_world(tmp_path, monkeypatch)
    seat = _a_session("review session 1", root)
    me = _a_session("orchestrator 1", root)
    monkeypatch.setattr("flotilla.fleet.commands.census", lambda: [me, seat])
    limits.record(paths.state_dir(), limits.Limit(seat.session_id, "2026-11-13T17:05:00+00:00",
                                                  "2099-11-18T18:00:00+00:00", "model:fable",
                                                  "2099-11-18T18:00:00+00:00"))
    code, out = run_cli("spawn", "main", "--model", "fable", "--for", "q", "--task", "look", "--root", str(root))
    assert code == 2 and "fable" in out and "stopped on" in out, out
    code, out = run_cli("spawn", "main", "--model", "sonnet", "--for", "q", "--task", "look", "--dry-run",
                        "--root", str(root))
    assert code == 0 and "stopped on" not in out, out


def test_the_fleet_distinguishes_a_recorded_window_from_a_direct_reserve(tmp_path, monkeypatch):
    from fleetkit import FakeClaude
    from flotilla.fleet import spawn
    from flotilla.ledger.commands import open_ledger
    from flotilla.core.storage import LocalLogStore
    root = onboarded(tmp_path, monkeypatch)
    fake = FakeClaude()
    ledger = open_ledger(root)
    ledger.run = fake
    spawn.spawn(ledger, {"main": 1}, census=fake.census, store=LocalLogStore(tmp_path / "names"), caller="test",
                wait=0.1, poll=0.05, sleep=lambda s: None)
    monkeypatch.setattr("flotilla.fleet.commands.census", fake.census)
    code, out = run_cli("fleet", "--root", str(root))
    assert code == 0 and "model opus, compacts near 200k" in out
    code, out = run_cli("work", "reserve", "fleet/main-2", "--tree", str(tmp_path / "app-main-2"),
                        "--root", str(root), "--as", "main session 2")
    assert code == 0, out
    code, out = run_cli("fleet", "--root", str(root))
    assert code == 0 and "raised before compaction windows" not in out
    assert "window not recorded" in next(line for line in out.splitlines() if line.startswith("main session 2 "))


@pytest.mark.parametrize("borrowed, window, expected", [
    (False, 321_000, "compacts near 321k"),
    (True, 275_000, "compacts near 275k"),
    (True, "off", "compacts at Claude Code's default"),
])
def test_spawn_table_shows_the_launched_window(tmp_path, monkeypatch, borrowed, window, expected):
    import dataclasses
    import json
    from fleetkit import FakeClaude
    from flotilla.fleet import commands
    root = _borrow_world(tmp_path, monkeypatch, caller_name=None)
    fake = FakeClaude()
    ledger = commands.open_ledger(root)
    ledger.run = fake
    ledger.posts["main"] = dataclasses.replace(ledger.posts["main"], compact_window=window)
    monkeypatch.setattr(commands, "open_ledger", lambda root: ledger)
    monkeypatch.setattr(commands, "census", fake.census)
    args = ["main", "--model", "fable", "--for", "q", "--task", "look"] if borrowed else ["-M", "1"]
    code, out = run_cli("spawn", *args, "--root", str(root))
    assert code == 0, out
    command, = fake.launched
    settings = json.loads(command[command.index("--settings") + 1]) if "--settings" in command else {}
    assert settings.get("autoCompactWindow") == (None if window == "off" else window)
    line, = [line for line in out.splitlines() if "claude attach" in line]
    assert "main session 1" in line and expected in line
