import hashlib
import os
from pathlib import Path

import pytest


def _real_machine_file() -> Path:
    """The person's machine.toml, found as the plugin finds it; read once, before any test sets its own directory."""
    override = os.environ.get("FLOTILLA_STATE_DIR")
    if override:
        return Path(override) / "machine.toml"
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "flotilla" / "machine.toml"


def _fingerprint(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return "absent"
    except OSError as err:
        return f"unreadable: {err}"


def pytest_sessionstart(session):
    session.config.stash[_MACHINE] = (_real_machine_file(), _fingerprint(_real_machine_file()))


def pytest_sessionfinish(session, exitstatus):
    """alpha feedback item 21: a test run rewrote the person's machine.toml. The state-directory refusal covers the
    plugin's own door; this covers every other road (a shell hook, a child with a scrubbed environment)."""
    path, before = session.config.stash.get(_MACHINE, (None, None))
    if path is None:
        return
    after = _fingerprint(path)
    if after != before:
        import sys
        print(f"\nFAILED: the person's real {path} changed during this run ({before[:12]} -> {after[:12]}): a test "
              f"wrote outside its own state directory, or something else on this machine wrote it", file=sys.stderr)
        if session.exitstatus in (pytest.ExitCode.OK, pytest.ExitCode.NO_TESTS_COLLECTED):
            session.exitstatus = pytest.ExitCode.TESTS_FAILED


_MACHINE = pytest.StashKey[tuple]()


@pytest.fixture(autouse=True)
def signal_handlers_are_put_back():
    """A lane command run in this process sets SIGTERM and SIGHUP to raise SystemExit, for the rest of a CLI
    process's short life. Left in the test process, a SIGTERM became a failure of whichever test was running and
    the suite computed on: a run the lane stopped outlived it (2026-10-15)."""
    import signal
    numbers = (signal.SIGTERM, signal.SIGHUP)
    before = {number: signal.getsignal(number) for number in numbers}
    yield
    for number, handler in before.items():
        signal.signal(number, handler)


@pytest.fixture(autouse=True)
def state_dir_per_test(tmp_path, monkeypatch):
    """No test writes into the real state directory: each gets its own unless it sets one."""
    monkeypatch.setenv("FLOTILLA_STATE_DIR", str(tmp_path / "flotilla-state"))


STAND_IN = """#!/bin/sh
case "$1 $2" in
  "--version "|"agents --json"|"plugin list") ;;
  *) printf '%s\\n' "claude $1 $2 $3" >> "$0.calls" ;;
esac
echo 'the real Claude Code is not reached from a test' >&2
exit 1
"""


@pytest.fixture(scope="session")
def claude_stand_in(tmp_path_factory):
    """A `claude` that does nothing and fails, and writes down every call but the three that only read."""
    program = tmp_path_factory.mktemp("no-claude") / "claude"
    program.write_text(STAND_IN, encoding="utf-8")
    program.chmod(0o755)
    return program


@pytest.fixture(autouse=True)
def the_real_claude_code_is_not_reached(claude_stand_in, monkeypatch):
    """The doubles below each close one known way to the machine's Claude Code. A test found another one: it raised a
    seat with the real `claude --bg`, in every run of the suite, and passed whatever came of it (2026-12-25). So the
    first `claude` on a test's PATH is a stand-in. A test that asks it for the version, the sessions or the plugins
    gets no answer, as on a machine without Claude Code; one that calls anything else fails."""
    calls = claude_stand_in.with_name("claude.calls")
    monkeypatch.setenv("PATH", f"{claude_stand_in.parent}{os.pathsep}{os.environ.get('PATH', os.defpath)}")
    yield
    if calls.exists():
        said = calls.read_text(encoding="utf-8")
        calls.unlink()
        pytest.fail(f"this test called Claude Code for more than a look:\n{said}")


@pytest.fixture(autouse=True)
def github_is_not_asked(monkeypatch):
    """No test asks GitHub for the newest release: a pin in the user's real settings would make a doctor or hook test
    depend on the network. The tests of that door call it with a double of their own."""
    from flotilla.core import releases, updates

    def offline(*args, **kwargs):
        return releases.Releases(None, None, "", "offline in tests")
    monkeypatch.setattr(updates, "ASK", offline)


@pytest.fixture(autouse=True)
def the_machines_installs_do_not_split_a_test_fleet(monkeypatch):
    """A seat is not raised beside a fleet on another release (spec 2026-11-04-plugin-updates); the release a seat
    would load is read from this machine's install records, which no test may depend on. The tests of that check
    hold the real function from before this fixture (tests/test_release_split.py)."""
    from flotilla.fleet import spawn
    monkeypatch.setattr(spawn, "release_split", lambda *args, **kwargs: "")


@pytest.fixture(autouse=True)
def memory_is_not_asked(monkeypatch):
    """No test depends on this machine's free memory; the tests of the floor set it themselves."""
    from flotilla.fleet import spawn
    monkeypatch.setattr(spawn, "available_mb", lambda: None)


@pytest.fixture(autouse=True)
def memory_is_not_this_machines(monkeypatch):
    """The lane asks memory; a test's lane must not close because the machine running the suite is short of it."""
    monkeypatch.setattr("flotilla.lane.machine._meminfo", lambda: None)
    monkeypatch.setattr("flotilla.lane.machine._memtotal", lambda: None)
    monkeypatch.setattr("flotilla.lane.machine._host_total", lambda: None)   # Claude Code's line: drawn by the tests
    monkeypatch.setattr("flotilla.lane.report._available", lambda: None)
    monkeypatch.setattr("flotilla.core.resources.CLAUDE_PROC_ROOT", Path("/nonexistent-proc"))   # nor this /proc


@pytest.fixture(autouse=True)
def a_suite_in_the_lane_is_not_a_nested_run(monkeypatch):
    """The suite runs under a lane booking when it runs through the lane, as docs/development.md says it should, and
    two traces of that booking reached every test. Its environment names the booking (`FLOTILLA_LANE_BOOKING`): a
    test's `execute` took itself for a booked command, and a booking made in a test would reuse the suite's own.
    And this process sits in the booking's `flotilla-lane-*` scope, which the lane reads from /proc/self/cgroup to
    tell a nested run: six freeze tests took their slots for nested ones. A test sees neither - the cgroup this
    process would be in outside any lane scope, and no booking - and a test that names its own cgroup file, or sets
    the booking itself, gets what it set."""
    from pathlib import Path

    from flotilla.lane import acquire, freeze
    monkeypatch.delenv(acquire.ENV, raising=False)
    real = freeze._own_cgroup

    def own(proc_self):
        found = real(proc_self)
        if Path(proc_self) != freeze.PROC_SELF:
            return found
        parts = found.split("/")
        while len(parts) > 1 and parts[-1].startswith(freeze.UNIT_PREFIX):
            parts.pop()
        return "/".join(parts)
    monkeypatch.setattr(freeze, "_own_cgroup", own)


@pytest.fixture(autouse=True)
def no_real_process_is_stopped(tmp_path, monkeypatch):
    """Retire stops orphans it finds in /proc; no test may look at, or signal, this machine's processes."""
    monkeypatch.setattr("flotilla.fleet.leftovers.PROC_ROOT", tmp_path / "no-proc-in-tests")
    monkeypatch.setattr("flotilla.fleet.leftovers.CONFIG_DIR", tmp_path / "no-claude-config-in-tests")


@pytest.fixture(autouse=True)
def no_seat_is_held_at_start(monkeypatch):
    """Asking whether a seat is held on a start-up question asks the real `claude agents` and `claude logs`; no test
    does unless it says so (test_census.py keeps the real one)."""
    monkeypatch.setattr("flotilla.core.census.held_at_start", lambda names, **kw: [])


@pytest.fixture(autouse=True)
def no_stopped_session_is_asked(monkeypatch):
    """Saying why a seat is gone asks the real `claude agents --json --all`; no test does unless it passes its own
    runner (tests/test_gone.py). Claude Code's daemon log is read from CLAUDE_CONFIG_DIR, which no_real_crontab
    points into the test's own directory."""
    monkeypatch.setattr("flotilla.fleet.gone.stopped_sessions", lambda **kw: [])

    def no_respawn(*args, **kwargs):
        raise AssertionError("a test reached the real `claude respawn`")
    monkeypatch.setattr("flotilla.fleet.revive.RESPAWN", no_respawn)


@pytest.fixture(autouse=True)
def the_machines_claude_code_is_not_asked(tmp_path, monkeypatch):
    """Which Claude Code a session runs on is read from its hook's environment, and which one is installed from
    `claude --version`. The suite may itself run inside a Claude Code session, so a test sees neither unless it
    sets them. A session nothing was recorded of is read from its process: a test's pid is some other program's here."""
    monkeypatch.delenv("AI_AGENT", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_EXECPATH", raising=False)

    def no_claude(*args, **kwargs):
        raise FileNotFoundError("no test asks the real `claude --version`")
    monkeypatch.setattr("flotilla.fleet.version.RUN", no_claude)
    monkeypatch.setattr("flotilla.fleet.version.PROC", tmp_path / "no-proc-in-tests", raising=False)


@pytest.fixture(autouse=True)
def the_caller_is_a_person_in_a_terminal(monkeypatch):
    """Answering a permission question and recording onboarding answers ask who calls (security review F2-F12).
    A test is a person at a terminal in an interactive session unless it says otherwise; no test asks the census."""
    from flotilla.core import caller
    from flotilla.core.census import Session
    monkeypatch.setattr(caller, "has_terminal", lambda: True)
    monkeypatch.setattr(caller, "calling_sessions", lambda: [Session(
        name="", session_id="person", kind="interactive", pid=None, short_id=None, status=None, state=None, cwd="",
        started_at_ms=None)])


@pytest.fixture(autouse=True)
def a_push_is_made_by_a_session_that_holds_no_post(monkeypatch):
    """The push guard asks which session calls, and which seats its process runs under, before a push that lands
    (decision 236). No test asks the machine's census: the caller holds no post unless the test names one."""
    monkeypatch.setattr("flotilla.guards.push.callers", lambda session_id="": ([], []))


@pytest.fixture(autouse=True)
def git_rewrites_switched_off_per_test(monkeypatch):
    """The hook entry points switch off git's replace refs and grafts for their whole process; in a test process
    that would outlive the test. Each test starts without them and leaves none behind."""
    from flotilla.guards.push import NO_REWRITES
    for key in NO_REWRITES:
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key)


@pytest.fixture(autouse=True)
def no_real_rental_service(monkeypatch, tmp_path):
    """No test reaches a rental service or the person's keys (rig design, section 10): every adapter's door refuses
    unless a test opens it with a double, and the key directory is the test's own."""
    from flotilla.rig import providers

    def no_network(*args, **kwargs):
        raise AssertionError("a test reached a real rental service")
    for name in providers.KNOWN:
        monkeypatch.setattr(providers.load(name), "SEND", no_network)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))


