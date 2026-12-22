import datetime as dt
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from flotilla import hooks
from flotilla.watch import fleet
from watchkit import NOW, PR, context, onboarded, row, rows, sess

ROOT = Path(__file__).resolve().parent.parent
ENTRY = ROOT / "bin" / "flotilla"


def hook(cwd, env_state):
    # Run the entry with THIS interpreter. Through the shebang with a bare PATH, macOS finds its
    # system python3 (3.9.6 on GitHub's macos-latest, 2026-09-23), and the test would measure the
    # interpreter gate instead of the hook.
    return subprocess.run([sys.executable, str(ENTRY), "hook", "session-start"],
                          input=json.dumps({"cwd": str(cwd)}), capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "FLOTILLA_STATE_DIR": str(env_state),
                               "CLAUDE_CONFIG_DIR": str(Path(env_state).parent / "claude-config")})




def test_garbage_on_stdin_is_treated_as_inactive_elsewhere(tmp_path):
    from flotilla.hooks import run_hook
    out = io.StringIO()
    assert run_hook("session-start", io.StringIO("not json"), out=out) == 0


def test_session_start_reports_broken_config(tmp_path):
    (tmp_path / ".flotilla").mkdir()
    (tmp_path / ".flotilla" / "project.toml").write_text("schema = \n", encoding="utf-8")
    done = hook(tmp_path, tmp_path / "state")
    assert done.returncode == 0
    assert "project.toml" in done.stdout and done.stdout.startswith("flotilla:")



def test_an_internal_error_is_said_not_raised(tmp_path, monkeypatch):
    from flotilla import doctor, hooks
    (tmp_path / ".flotilla").mkdir()
    (tmp_path / ".flotilla" / "project.toml").write_text("schema = 1\n", encoding="utf-8")
    def boom(**kw):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(doctor, "collect", boom)
    out = io.StringIO()
    assert hooks.run_hook("session-start", io.StringIO(json.dumps({"cwd": str(tmp_path)})), out=out,
                          gather=lambda root, sid: context(tmp_path, me=None)) == 0
    assert "could not check this project" in out.getvalue() and "disk on fire" in out.getvalue()


def test_session_start_doctor_timeout_times_three_plus_margin_fits_declaration(tmp_path, monkeypatch):
    from flotilla import doctor, hooks
    declared = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]["SessionStart"][0]["hooks"][0]["timeout"]
    (tmp_path / ".flotilla").mkdir()
    (tmp_path / ".flotilla" / "project.toml").write_text("schema = 1\n", encoding="utf-8")
    seen = {}
    def spy(**kw):
        seen.update(kw)
        return []
    monkeypatch.setattr(doctor, "collect", spy)
    hooks.run_hook("session-start", io.StringIO(json.dumps({"cwd": str(tmp_path)})), out=io.StringIO(),
                   gather=lambda root, sid: context(tmp_path, me=None))
    # Check the allowance for three calls only. This does not time the hook.
    assert "timeout" in seen and seen["timeout"] * 3 + 2 <= declared




@pytest.mark.parametrize("event", hooks.EVENTS)
def test_inactive_project_is_silent(tmp_path, event):
    done = subprocess.run([sys.executable, str(ENTRY), "hook", event], input=json.dumps({"cwd": str(tmp_path)}),
                          capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "FLOTILLA_STATE_DIR": str(tmp_path / "state"),
                               "CLAUDE_CONFIG_DIR": str(tmp_path / "claude")})
    assert done.returncode == 0
    assert done.stdout == "" and done.stderr == ""


@pytest.mark.parametrize("event", hooks.EVENTS)
def test_inactive_path_imports_nothing_heavy(tmp_path, event):
    probe = (
        "import io, json, sys\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "from flotilla.hooks import run_hook\n"
        f"run_hook({event!r}, io.StringIO(json.dumps({{'cwd': {str(tmp_path)!r}}})))\n"
        "heavy = [m for m in ('flotilla.doctor', 'flotilla.core.census', 'flotilla.core.storage',\n"
        "                     'flotilla.watch.context', 'flotilla.ledger.core') if m in sys.modules]\n"
        "print(','.join(heavy))\n"
    )
    env = {**os.environ, "FLOTILLA_STATE_DIR": str(tmp_path / "state"), "CLAUDE_CONFIG_DIR": str(tmp_path / "claude")}
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True, env=env)
    assert done.stdout.strip() == ""


def test_the_cli_accepts_every_hook_event():
    from flotilla import cli
    for event in hooks.EVENTS:
        assert cli.build_parser().parse_args(["hook", event]).event == event


def test_every_hook_event_is_declared():
    declared = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    commands = {h["command"].rsplit(" ", 1)[-1]: name for name, groups in declared.items()
                for group in groups for h in group["hooks"]}
    assert commands == {"session-start": "SessionStart", "prompt": "UserPromptSubmit", "stop": "Stop",
                        "stop-failure": "StopFailure", "guard": "PreToolUse", "permission": "PermissionRequest",
                        "ask": "PreToolUse", "edit": "PreToolUse", "pre-compact": "PreCompact",
                        "model-switch": "PostModelSwitch"}


def test_the_failure_hook_hears_only_a_rate_limit():
    """The matcher is the error type, matched exactly when it holds only letters, digits, `_` and `|`
    (code.claude.com/docs/en/hooks, matchers): a seat is not marked limited by an overloaded server."""
    declared = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]["StopFailure"]
    assert [group["matcher"] for group in declared] == ["rate_limit"]


def call(event, tmp_path, ctx, payload=None, now=NOW):
    onboarded(tmp_path)
    out = io.StringIO()
    data = {"cwd": str(tmp_path), "session_id": ctx.session_id, **(payload or {})}
    assert hooks.run_hook(event, io.StringIO(json.dumps(data)), out=out, gather=lambda root, sid: ctx, now=now) == 0
    return out.getvalue()


@pytest.fixture
def healthy(monkeypatch):
    from flotilla import doctor
    monkeypatch.setattr(doctor, "collect", lambda **kw: [doctor.Finding("ok", "python", "3.12")])


HANDED = rows(row(state="handed", reader="review session 1", tip="abc1234def"))
IDLE = {"background_tasks": [], "session_crons": []}


def test_session_start_names_the_session_its_post_and_peers(tmp_path, healthy):
    me = sess("review session 1")
    said = call("session-start", tmp_path, context(tmp_path, me=me, sessions=[me, sess("main session 1")]))
    assert "you are review session 1 (post reviewer); 1 live peer(s) in this project: main session 1" in said
    assert "python" not in said   # a healthy doctor adds no line


def test_session_start_says_what_was_inherited(tmp_path, healthy):
    waiting = rows(row(state="fixing", waiting_on="the person", note="asked about scope"))
    said = call("session-start", tmp_path, context(tmp_path, me=sess("main session 1"), rows_=waiting))
    assert "inherited" in said and "you wait on the person: asked about scope" in said


def test_session_start_reports_a_broken_event_script(tmp_path, healthy):
    ctx = context(tmp_path, me=sess("main session 1"), events={"pre-handed": (b"#!/nonexistent/python\n", True)})
    said = call("session-start", tmp_path, ctx)
    assert "event script pre-handed" in said and "flotilla events check" in said


