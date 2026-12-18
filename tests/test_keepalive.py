"""The seat keep-alive (seat keep-alive design, part 1): what the Stop hook asks a background seat to schedule or
delete, what the Stop guard counts, and the last real turn the prompt hook records."""

import datetime as dt
import io
import json
import os
import time

import pytest

from flotilla import hooks
from flotilla.watch import keepalive
from watchkit import NOW, PR, context, onboarded, row, rows, sess

IDLE = {"background_tasks": [], "session_crons": []}
OWN = {"id": "own1", "schedule": "*/5 * * * *", "recurring": True, "prompt": "check the deploy",
       "next_fire_at": 1798777020000}
MARKED = {"id": "7c925d92", "schedule": "17 4 1 1 *", "recurring": False, "prompt": keepalive.PROMPT,
          "next_fire_at": 1798777020000}
#: Work a seat owns and recorded a wait on: the Stop guard lets it stop, so only the keep-alive speaks.
WAITING = rows(row(state="claimed", waiting_on="the person", note="asked about scope"))


@pytest.fixture
def zone():
    """The machine's local time zone, for one test; put back afterwards."""
    before = os.environ.get("TZ")

    def use(name):
        os.environ["TZ"] = name
        time.tzset()
    yield use
    if before is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = before
    time.tzset()


@pytest.fixture(autouse=True)
def utc(zone):
    zone("UTC")


def stop(tmp_path, ctx, payload, now=NOW):
    onboarded(tmp_path)
    out = io.StringIO()
    data = {"cwd": str(tmp_path), "session_id": ctx.session_id, **payload}
    assert hooks.run_hook("stop", io.StringIO(json.dumps(data)), out=out, gather=lambda root, sid: ctx, now=now) == 0
    said = out.getvalue()
    return json.loads(said) if said else None


def seat(tmp_path, name="main session 1", rows_=WAITING, profile=PR, **kw):
    return context(tmp_path, me=sess(name, **kw), rows_=rows_, profile=profile)


def with_watch(**settings):
    return {**PR, "watch": settings}


# --- arming


def test_a_seat_with_open_work_and_nothing_scheduled_is_asked_for_one_keep_alive_task(tmp_path):
    said = stop(tmp_path, seat(tmp_path), IDLE)
    assert said["decision"] == "block"
    reason = said["reason"]
    # 12:00 UTC + 6 days is 12:00 on Oct 3, a crowded minute: one minute earlier
    expected = f'CronCreate(cron="59 11 3 10 *", recurring=false, prompt={json.dumps(keepalive.PROMPT)})'
    assert expected in reason and reason.count("CronCreate(") == 1
    assert "work wait" not in reason   # the guard has nothing to say: the wait is recorded


def test_the_fire_time_is_the_machines_local_time_and_never_on_the_half_hour(tmp_path, zone):
    zone("Asia/Kolkata")   # +05:30: 12:00 UTC is 17:30 there, a crowded minute
    said = stop(tmp_path, seat(tmp_path), IDLE)
    assert 'cron="29 17 3 10 *"' in said["reason"]


def test_the_task_fires_with_a_prompt_that_ends_the_turn_at_once():
    assert keepalive.PROMPT.startswith(keepalive.MARKER)
    assert "end this turn at once, with no tool call and no text" in keepalive.PROMPT


@pytest.mark.parametrize("payload", [
    {"background_tasks": [], "session_crons": [OWN]},
    {"background_tasks": [], "session_crons": [MARKED]},
    {"background_tasks": [{"id": "t1", "type": "shell", "status": "running"}], "session_crons": []},
], ids=["its own task", "the keep-alive task", "a background task"])
def test_a_seat_holding_any_task_is_asked_for_nothing(tmp_path, payload):
    assert stop(tmp_path, seat(tmp_path), payload) is None


def test_a_seat_with_no_work_and_no_task_is_asked_for_nothing(tmp_path):
    assert stop(tmp_path, seat(tmp_path, rows_={}), IDLE) is None