@pytest.fixture(autouse=True)
def no_real_crontab(monkeypatch, tmp_path):
    """No test touches the person's crontab, reads their plugin list, or reaches a service through the launcher's
    adapter copies (second review of 2026-10-06)."""
    from flotilla.rig import commands

    def no_crontab(*args, **kwargs):
        raise AssertionError("a test reached the real crontab")
    monkeypatch.setattr(commands, "CRON_RUN", no_crontab)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-config"))

    def no_keygen(*args, **kwargs):
        raise AssertionError("a test reached the real ssh-keygen")
    monkeypatch.setattr(commands, "SSH_KEY", no_keygen, raising=False)


@pytest.fixture(autouse=True)
def no_real_foreign_run(monkeypatch):
    """The lane asks this machine for runs it did not book; a test's lane must not see the suite's own neighbours.
    A test's isolated lane books nothing of the machine's, so any other pytest or `lane run` on it - a peer's, or the
    run queued behind this very suite - read as a foreign run and the test waited on it, while it waited on the
    suite: a deadlock (0.10.5, seen in a full suite run under `flotilla lane run`). Tables a test builds itself
    (its own proc root or `ps` runner) are still asked."""
    import subprocess
    from pathlib import Path
    from flotilla.lane import machine
    real = machine.foreign_runs

    def only_a_tests_own_table(table, patterns, exclude):
        if getattr(table, "proc_root", None) == Path("/proc") and getattr(table, "run", None) is subprocess.run:
            return []
        return real(table, patterns, exclude)
    monkeypatch.setattr(machine, "foreign_runs", only_a_tests_own_table)


@pytest.fixture(autouse=True)
def no_lane_daemon_is_raised(monkeypatch):
    """A lane client raises the lane daemon when none runs (lane daemon design, ruling 2); in a test that would leave a
    real process and a scope behind. A test's client takes the fallback instead; the daemon's own tests start it in
    child processes or pass their own `spawn`."""
    from flotilla.lane import daemon

    def refused(where, root, handover=False):
        raise OSError("tests raise no lane daemon")
    monkeypatch.setattr(daemon, "_spawn", refused)
    monkeypatch.setenv(daemon.OFF_ENV, "off")   # and a CLI a test runs in a child process does not either
