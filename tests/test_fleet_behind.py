"""Which seats an update of Claude Code left behind (model version design, part 2): `older` compares versions, `behind`
needs a session of the same family that answered on the installed one."""

import dataclasses
import datetime as dt
import subprocess

import pytest

from flotilla.fleet import override, version
from test_fleet_cli import onboarded, run_cli

NOW = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc)
OLD, NEW = "2.1.353", "2.1.354"
SEAT = {"model": "claude-opus-5-5", "version": OLD}
ANSWERED = {"model": "claude-opus-5-6", "version": NEW}


def gives(raised="opus", seat=SEAT, installed=NEW, others=(ANSWERED,)):
    return version.gives(raised, seat, installed, {"seat": seat, **{f"s{n}": item for n, item in enumerate(others)}})


@pytest.mark.parametrize("name, read", [
    ("claude-opus-5-6", ("opus", (5, 6))),
    ("claude-opus-5-6[1m]", ("opus", (5, 6))),
    ("claude-opus-5-6-20261120", ("opus", (5, 6))),
    ("claude-3-5-sonnet-20241022", ("sonnet", (3, 5))),
    ("claude-newfamily-1", ("newfamily", (1,))),
    ("claude-opus-5-0", ("opus", (5,))),
    ("opus", None), ("claude-opus", None), ("claude-opus-5-6-fast", None), ("claude-opus-20261120", None),
    ("us.anthropic.claude-opus-5-6-v1", None), ("gateway/opus-5-6", None), ("", None), (None, None),
])
def test_a_model_id_is_read_as_a_family_and_a_version_or_not_at_all(name, read):
    assert version.model(name) == read


def test_a_seat_is_older_when_its_claude_code_is():
    assert version.older(SEAT, NEW)
    assert version.older({"version": "2.1.99"}, "2.1.100")   # compared as numbers
    assert not version.older(ANSWERED, NEW)
    assert not version.older(SEAT, "2.1.352")   # downgraded since
    assert not version.older({"model": "claude-opus-5-5"}, NEW) and not version.older(SEAT, "")


def test_an_older_seat_is_behind_a_session_of_its_family_that_answered_on_the_installed_version():
    assert gives() == "claude-opus-5-6"
    assert gives(raised="opus[1m]", seat={**SEAT, "model": "claude-opus-5-5[1m]"}) == "claude-opus-5-6"
    assert gives(others=[ANSWERED, {**ANSWERED, "model": "claude-opus-5-7[1m]"}, {**ANSWERED}]) == "claude-opus-5-7"


def test_seats_raised_on_the_alias_are_the_evidence_when_there_are_any():
    """Another session may run on a full id somebody typed: it says nothing of what `opus` gives."""
    typed = {**ANSWERED, "model": "claude-opus-5-7"}

    def says(*seats, others=(typed,)):
        return version.gives("opus", SEAT, NEW, {f"s{n}": item for n, item in enumerate(others)}, seats)
    alias = {**ANSWERED, "at": "2026-12-22T10:00:00+00:00"}
    assert says(("opus", alias)) == "claude-opus-5-6"
    assert says(("opus[1m]", alias)) == "claude-opus-5-6"
    assert says(("opus", {**ANSWERED, "model": "claude-opus-5-5"})) == ""   # `opus` still gives the seat's own model
    newer = {**ANSWERED, "model": "claude-opus-5-8", "at": "2026-12-22T11:00:00+00:00"}
    assert says(("opus", newer), ("opus", alias)) == "claude-opus-5-8"   # the newest word, whatever the order
    assert says(("opus", alias), ("opus", newer)) == "claude-opus-5-8"
    assert says(("opus", {**newer, "model": "claude-opus-5-6"}), ("opus", {**alias, "model": "claude-opus-5-8"})) == \
        "claude-opus-5-6"
    # none of these is such a seat: the other sessions' word is taken, as before
    for seat in (("claude-opus-5-6", alias), ("sonnet", {**alias, "model": "claude-sonnet-5-6"}), ("sonnet", alias),
                 ("opus", {**alias, "version": OLD}), ("opus", {"version": NEW}), ("", alias),
                 ("opus", {**alias, "model": "claude-sonnet-5-6"})):
        assert says(seat) == "claude-opus-5-7", seat