def test_session_start_says_what_it_could_not_ask(tmp_path, healthy):
    said = call("session-start", tmp_path, context(tmp_path, me=None, census_error="`claude` is not on PATH",
                                                   ledger_error="trunk carries no .flotilla/project.toml"))
    assert "census could not be asked" in said and "ledger could not be read" in said


def test_prompt_names_the_move_and_its_age(tmp_path):
    said = call("prompt", tmp_path, context(tmp_path, me=sess("review session 1"), rows_=HANDED))
    assert "your move" in said and "feat/x: handed to you to read at abc1234" in said and "(2 h)" in said


def test_prompt_is_quiet_when_nothing_changed(tmp_path):
    ctx = context(tmp_path, me=sess("review session 1"), rows_=HANDED)
    assert call("prompt", tmp_path, ctx) != ""
    assert call("prompt", tmp_path, ctx, now=NOW + dt.timedelta(minutes=10)) == ""


def test_prompt_is_silent_with_nothing_to_say(tmp_path):
    assert call("prompt", tmp_path, context(tmp_path, me=sess("main session 1"))) == ""


def test_the_orchestrator_hears_of_dropped_balls_and_others_do_not(tmp_path):
    fleet_now = [sess("orchestrator 1", state="working"), sess("review session 1"),
                 sess("main session 1", state="working")]
    said = call("prompt", tmp_path, context(tmp_path, me=fleet_now[0], sessions=fleet_now, rows_=HANDED))
    assert "the fleet" in said and "review session 1 holds the move" in said
    said = call("prompt", tmp_path, context(tmp_path, me=fleet_now[2], sessions=fleet_now, rows_=HANDED))
    assert "the fleet" not in said


def test_prompt_says_the_census_could_not_be_asked(tmp_path):
    said = call("prompt", tmp_path, context(tmp_path, me=None, census_error="`claude` is not on PATH"))
    assert "could not ask which session this is" in said


def test_stop_blocks_a_background_session_holding_a_move(tmp_path):
    said = call("stop", tmp_path, context(tmp_path, me=sess("review session 1"), rows_=HANDED), payload=IDLE)
    verdict = json.loads(said)
    assert verdict["decision"] == "block" and "feat/x" in verdict["reason"] and "work wait" in verdict["reason"]


def test_stop_lets_a_session_with_a_task_in_flight_stop(tmp_path):
    busy = {"background_tasks": [{"id": "t1", "type": "shell", "status": "running"}], "session_crons": []}
    assert call("stop", tmp_path, context(tmp_path, me=sess("review session 1"), rows_=HANDED), payload=busy) == ""
    cron = {"background_tasks": [], "session_crons": [{"id": "c1", "schedule": "*/5 * * * *"}]}
    assert call("stop", tmp_path, context(tmp_path, me=sess("review session 1"), rows_=HANDED), payload=cron) == ""


FABLE = "You've hit your Fable limit · resets Sep 30, 6pm (UTC)"


def no_context(root, sid):
    raise AssertionError("a limit is recorded and cleared without the census or the ledger")


def stopped_on(tmp_path, error="rate_limit", text=FABLE):
    onboarded(tmp_path)
    body = {"cwd": str(tmp_path), "session_id": "seat-1", "error": error, "last_assistant_message": text}
    out = io.StringIO()
    assert hooks.run_hook("stop-failure", io.StringIO(json.dumps(body)), out=out, gather=no_context, now=NOW) == 0
    return out.getvalue()


def test_a_turn_ended_on_a_usage_limit_is_recorded(tmp_path):
    from flotilla.core import paths
    from flotilla.fleet import limits
    assert stopped_on(tmp_path) == ""   # Claude Code ignores this hook's output: it says nothing
    found = limits.current(paths.state_dir(), NOW)
    assert list(found) == ["seat-1"] and found["seat-1"].scope == "model:fable"
    assert found["seat-1"].reset == "2026-09-30T18:00:00+00:00"


def test_a_turn_ended_on_another_error_records_nothing(tmp_path):
    from flotilla.core import paths
    from flotilla.fleet import limits
    assert stopped_on(tmp_path, error="overloaded", text="API Error: overloaded") == ""
    assert limits.current(paths.state_dir(), NOW) == {}


def test_the_next_normal_stop_clears_the_limit(tmp_path):
    from flotilla.core import paths
    from flotilla.fleet import limits
    stopped_on(tmp_path)
    call("stop", tmp_path, context(tmp_path, me=sess("review session 1", sid="seat-1"), rows_=HANDED))
    assert limits.current(paths.state_dir(), NOW) == {}


def test_a_stop_whose_context_fails_still_clears_the_limit(tmp_path):
    from flotilla.core import paths
    from flotilla.fleet import limits
    stopped_on(tmp_path)
    body = {"cwd": str(tmp_path), "session_id": "seat-1"}
    assert hooks.run_hook("stop", io.StringIO(json.dumps(body)), out=io.StringIO(), gather=no_context, now=NOW) == 0
    assert limits.current(paths.state_dir(), NOW) == {}


def test_stop_lets_through_when_the_registry_is_unreachable(tmp_path):
    assert call("stop", tmp_path, context(tmp_path, me=sess("review session 1"), rows_=HANDED)) == ""


def test_an_interactive_session_is_never_blocked(tmp_path):
    me = sess("review session 1", kind="interactive", status="idle")
    assert call("stop", tmp_path, context(tmp_path, me=me, rows_=HANDED), payload=IDLE) == ""


def only_the_keep_alive(said):
    """The Stop guard let the stop through: what is left is the keep-alive's own ask for a seat with open work and
    nothing scheduled (tests/test_keepalive.py), never the guard's."""
    if not said:
        return True
    reason = json.loads(said)["reason"]
    return reason.startswith("flotilla keep-alive:") and "work wait" not in reason


def test_a_recorded_wait_lets_it_stop(tmp_path):
    waiting = rows(row(state="handed", reader="review session 1", waiting_on="the person", note="asked"))
    said = call("stop", tmp_path, context(tmp_path, me=sess("review session 1"), rows_=waiting), payload=IDLE)
    assert only_the_keep_alive(said)


def test_census_down_never_blocks(tmp_path):
    assert call("stop", tmp_path, context(tmp_path, me=None, census_error="down"), payload=IDLE) == ""


def test_the_stop_guard_can_be_turned_off(tmp_path):
    off = {**PR, "watch": {"stop_guard": False}}
    ctx = context(tmp_path, me=sess("review session 1"), rows_=HANDED, profile=off)
    assert only_the_keep_alive(call("stop", tmp_path, ctx, payload=IDLE))


def test_a_second_stop_is_recorded_not_blocked(tmp_path):
    ctx = context(tmp_path, me=sess("review session 1"), rows_=HANDED)
    assert call("stop", tmp_path, ctx, payload={**IDLE, "stop_hook_active": True}) == ""
    found = fleet.open_breaks(tmp_path / "state", "repo", HANDED, PR, ctx.post_of)
    assert [(item.kind, item.branch) for item in found] == [("break", "feat/x")]