# --- deleting


def test_a_seat_with_no_work_left_is_asked_to_delete_only_the_keep_alive_task(tmp_path):
    said = stop(tmp_path, seat(tmp_path, rows_={}), {**IDLE, "session_crons": [OWN, MARKED]})
    assert said["decision"] == "block"
    assert 'CronDelete(id="7c925d92")' in said["reason"]
    assert "own1" not in said["reason"] and "CronCreate" not in said["reason"]


def test_a_post_row_alone_is_no_open_work(tmp_path):
    post_row = rows(row(branch="post/main", state="reserved"))
    said = stop(tmp_path, seat(tmp_path, rows_=post_row), {**IDLE, "session_crons": [MARKED]})
    assert 'CronDelete(id="7c925d92")' in said["reason"]


# --- the setting


def test_off_asks_for_nothing_and_deletes_nothing(tmp_path):
    off = with_watch(keep_alive="off")
    assert stop(tmp_path, seat(tmp_path, profile=off), IDLE) is None
    assert stop(tmp_path, seat(tmp_path, rows_={}, profile=off), {**IDLE, "session_crons": [MARKED]}) is None


def turn_at(tmp_path, session_id, at):
    keepalive.record_turn(tmp_path / "flotilla-state", session_id, at)


def test_with_a_time_limit_the_last_task_fires_the_daemons_idle_time_before_the_limit(tmp_path):
    """The firing is a turn, and the daemon's 8 h idle clock runs from it: a seat kept at most 10 h after its last
    real turn has its task fire 2 h after that turn, and is retired about 10 h after it."""
    ctx = seat(tmp_path, profile=with_watch(keep_alive_hours=10))
    turn_at(tmp_path, ctx.session_id, NOW - dt.timedelta(minutes=50))
    said = stop(tmp_path, ctx, IDLE)
    assert 'cron="10 13 27 9 *"' in said["reason"]   # 11:10 + 10 h - 8 h


def test_a_time_limit_whose_window_is_over_asks_for_nothing(tmp_path):
    ctx = seat(tmp_path, profile=with_watch(keep_alive_hours=10))
    turn_at(tmp_path, ctx.session_id, NOW - dt.timedelta(hours=3))   # 09:00 + 2 h is past
    assert stop(tmp_path, ctx, IDLE) is None


@pytest.mark.parametrize("hours", [1, 8])
def test_a_time_limit_within_the_daemons_idle_time_asks_for_nothing(tmp_path, hours):
    """The daemon's own clock retires the seat 8 h after its last turn: a shorter limit needs no task."""
    ctx = seat(tmp_path, profile=with_watch(keep_alive_hours=hours))
    turn_at(tmp_path, ctx.session_id, NOW)
    assert stop(tmp_path, ctx, IDLE) is None


def test_a_time_limit_within_the_daemons_idle_time_asks_for_nothing_whatever_the_clock_says():
    """Said as its own rule, not only as a time already past: a turn stamped a little ahead of this clock (another
    process's write) still gets no task under an 8 h limit."""
    assert keepalive.fire_at(NOW, 8, NOW + dt.timedelta(hours=1)) is None
    assert keepalive.fire_at(NOW, 10, NOW + dt.timedelta(hours=1)) is not None


def pending_at(moment):
    return {**MARKED, "next_fire_at": int(moment.timestamp() * 1000)}


def test_a_limit_set_after_a_no_limit_task_replaces_that_task_in_one_block(tmp_path):
    """The seat armed six days ahead, then the person set a limit: the pending task would keep it past the limit
    (second review of a056ca0, F)."""
    ctx = seat(tmp_path, profile=with_watch(keep_alive_hours=10))
    turn_at(tmp_path, ctx.session_id, NOW - dt.timedelta(minutes=50))
    six_days = pending_at(NOW + dt.timedelta(days=6))
    said = stop(tmp_path, ctx, {**IDLE, "session_crons": [six_days]})["reason"]
    assert 'CronDelete(id="7c925d92")' in said and 'CronCreate(cron="10 13 27 9 *"' in said
    assert said.index("CronDelete") < said.index("CronCreate")
    on_time = pending_at(dt.datetime(2026, 9, 27, 13, 10, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=4))
    assert stop(tmp_path, ctx, {**IDLE, "session_crons": [on_time]}) is None   # within the slack: let be
    with_own = stop(tmp_path, ctx, {**IDLE, "session_crons": [six_days, OWN]})["reason"]
    assert 'CronDelete(id="7c925d92")' in with_own and "CronCreate" not in with_own   # its own task keeps it


