import io
import json
import re
import sys
from contextlib import redirect_stdout

import pytest

from flotilla import cli
from flotilla.onboard.tomlw import render_toml
from flotilla.posts import TEMPLATE_DIR, install_templates
from ledgerkit import commit, git, merge, repo_with_origin

GREEN = f"{sys.executable} -c \"print('1 passed')\""
CALL = re.compile(r"`flotilla ([a-z-]+)(?: ([a-z-]+))?")


def run_cli(*args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(list(args))
    return code, out.getvalue()


def subcommands(parser):
    action = next(a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction")
    return action.choices


def onboarded(tmp_path, monkeypatch, profile):
    monkeypatch.setenv("FLOTILLA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FLOTILLA_NO_CENSUS", "1")
    root = repo_with_origin(tmp_path)
    (root / ".flotilla").mkdir()
    (root / ".flotilla" / "project.toml").write_text(render_toml(profile), encoding="utf-8")
    install_templates(root)
    git(root, "add", ".flotilla")
    commit(root, "onboard")
    git(root, "push", "-q", "origin", "main")
    return root


PLAIN = {"schema": 1, "trunk": {"branch": "main"}, "flow": {"mode": "pr"}, "review": {"depth": "every"}}


def test_a_review_cycle_through_the_cli(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    tree = tmp_path / "app-main-1"
    code, out = run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")
    assert code == 0, out
    tip = commit(tree, "work", "work.txt")
    assert run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")[0] == 0
    assert run_cli("work", "take", "feat/x", "--root", str(root), "--as", "review session 1")[0] == 0
    code, out = run_cli("work", "accept", "feat/x", "--reviewed", tip[:8], "--root", str(root),
                        "--as", "review session 1")
    assert code == 0 and "accepted" in out
    code, out = run_cli("work", "show", "feat/x", "--root", str(root))
    history = out.split("history:", 1)[1].split()
    assert [word for word in history if word in ("claim", "hand", "take", "accept")] == ["claim", "hand", "take", "accept"]


def test_a_refusal_exits_2_with_the_reason(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    assert run_cli("work", "claim", "feat/x", "--root", str(root), "--as", "main session 1")[0] == 0
    code, out = run_cli("work", "accept", "feat/x", "--reviewed", "HEAD", "--root", str(root),
                        "--as", "main session 1")
    assert code == 2 and "may not `accept`" in out


def test_outside_an_onboarded_project(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOTILLA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FLOTILLA_NO_CENSUS", "1")
    root = repo_with_origin(tmp_path)
    code, out = run_cli("work", "claim", "feat/x", "--root", str(root), "--as", "main session 1")
    assert code == 2 and "not onboarded" in out


def test_receipt_then_hand(tmp_path, monkeypatch):
    profile = {**PLAIN, "tests": {"tier": [{"name": "unit", "command": GREEN, "required_for": ["handover"]}]}}
    root = onboarded(tmp_path, monkeypatch, profile)
    tree = tmp_path / "app-main-1"
    assert run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")[0] == 0
    commit(tree, "work", "work.txt")
    code, out = run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")
    assert code == 2 and "receipt run" in out
    code, out = run_cli("receipt", "run", "--purpose", "handover", "--tree", str(tree), "--no-lane")
    assert code == 0, out
    assert run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")[0] == 0


def test_a_broken_post_file_refuses_by_name(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    post = root / ".flotilla" / "posts" / "main.md"
    post.write_text(post.read_text(encoding="utf-8").replace("{n}", "", 1), encoding="utf-8")   # an unknown
    git(root, "add", ".flotilla")                                                     # move is read now (item 4)
    commit(root, "a broken post")
    git(root, "push", "-q", "origin", "main")
    code, out = run_cli("work", "claim", "feat/y", "--root", str(root), "--as", "main session 1")
    assert code == 2 and "origin/main:.flotilla/posts/main.md" in out and "name_pattern" in out


def test_every_cli_call_in_the_post_templates_exists():
    top = subcommands(cli.build_parser())
    for path in sorted(TEMPLATE_DIR.glob("*.md")):
        for command, sub in CALL.findall(path.read_text(encoding="utf-8")):
            assert command in top, f"{path.name}: `flotilla {command}`"
            if sub and command in ("work", "tree", "receipt", "onboard", "events"):
                assert sub in subcommands(top[command]), f"{path.name}: `flotilla {command} {sub}`"


def test_the_rules_come_from_trunk_not_from_the_callers_tree(tmp_path, monkeypatch):
    profile = {**PLAIN, "tests": {"tier": [{"name": "unit", "command": GREEN, "required_for": ["handover"]}]}}
    root = onboarded(tmp_path, monkeypatch, profile)
    tree = tmp_path / "app-main-1"
    assert run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")[0] == 0
    commit(tree, "work", "work.txt")
    (tree / ".flotilla" / "project.toml").write_text(render_toml(PLAIN), encoding="utf-8")   # drop the tier, uncommitted
    post = tree / ".flotilla" / "posts" / "main.md"
    post.write_text(post.read_text(encoding="utf-8").replace("may: [", "may: [accept, "), encoding="utf-8")
    code, out = run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")
    assert code == 2 and "receipt" in out


def test_the_census_switch_is_recorded_in_the_event(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    assert run_cli("work", "claim", "feat/x", "--root", str(root), "--as", "main session 1")[0] == 0
    log = next((tmp_path / "state" / "ledger").glob("*.jsonl")).read_text(encoding="utf-8")
    assert "FLOTILLA_NO_CENSUS" in log


def test_a_damaged_log_is_refused_not_a_traceback(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    assert run_cli("work", "claim", "feat/x", "--root", str(root), "--as", "main session 1")[0] == 0
    log = next((tmp_path / "state" / "ledger").glob("*.jsonl"))
    log.write_text("not json\n" + log.read_text(encoding="utf-8"), encoding="utf-8")
    code, out = run_cli("work", "show", "feat/x", "--root", str(root))
    assert code == 2 and "refused" in out


def add_event(root, name, body):
    folder = root / ".flotilla" / "events"
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(body, encoding="utf-8")
    (folder / name).chmod(0o755)


def test_event_scripts_come_from_trunk(tmp_path, monkeypatch):
    from flotilla.ledger.commands import trunk_rules
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    add_event(root, "pre-handed", "#!/bin/sh\nexit 0\n")
    assert "pre-handed" not in trunk_rules(root).events
    git(root, "add", ".flotilla")
    commit(root, "an event")
    git(root, "push", "-q", "origin", "main")
    assert trunk_rules(root).events["pre-handed"] == (b"#!/bin/sh\nexit 0\n", True)


def test_events_schema_prints_the_contract(tmp_path, monkeypatch):
    from flotilla.ledger import events
    code, out = run_cli("events", "schema")
    assert code == 0 and json.loads(out) == events.schema()


def test_events_check_names_a_broken_script_on_trunk(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    add_event(root, "pre-handed", "#!/bin/sh\nexit 3\n")
    git(root, "add", ".flotilla")
    commit(root, "a broken event")
    git(root, "push", "-q", "origin", "main")
    code, out = run_cli("events", "check", "--root", str(root))
    assert code == 1 and "broken" in out and "pre-handed" in out


def test_events_run_replays_a_script_over_a_row(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    add_event(root, "pre-handed", "#!/bin/sh\necho no ticket\nexit 2\n")
    git(root, "add", ".flotilla")
    commit(root, "a rejecting event")
    git(root, "push", "-q", "origin", "main")
    assert run_cli("work", "claim", "feat/x", "--root", str(root), "--as", "main session 1")[0] == 0
    code, out = run_cli("events", "run", "pre-handed", "--row", "feat/x", "--root", str(root))
    assert code == 2 and "rejected: no ticket" in out


DIRECT_PLAIN = {**PLAIN, "flow": {"mode": "direct"}}


def test_a_direct_push_cycle_through_the_cli(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, DIRECT_PLAIN)
    tree = tmp_path / "app-main-1"
    assert run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")[0] == 0
    tip = commit(tree, "work", "work.txt")
    assert run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")[0] == 0
    assert run_cli("work", "take", "feat/x", "--root", str(root), "--as", "review session 1")[0] == 0
    assert run_cli("work", "accept", "feat/x", "--reviewed", tip[:8], "--root", str(root),
                   "--as", "review session 1")[0] == 0
    code, out = run_cli("brief", "--root", str(root))
    assert code == 0 and "`feat/x` (accepted)" in out and "Answer yes to ship 1 row." in out
    assert run_cli("work", "queue", "feat/x", "--root", str(root), "--as", "sender 1")[0] == 0
    merge(root, "feat/x")
    assert run_cli("work", "land", "feat/x", "--root", str(root), "--as", "sender 1")[0] == 0
    code, out = run_cli("work", "ship", "feat/x", "--root", str(root), "--as", "sender 1")
    assert code == 3 and "landed, not pushed" in out
    git(root, "push", "-q", "origin", "main")
    code, out = run_cli("work", "reconcile", "--root", str(root), "--as", "sender 1")
    assert code == 0 and "shipped feat/x" in out
    assert run_cli("work", "close", "feat/x", "--root", str(root), "--as", "main session 1")[0] == 0
    code, out = run_cli("status", "--root", str(root), "--stalled", "4")
    assert code == 0 and "census: unknown" in out and "no open rows" in out and "findings: none" in out
    code, out = run_cli("metrics", "--root", str(root))
    assert code == 0 and "return rate: 0% of handovers came back" in out


def test_status_names_whose_move_it_is(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    tree = tmp_path / "app-main-1"
    assert run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")[0] == 0
    commit(tree, "work", "work.txt")
    assert run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")[0] == 0
    code, out = run_cli("status", "--root", str(root))
    assert "r1 feat/x: handed -> nobody named" in out
    assert "feat/x: nobody_named" in out


def test_a_skipped_event_must_name_a_real_event_and_say_why(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    code, out = run_cli("work", "claim", "feat/x", "--root", str(root), "--as", "main session 1",
                        "--skip-event", "pre-nonsense", "--skip-why", "x")
    assert code == 2 and "not an event name" in out
    code, out = run_cli("work", "claim", "feat/x", "--root", str(root), "--as", "main session 1",
                        "--skip-event", "pre-claimed")
    assert code == 2 and "--skip-why" in out


def test_broke_prints_the_fix_row_it_filed(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, DIRECT_PLAIN)
    tree = tmp_path / "app-main-1"
    run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")
    tip = commit(tree, "work", "work.txt")
    run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")
    run_cli("work", "take", "feat/x", "--root", str(root), "--as", "review session 1")
    run_cli("work", "accept", "feat/x", "--reviewed", tip, "--root", str(root), "--as", "review session 1")
    run_cli("work", "queue", "feat/x", "--root", str(root), "--as", "sender 1")
    merge(root, "feat/x")
    run_cli("work", "land", "feat/x", "--root", str(root), "--as", "sender 1")
    git(root, "push", "-q", "origin", "main")
    run_cli("work", "ship", "feat/x", "--root", str(root), "--as", "sender 1")
    code, out = run_cli("work", "broke", "feat/x", "--where", "Settings > Export", "--saw", "nothing happens",
                        "--root", str(root), "--as", "acceptance judge 1")
    assert code == 0 and "fix row r2 `fix/x` filed for main session 1" in out
    assert "flotilla tree switch fix/x" in out and "tree cut" not in out
    code, out = run_cli("status", "--root", str(root))
    assert "r1 feat/x: shipped -> the fix `fix/x` (main session 1)" in out   # not "nobody named" (H26b)


def test_a_session_takes_a_task_in_its_home_tree(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    home = tmp_path / "app-main-1"
    git(root, "worktree", "add", "-q", "-b", "fleet/main-1", str(home), "origin/main")
    assert run_cli("work", "reserve", "fleet/main-1", "--tree", str(home), "--root", str(root),
                   "--as", "main session 1")[0] == 0
    code, out = run_cli("tree", "switch", "feat/x", "--ref", "LIN-1", "--root", str(home), "--as", "main session 1")
    assert code == 0 and "feat/x: claimed" in out
    assert git(home, "rev-parse", "--abbrev-ref", "HEAD") == "feat/x"


def test_an_empty_branch_is_never_called_finished(tmp_path):
    from flotilla.ledger import commands, core, receipts
    from ledgerkit import actor, git, make_ledger, repo_with_origin
    root = repo_with_origin(tmp_path)
    profile = {"schema": 1, "trunk": {"branch": "main"}, "flow": {"mode": "direct"},
               "tests": {"tier": [{"name": "t", "command": "true", "required_for": ["handover"]}]}}
    ledger = make_ledger(root, tmp_path / "state", profile=profile)
    git(root, "branch", "fix/empty", "main")
    row = core.claim(ledger, actor(ledger, "main session 1"), "fix/empty")
    receipts.run_receipt(root, state=tmp_path / "state", repo_key=ledger.repo_key, purpose="handover",
                         profile=profile, timeout=60)
    assert commands._finished(ledger, row) is False


def test_a_stacked_branch_with_no_commit_of_its_own_is_not_finished(tmp_path):
    from flotilla.ledger import commands, core, receipts
    from ledgerkit import actor, branch, git, make_ledger, repo_with_origin
    root = repo_with_origin(tmp_path)
    profile = {"schema": 1, "trunk": {"branch": "main"}, "flow": {"mode": "direct"},
               "tests": {"tier": [{"name": "t", "command": "true", "required_for": ["handover"]}]}}
    ledger = make_ledger(root, tmp_path / "state", profile=profile)
    branch(root, "feat/a", "the part")
    first = core.claim(ledger, actor(ledger, "main session 1"), "feat/a")
    git(root, "branch", "feat/b", "feat/a")             # stacked on feat/a, nothing of its own yet
    second = core.claim(ledger, actor(ledger, "main session 1"), "feat/b")
    git(root, "checkout", "-q", "feat/a")
    receipts.run_receipt(root, state=tmp_path / "state", repo_key=ledger.repo_key, purpose="handover",
                         profile=profile, timeout=60)
    git(root, "checkout", "-q", "main")
    assert commands._finished(ledger, second) is False
    assert commands._finished(ledger, first) is True


def test_a_stacked_branch_stays_unfinished_when_the_part_under_it_moves_on(tmp_path):
    from flotilla.ledger import commands, core, receipts
    from ledgerkit import actor, branch, commit, git, make_ledger, repo_with_origin
    root = repo_with_origin(tmp_path)
    profile = {"schema": 1, "trunk": {"branch": "main"}, "flow": {"mode": "direct"},
               "tests": {"tier": [{"name": "t", "command": "true", "required_for": ["handover"]}]}}
    ledger = make_ledger(root, tmp_path / "state", profile=profile)
    branch(root, "feat/a", "the part")
    core.claim(ledger, actor(ledger, "main session 1"), "feat/a")
    git(root, "branch", "feat/b", "feat/a")
    second = core.claim(ledger, actor(ledger, "main session 2"), "feat/b")
    git(root, "checkout", "-q", "feat/b")
    receipts.run_receipt(root, state=tmp_path / "state", repo_key=ledger.repo_key, purpose="handover",
                         profile=profile, timeout=60)
    git(root, "checkout", "-q", "feat/a")
    commit(root, "the part's author keeps working", "more.txt")
    git(root, "checkout", "-q", "main")
    assert commands._finished(ledger, second) is False


def test_every_refusal_names_a_way_forward(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    assert run_cli("work", "claim", "feat/x", "--root", str(root), "--as", "main session 1")[0] == 0
    code, out = run_cli("work", "accept", "feat/x", "--reviewed", "HEAD", "--root", str(root),
                        "--as", "main session 1")
    last = out.rstrip().splitlines()[-1]
    assert code == 2 and last.startswith("next: ")
    assert "work wait" in last and "tell the orchestrator" in last and "git plumbing" in last



def test_a_wait_the_rules_intend_tells_the_session_it_is_no_fault(tmp_path, monkeypatch):
    """The person, 2026-10-27: a refusal by design must not read to a seat as a flotilla defect to report."""
    root = onboarded(tmp_path, monkeypatch, {**DIRECT_PLAIN, "review": {"depth": "none"}})
    for name, extra in (("feat/a", ()), ("feat/b", ("--after", "feat/a"))):
        git(root, "branch", name)
        assert run_cli("work", "claim", name, *extra, "--root", str(root), "--as", "main session 1")[0] == 0
    code, out = run_cli("work", "queue", "feat/b", "--root", str(root), "--as", "sender 1")
    lines = out.rstrip().splitlines()
    assert code == 3 and lines[0].startswith("not yet: ") and "goes after `feat/a`" in lines[0]
    assert lines[-1] == commands_module().WAITING and "defect" not in lines[0]


def test_a_not_yet_that_may_be_a_fault_does_not_say_nothing_is_wrong(tmp_path, monkeypatch):
    """gh not answering is a not-yet too, and something may well be wrong there: only a wait the rules intend
    carries the no-fault line."""
    from flotilla.ledger import commands
    from flotilla.ledger.errors import NotYet
    root = onboarded(tmp_path, monkeypatch, DIRECT_PLAIN)

    def silent(*args, **kwargs):
        raise NotYet("gh did not answer about PR #4 within 30 s; ask again")
    monkeypatch.setitem(commands.MOVES, "queue", silent)
    code, out = run_cli("work", "queue", "feat/b", "--root", str(root), "--as", "sender 1")
    assert code == 3 and out.startswith("not yet: gh did not answer") and commands.WAITING not in out


def commands_module():
    from flotilla.ledger import commands
    return commands

def test_the_way_forward_is_one_fixed_line():
    from flotilla.ledger import commands
    assert commands.STUCK.startswith("next: ")


def test_accept_prints_the_letter_for_the_sender(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    tree = tmp_path / "app-main-1"
    run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")
    tip = commit(tree, "work", "work.txt")
    run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")
    run_cli("work", "take", "feat/x", "--root", str(root), "--as", "review session 1")
    code, out = run_cli("work", "accept", "feat/x", "--reviewed", tip, "--root", str(root),
                        "--as", "review session 1")
    assert code == 0
    assert "letter for the session holding the sender post - send it with SendMessage" in out


def test_assign_prints_one_letter_for_the_reader(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    tree = tmp_path / "app-main-1"
    run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")
    commit(tree, "work", "work.txt")
    run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")
    monkeypatch.setattr("flotilla.ledger.core.Ledger.live_names", lambda self: {"review session 1"})
    code, out = run_cli("work", "assign", "feat/x", "--reader", "review session 1", "--root", str(root),
                        "--as", "orchestrator 1")
    assert code == 0 and out.count("flotilla work take feat/x") == 1
    assert "letter for review session 1" in out


def test_a_project_error_is_not_dressed_as_a_move_refusal(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOTILLA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FLOTILLA_NO_CENSUS", "1")
    root = repo_with_origin(tmp_path)
    code, out = run_cli("work", "claim", "feat/x", "--root", str(root), "--as", "main session 1")
    assert code == 2 and "next: if no move" not in out and "send this text to the orchestrator" in out


def test_a_recorded_move_survives_a_letter_that_cannot_be_computed(tmp_path, monkeypatch):
    from flotilla.ledger import letters
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    def boom(*args, **kwargs):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(letters, "changed", boom)
    code, out = run_cli("work", "claim", "feat/x", "--root", str(root), "--as", "main session 1")
    assert code == 0 and "the move is recorded; its letters could not be computed: disk on fire" in out


def test_status_prints_a_run_recorded_with_colour_codes_plain(tmp_path, monkeypatch):
    from flotilla.ledger import runs
    from flotilla.ledger.actor import resolve_actor
    from flotilla.ledger.commands import open_ledger
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    run_cli("work", "claim", "feat/x", "--root", str(root), "--as", "main session 1")
    ledger = open_ledger(root)
    runs.record_run(ledger, resolve_actor(ledger.posts, as_name="main session 1"), "feat/x", verdict="green",
                    summary="\x1b[32m12 passed\x1b[0m in 0.02s", revision="0" * 40, evidence={})
    code, out = run_cli("status", "--root", str(root))
    assert "12 passed in 0.02s" in out and "\x1b" not in out


def test_an_accepted_row_does_not_say_its_reader_is_reading(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    tree = tmp_path / "app-main-1"
    run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")
    tip = commit(tree, "work", "work.txt")
    run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")
    code, out = run_cli("work", "take", "feat/x", "--root", str(root), "--as", "review session 1")
    assert "(reading)" in out
    run_cli("work", "accept", "feat/x", "--reviewed", tip, "--root", str(root), "--as", "review session 1")
    code, out = run_cli("work", "show", "feat/x", "--root", str(root))
    assert "(reading)" not in out and "reader review session 1" in out


def test_show_says_a_row_has_no_branch_yet(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    code, out = run_cli("work", "claim", "feat/later", "--root", str(root), "--as", "main session 1")
    assert code == 0, out
    code, out = run_cli("work", "show", "feat/later", "--root", str(root))
    assert "base: no branch yet" in out and "base unknown" not in out


def _read_and_on_trunk(root, tmp_path, branch="feat/other", owner="main session 2"):
    """Another row read and accepted, then on origin's trunk: trunk moved by work the ledger accounts for."""
    tree = tmp_path / "app-main-2"
    run_cli("tree", "cut", branch, "--tree", str(tree), "--root", str(root), "--as", owner)
    tip = commit(tree, "another row's work", "other.txt")
    run_cli("work", "hand", branch, "--root", str(tree), "--as", owner)
    run_cli("work", "take", branch, "--root", str(root), "--as", "review session 1")
    code, out = run_cli("work", "accept", branch, "--reviewed", tip, "--root", str(root), "--as", "review session 1")
    assert code == 0, out
    git(root, "merge", "-q", "--ff-only", branch)
    git(root, "push", "-q", "origin", "main")
    return tip


def _rebased_after_claim(tmp_path, monkeypatch):
    """`feat/x` cut on trunk, another row read and on trunk, and the owner rebased onto it: a field test's case."""
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    tree = tmp_path / "app-main-1"
    run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")
    claimed_on = git(root, "rev-parse", "main")
    commit(tree, "work", "work.txt")
    moved_to = _read_and_on_trunk(root, tmp_path)
    git(tree, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "rebase", "-q", "origin/main")
    return root, tree, claimed_on, moved_to


def test_only_rows_moved_since_the_claim_are_asked_about_a_rebase(tmp_path, monkeypatch):
    """Review of bedca8d, A: accounting costs about five git calls a row, closed rows included; a row that last
    moved before this one's claim cannot have read what reached trunk since, so it is not asked."""
    from flotilla.ledger import batch
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    run_cli("work", "claim", "feat/old", "--root", str(root), "--as", "main session 2")
    run_cli("work", "release", "feat/old", "--why", "not needed", "--root", str(root), "--as", "main session 2")
    monkeypatch.setattr("flotilla.ledger.core.Ledger.now", lambda self: "2999-01-01T00:00:00+00:00")
    tree = tmp_path / "app-main-1"
    run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")
    commit(tree, "work", "work.txt")
    moved_to = _read_and_on_trunk(root, tmp_path)
    git(tree, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "rebase", "-q", "origin/main")
    asked = []
    real = batch.unaccounted

    def spy(ledger, rows, *args, **kwargs):
        asked.append(sorted(row.branch for row in rows.values()))
        return real(ledger, rows, *args, **kwargs)
    monkeypatch.setattr(batch, "unaccounted", spy)
    code, out = run_cli("work", "show", "feat/x", "--root", str(root))
    assert f"base {moved_to}" in out and asked == [["feat/other"]], (asked, out)


def test_work_that_reached_trunk_unread_is_not_shown_as_read(tmp_path, monkeypatch):
    """Second review of a7a44df, finding 1: the row's own commits pushed to trunk without a verdict, then another
    row on top - the base shown was the tip itself, and the reader's diff was empty."""
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    tree = tmp_path / "app-main-1"
    run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")
    claimed_on = git(root, "rev-parse", "main")
    commit(tree, "work that skips its reader", "work.txt")
    run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")
    git(root, "merge", "-q", "--ff-only", "feat/x")
    git(root, "push", "-q", "origin", "main")
    _read_and_on_trunk(root, tmp_path)
    code, out = run_cli("work", "show", "feat/x", "--root", str(root))
    assert f"base {claimed_on} |" in out and "rebased" not in out, out


def test_a_repointed_origin_ref_cannot_narrow_what_the_reader_is_shown(tmp_path, monkeypatch):
    """Security review of a7a44df: an owner that points `refs/remotes/origin/<trunk>` at a commit of its own would
    have the reader start below it, and that commit would go unread. The shown base moves only past commits another
    row's verdict accounts for."""
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    tree = tmp_path / "app-main-1"
    run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")
    claimed_on = git(root, "rev-parse", "main")
    hidden = commit(tree, "the part meant to go unread", "hidden.txt")
    git(tree, "update-ref", "refs/remotes/origin/main", hidden)
    commit(tree, "the part shown", "shown.txt")
    code, out = run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")
    assert code == 0, out
    code, out = run_cli("work", "show", "feat/x", "--root", str(root))
    assert f"base {claimed_on} |" in out and "rebased" not in out, out


def test_show_names_the_base_a_rebase_moved_the_work_onto(tmp_path, monkeypatch):
    """A field test: after the owner rebased, `work show` and the reader's letter named a base two ships old, so the
    reader's diff carried trunk's own commits, and an orchestrator corrected the reviewer by hand."""
    root, tree, claimed_on, moved_to = _rebased_after_claim(tmp_path, monkeypatch)
    code, out = run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")
    assert code == 0, out
    code, out = run_cli("work", "show", "feat/x", "--root", str(root))
    assert f"base {moved_to} (rebased from {claimed_on[:7]})" in out, out


def test_the_readers_letter_names_the_base_after_a_rebase(tmp_path, monkeypatch):
    import dataclasses
    from watchkit import sess
    root, tree, claimed_on, moved_to = _rebased_after_claim(tmp_path, monkeypatch)
    run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")
    monkeypatch.setattr("flotilla.ledger.core.Ledger.live_sessions",
                        lambda self: [dataclasses.replace(sess("review session 1"), cwd=str(root))])
    code, out = run_cli("work", "assign", "feat/x", "--reader", "review session 1", "--root", str(root),
                        "--as", "orchestrator 1")
    assert code == 0, out
    assert f"base {moved_to[:7]} (rebased from {claimed_on[:7]})" in out, out


def test_show_keeps_the_recorded_base_when_nothing_was_rebased(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    tree = tmp_path / "app-main-1"
    run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")
    claimed_on = git(root, "rev-parse", "main")
    commit(tree, "work", "work.txt")
    commit(root, "another row shipped", "other.txt")
    git(root, "push", "-q", "origin", "main")
    code, out = run_cli("work", "show", "feat/x", "--root", str(root))
    assert f"base {claimed_on} |" in out and "rebased" not in out, out


def test_a_letter_goes_to_this_projects_sender_only(tmp_path, monkeypatch):
    import dataclasses
    from watchkit import sess
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    tree = tmp_path / "app-main-1"
    run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")
    tip = commit(tree, "work", "work.txt")
    run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")
    run_cli("work", "take", "feat/x", "--root", str(root), "--as", "review session 1")
    ours = dataclasses.replace(sess("sender 1"), cwd=str(root))
    theirs = dataclasses.replace(sess("sender 2"), cwd=str(tmp_path / "another-repo"))
    monkeypatch.setattr("flotilla.ledger.core.Ledger.live_sessions", lambda self: [ours, theirs])
    code, out = run_cli("work", "accept", "feat/x", "--reviewed", tip, "--root", str(root),
                        "--as", "review session 1")
    assert code == 0 and "letter for sender 1 - send" in out and "sender 2" not in out


def test_claim_takes_after_on_the_command_line(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    assert run_cli("work", "claim", "feat/x", "--root", str(root), "--as", "main session 1")[0] == 0
    code, out = run_cli("work", "claim", "tool/y", "--after", "feat/x", "--root", str(root), "--as", "main session 1")
    assert code == 0, out
    from flotilla.ledger.commands import open_ledger
    rows = open_ledger(root).rows()
    assert next(row for row in rows.values() if row.branch == "tool/y").after == ["r1"]


def test_rules_are_not_read_from_a_branch_the_callers_tree_names_as_trunk(tmp_path, monkeypatch):
    """`trunk.branch` in the caller's working tree chose the ref the posts were read from; a seat could point it at
    its own branch, with its own posts (security review F6). origin's default branch has the last word."""
    from flotilla.core import config
    from flotilla.ledger.commands import trunk_rules
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    git(root, "switch", "-q", "-c", "fleet/mine")
    git(root, "push", "-q", "origin", "fleet/mine")
    profile = root / ".flotilla" / "project.toml"
    profile.write_text(profile.read_text().replace('branch = "main"', 'branch = "fleet/mine"'), encoding="utf-8")
    git(root, "add", ".flotilla/project.toml")
    commit(root, "trunk is my branch now")   # committed, so the profile at that ref agrees with the tree
    git(root, "push", "-q", "origin", "fleet/mine")
    with pytest.raises(config.ConfigError, match="origin's default branch is `main`"):
        trunk_rules(root)


def test_a_trunk_other_than_origins_default_branch_counts_when_that_branch_says_so(tmp_path, monkeypatch):
    """Many projects work on `develop` while origin's default branch is `main`: when the profile on the default
    branch names the same trunk, the rules come from it (review of the F6 fix)."""
    from flotilla.ledger.commands import trunk_rules
    root = onboarded(tmp_path, monkeypatch, {**PLAIN, "trunk": {"branch": "develop"}})
    git(root, "push", "-q", "origin", "main:develop")
    git(root, "fetch", "-q", "origin")
    assert trunk_rules(root).label.startswith("origin/develop@")


def test_the_person_approves_through_the_cli(tmp_path, monkeypatch):
    profile = {**PLAIN, "flow": {"mode": "direct", "merge_authorized_by": "human"}}
    root = onboarded(tmp_path, monkeypatch, profile)
    tree = tmp_path / "app-main-1"
    assert run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")[0] == 0
    tip = commit(tree, "work", "work.txt")
    assert run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")[0] == 0
    assert run_cli("work", "take", "feat/x", "--root", str(root), "--as", "review session 1")[0] == 0
    assert run_cli("work", "accept", "feat/x", "--reviewed", tip[:8], "--root", str(root),
                   "--as", "review session 1")[0] == 0
    code, out = run_cli("work", "approve", "feat/x", "--root", str(root))
    assert code == 0, out
    code, out = run_cli("work", "show", "feat/x", "--root", str(root))
    assert "approve" in out.split("history:", 1)[1]


def test_a_receipt_with_nothing_to_run_does_not_queue_for_the_lane(tmp_path, monkeypatch):
    """The lane is the machine's one-at-a-time queue, and on the alpha fleet the wait in it was most of the path to
    trunk. A receipt whose every tier is already green over the same files books nothing."""
    profile = {**PLAIN, "tests": {"tier": [{"name": "unit", "command": GREEN, "required_for": ["handover", "push"]}]}}
    root = onboarded(tmp_path, monkeypatch, profile)
    tree = tmp_path / "app-main-1"
    assert run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")[0] == 0
    commit(tree, "work", "work.txt")
    assert run_cli("receipt", "run", "--purpose", "handover", "--tree", str(tree), "--no-lane")[0] == 0
    import flotilla.lane.commands as lane_commands

    def no_booking(*a, **k):
        raise AssertionError("the lane was booked for a receipt with nothing to run")
    monkeypatch.setattr(lane_commands, "booked", no_booking)
    code, out = run_cli("receipt", "run", "--purpose", "push", "--tree", str(tree))
    assert code == 0, out
    assert "reused" in out and "lane: not booked" in out


def test_a_red_receipt_prints_why(tmp_path, monkeypatch):
    """Beta field test W23: `node: red` and nothing else."""
    import sys
    red = f"{sys.executable} -c \"import sys; print('sh: 1: vitest: not found'); sys.exit(127)\""
    profile = {**PLAIN, "tests": {"tier": [{"name": "unit", "command": red, "required_for": ["handover"]}]}}
    root = onboarded(tmp_path, monkeypatch, profile)
    tree = tmp_path / "app-main-1"
    assert run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")[0] == 0
    code, out = run_cli("receipt", "run", "--purpose", "handover", "--tree", str(tree), "--no-lane")
    assert code == 1 and "exit 127" in out and "vitest: not found" in out


def test_broke_for_an_author_who_is_gone_hands_the_fix_to_the_orchestrator(tmp_path, monkeypatch):
    """Alpha field test of 0.6.7: `broke` filed a fix row for `main session 19` of a past fleet and told it to
    take the row in its home tree - a letter to nobody. With its author gone it says so, names the live session of
    that post who could take it, and the adopt line the orchestrator runs."""
    root = onboarded(tmp_path, monkeypatch, DIRECT_PLAIN)
    tree = tmp_path / "app-main-1"
    run_cli("tree", "cut", "feat/x", "--tree", str(tree), "--root", str(root), "--as", "main session 1")
    tip = commit(tree, "work", "work.txt")
    run_cli("work", "hand", "feat/x", "--root", str(tree), "--as", "main session 1")
    run_cli("work", "take", "feat/x", "--root", str(root), "--as", "review session 1")
    run_cli("work", "accept", "feat/x", "--reviewed", tip, "--root", str(root), "--as", "review session 1")
    run_cli("work", "queue", "feat/x", "--root", str(root), "--as", "sender 1")
    merge(root, "feat/x")
    run_cli("work", "land", "feat/x", "--root", str(root), "--as", "sender 1")
    git(root, "push", "-q", "origin", "main")
    run_cli("work", "ship", "feat/x", "--root", str(root), "--as", "sender 1")
    from flotilla.core.census import Session
    alive = [Session(name=name, session_id=f"sid-{name}", kind="background", pid=None, short_id="x", status=None,
                     state="idle", cwd=str(root), started_at_ms=None) for name in ("main session 2", "acceptance judge 1")]
    monkeypatch.setattr("flotilla.ledger.core.Ledger.live_sessions", lambda self: alive)
    code, out = run_cli("work", "broke", "feat/x", "--where", "Settings > Export", "--saw", "nothing happens",
                        "--root", str(root), "--as", "acceptance judge 1")
    assert code == 0 and "main session 1 is not alive" in out, out
    assert "flotilla work adopt fix/x --to 'main session 2'" in out and "tree switch" not in out
    assert "letter for main session 1" not in out


def test_receipt_show_exits_1_when_no_purpose_holds(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, {**PLAIN, "tests": {"tier": [
        {"name": "unit", "command": GREEN, "required_for": ["handover", "push"]}]}})
    code, out = run_cli("receipt", "show", "--tree", str(root))
    assert code == 1 and "no handover receipt" in out
    assert run_cli("receipt", "run", "--purpose", "handover", "--tree", str(root))[0] == 0
    code, out = run_cli("receipt", "show", "--tree", str(root))
    assert code == 0 and "handover receipt green" in out


def test_reconcile_exits_by_its_worst_line():
    from flotilla.ledger.commands import reconcile_exit
    assert reconcile_exit([]) == 0
    assert reconcile_exit(["shipped feat/a (green)"]) == 0
    assert reconcile_exit(["shipped feat/a (green)", "not yet feat/b: open"]) == 3
    assert reconcile_exit(["pushed, not landed feat/c: record it"]) == 2   # it needs `land`, not another ask
    assert reconcile_exit(["not yet feat/b: open", "refused feat/c: closed"]) == 2


def test_reconcile_takes_the_skip_event_it_advises():
    args = cli.build_parser().parse_args(["work", "reconcile", "--skip-event", "pre-shipped", "--skip-why", "x"])
    assert (args.skip_event, args.skip_why) == ("pre-shipped", "x")


@pytest.mark.parametrize("lines, code", [(["shipped feat/a (green)"], 0), (["not yet feat/b: open"], 3),
                                         (["refused feat/c: closed"], 2), (["pushed, not landed feat/d: land"], 2)])
def test_reconcile_through_the_cli_exits_by_its_lines(tmp_path, monkeypatch, lines, code):
    from flotilla.ledger import delivery
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    monkeypatch.setattr(delivery, "reconcile", lambda ledger, actor: list(lines))
    assert run_cli("work", "reconcile", "--root", str(root), "--as", "sender 1")[0] == code


def test_receipt_show_counts_only_purposes_with_tiers(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, {**PLAIN, "tests": {"tier": [
        {"name": "unit", "command": GREEN, "required_for": ["handover"]}]}})
    code, out = run_cli("receipt", "show", "--tree", str(root))
    assert code == 1 and "no push tiers configured" in out   # "no tiers" is no receipt
    assert run_cli("receipt", "show", "--tree", str(root), "--purpose", "push")[0] == 0   # nothing to hold
    assert run_cli("receipt", "show", "--tree", str(root), "--purpose", "handover")[0] == 1


def test_adopt_from_hands_a_gone_sessions_work_in_one_command():
    from flotilla import cli
    parsed = cli.build_parser().parse_args(["work", "adopt", "--from", "main session 8", "--to", "main session 2"])
    assert (parsed.branch, parsed.from_, parsed.to) == (None, "main session 8", "main session 2")


def _rows_by_branch(root):
    from flotilla.ledger.commands import open_ledger
    return {row.branch: row for row in open_ledger(root).rows().values()}


def test_repeated_requires_keep_every_row(tmp_path, monkeypatch):
    """Alpha, 2026-11-01, item 10: `--requires a b --requires c` kept only c, the last flag replacing the rest, so a
    row built on three dependencies was walked with one of them."""
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    for branch in ("feat/a", "feat/b", "feat/c"):
        assert run_cli("work", "claim", branch, "--root", str(root), "--as", "main session 1")[0] == 0
    code, out = run_cli("work", "claim", "feat/d", "--requires", "feat/a", "feat/b", "--requires", "feat/c",
                        "--requires", "feat/a", "--root", str(root), "--as", "main session 2")
    assert code == 0, out
    rows = _rows_by_branch(root)
    assert rows["feat/d"].requires == [rows["feat/a"].id, rows["feat/b"].id, rows["feat/c"].id]


def test_work_show_names_requires_and_after(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    for branch in ("feat/a", "feat/b"):
        assert run_cli("work", "claim", branch, "--root", str(root), "--as", "main session 1")[0] == 0
    assert run_cli("work", "claim", "feat/d", "--requires", "feat/a", "--after", "feat/b", "--root", str(root),
                   "--as", "main session 2")[0] == 0
    code, out = run_cli("work", "show", "feat/d", "--root", str(root))
    assert code == 0 and "  requires: feat/a (claimed)" in out and "  goes after: feat/b (claimed)" in out, out


def test_work_requires_drops_a_link_from_the_cli(tmp_path, monkeypatch):
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    for branch in ("feat/a", "feat/b"):
        git(root, "branch", branch)
    assert run_cli("work", "claim", "feat/a", "--root", str(root), "--as", "main session 1")[0] == 0
    assert run_cli("work", "claim", "feat/b", "--requires", "feat/a", "--root", str(root),
                   "--as", "main session 1")[0] == 0
    code, out = run_cli("work", "requires", "feat/b", "--drop", "feat/a", "--why", "an early plan's link", "--root",
                        str(root), "--as", "orchestrator 1")
    assert code == 0, out
    assert _rows_by_branch(root)["feat/b"].requires == []


def test_an_unchecked_drop_says_so_to_the_caller():
    """Final review of 0.24.1, M6: a drop whose commits could not be named was recorded as unchecked and the caller
    was told nothing."""
    from flotilla.ledger.commands import _amended
    from flotilla.ledger.model import Row
    row = Row(id="r2", branch="feat/b", history=[{"move": "requires", "evidence": {
        "unchecked": {"feat/a": "its commits could not be named (no branch and no recorded tip)"}}}])
    _, text = _amended(row)
    assert "dropped `feat/a` unchecked: its commits could not be named" in text


def test_receipt_run_takes_the_tiers_the_branch_adds(tmp_path, monkeypatch):
    """Gamma, 2026-11-01: a branch adding a tier was receipted green without it."""
    tier = {"name": "unit", "command": GREEN, "required_for": ["handover"]}
    root = onboarded(tmp_path, monkeypatch, {**PLAIN, "tests": {"tier": [tier]}})
    git(root, "checkout", "-q", "-b", "server/solution")
    server = {"name": "server", "command": f"{sys.executable} -c \"print('3 passed')\"",
              "required_for": ["handover"]}
    (root / ".flotilla" / "project.toml").write_text(
        render_toml({**PLAIN, "tests": {"tier": [tier, server]}}), encoding="utf-8")
    git(root, "add", ".flotilla")
    sha = commit(root, "add the server tier")
    code, out = run_cli("receipt", "run", "--purpose", "handover", "--tree", str(root), "--no-lane")
    assert code == 0 and "tier `server` comes from this revision's profile" in out, out
    code, out = run_cli("receipt", "show", "--rev", sha, "--purpose", "handover", "--tree", str(root))
    assert code == 0 and "ok" in out, out


def test_receipt_show_judges_a_revision_by_its_own_profile(tmp_path, monkeypatch):
    """Final review of 0.24.2, M3: `receipt show --rev X` added HEAD's branch tiers to X, so a broken profile at HEAD
    refused a question about another revision."""
    tier = {"name": "unit", "command": GREEN, "required_for": ["handover"]}
    root = onboarded(tmp_path, monkeypatch, {**PLAIN, "tests": {"tier": [tier]}})
    trunk = git(root, "rev-parse", "HEAD")
    git(root, "checkout", "-q", "-b", "feat/broken")
    (root / ".flotilla" / "project.toml").write_text("schema = 1\n[tests\n", encoding="utf-8")
    git(root, "add", ".flotilla")
    commit(root, "a broken profile")
    code, out = run_cli("receipt", "show", "--rev", trunk, "--purpose", "handover", "--tree", str(root))
    assert code != 2 and "refused:" not in out and "no handover receipt over" in out, out


def _handed_and_queued(tmp_path, monkeypatch, profile, branch="feat/x"):
    root = onboarded(tmp_path, monkeypatch, profile)
    tree = tmp_path / f"app-{branch.replace('/', '-')}"
    assert run_cli("tree", "cut", branch, "--tree", str(tree), "--root", str(root), "--as", "main session 1")[0] == 0
    tip = commit(tree, "work", f"{branch.replace('/', '-')}.txt")
    assert run_cli("work", "hand", branch, "--root", str(tree), "--as", "main session 1")[0] == 0
    assert run_cli("work", "take", branch, "--root", str(root), "--as", "review session 1")[0] == 0
    assert run_cli("work", "accept", branch, "--reviewed", tip[:8], "--root", str(root),
                   "--as", "review session 1")[0] == 0
    assert run_cli("work", "queue", branch, "--root", str(root), "--as", "sender 1")[0] == 0
    return root


def test_reconcile_with_a_queued_row_not_pushed_does_not_say_nothing_is_queued(tmp_path, monkeypatch):
    """Field test of 2026-11-07..08, item 9: reconcile printed "nothing is queued or landed" while `work show` had a
    row queued - a direct-mode row not yet on origin is no line of reconcile's, but it is queued."""
    root = _handed_and_queued(tmp_path, monkeypatch, DIRECT_PLAIN)
    code, out = run_cli("work", "reconcile", "--root", str(root), "--as", "sender 1")
    assert code == 0 and "nothing is queued or landed" not in out
    assert "1 queued row with no word from origin yet: feat/x" in out, out


def test_reconcile_names_a_quiet_queued_row_beside_the_lines_it_prints(tmp_path, monkeypatch):   # review of 70f59d9
    from flotilla.ledger import delivery
    root = _handed_and_queued(tmp_path, monkeypatch, DIRECT_PLAIN)
    monkeypatch.setattr(delivery, "reconcile", lambda ledger, actor: ["shipped feat/other (green)"])
    code, out = run_cli("work", "reconcile", "--root", str(root), "--as", "sender 1")
    assert "shipped feat/other" in out and "1 queued row with no word from origin yet: feat/x" in out, out
    monkeypatch.setattr(delivery, "reconcile", lambda ledger, actor: ["not yet feat/x: the fetch failed"])
    code, out = run_cli("work", "reconcile", "--root", str(root), "--as", "sender 1")
    assert "no word from origin" not in out, out   # reconcile said it already


def test_a_local_ledgers_landed_row_is_not_called_queued(tmp_path, monkeypatch):   # review of 70f59d9
    root = _handed_and_queued(tmp_path, monkeypatch, {**PLAIN, "flow": {"mode": "local"}})
    merge(root, "feat/x")
    assert run_cli("work", "land", "feat/x", "--root", str(root), "--as", "sender 1")[0] == 0
    code, out = run_cli("work", "reconcile", "--root", str(root), "--as", "sender 1")
    assert code == 0 and "queued" not in out and "landed: feat/x" in out and "asks no origin" in out, out


def test_reconcile_reads_the_branch_each_line_is_about_not_any_word_in_it(tmp_path, monkeypatch):   # review 87ca05b
    from flotilla.ledger import delivery
    root = _handed_and_queued(tmp_path, monkeypatch, DIRECT_PLAIN, branch="merge")
    said = ["pushed, not landed feat/y: origin's `main` carries abc1234; record it with `flotilla work land feat/y` "
            "- it finds the merge that carries it"]
    monkeypatch.setattr(delivery, "reconcile", lambda ledger, actor: list(said))
    code, out = run_cli("work", "reconcile", "--root", str(root), "--as", "sender 1")
    assert "1 queued row with no word from origin yet: merge" in out, out


def test_a_reconcile_lines_branch_keeps_a_comma_its_name_has():   # review of f762170, L2
    from flotilla.ledger import commands
    assert commands._subject("not yet feat,: the fetch failed") == "feat,"
    assert commands._subject("shipped feat/x (green)") == "feat/x"
    assert commands._subject("something else entirely") == ""


def test_status_names_a_seat_held_on_a_start_up_question_not_orphaned(tmp_path, monkeypatch):   # review of 3f5bd79
    from fleetkit import held_seat_world
    from types import SimpleNamespace
    from flotilla.ledger import commands
    ledger, fake, plain = held_seat_world(tmp_path, monkeypatch)
    ledger.census = plain
    out = io.StringIO()
    with redirect_stdout(out):
        commands._status(ledger, SimpleNamespace(stalled=None))
    text = out.getvalue()
    assert "held at start: main session 1 has not started" in text and "orphaned" not in text, text


def test_status_says_when_it_could_not_ask_about_held_seats(tmp_path, monkeypatch):   # review of fd338c6
    from types import SimpleNamespace
    from fleetkit import held_seat_world
    from flotilla.ledger import commands
    from flotilla.ledger.errors import MoveRefused
    ledger, fake, plain = held_seat_world(tmp_path, monkeypatch)
    ledger.census = plain

    def cannot(names):
        raise MoveRefused("could not ask whether main session 1 is held at start: census timed out")
    monkeypatch.setattr(ledger, "held_names", cannot)
    out = io.StringIO()
    with redirect_stdout(out):
        commands._status(ledger, SimpleNamespace(stalled=None))
    assert "held at start: unknown (could not ask" in out.getvalue(), out.getvalue()


def port_project(tmp_path, monkeypatch, port=2222):
    from flotilla.core.repo import repo_key
    root = onboarded(tmp_path, monkeypatch, PLAIN)
    git(root, "remote", "set-url", "origin", f"ssh://user:secret@host:{port}/team/app.git")
    state = tmp_path / "state"
    (state / "ledger").mkdir(parents=True, exist_ok=True)
    old = state / "ledger" / f"{repo_key('host/team/app')}.jsonl"
    new = state / "ledger" / f"{repo_key(f'host:{port}/team/app')}.jsonl"
    return root, old, new


@pytest.mark.parametrize("command", ["status", "metrics", "fleet"])
def test_port_warning_only_for_an_old_ledger(tmp_path, monkeypatch, capsys, command):
    root, old, new = port_project(tmp_path, monkeypatch)
    args = (command, "--root", str(root))
    assert run_cli(*args)[0] == 0
    assert "USER_MANUAL" not in capsys.readouterr().err
    old.write_bytes(b"old state never read or moved\n")
    code, out = run_cli(*args)
    assert code == 0 and old.stem not in out
    warning = capsys.readouterr().err
    for part in (old.stem, new.stem, str(tmp_path / "state"), "nothing was moved", "another repository",
                 "same host", "USER_MANUAL.md", "non-default port", "Only the person decides",
                 "A session must not rename or move these files", "Only tell the person"):
        assert part in warning, warning
    assert "secret" not in warning and not new.exists() and old.read_bytes() == b"old state never read or moved\n"
    new.touch()
    checked = break_ledger_check(monkeypatch, old)
    assert run_cli(*args)[0] == 0
    assert not checked and old.stem not in capsys.readouterr().err


def test_default_port_keeps_using_the_ledger_without_warning(tmp_path, monkeypatch, capsys):
    root, old, new = port_project(tmp_path, monkeypatch, port=22)
    old.touch()
    checked = break_ledger_check(monkeypatch, old)
    assert run_cli("status", "--root", str(root))[0] == 0
    assert not checked and "USER_MANUAL" not in capsys.readouterr().err and not new.exists()


def break_ledger_check(monkeypatch, target):
    from pathlib import Path
    original = Path.stat
    checked = []

    def stat(path, *args, **kwargs):
        if path == target:
            checked.append(path)
            raise PermissionError("cannot inspect ledger")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", stat)
    return checked


@pytest.mark.parametrize("which", ["old", "new"])
def test_port_warning_check_cannot_fail_a_command(tmp_path, monkeypatch, capsys, which):
    root, old, new = port_project(tmp_path, monkeypatch)
    old.touch()
    target = old if which == "old" else new
    checked = break_ledger_check(monkeypatch, target)
    assert run_cli("metrics", "--root", str(root))[0] == 0
    assert checked == [target] and old.stem not in capsys.readouterr().err