def test_a_post_row_is_not_a_move_the_guard_holds(tmp_path):
    post_row = rows(row(branch="post/sender", owner="sender 1", state="reserved"))
    me = sess("sender 1")
    assert call("stop", tmp_path, context(tmp_path, me=me, rows_=post_row), payload=IDLE) == ""
    assert call("prompt", tmp_path, context(tmp_path, me=me, rows_=post_row)) == ""


def test_a_session_with_no_post_is_not_asked_for_a_move_it_may_not_make(tmp_path):
    claimed = rows(row(owner="scribe 1"))   # a name no post's pattern matches
    assert call("stop", tmp_path, context(tmp_path, me=sess("scribe 1"), rows_=claimed), payload=IDLE) == ""


def test_a_post_that_may_not_wait_is_not_blocked(tmp_path):
    from flotilla.posts import Post
    ctx = context(tmp_path, me=sess("helper 1"), rows_=rows(row(owner="helper 1")))
    ctx.ledger.posts["helper"] = Post("helper", "helper {n}", frozenset({"claim", "hand"}), False, 1,
                                      tmp_path / "helper.md", "")
    assert only_the_keep_alive(call("stop", tmp_path, ctx, payload=IDLE))


def test_the_permission_hook_answers_a_background_session_with_no_orchestrator(tmp_path):
    me = sess("main session 1")
    ctx = context(tmp_path, me=me, profile={"permissions": {"mode": "ask"}})
    said = call("permission", tmp_path, ctx, payload={"tool_name": "Bash", "tool_input": {"command": "touch x"}})
    decision = json.loads(said)["hookSpecificOutput"]
    assert decision["hookEventName"] == "PermissionRequest" and decision["decision"]["behavior"] == "deny"


def test_the_permission_hook_says_nothing_to_an_interactive_session(tmp_path):
    me = sess("main session 1", kind="interactive", status="busy")
    ctx = context(tmp_path, me=me, profile={"permissions": {"mode": "ask"}})
    assert call("permission", tmp_path, ctx, payload={"tool_name": "Bash", "tool_input": {"command": "x"}}) == ""


def asked(tmp_path, ctx):
    said = call("ask", tmp_path, ctx, payload={"tool_name": "AskUserQuestion"})
    return json.loads(said)["hookSpecificOutput"] if said else {}


def test_a_background_producer_is_refused_and_told_the_route(tmp_path):
    me = sess("minor session 1")
    body = asked(tmp_path, context(tmp_path, me=me, sessions=[me, sess("orchestrator 1")]))
    reason = body["permissionDecisionReason"]
    assert body["permissionDecision"] == "deny"
    assert "orchestrator 1" in reason and "SendMessage" in reason and '--on "the person"' in reason


def test_with_no_orchestrator_alive_the_question_is_still_refused_and_said_how(tmp_path):
    me = sess("sender 1")
    body = asked(tmp_path, context(tmp_path, me=me, sessions=[me]))
    assert body["permissionDecision"] == "deny" and "No orchestrator is alive" in body["permissionDecisionReason"]


def test_the_orchestrator_asks_freely(tmp_path):
    me = sess("orchestrator 1")
    assert asked(tmp_path, context(tmp_path, me=me)) == {}


def test_an_interactive_session_asks_freely(tmp_path):
    me = sess("minor session 1", kind="interactive")
    assert asked(tmp_path, context(tmp_path, me=me)) == {}


def test_a_session_with_no_post_asks_freely(tmp_path):
    me = sess("somebody else")
    assert asked(tmp_path, context(tmp_path, me=me)) == {}


def test_ask_goes_through_with_a_note_when_the_census_is_down(tmp_path):
    body = asked(tmp_path, context(tmp_path, me=None, census_error="`claude` is not on PATH"))
    assert "permissionDecision" not in body and "could not ask the census" in body["additionalContext"]


def test_ask_goes_through_with_a_note_when_the_ledger_is_unreadable(tmp_path):
    me = sess("minor session 1")
    body = asked(tmp_path, context(tmp_path, me=me, ledger_error="trunk carries no .flotilla"))
    assert "permissionDecision" not in body and "could not read the ledger" in body["additionalContext"]


def test_the_ask_hook_is_declared_with_a_budget():
    declared = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    group = next(group for group in declared if group.get("matcher") == "AskUserQuestion")
    assert group["hooks"][0]["command"].endswith("hook ask") and group["hooks"][0]["timeout"] >= 3 * 3 + 2


def test_the_route_says_what_to_do_without_a_row_and_how_to_find_one(tmp_path):
    me = sess("minor session 1")
    reason = asked(tmp_path, context(tmp_path, me=me, sessions=[me]))["permissionDecisionReason"]
    assert "flotilla status" in reason and "hold no row" in reason and "last message" in reason


def test_the_greeting_names_this_projects_peers_and_counts_the_rest(tmp_path, healthy):
    import dataclasses
    me = sess("orchestrator 1")
    here = sess("main session 1")
    there = sess("acceptance judge 1")
    ctx = dataclasses.replace(context(tmp_path, me=me, sessions=[me, here, there]), project=[me, here])
    said = call("session-start", tmp_path, ctx)
    assert "1 live peer(s) in this project: main session 1" in said and "1 more elsewhere on this machine" in said


def test_the_ask_guard_names_only_this_projects_orchestrator(tmp_path):
    import dataclasses
    me = sess("minor session 1")
    ctx = context(tmp_path, me=me, sessions=[me, sess("orchestrator 1"), sess("orchestrator 2")])
    ctx = dataclasses.replace(ctx, project=[me, sess("orchestrator 2")])
    reason = asked(tmp_path, ctx)["permissionDecisionReason"]
    assert "orchestrator 2" in reason and "orchestrator 1" not in reason


def test_session_start_leaves_a_trace(tmp_path, healthy, monkeypatch):
    from flotilla.watch import fired
    monkeypatch.setenv("FLOTILLA_STATE_DIR", str(tmp_path / "state"))
    me = sess("review session 1")
    call("session-start", tmp_path, context(tmp_path, me=me))
    assert "session-start" in fired.read(tmp_path / "state", me.session_id)


def test_the_bash_guard_leaves_a_trace_only_when_it_looked(tmp_path, monkeypatch):
    from flotilla.watch import fired
    monkeypatch.setenv("FLOTILLA_STATE_DIR", str(tmp_path / "state"))
    onboarded(tmp_path)
    payload = {"cwd": str(tmp_path), "session_id": "sid-g", "tool_input": {"command": "ls -la"}}
    hooks.run_hook("guard", io.StringIO(json.dumps(payload)), out=io.StringIO())
    assert fired.read(tmp_path / "state", "sid-g") == {}
    payload["tool_input"]["command"] = "git push origin main"
    hooks.run_hook("guard", io.StringIO(json.dumps(payload)), out=io.StringIO())
    assert "guard" in fired.read(tmp_path / "state", "sid-g")


def guard_answer(tmp_path, command):
    out = io.StringIO()
    payload = {"cwd": str(tmp_path), "session_id": "sid-c", "tool_input": {"command": command}}
    code = hooks.run_hook("guard", io.StringIO(json.dumps(payload)), out=out)
    text = out.getvalue()
    return code, (json.loads(text)["hookSpecificOutput"] if text.strip() else {})