def test_a_limit_that_allows_no_task_deletes_a_pending_one(tmp_path):
    ctx = seat(tmp_path, profile=with_watch(keep_alive_hours=8))
    turn_at(tmp_path, ctx.session_id, NOW)
    said = stop(tmp_path, ctx, {**IDLE, "session_crons": [pending_at(NOW + dt.timedelta(days=6))]})["reason"]
    assert 'CronDelete(id="7c925d92")' in said and "CronCreate" not in said


def test_a_limit_within_the_daemons_idle_time_deletes_a_pending_task_with_no_recorded_turn(tmp_path):
    """Such a limit allows no task whatever the last turn was, so a missing record changes nothing (fourth review
    of a056ca0, 1)."""
    ctx = seat(tmp_path, profile=with_watch(keep_alive_hours=8))
    said = stop(tmp_path, ctx, {**IDLE, "session_crons": [pending_at(NOW + dt.timedelta(days=6))]})["reason"]
    assert 'CronDelete(id="7c925d92")' in said and "CronCreate" not in said


def test_a_limit_with_no_recorded_turn_lets_a_pending_task_be(tmp_path):
    """No recorded turn: the hook cannot tell when the limit ends, so it asks nothing, as when it would arm (third
    review of a056ca0, 1)."""
    ctx = seat(tmp_path, profile=with_watch(keep_alive_hours=10))
    assert stop(tmp_path, ctx, {**IDLE, "session_crons": [pending_at(NOW + dt.timedelta(days=6))]}) is None


def test_the_guard_and_the_keep_alive_replacement_share_one_block(tmp_path):
    handed = rows(row(state="handed", reader="review session 1", tip="abc1234def"))
    ctx = seat(tmp_path, "review session 1", rows_=handed, profile=with_watch(keep_alive_hours=10))
    turn_at(tmp_path, ctx.session_id, NOW - dt.timedelta(minutes=50))
    said = stop(tmp_path, ctx, {**IDLE, "session_crons": [pending_at(NOW + dt.timedelta(days=6))]})
    assert said["decision"] == "block" and "work wait" in said["reason"]
    assert 'CronDelete(id="7c925d92")' in said["reason"] and 'CronCreate(cron="10 13 27 9 *"' in said["reason"]


def test_without_a_limit_a_pending_task_is_let_be(tmp_path):
    assert stop(tmp_path, seat(tmp_path), {**IDLE, "session_crons": [pending_at(NOW + dt.timedelta(days=6))]}) \
        is None


def test_the_longest_limit_is_as_long_as_a_turns_record_is_kept(tmp_path):
    """A 60-day limit lost its turn record at day 30 and the seat was retired early (fourth review of a056ca0, 2)."""
    assert keepalive.MOST_HOURS == 720 and dt.timedelta(hours=keepalive.MOST_HOURS) == keepalive.TURNS_KEPT
    chosen = keepalive.settings(with_watch(keep_alive_hours=24 * 60))
    assert chosen.hours == 720 and "more than the most, 30 days; 720 is used" in chosen.notes[0]
    assert keepalive.settings(with_watch(keep_alive_hours=720)) == keepalive.Settings(hours=720)
    ctx = seat(tmp_path, profile=with_watch(keep_alive_hours=24 * 60))
    turn_at(tmp_path, ctx.session_id, NOW - dt.timedelta(days=29))
    keepalive.record_turn(tmp_path / "flotilla-state", "another session", NOW)   # a write drops records past 30 days
    assert keepalive.last_turn(tmp_path / "flotilla-state", ctx.session_id) is not None
    said = stop(tmp_path, ctx, IDLE)["reason"]   # 08-29 12:00 + 720 h - 8 h = 09-28 04:00, one minute early
    assert 'cron="59 3 28 9 *"' in said


