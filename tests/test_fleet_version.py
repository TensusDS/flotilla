"""What a session runs on, recorded by its hooks (model version design, part 1): the model Claude Code names, the
Claude Code version its hook's environment names, and whether background tasks ran when its last turn ended."""

import datetime as dt
import io
import json

import pytest

from flotilla import hooks
from flotilla.fleet import override, version

NOW = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc)
LATER = NOW + dt.timedelta(hours=1)


def record(state, sid="sid-1"):
    return override.sessions(state).get(sid, {})


def told(state, model="claude-opus-5-5", *, by="stop", sid="sid-1", now=NOW, **fields):
    override.record_session(state, sid, by=by, now=now, model=model, **fields)


@pytest.mark.parametrize("env, found", [
    ({"AI_AGENT": "claude-code_2-1-354_harness"}, "2.1.354"),
    ({"AI_AGENT": "claude-code_2-1-354_agent"}, "2.1.354"),
    ({"CLAUDE_CODE_EXECPATH": "/opt/claude/versions/2.1.354"}, "2.1.354"),
    ({"AI_AGENT": "another-agent", "CLAUDE_CODE_EXECPATH": "/opt/claude/versions/2.1.354"}, "2.1.354"),
    ({"CLAUDE_CODE_EXECPATH": "/opt/pyenv/versions/3.11.4/bin/claude"}, ""),
    ({"AI_AGENT": "claude-code"}, ""),
    ({}, ""),
])
def test_a_hook_reads_its_sessions_claude_code_version_from_its_environment(env, found):
    assert version.of_session(env) == found


@pytest.mark.parametrize("program, found", [
    ("/opt/claude/versions/2.1.353", "2.1.353"),
    ("/opt/claude/versions/2.1.353 (deleted)", "2.1.353"),   # the version was pruned while its session runs on
    ("/opt/pyenv/versions/3.11.4/bin/python3.11", ""),
    ("/usr/bin/node", ""),
    (None, ""),
])
def test_a_sessions_process_names_its_version(tmp_path, monkeypatch, program, found):
    monkeypatch.setattr(version, "PROC", tmp_path)
    (tmp_path / "77").mkdir()
    if program:
        (tmp_path / "77" / "exe").symlink_to(program)
    assert version.of_process(77) == found
    assert version.of_process(78) == "" and version.of_process(None) == ""