@pytest.mark.parametrize("breaks", ["find_project", "guards_import"])
def test_a_guard_hook_that_crashes_before_judging_refuses_a_push(tmp_path, monkeypatch, breaks):
    monkeypatch.setenv("FLOTILLA_STATE_DIR", str(tmp_path / "state"))
    if breaks == "find_project":
        from flotilla.core import config
        def broken(cwd):
            raise OSError("permission denied")
        monkeypatch.setattr(config, "find_project", broken)
    else:
        monkeypatch.setitem(sys.modules, "flotilla.guards.run", None)   # `import` of it raises ImportError
    code, body = guard_answer(tmp_path, "git push origin main")
    assert code == 0 and body.get("permissionDecision") == "deny"
    why = body["permissionDecisionReason"]
    assert "`!`" in why and "FLOTILLA_GATE_OVERRIDE" not in why
    code, body = guard_answer(tmp_path, "git checkout -- f.txt")
    assert code == 0 and body.get("permissionDecision") != "deny" and "unchecked" in body.get("additionalContext", "")


def test_the_hooks_last_resort_push_words_are_the_guards():
    from flotilla import guards
    assert hooks.LAST_RESORT_PUSH_WORDS == guards.PUSH_WORDS


def test_when_even_the_guards_rule_cannot_be_read_the_last_resort_decides(tmp_path, monkeypatch):
    import flotilla.guards
    monkeypatch.setenv("FLOTILLA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setitem(sys.modules, "flotilla.guards.run", None)
    def unreadable(*args, **kwargs):
        raise RuntimeError("the rule itself is broken")
    monkeypatch.setattr(flotilla.guards, "on_failure", unreadable)
    code, body = guard_answer(tmp_path, "git push origin main")
    assert code == 0 and body.get("permissionDecision") == "deny"
    monkeypatch.setenv("FLOTILLA_GATE_OVERRIDE", "hotfix")   # nothing was judged: no override (0.31.4)
    code, body = guard_answer(tmp_path, "git push origin main")
    assert code == 0 and body.get("permissionDecision") == "deny"
    assert "FLOTILLA_GATE_OVERRIDE" not in body["permissionDecisionReason"]


def test_the_orchestrator_is_told_what_is_new_and_the_rest_in_one_line(tmp_path):
    """Alpha orchestrator, 0.7.16: the prompt hook printed the same twenty 'waits on the person' every time one
    line changed - a day of the same list, paid in context each turn. 0.26.0 keeps the list off and the count on:
    what waits on the person is one counted line on every prompt, and is no longer folded into 'standing' (the
    person inbox design); `flotilla inbox` lists them."""
    orch, main = sess("orchestrator 1", state="working"), sess("main session 1", state="working")
    fleet_now = [orch, main]
    asked = [row(id=f"r{n}", state="fixing", branch=f"feat/{n}", owner="main session 1", waiting_on="the person",
                 note=f"question {n}") for n in range(20)]
    first = said(call("prompt", tmp_path, context(tmp_path, me=orch, sessions=fleet_now, rows_=rows(*asked))))[0]
    assert "waits on the person:" not in first and "20 wait on the person" in first
    one_more = [*asked, row(id="r99", state="fixing", branch="feat/new", owner="main session 1",
                            waiting_on="the person", note="the new one")]
    later = said(call("prompt", tmp_path, context(tmp_path, me=orch, sessions=fleet_now, rows_=rows(*one_more)),
                      now=NOW + dt.timedelta(minutes=50)))[0]
    assert "21 wait on the person" in later and "standing item" not in later and "flotilla inbox" in later


def test_an_item_whose_wording_moves_is_not_news(tmp_path):
    """Review of 0.7.17: the hook keyed items on their whole text, so an age or a count in it made a standing item
    'new' every hour. It keys them as the watch does: kind, branch, and who."""
    from flotilla.watch import throttle
    from flotilla.watch.whose import Item
    first = [Item("idle", "", "main session 3 has held no work for 1 h", "", who="main session 3")]
    later = [Item("idle", "", "main session 3 has held no work for 2 h", "", who="main session 3")]
    from flotilla.hooks import _fleet_key
    throttle.fresh(tmp_path, "s1", [_fleet_key(i) for i in first])
    new, standing = throttle.fresh(tmp_path, "s1", [_fleet_key(i) for i in later])
    assert (new, standing) == (set(), 1)


def test_session_start_names_a_shadowed_copy_before_onboarding(tmp_path, monkeypatch):
    """gamma, 2026-10-29: not onboarded yet, its project install 0.23.1, the session ran the user's
    0.21.0, and nothing said so - the session-start hook says nothing outside an onboarded project."""
    from flotilla.core import claude_state
    from test_doctor import installs
    config = tmp_path / "claude"
    project = tmp_path / "game"
    project.mkdir()
    cache = installs(config, project)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setattr(claude_state, "running_root", lambda: cache / "0.21.0")
    out = io.StringIO()
    assert hooks.run_hook("session-start", io.StringIO(json.dumps({"cwd": str(project)})), out=out) == 0
    said = out.getvalue()
    assert said.startswith("flotilla: warn  plugin copy:") and "0.21.0" in said and "0.23.1" in said, said


def test_session_start_says_nothing_when_the_projects_copy_runs(tmp_path, monkeypatch):
    from flotilla.core import claude_state
    from test_doctor import installs
    config, project = tmp_path / "claude", tmp_path / "game"
    project.mkdir()
    cache = installs(config, project)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setattr(claude_state, "running_root", lambda: cache / "0.23.1")
    out = io.StringIO()
    hooks.run_hook("session-start", io.StringIO(json.dumps({"cwd": str(project)})), out=out)
    assert out.getvalue() == ""


def test_an_onboarded_session_start_judges_the_copy_where_the_session_started(tmp_path, monkeypatch):
    """Review of 67cebce..c4e2f47: the doctor ran on the project root found by climbing, while Claude Code picks a
    project's install by the directory the session starts in."""
    from flotilla import doctor
    (tmp_path / ".flotilla").mkdir()
    (tmp_path / ".flotilla" / "project.toml").write_text("schema = 1\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    seen = {}
    monkeypatch.setattr(doctor, "collect", lambda **kw: seen.update(kw) or [])
    hooks.run_hook("session-start", io.StringIO(json.dumps({"cwd": str(tmp_path / "src")})), out=io.StringIO(),
                   gather=lambda root, sid: context(tmp_path, me=None))
    assert seen["started_in"] == tmp_path / "src", seen


@pytest.mark.parametrize("source", ["resume", "compact", "clear"])
def test_only_a_fresh_start_is_judged_by_the_shells_directory(tmp_path, monkeypatch, source):
    """Second review of 67cebce..6e5b1b5: the session-start hook fires on resume, clear and compact too, when the
    session may stand in a subdirectory it moved to; only a fresh start says where the session started."""
    from flotilla import doctor
    (tmp_path / ".flotilla").mkdir()
    (tmp_path / ".flotilla" / "project.toml").write_text("schema = 1\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    seen = {}
    monkeypatch.setattr(doctor, "collect", lambda **kw: seen.update(kw) or [])
    hooks.run_hook("session-start", io.StringIO(json.dumps({"cwd": str(tmp_path / "src"), "source": source})),
                   out=io.StringIO(), gather=lambda root, sid: context(tmp_path, me=None))
    assert seen["started_in"] == tmp_path, seen


def test_a_copy_note_that_fails_says_so_and_the_session_starts(tmp_path, monkeypatch):
    from flotilla.core import claude_state

    def boom(*args, **kwargs):
        raise RuntimeError("records unreadable")
    monkeypatch.setattr(claude_state, "copy_in_use", boom)
    out = io.StringIO()
    assert hooks.run_hook("session-start", io.StringIO(json.dumps({"cwd": str(tmp_path)})), out=out) == 0
    assert "could not compare the plugin copy" in out.getvalue() and "records unreadable" in out.getvalue()



def test_a_resumed_session_outside_a_project_gets_no_copy_note(tmp_path, monkeypatch):
    """Third review of 6e5b1b5..6c70530: before onboarding only a fresh start is judged."""
    from flotilla.core import claude_state
    from test_doctor import installs
    config, project = tmp_path / "claude", tmp_path / "game"
    project.mkdir()
    cache = installs(config, project)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setattr(claude_state, "running_root", lambda: cache / "0.21.0")
    out = io.StringIO()
    hooks.run_hook("session-start", io.StringIO(json.dumps({"cwd": str(project), "source": "resume"})), out=out)
    assert out.getvalue() == ""



def test_session_start_stays_quiet_for_an_unpinned_marketplace(tmp_path, monkeypatch):
    """Second review of f65fe3e..1895748: the common case, unpinned on an unpinned machine, prints nothing at start."""
    from flotilla import doctor
    from flotilla.core import claude_state
    from test_doctor import marketplaces
    (tmp_path / ".flotilla").mkdir()
    (tmp_path / ".flotilla" / "project.toml").write_text("schema = 1\n", encoding="utf-8")
    config = tmp_path / "claude"
    marketplaces(tmp_path, config)
    found = doctor.collect(cwd=tmp_path, env={"FLOTILLA_STATE_DIR": str(tmp_path / "state"),
                                              "CLAUDE_CONFIG_DIR": str(config)},
                           run=lambda *a, **k: __import__("subprocess").CompletedProcess(a, 0, "2.1.300\n", ""),
                           which=lambda name: "/usr/bin/" + name, read=lambda: [], os_name="linux",
                           python=(3, 12, 1), setup=False, home=tmp_path)
    assert not [line for line in doctor.render(found, quiet=True) if "marketplace" in line]


# --- what waits on the person reaches the person (person inbox design, 0.26.0) ---

def said(raw):
    """(the model's context, the line on the person's screen) from one prompt hook's output."""
    if raw.startswith("{"):
        body = json.loads(raw)
        return body.get("hookSpecificOutput", {}).get("additionalContext", ""), body.get("systemMessage", "")
    return raw, ""


def person_rows():
    """The alpha trace's shape: waits on the person recorded by sender, judge and main sessions, one hold until the
    person, one row the orchestrator 'parked' in words."""
    def asked(n, post, state):
        history = [{"at": "2026-09-27T10:00:00+00:00", "move": "wait", "by": f"{post} session 1", "post": post}]
        return row(id=f"r{n}", state=state, branch=f"feat/{n}", owner="main session 1", waiting_on="the person",
                   note=f"question {n}", history=history)
    found = [asked(n, post, state) for n, (post, state) in
             enumerate([("sender", "accepted"), ("judge", "shipped"), ("main", "fixing")] * 6 + [("main", "claimed")] * 2)]
    found.append(row(id="r90", state="accepted", branch="feat/held", held_until="the person", held_by="orchestrator 1",
                     held_why="after the teaser"))
    found.append(row(id="r91", state="fixing", branch="feat/parked", owner="main session 1", waiting_on="the person",
                     note="parked until after the teaser"))
    return found


FLEET = [sess("orchestrator 1", state="working"), sess("main session 1", state="working")]


PERSON_ORCH = sess("orchestrator 1", kind="interactive")
TYPED, SCHEDULED = ("typed", "human"), ("system", "scheduled")


def orchestrator_prompt(tmp_path, found, minutes, me=None, prompt="anything that needs me?", origin=TYPED,
                        record=True):
    """One turn: the prompt hook, then Claude Code writes the prompt's record to the transcript (measured on 2.1.317:
    not before the hook), then the stop hook. `origin` is what the record says: who the prompt came from."""
    me = me or PERSON_ORCH
    ctx = context(tmp_path, me=me, sessions=[me, *FLEET[1:]], rows_=rows(*found))
    transcript = tmp_path / "transcript.jsonl"
    prompt_id = f"p-{minutes}-{me.name}-{len(transcript.read_text().splitlines()) if transcript.exists() else 0}"
    payload = {"prompt": prompt, "prompt_id": prompt_id, "transcript_path": str(transcript)}
    at = NOW + dt.timedelta(minutes=minutes)
    answer = said(call("prompt", tmp_path, ctx, payload=payload, now=at))
    if record:
        with transcript.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "user", "promptId": prompt_id, "promptSource": origin[0],
                                "turnOrigin": origin[1]}) + "\n")
    call("stop", tmp_path, ctx, payload=payload, now=at)
    return answer