def test_a_huge_limit_is_read_as_the_most_and_says_so(tmp_path):
    chosen = keepalive.settings(with_watch(keep_alive_hours=10 ** 15))
    assert chosen.hours == keepalive.MOST_HOURS and "more than the most" in chosen.notes[0]
    ctx = seat(tmp_path, profile=with_watch(keep_alive_hours=10 ** 15))
    turn_at(tmp_path, ctx.session_id, NOW)
    assert 'cron="59 11 3 10 *"' in stop(tmp_path, ctx, IDLE)["reason"]   # capped at the horizon, no overflow


def test_a_time_limit_with_no_recorded_turn_asks_for_nothing(tmp_path):
    assert stop(tmp_path, seat(tmp_path, profile=with_watch(keep_alive_hours=10)), IDLE) is None


def test_a_time_limit_is_capped_at_the_horizon(tmp_path):
    ctx = seat(tmp_path, profile=with_watch(keep_alive_hours=1000))
    turn_at(tmp_path, ctx.session_id, NOW)
    said = stop(tmp_path, ctx, IDLE)
    assert 'cron="59 11 3 10 *"' in said["reason"]


@pytest.mark.parametrize("watch, mode, hours, noted", [
    ({}, "work", 0, 0),
    ({"keep_alive": "off", "keep_alive_hours": "12"}, "off", 12, 0),
    ({"keep_alive": "sometimes"}, "work", 0, 1),
    ({"keep_alive": False, "keep_alive_hours": -3}, "off", 0, 1),
    ({"keep_alive": True}, "work", 0, 0),
    ({"keep_alive_hours": 1.5}, "work", 0, 1),
])
def test_the_settings_fall_back_to_their_defaults_and_say_so(watch, mode, hours, noted):
    found = keepalive.settings({"watch": watch})
    assert (found.mode, found.hours, len(found.notes)) == (mode, hours, noted)
    assert all("is used" in note for note in found.notes)


def test_a_setting_that_falls_back_is_said_once_in_the_fleet_view(tmp_path, monkeypatch):
    from contextlib import redirect_stdout

    from flotilla import cli
    from flotilla.onboard.tomlw import render_toml
    from flotilla.posts import install_templates
    from ledgerkit import commit, git, repo_with_origin
    monkeypatch.setenv("FLOTILLA_NO_CENSUS", "1")
    root = repo_with_origin(tmp_path)
    (root / ".flotilla").mkdir()
    profile = {"schema": 1, "trunk": {"branch": "main"}, "flow": {"mode": "pr"}, "review": {"depth": "every"},
               "fleet": {"model": "opus"}, "watch": {"keep_alive": "always", "keep_alive_hours": "two"}}
    (root / ".flotilla" / "project.toml").write_text(render_toml(profile), encoding="utf-8")
    install_templates(root)
    git(root, "add", ".flotilla")
    commit(root, "onboard")
    git(root, "push", "-q", "origin", "main")
    out = io.StringIO()
    with redirect_stdout(out):
        assert cli.main(["fleet", "--root", str(root)]) == 0
    text = out.getvalue()
    assert text.count("`[watch] keep_alive` = 'always'") == 1 and '"work" is used' in text
    assert text.count("`[watch] keep_alive_hours` = 'two' is not a whole number of hours") == 1


# --- the Stop guard beside it