def test_the_process_is_read_only_where_nothing_was_recorded(tmp_path, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(version, "PROC", tmp_path)
    (tmp_path / "77").mkdir()
    (tmp_path / "77" / "exe").symlink_to("/opt/claude/versions/2.1.353")
    session = SimpleNamespace(pid=77, started_at_ms=None)
    assert version.known(session, {}) == {"version": "2.1.353"}
    assert version.known(session, {"version": "2.1.354"}) == {"version": "2.1.354"}
    assert version.known(SimpleNamespace(pid=78, started_at_ms=None), {"tasks": False}) == {"tasks": False}


def test_a_model_told_before_the_process_started_is_not_joined_to_its_version(tmp_path, monkeypatch):
    """Claude Code moves some idle sessions to a new version by itself. The model an earlier release's hook recorded
    then belongs to the process before: joined to the new one's version it would say what an alias gives there."""
    from types import SimpleNamespace
    monkeypatch.setattr(version, "PROC", tmp_path)
    (tmp_path / "77").mkdir()
    (tmp_path / "77" / "exe").symlink_to("/opt/claude/versions/2.1.354")
    session = SimpleNamespace(pid=77, started_at_ms=int(NOW.timestamp() * 1000) + 400)
    told = {"model": "claude-opus-5-5", "by": "start", "tasks": False}

    def known(at, session=session, **more):
        return version.known(session, {**told, **({"at": at} if at else {}), **more})
    same_second, before = NOW.isoformat(), (NOW - dt.timedelta(seconds=1)).isoformat()
    assert known(same_second) == {**told, "at": same_second, "version": "2.1.354"}   # records keep whole seconds
    assert known(before) == {"tasks": False, "at": before, "version": "2.1.354"}
    assert known("") == {"tasks": False, "version": "2.1.354"}   # when it was told is not known
    assert "model" not in known("yesterday")
    assert "model" not in known(same_second, SimpleNamespace(pid=77, started_at_ms=None))
    assert known(before, version="2.1.353")["model"] == "claude-opus-5-5"   # told together: they belong together


def test_what_a_hook_says_replaces_the_start_and_the_sessions_own_word(tmp_path):
    told(tmp_path, "claude-opus-5-5", by="start")
    told(tmp_path, "claude-opus-5-6", version="2.1.354", tasks=False)
    assert record(tmp_path) == {"model": "claude-opus-5-6", "by": "stop", "version": "2.1.354", "tasks": False,
                                "at": NOW.isoformat(timespec="seconds")}
    override.record_session_model(tmp_path, "sid-1", "fable", now=NOW, said=True)
    assert record(tmp_path)["model"] == "fable" and record(tmp_path)["version"] == "2.1.354"
    told(tmp_path, "claude-opus-5-6", version="2.1.354", tasks=False)
    assert override.session_models(tmp_path, "sid-1") == ["claude-opus-5-6"]


def test_a_record_that_did_not_change_is_not_written(tmp_path, monkeypatch):
    """Every seat's every turn passes here: the same facts an hour later touch neither the file nor its lock."""
    told(tmp_path, version="2.1.354", tasks=False)
    path = tmp_path / override.FILE
    before = (path.read_bytes(), path.stat().st_mtime_ns)

    def locked(state):
        raise AssertionError("the lock was taken for a record that did not change")
    with monkeypatch.context() as patched:
        patched.setattr(override, "_edit", locked)
        told(tmp_path, version="2.1.354", tasks=False, now=LATER)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    told(tmp_path, version="2.1.354", tasks=True, now=LATER)
    assert record(tmp_path)["tasks"] is True and record(tmp_path)["at"] == LATER.isoformat(timespec="seconds")


def test_no_model_named_keeps_the_one_recorded(tmp_path):
    told(tmp_path, by="start")
    told(tmp_path, None, tasks=False)
    assert record(tmp_path)["model"] == "claude-opus-5-5" and record(tmp_path)["by"] == "start"
    told(tmp_path, None, sid="sid-new")
    assert "sid-new" not in override.sessions(tmp_path)   # nothing said of it: no record


def test_a_model_is_not_carried_over_to_another_claude_code_version(tmp_path):
    """A respawned seat's SessionStart may name no model: the one recorded ran on the old version, and what the
    alias gives on the new one is not known until Claude Code says it."""
    told(tmp_path, version="2.1.353", tasks=False)
    told(tmp_path, None, by="start", version="2.1.354")
    assert record(tmp_path)["version"] == "2.1.354" and "model" not in record(tmp_path)
    assert override.session_models(tmp_path, "sid-1") == []
    told(tmp_path, "claude-opus-5-6", version="2.1.354", tasks=False)
    assert override.session_models(tmp_path, "sid-1") == ["claude-opus-5-6"]


def test_a_model_recorded_before_versions_were_is_not_carried_over_a_start(tmp_path):
    """The start of a new process, over a record an earlier release left: which version its model ran on is not
    known, so it is no word on the one started now."""
    told(tmp_path, by="start")
    told(tmp_path, None, by="start", version="2.1.354")
    assert record(tmp_path)["version"] == "2.1.354" and "model" not in record(tmp_path)


def test_what_a_hook_cannot_read_is_not_kept_from_before(tmp_path):
    """A stale version would mark a seat older for good; a stale "no background task" would call it free."""
    told(tmp_path, version="2.1.353", tasks=False)
    told(tmp_path, version="", tasks=None)
    assert "version" not in record(tmp_path) and "tasks" not in record(tmp_path)


def test_a_damaged_record_reads_as_nothing(tmp_path):
    (tmp_path / override.FILE).write_text(json.dumps({"sessions": {
        "a": "x", "b": {"model": 5, "version": "new", "tasks": "yes", "by": 3},
        "c": {"model": "claude-opus-5-5", "version": "2.1.354", "tasks": True}}}), encoding="utf-8")
    assert override.sessions(tmp_path) == {"b": {}, "c": {"model": "claude-opus-5-5", "version": "2.1.354",
                                                         "tasks": True}}
    told(tmp_path, sid="a")   # and is written over
    assert record(tmp_path, "a")["model"] == "claude-opus-5-5"
    (tmp_path / override.FILE).write_text(json.dumps({"sessions": ["a"]}), encoding="utf-8")
    assert override.sessions(tmp_path) == {} and override.session_models(tmp_path, "a") == []


@pytest.fixture
def seat(tmp_path, monkeypatch):
    """A session of an onboarded project whose hooks run on Claude Code 2.1.354."""
    from watchkit import context, onboarded, sess
    onboarded(tmp_path)
    monkeypatch.setenv("AI_AGENT", "claude-code_2-1-354_harness")
    ctx = context(tmp_path, me=sess("main session 1", sid="sid-1"))

    def run(event, gather=None, **payload):
        out = io.StringIO()
        data = {"cwd": str(tmp_path), "session_id": "sid-1", **payload}
        assert hooks.run_hook(event, io.StringIO(json.dumps(data)), out=out, now=NOW,
                              gather=gather or (lambda root, sid: ctx)) == 0
        return out.getvalue()
    return run


@pytest.fixture
def state(tmp_path):
    return tmp_path / "flotilla-state"


def test_a_stop_records_the_model_the_version_and_the_background_tasks(seat, state):
    seat("stop", model="claude-opus-5-6", background_tasks=[], session_crons=[])
    assert record(state) == {"model": "claude-opus-5-6", "version": "2.1.354", "tasks": False, "by": "stop",
                             "at": NOW.isoformat(timespec="seconds")}
    seat("stop", model="claude-opus-5-6", background_tasks=[{"id": "t1", "status": "running"}], session_crons=[])
    assert record(state)["tasks"] is True
    seat("stop", model="claude-opus-5-6")   # the task registry could not be reached: unknown, not "none"
    assert "tasks" not in record(state)


def test_a_stop_that_names_no_model_leaves_the_recorded_one(seat, state):
    told(state, by="start")
    seat("stop", background_tasks=[], session_crons=[])
    assert override.session_models(state, "sid-1") == ["claude-opus-5-5"]


def test_a_stop_is_recorded_when_the_census_and_the_ledger_fail(seat, state):
    def broken(root, sid):
        raise RuntimeError("no census")
    seat("stop", gather=broken, model="claude-opus-5-6", background_tasks=[])
    assert record(state)["model"] == "claude-opus-5-6"


def test_a_model_switch_is_recorded_at_once_and_says_nothing(seat, state):
    told(state, "claude-fable-5-2", version="2.1.354", tasks=False)

    def asked(root, sid):
        raise AssertionError("a switch needs neither the census nor the ledger")
    said = seat("model-switch", gather=asked, from_model="claude-fable-5-2", to_model="claude-opus-5-6",
                source="command")
    assert said == ""   # Claude Code hands this hook's output to the model
    assert record(state)["model"] == "claude-opus-5-6" and record(state)["by"] == "switch"
    assert record(state)["tasks"] is False


def test_a_start_records_the_version_with_or_without_a_model(seat, state, monkeypatch):
    from flotilla import doctor
    monkeypatch.setattr(doctor, "collect", lambda **kw: [])
    seat("session-start", source="startup", model="claude-opus-5-6")
    assert record(state)["model"] == "claude-opus-5-6" and record(state)["version"] == "2.1.354"
    monkeypatch.setenv("AI_AGENT", "claude-code_2-1-360_harness")   # restarted: a new process of the same session
    seat("session-start", source="resume")
    assert record(state)["version"] == "2.1.360" and "model" not in record(state)


def test_a_record_that_cannot_be_kept_breaks_no_hook_and_is_known_to_be_missing(seat, state, monkeypatch, capsys):
    """The stop's other answers stand, and the seat is not taken for free on what an earlier turn left."""
    from flotilla.watch import fired

    def busy(*args, **kwargs):
        raise override.Busy("locked")
    monkeypatch.setattr(override, "record_session", busy)
    for event in ("stop", "model-switch"):
        assert seat(event, model="claude-opus-5-6", to_model="claude-opus-5-6", background_tasks=[],
                    session_crons=[]) == ""
        assert "could not be recorded: locked" in capsys.readouterr().err
    trace = fired.read(state, "sid-1")
    assert trace["stop-unrecorded"] == trace["stop"]


def test_no_hook_asks_claude_for_its_version(seat, state, monkeypatch):
    def asked(*args, **kwargs):
        raise AssertionError("a hook asked `claude --version`")
    monkeypatch.setattr(version, "RUN", asked)
    seat("stop", model="claude-opus-5-6", background_tasks=[], session_crons=[])
    seat("model-switch", to_model="claude-opus-5-6")
    seat("prompt", prompt="go on")
    assert record(state)["version"] == "2.1.354"


def test_the_switch_ends_the_note_at_the_next_prompt(tmp_path, monkeypatch):
    """Issue #7: the person switched the orchestrator back to the fleet's model, and the note went on comparing the
    model the session started on."""
    from flotilla.ledger.commands import open_ledger
    from flotilla.watch.context import Context
    from test_override import _lead_world
    root, lead = _lead_world(tmp_path, monkeypatch)
    ledger = open_ledger(root)
    ctx = Context(root=root, session_id="sid-lead", sessions=[lead], me=lead, ledger=ledger, rows=ledger.rows())

    def switched(model):
        data = {"cwd": str(root), "session_id": "sid-lead", "to_model": model, "source": "command"}
        hooks.run_hook("model-switch", io.StringIO(json.dumps(data)), out=io.StringIO(),
                       gather=lambda root, sid: ctx, now=NOW)
    switched("claude-fable-5-2")
    told_, notice = hooks._override(ctx, {"prompt": "how is it going"}, NOW)
    assert "runs on claude-fable-5-2" in told_ and notice.what == "fable"
    switched("claude-opus-5-6")
    assert hooks._override(ctx, {"prompt": "and now"}, NOW + dt.timedelta(minutes=2)) == \
        ("", override.Notice(lead=True))