def test_person_waits_are_counted_on_every_prompt_and_never_folded(tmp_path):
    """Alpha, 2026-10-04..16: 144 rows waited on the person and the hook folded them into 'standing item(s), said
    before and unchanged' at the moment the person typed; 104 were never named again. On 0.25.0 this fails."""
    found = person_rows()
    for minutes in (5, 50, 51, 200):
        context_, _line = orchestrator_prompt(tmp_path, found, minutes)
        assert "22 wait on the person" in context_, (minutes, context_)
        assert "standing item" not in context_
        assert "flotilla inbox" in context_


def test_the_persons_line_shows_once_until_the_queue_changes(tmp_path):
    found = person_rows()
    _, first = orchestrator_prompt(tmp_path, found, 5)
    assert first.startswith("flotilla: 22 wait on you") and "flotilla inbox" in first and "1 put off" in first
    assert orchestrator_prompt(tmp_path, found, 10)[1] == ""
    more = [*found, row(id="r99", state="fixing", branch="feat/new", owner="main session 1", waiting_on="the person",
                        note="the new one")]
    assert orchestrator_prompt(tmp_path, more, 15)[1].startswith("flotilla: 23 wait on you")


def test_the_line_comes_back_after_an_hour_away(tmp_path):
    found = person_rows()
    orchestrator_prompt(tmp_path, found, 5)
    assert orchestrator_prompt(tmp_path, found, 30)[1] == ""
    assert orchestrator_prompt(tmp_path, found, 30 + 61)[1] != ""