def test_the_guard_does_not_count_the_keep_alive_task_as_something_that_will_wake_the_seat(tmp_path):
    handed = rows(row(state="handed", reader="review session 1", tip="abc1234def"))
    said = stop(tmp_path, seat(tmp_path, "review session 1", rows_=handed), {**IDLE, "session_crons": [MARKED]})
    assert said["decision"] == "block" and "work wait" in said["reason"]
    assert "CronCreate" not in said["reason"] and "CronDelete" not in said["reason"]


def test_the_guard_still_honours_the_seats_own_task(tmp_path):
    handed = rows(row(state="handed", reader="review session 1", tip="abc1234def"))
    payload = {**IDLE, "session_crons": [OWN, MARKED]}
    assert stop(tmp_path, seat(tmp_path, "review session 1", rows_=handed), payload) is None


def test_the_guard_and_the_keep_alive_share_one_block(tmp_path):
    handed = rows(row(state="handed", reader="review session 1", tip="abc1234def"))
    said = stop(tmp_path, seat(tmp_path, "review session 1", rows_=handed), IDLE)
    assert said["decision"] == "block"
    assert "work wait" in said["reason"] and "CronCreate(" in said["reason"]


def test_a_second_stop_in_a_row_is_let_through(tmp_path):
    handed = rows(row(state="handed", reader="review session 1", tip="abc1234def"))
    assert stop(tmp_path, seat(tmp_path, "review session 1", rows_=handed), {**IDLE, "stop_hook_active": True}) \
        is None
    assert stop(tmp_path, seat(tmp_path, rows_={}), {**IDLE, "session_crons": [MARKED], "stop_hook_active": True}) \
        is None


@pytest.mark.parametrize("payload", [{"background_tasks": []}, {"background_tasks": [], "session_crons": None},
                                     {}], ids=["no crons", "crons not a list", "nothing"])
def test_a_stop_that_does_not_list_the_tasks_asks_for_nothing(tmp_path, payload):
    assert stop(tmp_path, seat(tmp_path), payload) is None


# --- which sessions


def test_an_interactive_session_is_never_asked(tmp_path):
    me = sess("main session 1", kind="interactive", status="idle")
    assert stop(tmp_path, context(tmp_path, me=me, rows_=WAITING), IDLE) is None


def test_a_session_holding_no_post_is_never_asked(tmp_path):
    scribe = rows(row(owner="scribe 1", waiting_on="the person", note="asked"))
    assert stop(tmp_path, seat(tmp_path, "scribe 1", rows_=scribe), IDLE) is None


def test_a_census_or_ledger_that_cannot_be_read_asks_for_nothing(tmp_path):
    assert stop(tmp_path, context(tmp_path, me=None, census_error="down"), IDLE) is None
    assert stop(tmp_path, context(tmp_path, me=sess("main session 1"), ledger_error="unreadable"), IDLE) is None


def test_an_owner_whose_work_is_in_review_has_open_work(tmp_path):
    in_review = rows(row(state="handed", reader="review session 1", tip="abc1234def"))
    said = stop(tmp_path, seat(tmp_path, "main session 1", rows_=in_review), IDLE)
    assert "CronCreate(" in said["reason"] and "work wait" not in said["reason"]


def test_the_named_reader_of_work_returned_for_fixes_has_open_work(tmp_path):
    returned = rows(row(state="fixing", reader="review session 1"))
    said = stop(tmp_path, seat(tmp_path, "review session 1", rows_=returned), IDLE)
    assert "CronCreate(" in said["reason"]


def test_a_reader_whose_reading_is_done_has_no_open_work_there(tmp_path):
    accepted = rows(row(state="accepted", reader="review session 1"))
    assert stop(tmp_path, seat(tmp_path, "review session 1", rows_=accepted), IDLE) is None


def test_a_seat_a_builder_waits_on_has_open_work(tmp_path):
    asked = rows(row(owner="main session 2", waiting_on="review session 1", note="is the schema right?"))
    said = stop(tmp_path, seat(tmp_path, "review session 1", rows_=asked), IDLE)
    assert "CronCreate(" in said["reason"]