@pytest.mark.parametrize("why, changed", [
    ("nobody has answered on the installed version yet", {"others": []}),
    ("the higher model was seen on another version", {"others": [{**ANSWERED, "version": "2.1.352"}]}),
    ("the seat runs on the installed version: a restart changes nothing", {"seat": {**SEAT, "version": NEW}}),
    ("it was raised on a full id, and asked for that version", {"raised": "claude-opus-5-5"}),
    ("a provider's full id is one too", {"raised": "us.anthropic.claude-opus-5-5-v1"}),
    ("the seat's raise recorded no model", {"raised": ""}),
    ("another family answered", {"others": [{**ANSWERED, "model": "claude-sonnet-5-6"}]}),
    ("the seat was switched to another family", {"seat": {**SEAT, "model": "claude-sonnet-5-5"}}),
    ("the evidence is lower", {"others": [{**ANSWERED, "model": "claude-opus-5-4"}]}),
    ("the evidence is the same", {"others": [{**ANSWERED, "model": "claude-opus-5-5"}]}),
    ("the seat's id has no known shape", {"seat": {**SEAT, "model": "opus-large"}}),
    ("the evidence has no known shape", {"others": [{**ANSWERED, "model": "claude-opus-next"}]}),
    ("the seat has no record", {"seat": {}}),
    ("the seat's version is not known", {"seat": {"model": "claude-opus-5-5"}}),
    ("`claude --version` did not answer", {"installed": ""}),
])
def test_a_seat_is_not_marked_when(why, changed):
    assert gives(**changed) == "", why


@pytest.mark.parametrize("answer, read", [
    (subprocess.CompletedProcess([], 0, "2.1.354 (Claude Code)\n", ""), "2.1.354"),
    (subprocess.CompletedProcess([], 1, "2.1.354 (Claude Code)\n", ""), ""),
    (subprocess.CompletedProcess([], 0, "an update is being installed\n", ""), ""),
    (subprocess.TimeoutExpired(["claude"], 30), ""),
    (FileNotFoundError("claude"), ""),
])
def test_the_installed_version_is_claudes_own_answer(monkeypatch, answer, read):
    def run(cmd, **kwargs):
        assert cmd == ["claude", "--version"] and kwargs["timeout"]
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(version, "RUN", run)
    assert version.installed() == read


@pytest.fixture
def two_seats(tmp_path, monkeypatch):
    """`flotilla fleet` over two seats raised on `opus`."""
    from fleetkit import FakeClaude
    from flotilla.core import paths
    from flotilla.core.storage import LocalLogStore
    from flotilla.fleet import spawn
    from flotilla.ledger.commands import open_ledger
    root = onboarded(tmp_path, monkeypatch)
    fake = FakeClaude()
    ledger = open_ledger(root)
    ledger.run = fake
    spawn.spawn(ledger, {"main": 2}, census=fake.census, store=LocalLogStore(tmp_path / "names"), caller="test",
                wait=0.1, poll=0.05, sleep=lambda s: None)
    monkeypatch.setattr("flotilla.fleet.commands.census", fake.census)
    monkeypatch.setattr(version, "RUN", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, NEW, ""))

    def told(who, model, on):
        sid = who if isinstance(who, str) else fake.sessions[who].session_id
        override.record_session(paths.state_dir(), sid, by="stop", now=NOW, model=model, version=on, tasks=False)

    def lines():
        code, out = run_cli("fleet", "--root", str(root))
        assert code == 0, out
        return [found for found in out.splitlines() if found.startswith("main session ")]
    return told, lines


@pytest.fixture
def fleet(tmp_path, monkeypatch):
    """`flotilla fleet` over one raised seat, on a machine with Claude Code NEW installed; asks are counted."""
    from fleetkit import FakeClaude
    from flotilla.core.storage import LocalLogStore
    from flotilla.fleet import spawn
    from flotilla.ledger.commands import open_ledger
    root = onboarded(tmp_path, monkeypatch)
    fake = FakeClaude()
    ledger = open_ledger(root)
    ledger.run = fake
    spawn.spawn(ledger, {"main": 1}, census=fake.census, store=LocalLogStore(tmp_path / "names"), caller="test",
                wait=0.1, poll=0.05, sleep=lambda s: None)
    monkeypatch.setattr("flotilla.fleet.commands.census", fake.census)
    asked = []

    def run(cmd, **kwargs):
        asked.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, f"{NEW} (Claude Code)\n", "")
    monkeypatch.setattr(version, "RUN", run)

    def line():
        code, out = run_cli("fleet", "--root", str(root))
        assert code == 0, out
        return next(found for found in out.splitlines() if found.startswith("main session 1 "))
    from flotilla.core import paths
    line.sessions = fake.sessions

    def told(sid, model, on):
        override.record_session(paths.state_dir(), sid, by="stop", now=NOW, model=model, version=on, tasks=False)
    return line, told, fake.sessions[0].session_id, asked