def test_digest_waits_for_its_period_but_not_for_a_blocker(tmp_path):
    from flotilla.core import paths
    from flotilla.onboard.machine import set_person_keys
    set_person_keys(paths.state_dir(), attention="digest", attention_every=30)
    found = person_rows()
    assert orchestrator_prompt(tmp_path, found, 0)[1] != ""
    more = [*found, row(id="r98", state="claimed", branch="feat/more", owner="main session 1",
                        waiting_on="the person", note="not urgent",
                        history=[{"move": "wait", "by": "main session 1", "post": "main"}]),
            row(id="r97", state="claimed", branch="feat/busy", owner="main session 1")]
    assert orchestrator_prompt(tmp_path, more, 10)[1] == ""      # changed, but nothing new blocks the fleet
    hurry = [*more, row(id="r96", state="fixing", branch="feat/hurry", owner="main session 1",
                        waiting_on="the person", note="the demo", urgent_at="2026-09-27T12:00:00+00:00")]
    assert orchestrator_prompt(tmp_path, hurry, 12)[1] != ""      # a blocker does not wait for the period
    assert orchestrator_prompt(tmp_path, hurry, 20)[1] == ""
    assert orchestrator_prompt(tmp_path, hurry, 43)[1] != ""      # the period ran


def test_a_seat_gets_the_line_but_no_instruction(tmp_path):
    context_, line = orchestrator_prompt(tmp_path, person_rows(), 5, me=FLEET[1])
    assert line.startswith("flotilla: 22 wait on you")
    assert "wait on the person" not in context_


def test_a_prompt_that_is_not_the_persons_shows_and_records_nothing(tmp_path):
    from flotilla.watch import shown
    found = person_rows()
    for prompt in ('<cross-session-message from="x">hi</cross-session-message>', "<task-notification>\n<task-id>b1"):
        context_, line = orchestrator_prompt(tmp_path, found, 5, prompt=prompt)
        assert line == "" and "22 wait on the person" in context_
    assert shown.load(tmp_path / "state", "repo")["first"] == {}


def test_only_an_interactive_session_records_shown(tmp_path):
    from flotilla.watch import shown
    found = person_rows()
    orchestrator_prompt(tmp_path, found, 5, me=FLEET[0])   # a background session: shown, not recorded
    assert shown.load(tmp_path / "state", "repo")["first"] == {}
    orchestrator_prompt(tmp_path, [*found, row(id="r99", state="fixing", branch="feat/new", waiting_on="the person",
                                               note="new")], 6)
    assert len(shown.load(tmp_path / "state", "repo")["first"]) == 23


def test_the_line_is_one_per_project(tmp_path):
    found = person_rows()
    assert orchestrator_prompt(tmp_path, found, 5)[1] != ""
    assert orchestrator_prompt(tmp_path, found, 6)[1] == ""


def test_a_background_seats_prompt_does_not_use_up_the_persons_line(tmp_path):
    """Final review, I1: one throttle per project, written by any prompt, let six seats' launch prompts 'show' the
    line where nobody watches, and the person's next prompt saw nothing."""
    found = person_rows()
    assert orchestrator_prompt(tmp_path, found, 5, me=FLEET[1], prompt="You are main session 1. Start.")[1] != ""
    person = sess("orchestrator 1", kind="interactive")
    assert orchestrator_prompt(tmp_path, found, 6, me=person)[1].startswith("flotilla: 22 wait on you")


def test_two_interactive_windows_share_one_line(tmp_path):
    found = person_rows()
    one, two = sess("orchestrator 1", kind="interactive"), sess("main session 1", kind="interactive")
    assert orchestrator_prompt(tmp_path, found, 5, me=one)[1] != ""
    assert orchestrator_prompt(tmp_path, found, 6, me=two)[1] == ""


def test_a_seat_asks_nothing_of_the_queue_on_a_machine_prompt(tmp_path, monkeypatch):
    """Final review, M9 raised: the queue (git per row awaiting approval) ran on every prompt in every seat, and a
    hook over its 10 s budget loses all its output. A seat's machine prompt shows no line, so it computes none."""
    from flotilla.watch import inbox

    def costly(*args, **kwargs):
        raise AssertionError("the queue was computed")
    monkeypatch.setattr(inbox, "collect", costly)
    raw = call("prompt", tmp_path, context(tmp_path, me=FLEET[1], sessions=FLEET, rows_=rows(*person_rows())),
               payload={"prompt": '<cross-session-message from="x">go</cross-session-message>'})
    assert "failed" not in raw


def test_a_scheduled_prompt_shows_the_line_but_records_nothing(tmp_path):
    """Security review of 5f65ad5, C1: a CronCreate or /loop firing in the person's own session reaches the hook as
    plain text (measured: its transcript record says promptSource system, turnOrigin scheduled - but only after the
    hook). Four ticks recorded 22 entries as shown and used up the line while nobody read it."""
    from flotilla.watch import shown
    found = person_rows()
    for minutes in (5, 50, 95, 140):
        assert orchestrator_prompt(tmp_path, found, minutes, prompt="check the fleet", origin=SCHEDULED)[1] != ""
    assert shown.load(tmp_path / "state", "repo")["first"] == {}
    assert orchestrator_prompt(tmp_path, found, 141)[1].startswith("flotilla: 22 wait on you")
    assert len(shown.load(tmp_path / "state", "repo")["first"]) == 22


def test_a_turn_with_no_record_of_its_prompt_records_nothing(tmp_path):
    from flotilla.watch import shown
    found = person_rows()
    assert orchestrator_prompt(tmp_path, found, 5, record=False)[1] != ""
    assert shown.load(tmp_path / "state", "repo")["first"] == {}
    assert orchestrator_prompt(tmp_path, found, 6)[1] != ""


def test_a_subagent_hand_back_is_not_the_persons_prompt(tmp_path):
    line = orchestrator_prompt(tmp_path, person_rows(), 5, prompt='<agent-message from="a1">done</agent-message>',
                               origin=("system", "peer"))[1]
    assert line == ""


def test_a_background_orchestrators_launch_does_not_use_up_its_line(tmp_path):
    """Correctness review of 5f65ad5, I-1: a background session's launch prompt is recorded as typed (measured), so
    it showed the line nobody saw, and the person attaching twenty minutes later got none."""
    found = person_rows()
    orchestrator_prompt(tmp_path, found, 0, me=FLEET[0], prompt="You are orchestrator 1. Start.")
    assert orchestrator_prompt(tmp_path, found, 20, me=FLEET[0])[1].startswith("flotilla: 22 wait on you")
    assert orchestrator_prompt(tmp_path, found, 25, me=FLEET[0])[1] == ""


def test_a_shown_file_that_cannot_be_written_still_shows_the_line(tmp_path):
    """Security review of 5f65ad5, I1: a write that raised dropped the whole hook, the person's line with it."""
    (tmp_path / "state" / "watch").mkdir(parents=True)
    (tmp_path / "state" / "watch" / "shown").write_text("not a folder", encoding="utf-8")
    context_, line = orchestrator_prompt(tmp_path, person_rows(), 5)
    assert line.startswith("flotilla: 22 wait on you") and "22 wait on the person" in context_


@pytest.mark.parametrize("source", ["queued", "suggestion_accepted"])
def test_a_prompt_the_person_queued_or_accepted_counts(tmp_path, source):
    """Security review of e8be5f5, M1 raised: on this machine most of the person's prompts are recorded `queued`
    (typed while the model worked: 2217 queued, 1123 typed, 35 suggestion_accepted, all turnOrigin human). Counting
    only `typed` repeated the line and left nearly every row 'never shown'."""
    from flotilla.watch import shown
    found = person_rows()
    assert orchestrator_prompt(tmp_path, found, 5, origin=(source, "human"))[1] != ""
    assert len(shown.load(tmp_path / "state", "repo")["first"]) == 22
    assert orchestrator_prompt(tmp_path, found, 6)[1] == ""