def test_a_seat_is_not_kept_alive_by_other_seats_work(tmp_path):
    others = rows(row(owner="main session 2", waiting_on="the person", note="asked"))
    assert stop(tmp_path, seat(tmp_path, "main session 1", rows_=others), IDLE) is None


def test_the_orchestrator_is_kept_alive_by_any_open_row(tmp_path):
    others = rows(row(owner="main session 2", waiting_on="the person", note="asked"))
    said = stop(tmp_path, seat(tmp_path, "orchestrator 1", rows_=others), IDLE)
    assert "CronCreate(" in said["reason"]


def test_the_orchestrator_is_kept_alive_by_a_question_waiting_on_the_person(tmp_path, monkeypatch):
    from flotilla.broker import queue
    monkeypatch.setattr(queue, "live", lambda state, repo, **kw: ["a question"])
    said = stop(tmp_path, seat(tmp_path, "orchestrator 1", rows_={}), IDLE)
    assert "CronCreate(" in said["reason"]


def test_the_orchestrator_with_nothing_open_lets_its_task_go(tmp_path):
    post_row = rows(row(branch="post/orchestrator", owner="orchestrator 1", state="reserved"))
    said = stop(tmp_path, seat(tmp_path, "orchestrator 1", rows_=post_row), {**IDLE, "session_crons": [MARKED]})
    assert 'CronDelete(id="7c925d92")' in said["reason"]


# --- the last real turn


def prompt(tmp_path, ctx, text, now=NOW):
    onboarded(tmp_path)
    data = {"cwd": str(tmp_path), "session_id": ctx.session_id, "prompt": text}
    assert hooks.run_hook("prompt", io.StringIO(json.dumps(data)), out=io.StringIO(), gather=lambda root, sid: ctx,
                          now=now) == 0


def test_a_real_turn_is_recorded_and_the_keep_alive_firing_is_not(tmp_path):
    ctx = seat(tmp_path)
    state = tmp_path / "flotilla-state"
    prompt(tmp_path, ctx, "a letter: feat/x is yours to fix")
    assert keepalive.last_turn(state, ctx.session_id) == NOW
    prompt(tmp_path, ctx, keepalive.PROMPT, now=NOW + dt.timedelta(days=6))
    assert keepalive.last_turn(state, ctx.session_id) == NOW


def test_the_keep_alive_firing_turn_is_told_nothing_and_is_not_the_persons(tmp_path):
    from flotilla.watch import shown
    handed = rows(row(state="handed", reader="review session 1", tip="abc1234def"))
    ctx = seat(tmp_path, "review session 1", rows_=handed)
    onboarded(tmp_path)

    def said(text):
        out = io.StringIO()
        data = {"cwd": str(tmp_path), "session_id": ctx.session_id, "prompt": text, "prompt_id": "p1"}
        assert hooks.run_hook("prompt", io.StringIO(json.dumps(data)), out=out, gather=lambda root, sid: ctx,
                              now=NOW) == 0
        return out.getvalue()
    assert said(keepalive.PROMPT) == ""
    assert not shown._pending_path(tmp_path / "state", ctx.session_id).exists()   # no turn held for the person
    assert not shown.persons_prompt(keepalive.PROMPT) and shown.KEEP_ALIVE == keepalive.MARKER
    assert "your move" in said("a letter: feat/x is yours to read")   # a real turn is told as before


def test_the_turns_record_keeps_each_session_once_and_forgets_old_ones(tmp_path):
    state = tmp_path / "state"
    keepalive.record_turn(state, "old", NOW - dt.timedelta(days=40))
    keepalive.record_turn(state, "a", NOW - dt.timedelta(hours=1))
    keepalive.record_turn(state, "a", NOW)
    keepalive.record_turn(state, "b", NOW)
    assert keepalive.last_turn(state, "a") == NOW and keepalive.last_turn(state, "old") is None
    from flotilla.core.storage import LocalLogStore
    records = LocalLogStore(state / "fleet").read("turns").records
    assert sorted(record["session_id"] for record in records) == ["a", "b"]