def test_the_fleet_says_what_each_seat_really_runs_on(fleet):
    line, told, seat, asked = fleet
    assert "model opus, compacts near 200k" in line() and asked == []   # nothing recorded: as before, and no ask
    told(seat, "claude-opus-5-6", NEW)
    assert line().endswith("model opus (claude-opus-5-6), compacts near 200k")
    told(seat, "claude-opus-5-5", OLD)
    assert line().endswith("model opus (claude-opus-5-5), compacts near 200k, started on Claude Code 2.1.353 "
                           "(2.1.354 is installed)")
    asked.clear()
    told("sid-another", "claude-opus-5-6", NEW)
    assert line().endswith("model opus (claude-opus-5-5), compacts near 200k, behind: a restart gives "
                           "claude-opus-5-6")
    assert asked == [["claude", "--version"]]


def test_a_seat_nothing_was_recorded_of_is_marked_by_its_process(fleet, monkeypatch, tmp_path):
    line, told, seat, asked = fleet
    monkeypatch.setattr(version, "PROC", tmp_path / "proc")
    (tmp_path / "proc" / "77").mkdir(parents=True)
    (tmp_path / "proc" / "77" / "exe").symlink_to("/opt/claude/versions/2.1.353")
    line.sessions[0] = dataclasses.replace(line.sessions[0], pid=77)
    assert line().endswith("model opus, compacts near 200k, started on Claude Code 2.1.353 (2.1.354 is installed)")


def test_a_model_told_under_an_earlier_process_marks_the_seat_and_is_not_shown_as_what_it_runs(fleet, monkeypatch,
                                                                                              tmp_path):
    line, told, seat, asked = fleet
    monkeypatch.setattr(version, "PROC", tmp_path / "proc")
    (tmp_path / "proc" / "77").mkdir(parents=True)
    (tmp_path / "proc" / "77" / "exe").symlink_to("/opt/claude/versions/2.1.353")
    told(seat, "claude-opus-5-5", "")   # a release that recorded no version
    told("sid-another", "claude-opus-5-6", NEW)
    line.sessions[0] = dataclasses.replace(line.sessions[0], pid=77,
                                           started_at_ms=int(NOW.timestamp() * 1000) + 3_600_000)   # revived since
    assert line().endswith("model opus, compacts near 200k, behind: a restart gives claude-opus-5-6")


def test_a_seat_is_marked_by_its_own_session_not_by_a_namesake_elsewhere(fleet):
    """The census is machine-wide, and another project's seat of the same name may come first in it."""
    line, told, seat, asked = fleet
    told(seat, "claude-opus-5-6", NEW)
    told("sid-elsewhere", "claude-opus-5-5", OLD)
    line.sessions.insert(0, dataclasses.replace(line.sessions[0], session_id="sid-elsewhere", short_id="elsewhere",
                                                cwd="/elsewhere"))
    assert line().endswith("model opus (claude-opus-5-6), compacts near 200k")
    del line.sessions[1]   # the seat's own session is gone: the namesake's marks are not its
    assert line().endswith("model opus, compacts near 200k")


def test_the_fleets_own_seats_are_the_evidence_in_its_list(two_seats):
    told, lines = two_seats
    told(0, "claude-opus-5-5", OLD)
    told(1, "claude-opus-5-6", NEW)
    told("sid-another", "claude-opus-5-7", NEW)   # another project's, or one switched to a full id
    assert lines()[0].endswith(", behind: a restart gives claude-opus-5-6")


def test_a_seat_running_what_it_was_raised_on_is_not_named_twice(fleet):
    line, told, seat, asked = fleet
    told(seat, "opus", NEW)
    assert line().endswith("model opus, compacts near 200k")


def test_a_fleet_whose_installed_version_cannot_be_asked_marks_nobody(fleet, monkeypatch):
    line, told, seat, asked = fleet
    told(seat, "claude-opus-5-5", OLD)
    told("sid-another", "claude-opus-5-6", NEW)

    def gone(*args, **kwargs):
        raise FileNotFoundError("claude")
    monkeypatch.setattr(version, "RUN", gone)
    assert line().endswith("model opus (claude-opus-5-5), compacts near 200k")