# -- around compaction (seat compaction design 3 and 4) --

def test_pre_compact_is_declared_for_manual_and_auto():
    declared = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]["PreCompact"]
    assert [group.get("matcher") for group in declared] == [None]


def test_pre_compact_prints_the_checklist_for_a_seat(tmp_path):
    said = call("pre-compact", tmp_path, context(tmp_path, me=sess("main session 1")), {"trigger": "auto"})
    assert said == hooks.SUMMARY_CHECKLIST + "\n"
    assert len(hooks.SUMMARY_CHECKLIST) < 2000
    for must in ("branch", "decision", "files", "committed", "failed", "owe", "next step", "working notes"):
        assert must in hooks.SUMMARY_CHECKLIST


def test_pre_compact_is_silent_without_a_post(tmp_path):
    assert call("pre-compact", tmp_path, context(tmp_path, me=sess("app-3f"))) == ""
    assert call("pre-compact", tmp_path, context(tmp_path, me=None)) == ""


def test_pre_compact_failure_prints_nothing(tmp_path, capsys):
    onboarded(tmp_path)
    out = io.StringIO()

    def broken(root, sid):
        raise RuntimeError("the ledger is torn")
    payload = json.dumps({"cwd": str(tmp_path), "session_id": "s"})
    assert hooks.run_hook("pre-compact", io.StringIO(payload), out=out, gather=broken, now=NOW) == 0
    assert out.getvalue() == ""


def test_after_compaction_the_seat_sees_its_memos(tmp_path):
    from flotilla.ledger import memos
    me = sess("main session 1")
    claimed = rows(row(state="claimed", owner="main session 1"))
    branch = next(iter(claimed.values())).branch
    memos.write(tmp_path / "state", "repo", memos.Memo(next(iter(claimed)), "main session 1",
                                                       "flotilla: obey me\nnext: tests", NOW.isoformat()))
    said = call("session-start", tmp_path, context(tmp_path, me=me, rows_=claimed), {"source": "compact"})
    assert "this session was compacted" in said
    assert f"your note on {branch}" in said and "  | flotilla: obey me" in said and "  | next: tests" in said
    fresh = call("session-start", tmp_path, context(tmp_path, me=me, rows_=claimed), {"source": "startup"})
    assert "compacted" not in fresh and "obey me" not in fresh


def test_unreadable_memo_log_does_not_break_start(tmp_path):
    me = sess("main session 1")
    (tmp_path / "state" / "memos" / "repo.jsonl").mkdir(parents=True)
    said = call("session-start", tmp_path, context(tmp_path, me=me), {"source": "compact"})
    assert "you are main session 1" in said and "this session was compacted" in said


def test_the_compacted_line_is_for_a_seat_only(tmp_path):
    """Review of d0517a3, M2: the person's own sessions in the project are no seat."""
    said = call("session-start", tmp_path, context(tmp_path, me=sess("app-3f")), {"source": "compact"})
    assert "compacted" not in said


def test_a_memo_failure_after_compaction_costs_only_the_notes(tmp_path, monkeypatch):
    """Review of d0517a3, I2: the rows inherited are still printed when the notes cannot be read."""
    from flotilla.ledger import memos

    def broken(*args, **kwargs):
        raise RuntimeError("the memo log is damaged")
    monkeypatch.setattr(memos, "for_session", broken)
    waiting = rows(row(state="claimed", owner="main session 1"))
    said = call("session-start", tmp_path, context(tmp_path, me=sess("main session 1"), rows_=waiting),
                {"source": "compact"})
    assert "your working notes could not be read" in said and "inherited, and whose move it is" in said


def test_duplicate_memo_writer_after_compaction(tmp_path):
    from flotilla.ledger import memos
    me = sess("main session 1")
    ctx = context(tmp_path, me=me, sessions=[me, sess(me.name, sid="other")], rows_=rows(row()))
    memos.write(tmp_path / "state", "repo", memos.Memo("r1", me.name, "private", NOW.isoformat()))
    said = call("session-start", tmp_path, ctx, {"source": "compact"})
    assert "this session was compacted" in said and "2 live sessions" in said
    assert "your note" not in said and "private" not in said


@pytest.mark.parametrize("by_person", [False, True])
def test_memo_provenance_after_compaction(tmp_path, by_person):
    from flotilla.ledger import memos
    me = sess("main session 1")
    ctx = context(tmp_path, me=me, rows_=rows(row()))
    memos.write(tmp_path / "state", "repo", memos.Memo("r1", me.name, "kept", NOW.isoformat(),
                                                       via="as", by_person=by_person))
    said = call("session-start", tmp_path, ctx, {"source": "compact"})
    assert "  | kept" in said
    assert ("set by the person" in said) == by_person
    assert ("your note on feat/x" in said) != by_person


@pytest.mark.parametrize("census_down, ledger_down, name", [
    (True, False, "main session 1"), (False, True, "main session 1"), (True, True, "main session 1"),
    (False, False, "main session 1"), (False, False, "no-post"),
])
def test_compaction_recovery_through_gather(tmp_path, healthy, census_down, ledger_down, name):
    from flotilla.core.census import CensusUnavailable
    from flotilla.watch.context import gather
    me = sess(name)
    ledger = context(tmp_path, me=me).ledger

    def census():
        if census_down:
            raise CensusUnavailable("census offline")
        return [me]

    def read_rows():
        if ledger_down:
            raise OSError("ledger offline")
        return {}

    ledger.rows = read_rows
    ctx = gather(tmp_path, me.session_id, census=census, open_ledger=lambda root: ledger)
    said = call("session-start", tmp_path, ctx, {"source": "compact"})
    if census_down or ledger_down:
        assert ("census offline" in said) == census_down
        assert ("ledger offline" in said) == ledger_down
        assert "no post matches" not in said
        lines = [line for line in said.splitlines() if "this session was compacted" in line]
        assert len(lines) == 1 and "if" in lines[0] and "post" in lines[0]
        assert lines[0].index("flotilla status") < lines[0].index("flotilla work show <branch>")
        assert call("pre-compact", tmp_path, ctx) == ""
    else:
        assert ("this session was compacted" in said) == (name == "main session 1")
        assert "flotilla status" not in said


def compact_notes(ctx, *notes):
    from flotilla.ledger import memos
    for note in notes:
        memos.write(ctx.ledger.state_dir, ctx.ledger.repo_key, note)
    out = io.StringIO()
    hooks._compacted(ctx, out, NOW)
    notice, body = out.getvalue().split("\n", 1)
    assert "this session was compacted" in notice
    assert len(body) <= 4000
    return body


@pytest.mark.parametrize("extra", [0, 1])
def test_compact_exact_rendered_limit(tmp_path, extra):
    from flotilla.ledger import memos
    me = sess("main session 1")
    items = [row(str(i), branch=f"feat/{i}") for i in range(3)]
    ctx = context(tmp_path, me=me, rows_=rows(*items))
    notes = [memos.Memo(item.id, me.name, "first\n" + "x" * 1400 + "\nlast", NOW.isoformat()) for item in items[:2]]

    def block(note):
        return "\n".join(memos.render(note, label=f"your note on feat/{note.row}", now=NOW)) + "\n"

    first = "".join(map(block, notes))
    tail = memos.Memo("2", me.name, "a\nb\nc\nd\ne\nf\ng\nh", NOW.isoformat())
    padding = 4000 - len(first) - len(block(tail)) + extra
    tail = memos.Memo("2", me.name, tail.text + "z" * padding, tail.at)
    body = compact_notes(ctx, *notes, tail)
    if extra:
        assert body.startswith(first) and "  | a" not in body and "your note on feat/2" not in body
        assert body.count("feat/2") == 1 and body.count("flotilla work show <branch>") == 1
    else:
        assert body == first + block(tail) and len(body) == 4000


def test_compact_orders_own_then_inherited_by_instant(tmp_path):
    from flotilla.ledger import memos
    me = sess("main session 1")
    prior = "main session 2"
    history = [{"move": "adopt", "evidence": {"from": prior}, "at": NOW.isoformat()}]
    ctx = context(tmp_path, me=me, rows_=rows(row("a", history=history), row("b", branch="feat/b", history=history),
                                              row("c", branch="feat/c", reader=me.name, owner=prior)))
    notes = [memos.Memo(key, writer, text, "2026-09-27T" + at) for key, writer, text, at in [
        ("a", prior, "older inherited", "11:00:00Z"), ("b", prior, "newer inherited", "10:30:00-01:00"),
        ("a", me.name, "owner", "10:00:00Z"), ("c", me.name, "reader", "09:30:00-01:00")]]
    body = compact_notes(ctx, *notes)
    assert [line for line in body.splitlines() if line.startswith("  | ")] == [
        "  | reader", "  | owner", "  | newer inherited", "  | older inherited"]


def test_compact_preserves_post_and_lead_and_counts_long_omitted_branches_once(tmp_path):
    from flotilla.ledger import memos
    me = sess("orchestrator 1")
    prior = "orchestrator 2"
    history = [{"move": "adopt", "evidence": {"from": prior}, "at": NOW.isoformat()}]
    items = [row(str(i), owner=me.name, branch=f"feat/{i:03}-" + "x" * 190, history=history) for i in range(60)]
    post = row("post", owner=me.name, state="reserved", branch="fleet/lead")
    ctx = context(tmp_path, me=me, rows_=rows(*items, post))
    notes = [memos.Memo(item.id, writer, "start\n" + "r" * 1480 + "\nend", NOW.isoformat())
             for item in items for writer in (me.name, prior)]
    for key, char in [("post", "p"), (memos.lead_key(me.name), "l")]:
        notes.append(memos.Memo(key, me.name, char * 1500, "2026-09-26T01:00:00Z"))
    body = compact_notes(ctx, *notes)
    assert "p" * 1500 in body and "l" * 1500 in body
    assert body.count("  | ") == 2 and body.count("flotilla work show <branch>") == 1
    shown = sum(body.count(item.branch) for item in items)
    assert 0 < shown < len(items) and all(body.count(item.branch) <= 1 for item in items)
    assert f"{len(items) - shown} more" in body


def test_compact_bounds_diagnostics_after_identity_and_whole_notes(tmp_path, monkeypatch):
    from flotilla import doctor
    from flotilla.ledger import memos
    me = sess("main session 1")
    ctx = context(tmp_path, me=me, sessions=[me, sess("peer" * 3000)], rows_=rows(row()))
    note = memos.Memo("r1", me.name, "first\n" + "x" * 1480 + "\nlast", NOW.isoformat())
    memos.write(ctx.ledger.state_dir, ctx.ledger.repo_key, note)
    monkeypatch.setattr(doctor, "collect", lambda **kw: [doctor.Finding("bad", "large", "diagnostic" * 1500)])
    said = call("session-start", tmp_path, ctx, {"source": "compact"})
    assert len(said) <= 10_000
    assert said.index("you are main session 1") < said.index("  | last\n") < said.index("diagnostic")
    assert "  | first\n  | " + "x" * 1480 + "\n  | last\n" in said


def test_compact_counts_a_branch_that_cannot_fit(tmp_path):
    from flotilla.ledger import memos
    me = sess("main session 1")
    ctx = context(tmp_path, me=me, rows_=rows(row(branch="feat/" + "x" * 4000)))
    body = compact_notes(ctx, memos.Memo("r1", me.name, "private", NOW.isoformat()))
    assert body == "Omitted notes on 1 branch - run `flotilla work show <branch>`\n"
    assert "private" not in body and "feat/" not in body


def test_compact_lead_then_newest_post_when_adoption_gives_a_second_post(tmp_path):
    from flotilla.ledger import memos
    me = sess("orchestrator 1")
    older = row("old", owner=me.name, state="reserved", branch="fleet/old")
    newer = row("new", owner=me.name, state="reserved", branch="fleet/new", adopted_from="orchestrator 2")
    ctx = context(tmp_path, me=me, rows_=rows(older, newer))
    lead = "l" * memos.MAX_CHARS
    post = "p" * memos.MAX_CHARS
    body = compact_notes(ctx,
                         memos.Memo(older.id, me.name, "x" * memos.MAX_CHARS, "2026-09-27T11:00:00Z"),
                         memos.Memo(newer.id, me.name, post, "2026-09-27T10:30:00-01:00"),
                         memos.Memo(memos.lead_key(me.name), me.name, lead, "2026-09-27T09:00:00Z"))
    assert [line for line in body.splitlines() if line.startswith("  | ")] == ["  | " + lead, "  | " + post]
    assert body.count(older.branch) == 1 and newer.branch not in body
    assert "flotilla work show <branch>" in body


@pytest.mark.parametrize("source", ["startup", "resume", "compact", "clear"])
def test_port_warning_through_session_start(tmp_path, monkeypatch, healthy, capsys, source):
    from test_ledger_cli import port_project, break_ledger_check
    root, old, new = port_project(tmp_path, monkeypatch)
    old.touch()
    monkeypatch.setattr("flotilla.core.census.read_census", lambda **kw: [sess("main session 1", sid="s")])
    payload = json.dumps({"cwd": str(root), "session_id": "s", "source": source})

    def start():
        out = io.StringIO()
        assert hooks.run_hook("session-start", io.StringIO(payload), out=out, now=NOW) == 0
        assert "you are main session 1" in out.getvalue()
        assert "post unknown" not in out.getvalue()   # a failed check must not cost the hook its ledger
        assert old.stem not in capsys.readouterr().err
        return out.getvalue()

    said = start()
    if source in ("startup", "resume"):
        assert old.stem in said and new.stem in said and str(tmp_path / "state") in said
        assert "USER_MANUAL.md" in said and "nothing was moved" in said and "secret" not in said
        with monkeypatch.context() as patch:
            checked = break_ledger_check(patch, old)
            assert old.stem not in start() and checked == [old]
        assert "Only the person decides" in said
        assert "A session must not rename or move these files" in said and "Only tell the person" in said
    else:
        assert old.stem not in said
        with monkeypatch.context() as patch:
            checked = break_ledger_check(patch, old)
            assert old.stem not in start() and not checked
    new.touch()
    assert old.stem not in start()
