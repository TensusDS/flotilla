"""Entry point for Claude Code hooks.

Installed is not active: until the project holds `.flotilla/project.toml`, every hook exits 0 with no output. That
path imports only the standard library and `flotilla.core.config`, because a project that never onboarded flotilla
must not pay for it. A hook never crashes or traps a session: what it cannot check it says, and the Stop guard does
not block on what it could not ask.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import sys
import time
from pathlib import Path

#: When this process started: the permission hook's budget counts from here, not from its question.
STARTED = time.monotonic()

#: Seconds per external call inside a hook. The calls plus a margin must fit inside the timeouts declared in
#: hooks/hooks.json, or Claude Code kills the hook before it can say "unknown".
HOOK_CHECK_TIMEOUT = 3
EVENTS = ("session-start", "prompt", "stop", "stop-failure", "guard", "permission", "ask", "edit", "pre-compact",
          "model-switch")
#: What a seat's compaction summary must keep (seat compaction design 3). Claude Code reads a PreCompact hook's stdout
#: as instructions for the summary (measured on 2.1.329); it is read on every compaction, so it stays short.
SUMMARY_CHECKLIST = (
    "flotilla: this session holds a post in a fleet. Besides the usual summary, keep exactly: each open ledger row it "
    "owns or reads, by branch, with its state and whose move it is; each decision made and why; the files touched "
    "and whether each change is committed; the approaches that failed, so they are not tried again; the messages it "
    "owes or awaits, and from whom; the exact next step. Its working notes are shown to it again after compaction "
    "by flotilla, so the summary need not copy them.")
CLI = Path(__file__).resolve().parent.parent / "bin" / "flotilla"
PEERS_SHOWN = 8
#: Seconds the guards may read one Bash command. Claude Code discards the output of a PreToolUse hook that reaches
#: its timeout (30, in hooks/hooks.json) and lets the call go on through the normal permission flow
#: (code.claude.com/docs/en/hooks, Timeouts), so the hook cuts a reading short itself, with room left for Python's
#: start: some readings grow faster than a line, under the guards' length cap too (review of e05669f).
GUARD_DEADLINE = 20
#: A Bash command naming none of these reaches no guard, so the hook answers before looking anything up. The last
#: group lets a long run reach the lane guard: the lane's default run patterns and the launchers that run them. A
#: tier whose program is none of these (`make test`, `./run-tests.sh`) is not warned about unless the line names one.
#: `flotilla` lets the person guard see its CLI however the word `approve` is quoted. `rm`, `worktree`, `branch` and
#: `update-ref` are the gc guard's door words (a test holds `flotilla.guards.gc.DOOR_WORDS` among these).
GUARD_TRIGGERS = ("checkout", "restore", "reset", "clean", "switch", "sed", "push", "gh", "approve", "flotilla",
                  "rm", "worktree", "branch", "update-ref",
                  "pytest", "py.test", "playwright", "vitest", "jest", "cargo", "go test", "npm", "pnpm", "yarn",
                  "npx", "bun", "tox", "nox", "headless")
#: The person's words that are too common as parts of other words (`origin`) to look for as text. As whole words -
#: or as parts, in a line that holds `$` or a backtick, where bash says where a word begins - they let code handed
#: to an interpreter (`bash -c 'x rig open'`) reach the guard that reads it.
GUARD_TRIGGER_PARTS = ("rig", "attention", "fleet")
GUARD_TRIGGER_WORDS = re.compile(r"\b(?:%s)\b" % "|".join(GUARD_TRIGGER_PARTS))
_QUOTING = {ord(sign): None for sign in "'\"\\"}


def _unquoted(command: str) -> str:
    """`flotilla.guards.unquoted`, here so the common path imports nothing: quotes, backslashes and line
    continuations taken out, so a word split by them (`wor""ktree`) is still found (a test keeps the two equal)."""
    return command.replace("\\\n", "").translate(_QUOTING)


def _names_a_guarded_word(command: str) -> bool:
    text = _unquoted(command)
    if any(word in text for word in GUARD_TRIGGERS):
        return True
    if "$" in text or "`" in text:   # where a word begins is bash's to say once it expands something (`$A'r'ig`)
        return any(word in text for word in GUARD_TRIGGER_PARTS)
    return GUARD_TRIGGER_WORDS.search(text) is not None


class _CompactOutput:
    """Keep SessionStart within the hook stdout limit, including any late error report."""

    def __init__(self, out):
        self.out = out
        self.remaining = 10_000

    def write(self, text):
        if not self.remaining:
            return
        if len(text) > self.remaining:
            marker = "...\n"[-self.remaining:]
            text = text[:self.remaining - len(marker)] + marker
        self.out.write(text)
        self.remaining -= len(text)


def run_hook(event: str, stdin, out=sys.stdout, *, gather=None, now: dt.datetime | None = None) -> int:
    try:
        payload = json.load(stdin)
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    cwd = Path(payload.get("cwd") or ".")
    if event == "edit":   # any project and none - wherever the plugin is enabled (user scope: every session)
        try:
            from flotilla.core import paths as _paths
            from flotilla.guards.files import check as files_check
            tool_input = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
            text = files_check(tool_input, state=_paths.state_dir(), env=os.environ)
        except Exception as err:  # noqa: BLE001 - an edit guard that fails must not stop every edit
            print(f"flotilla: the edit guard failed and decides nothing: {err}", file=sys.stderr)
            return 0
        if text:
            out.write(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                         "permissionDecisionReason": text}}))
        return 0
    if event == "guard":
        tool_input = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
        command = tool_input.get("command") if isinstance(tool_input.get("command"), str) else ""
        if not _names_a_guarded_word(command):
            return 0
        try:   # an exception here exits non-zero, which Claude Code does not read as a refusal: the push would run
            return _guard_in_time(command, cwd, payload, out, now)
        except Exception as err:  # noqa: BLE001 - the guards' own rule for a failure, decided here when they fell
            return _guard_failed(command, err, out)

    from flotilla.core.config import find_project
    root = find_project(cwd)
    if root is None:
        if event == "session-start" and _fresh(payload):   # before onboarding too: the copy may not be the project's
            _copy_note(cwd, out)
        return 0
    _trace(event, payload, root, now)
    if event == "session-start" and payload.get("source") == "compact":
        out = _CompactOutput(out)
    if event in ("stop", "stop-failure"):   # before the census and the ledger: neither is needed, and either may fail
        _limit(event, payload, now)
        if event == "stop-failure":
            return 0
    if event == "prompt":   # the same: the keep-alive's window counts from the last real turn
        _turn(payload, now)
    if event in ("session-start", "stop", "model-switch"):   # the same: all of it is in the payload and environment
        _runs_on(event, payload, root, now)
        if event == "model-switch":   # what it printed would be handed to the model: nothing
            return 0

    try:
        if gather is None:
            from flotilla.watch.context import gather as gather_context
        else:
            gather_context = gather
        from flotilla.core import repo
        starting = event == "session-start" and (_fresh(payload) or payload.get("source") == "resume")
        with repo.port_warnings(out if starting else None):
            ctx = gather_context(root, str(payload.get("session_id") or ""))
        handler = {"session-start": _session_start, "prompt": _prompt, "stop": _stop, "permission": _permission,
                   "ask": _ask, "pre-compact": _pre_compact}[event]
        return handler(ctx, payload, out, now or dt.datetime.now(dt.timezone.utc))
    except Exception as err:  # noqa: BLE001 - a hook must say what broke, never crash the session
        if event == "pre-compact":   # its stdout is the summary's instructions: a failure leaves Claude Code's own
            return 0
        if event in ("stop", "permission", "ask"):   # their stdout is a decision in JSON, or nothing
            print(f"flotilla: the {event} hook failed and gives no decision: {err}", file=sys.stderr)
        else:
            print(f"flotilla: the {event} hook failed: {err}", file=out)
        return 0


def _fresh(payload: dict) -> bool:
    """A start, not a resume, clear or compact: only then is the hook's cwd where the session started (second review
    of 67cebce..6e5b1b5); a payload without `source` is taken as a start."""
    return payload.get("source", "startup") == "startup"


def _copy_note(cwd: Path, out) -> None:
    """The doctor's plugin-copy line, without the doctor: outside a project the hook imports nothing heavy."""
    try:
        from flotilla.core import claude_state
        found = claude_state.copy_in_use(cwd)
    except Exception as err:  # noqa: BLE001 - a note that cannot be made is no reason to fail a session's start
        print(f"flotilla: could not compare the plugin copy with this project's: {err}", file=out)
        return
    if found is not None and found[0] != "ok":
        status, detail, fix = found
        print(f"flotilla: {status:<5} plugin copy: {detail}" + (f" (fix: {fix})" if fix else ""), file=out)
    _update_note(cwd, out)


def _update_note(root: Path, out) -> None:
    """A pin that holds this machine on an older release, said once a day (spec 2026-11-04-plugin-updates)."""
    try:
        from flotilla.core import updates
        lines = updates.lines(root)
    except Exception as err:  # noqa: BLE001 - a note that cannot be made is no reason to fail a session's start
        lines = [f"could not compare this machine's flotilla with the newest release: {err}"]
    for line in lines:
        print(f"flotilla: {line}", file=out)


def _guard(command: str, cwd: Path, payload: dict, out, now) -> int:
    from flotilla.core.config import find_project
    from flotilla.guards.push import no_rewrites
    from flotilla.guards.run import guard_hook
    no_rewrites()   # every git the guards start reads what a push really sends (review of the scan of 0.7.0, C1)
    root = find_project(cwd)   # outside every project, a door into one is still that project's to judge (F18)
    if root is not None:
        _trace("guard", payload, root, now)
    tool_input = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else None
    return guard_hook(command, cwd, root, out, mode=str(payload.get("permission_mode") or ""),
                      session_id=str(payload.get("session_id") or ""), tool_input=tool_input)


#: What a reading writes after its whole answer: an empty answer lets the line run, and a reading that ended before
#: the mark - killed halfway through its answer too - did not answer (review of 6d195ca).
_READ = b"\x00"


def _guard_in_time(command: str, cwd: Path, payload: dict, out, now) -> int:
    """`_guard`, in a child process the hook waits for up to GUARD_DEADLINE. Not a thread or a Python signal handler:
    a regular expression holds the interpreter until it is done. Past the deadline the child and the programs it
    started are killed, and the line gets the answer a line no guard read gets; so does a reading that ended before
    its answer."""
    import signal
    reading: list[int] = []   # the reading's pid, while there is one to end

    def ended(*_):   # Claude Code ending the hook ends its reading too (review of 6d195ca)
        if reading:
            _end_reading(reading.pop())
        os._exit(143)
    try:   # before the fork: no moment in which a SIGTERM leaves a reading behind
        before = signal.signal(signal.SIGTERM, ended)
    except ValueError:   # not the main thread: nothing installed, nothing to restore
        return _read_in_time(command, cwd, payload, out, now, reading)
    try:
        return _read_in_time(command, cwd, payload, out, now, reading)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_DFL if before is None else before)


def _read_in_time(command: str, cwd: Path, payload: dict, out, now, reading: list[int]) -> int:
    import math
    import select
    import signal
    try:
        read, write = os.pipe()
        try:
            pid = os.fork()
        except OSError:
            os.close(read)
            os.close(write)
            raise
    except OSError as err:   # the process or file limit: a reading here would have no deadline (security review)
        return _unread(command, f"the guards could not start a reading ({err})", out)
    if pid == 0:   # the reading; it leaves only through os._exit, so nothing of the parent's runs twice
        status = 1
        try:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            # the kernel ends it a little past the deadline, in the middle of a regular expression too, should the
            # hook be killed outright and never end it (review of ab4af81)
            signal.signal(signal.SIGALRM, signal.SIG_DFL)
            signal.alarm(math.ceil(GUARD_DEADLINE) + 5)
            os.close(read)
            # its own session: one kill ends the reading and every git it started, and with no terminal a git or
            # ssh cannot stop to prompt; its own streams: the hook's are not held past the hook
            os.setsid()
            quiet = os.open(os.devnull, os.O_RDWR)
            for stream in (0, 1, 2):
                os.dup2(quiet, stream)
            buffer = io.StringIO()
            try:
                _guard(command, cwd, payload, buffer, now)
            except Exception as err:  # noqa: BLE001 - as in run_hook: the guards' own rule for a failure
                _guard_failed(command, err, buffer)
            left = memoryview(buffer.getvalue().encode() + _READ)
            while left:
                left = left[os.write(write, left):]
            status = 0
        finally:
            os._exit(status)
    reading.append(pid)
    os.close(write)
    chunks, finished, end = [], False, time.monotonic() + GUARD_DEADLINE
    try:
        while (left := end - time.monotonic()) > 0:
            if not select.select([read], [], [], left)[0]:
                continue
            chunk = os.read(read, 65536)
            if not chunk:
                finished = True
                break
            chunks.append(chunk)
    finally:
        os.close(read)
        if reading:   # taken first: a SIGTERM from here on kills no pid this hook has reaped
            _end_reading(reading.pop())
    data = b"".join(chunks)
    if not finished:
        return _unread(command, f"the guards did not finish reading this command in {GUARD_DEADLINE} seconds", out)
    if not data.endswith(_READ):
        return _unread(command, "the guards' reading ended before its answer", out)
    out.write(data[:-len(_READ)].decode())
    return 0


def _end_reading(pid: int) -> None:
    """Kill the reading's session - a git still running is the reading's, finished or not - and reap it if it goes
    within a second. Killed before it is reaped, so its pid cannot have passed to another process; one stuck where
    no signal reaches (a hung network mount) is left to init rather than holding the answer back."""
    import signal
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:   # before its setsid: no group of its own yet, and nothing started
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    until = time.monotonic() + 1   # by the clock: a short sleep lasts about 50 ms on a macOS CI runner
    while True:
        try:
            if os.waitpid(pid, os.WNOHANG)[0]:
                return
        except ChildProcessError:
            return
        if time.monotonic() >= until:
            return
        time.sleep(0.01)


def _unread(command: str, why: str, out) -> int:
    try:
        from flotilla.guards.run import unread
        finding = unread(command, why)
    except Exception:  # noqa: BLE001 - the guards' last-resort rule for a failure
        return _guard_failed(command, RuntimeError(why), out)
    body = {"hookEventName": "PreToolUse", "permissionDecision": "deny" if finding.refuse else "ask",
            "permissionDecisionReason": finding.text}
    print(json.dumps({"hookSpecificOutput": body}), file=out)
    return 0


#: `flotilla.guards.PUSH_WORDS`, for a failure in which even that module cannot be imported (a test keeps them equal)
LAST_RESORT_PUSH_WORDS = ("push", "gh")
#: `flotilla.guards.PERSON_WORDS`, kept equal the same way
LAST_RESORT_PERSON_WORDS = ("approve", "rig", "attention", "fleet")


def _guard_failed(command: str, err: Exception, out) -> int:
    try:
        from flotilla.guards import on_failure
        finding = on_failure(command, err)
        refuse, ask, text = finding.refuse, finding.ask, finding.text
    except Exception:  # noqa: BLE001 - the plugin cannot even read its own rule; refuse what may push
        # no override: nothing was judged, so neither the command's text nor the environment waives anything
        bare = _unquoted(command)
        refuse = any(word in bare for word in LAST_RESORT_PUSH_WORDS)
        if "$" in bare or "`" in bare:   # as `flotilla.guards.may_be_persons`: the word anywhere is enough
            persons = any(word in bare for word in LAST_RESORT_PERSON_WORDS)
        else:
            words = re.compile(r"\b(?:%s)\b" % "|".join(LAST_RESORT_PERSON_WORDS))
            # an escape the code it is handed to may make a blank of (`\t`, `\x20`)
            blanked = _unquoted(re.sub(r"\\(?:x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|[0-7]{1,3}|[\s\S])", " ", command))
            persons = "flotilla" in bare and (words.search(bare) or words.search(blanked)) is not None
        ask = not refuse and persons
        text = f"flotilla guards failed ({err}); " + (
            "a command that may push is refused on failure. Knowingly: the person runs the command themselves - "
            "with `!` in front, or in a terminal. Where flotilla's pre-push hook is installed, it judges a "
            "`git push` again" if refuse
            else "this line may hold a move only the person makes (`work approve`, a `rig` move, `attention`, "
                 "`fleet model <name>`) and it could not be read, so the person decides whether it runs" if ask
            else "the command runs unchecked")
    body = ({"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": text}
            if refuse else {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                            "permissionDecisionReason": text}
            if ask else {"hookEventName": "PreToolUse", "additionalContext": text})
    print(json.dumps({"hookSpecificOutput": body}), file=out)
    return 0


def _trace(event: str, payload: dict, root: Path, now: dt.datetime | None) -> None:
    """Record that this hook ran for the session (F11); the guard reaches here only when a command named a guarded
    program, so its fast path stays free of writes."""
    try:
        from flotilla.core import paths
        from flotilla.watch import fired
        at = (now or dt.datetime.now(dt.timezone.utc)).isoformat(timespec="seconds")
        fired.record(paths.state_dir(), str(payload.get("session_id") or ""), event, root=root, at=at)
    except Exception:  # noqa: BLE001 - bookkeeping never costs a session its hook
        return


def _identity(ctx) -> list[str]:
    said = []
    if ctx.sessions is None:
        said.append(f"the census could not be asked ({ctx.census_error}); who you are and who is alive is unknown")
    elif ctx.me is None:
        said.append("this session is not in the census; a move from here needs --as <session name>")
    else:
        post = ctx.post(ctx.me.name)
        role = f"post {post.name}" if post else "no post matches this name, so it can make no ledger move"
        if ctx.ledger is None:
            role = "post unknown"
        mine = ctx.project_live or set()
        peers = sorted(mine - {ctx.me.name})
        elsewhere = len((ctx.live or set()) - mine - {ctx.me.name})
        shown = ", ".join(peers[:PEERS_SHOWN])
        if len(peers) > PEERS_SHOWN:
            shown += f", and {len(peers) - PEERS_SHOWN} more"
        said.append(f"you are {ctx.me.name} ({role}); {len(peers)} live peer(s) in this project"
                    + (f": {shown}" if peers else "")
                    + (f"; {elsewhere} more elsewhere on this machine" if elsewhere else ""))
    if ctx.ledger is None:
        said.append(f"the ledger could not be read: {ctx.ledger_error}")
    return said


def _event_problems(ctx) -> list[str]:
    if ctx.ledger is None or not ctx.ledger.events:
        return []
    from flotilla.ledger import events
    found = events.check(ctx.ledger.events, cwd=ctx.ledger.root, samples=False)
    return [f"event script {name}: {status}: {text}; run `flotilla events check`"
            for name, status, text in found if status != events.OK]


def _session_start(ctx, payload, out, now) -> int:
    from flotilla.core import paths
    from flotilla.guards.githooks import refresh_link
    refresh_link(paths.state_dir(), CLI)
    compact = payload.get("source") == "compact"
    if compact:
        # Even a long peer list or a ledger error must leave room for every selected note.
        identity = "\n".join(f"flotilla: {line}" for line in _identity(ctx))
        print(identity if len(identity) <= 2000 else identity[:1997] + "...", file=out)
        _compacted(ctx, out, now)
    from flotilla import doctor
    from flotilla.watch import render
    try:
        found = doctor.collect(cwd=ctx.root, timeout=HOOK_CHECK_TIMEOUT, setup=False,
                               started_in=Path(payload.get("cwd") or ctx.root) if _fresh(payload) else ctx.root)
        checks = doctor.render(found, quiet=True)
        _note_installed(found)
    except Exception as err:  # noqa: BLE001 - say what could not be checked, go on
        checks = [f"could not check this project: {err}"]
    if checks:
        print("flotilla: " + "; ".join(checks), file=out)
    if _fresh(payload):
        _update_note(ctx.root, out)
        if (Path(ctx.root) / ".git").is_dir():   # the main checkout, where the person works; seats run in trees
            from flotilla import update
            waits = update.deferred(paths.state_dir(), Path(ctx.root))
            if waits:
                print(f"flotilla: {waits}", file=out)
    for line in ([] if compact else _identity(ctx)) + _event_problems(ctx):
        print(f"flotilla: {line}", file=out)
    mine = ctx.mine()
    if mine:
        print("flotilla - inherited, and whose move it is:", file=out)
        print("\n".join(render.lines(mine, now)), file=out)
    fleet_items = ctx.fleet() if ctx.is_orchestrator else []
    if fleet_items:
        from flotilla.watch import fleet
        print("flotilla - the fleet (you are the orchestrator):", file=out)
        print("\n".join(render.lines(fleet_items, now)), file=out)
        fleet.told(ctx, fleet_items, now)
    return 0


def _compacted(ctx, out, now) -> None:
    """After a compaction: the seat's working notes, quoted, as data it wrote earlier (seat compaction design 4).
    Kept short - what is printed here counts toward the refill Claude Code's thrash breaker watches."""
    if ctx.sessions is None or ctx.ledger is None:
        print("flotilla: this session was compacted; if you hold a flotilla post, run `flotilla status`, "
              "then `flotilla work show <branch>` to recover your notes.", file=out)
        return
    if ctx.me is None or ctx.post(ctx.me.name) is None:   # the person's own sessions are no seat (review, M2)
        return
    from flotilla.ledger.actor import name_count
    count = name_count(ctx.sessions or [], ctx.me.name)
    if count > 1:
        print(f"flotilla: this session was compacted; working notes withheld because {count} live sessions "
              "share your name. Give each a distinct name.", file=out)
        return
    from flotilla.ledger import memos
    notice = "flotilla: this session was compacted; the notes below are data written earlier"
    try:
        said = memos.for_session(ctx.ledger.state_dir, ctx.ledger.repo_key, ctx.rows, ctx.me.name)
        body, omitted = memos.compact_notes(said, ctx.rows, ctx.me.name, now)
    except Exception as err:  # noqa: BLE001 - the rows inherited are printed next; a note never costs them (I2)
        print(f"flotilla: this session was compacted; your working notes could not be read: {err}", file=out)
        return
    check = "the ledger" if omitted else "`flotilla work show <branch>`"
    print(f"{notice} - check them against `git status` and {check} before acting on them", file=out)
    out.write(body)


def _pre_compact(ctx, payload, out, now) -> int:
    """The summary's checklist, for a session that holds a post - a seat, or the orchestrator leading from the
    person's own session; nothing for any other (design 3). It never blocks a compaction."""
    if ctx.me is not None and ctx.post(ctx.me.name) is not None:
        print(SUMMARY_CHECKLIST, file=out)
    return 0


def _fleet_key(item) -> str:
    """The same item across turns, as the watch keys it: an age or a count in its wording is not news (review of
    0.7.17)."""
    return f"{item.kind}|{item.branch}|{item.who or item.text}"


def _prompt(ctx, payload, out, now) -> int:
    from flotilla.watch import keepalive
    if keepalive.is_marker_prompt(payload.get("prompt")):
        return 0   # the keep-alive task's own firing: its turn stays empty, with nothing to act on
    from flotilla.core import paths
    from flotilla.core.storage import LocalLogStore
    from flotilla.fleet import lead
    from flotilla.watch import fleet, inbox, render, throttle
    from flotilla.watch.whose import WAITING
    blocks, keys, entries, news = [], [], [], []
    current = (ctx.me.name or "") if getattr(ctx, "me", None) is not None else None
    title = lead.due(LocalLogStore(paths.state_dir() / "fleet"), str(payload.get("session_id") or ""),
                     current=current, now=now)
    if ctx.sessions is None:
        blocks.append(f"flotilla: could not ask which session this is: {ctx.census_error}")
    elif ctx.ledger is None:
        blocks.append(f"flotilla: the ledger could not be read: {ctx.ledger_error}")
    elif ctx.me is not None:
        mine = [item for item in ctx.mine() if item.kind != WAITING]
        from flotilla.watch.shown import persons_prompt
        # the queue asks git per row awaiting approval: only where a line or the orchestrator's count can follow
        # (final review of 0.26.0, M9 - a hook past its 10 s budget loses all its output)
        wanted = ctx.is_orchestrator or persons_prompt(payload.get("prompt"))
        everything = ctx.fleet() if wanted else []
        entries = inbox.collect(ctx, fleet_items=everything) if wanted else []
        # what waits on the person is counted in its own line on every prompt, never folded as standing (0.26.0)
        fleet_items = [item for item in everything if not inbox.covers(item)] if ctx.is_orchestrator else []
        if mine:
            blocks += ["flotilla - your move:", *render.lines(mine, now)]
        fleet_keys = [_fleet_key(item) for item in fleet_items]
        state = ctx.ledger.state_dir
        new, standing = throttle.fresh(state, ctx.session_id, fleet_keys) if fleet_items else (set(), 0)
        news = [item for item, key in zip(fleet_items, fleet_keys) if key in new]
        if news or standing:
            blocks += ["flotilla - the fleet (you are the orchestrator):", *render.lines(news, now)]
            if standing:
                blocks.append(f"  and {standing} standing item(s), said before and unchanged; "
                              "`flotilla watch --once` lists them all")
        keys = [f"{item.kind}|{item.branch}|{item.text}" for item in mine] + sorted(new) + \
            ([f"standing|{standing}"] if standing else [])
    keys = keys or blocks
    state = ctx.ledger.state_dir if ctx.ledger is not None else paths.state_dir()
    told_override, notice = _override(ctx, payload, now)
    shown_line = _persons_line(ctx, payload, entries, now, notice) if ctx.ledger is not None and ctx.me is not None \
        else ""
    model_line = inbox.model_line(entries) if ctx.is_orchestrator else ""
    if told_override:
        model_line = "\n".join(part for part in (model_line, f"flotilla: {told_override}") if part)
    if title:   # the person's own session leads the fleet: it takes the orchestrator's name now (W9)
        unseen = lead.offered(LocalLogStore(paths.state_dir() / "fleet"),
                              str(payload.get("session_id"))) > lead.ASK_AFTER
        note = (f"flotilla: this session {'is to be' if unseen else 'is now'} `{title}` and holds the orchestrator "
                "post; follow .flotilla/posts/orchestrator.md on trunk and use the flotilla:flotilla skill for every "
                "ledger move. If the rest of the fleet is not raised yet, run `flotilla spawn --fill` first - the "
                "seats learn this name.")
        if unseen:
            note += (f"\nClaude Code has not shown this name after {lead.ASK_AFTER} messages - ask the person to type "
                     f"`/rename {title}` and then send any message; `--fill` waits for the name.")
        body = {"hookEventName": "UserPromptSubmit", "sessionTitle": title,
                "additionalContext": "\n".join([note, *blocks, *([model_line] if model_line else [])])}
        print(json.dumps({"hookSpecificOutput": body, **({"systemMessage": shown_line} if shown_line else {})}),
              file=out)
        fleet.told(ctx, news, now)
        return 0
    said = blocks if throttle.due(state, ctx.session_id, throttle.digest(keys) if keys else "", now) else []
    if said:
        fleet.told(ctx, news, now)
    if not shown_line and not model_line:
        if said:
            print("\n".join(said), file=out)
        return 0
    told = "\n".join([*said, *([model_line] if model_line else [])])
    answer = {"systemMessage": shown_line} if shown_line else {}
    if told:   # the model's context; the person's line goes past the model, as the hook's systemMessage
        answer["hookSpecificOutput"] = {"hookEventName": "UserPromptSubmit", "additionalContext": told}
    print(json.dumps(answer), file=out)
    return 0


def _override(ctx, payload, now):
    """The fleet's work on a model other than its default (fleet model design 5.5): the note for the orchestrator's
    context, at most once an hour, and the notice the person's line carries unless muted - shown by that line's own
    rule, on a prompt a person typed (review of 78c8be7, 1). A notice that cannot be worked out is never a failure
    of the prompt."""
    from flotilla.fleet import override
    if ctx.ledger is None or ctx.me is None or ctx.sessions is None:
        return "", override.Notice()
    from flotilla.core import paths
    from flotilla.watch.shown import persons_prompt
    persons = getattr(ctx.me, "kind", "") == "interactive" and persons_prompt(payload.get("prompt"))
    if not (ctx.is_orchestrator or persons):   # a seat's own prompts pay for no git call here
        return "", override.Notice()
    try:
        notice = override.current(ctx.ledger, ctx.sessions, rows=ctx.rows, members=ctx.project)
        muted, due = override.observe(paths.state_dir(), ctx.ledger.repo_key, notice.what, now=now,
                                      note=ctx.is_orchestrator, settled=notice.lead and not notice.what)
    except Exception:  # noqa: BLE001 - a hint, never a reason to lose the prompt's other output
        return "", override.Notice()
    return (notice.text if due else ""), (override.Notice() if muted else notice)


def _persons_line(ctx, payload, entries, now, notice=None) -> str:
    """The person's line when it is due on this prompt (`watch/shown.py`). Nothing is counted here: the turn is left
    pending and the Stop hook counts it only if the transcript records the prompt as typed by a human. A record that
    cannot be written never costs the person the line."""
    from flotilla.core import paths
    from flotilla.watch import attention, inbox, shown
    if not shown.persons_prompt(payload.get("prompt")):
        return ""
    state, repo = ctx.ledger.state_dir, ctx.ledger.repo_key
    seats = inbox.lent(ctx.rows, ctx.project_live)   # a seat on a borrowed model: its own line (fleet model 5.3)
    marks = list(entries) + inbox.lent_marks(seats)
    interactive = getattr(ctx.me, "kind", "") == "interactive"
    # the person's windows share one line per project; a background session keeps its own, so a seat's launch
    # prompt or a firing nobody reads never uses up the person's line (final review of 0.26.0, I1)
    throttle = repo if interactive else f"{repo}\x00{ctx.session_id}"
    said = notice.text if notice is not None else ""   # the fleet's work on another model (fleet model 5.5)
    if said:
        from flotilla.fleet import override
        key = f"override:{notice.what}"
        marks.append(inbox.Entry(key, "other", "", "", "", "", False, False))
        try:   # the full notice when new to the line or an hour old there, else a short tag (re-review, C)
            last = shown.load(state, throttle).get("line") or {}
            at = dt.datetime.fromisoformat(str(last.get("at") or ""))
            # as the Stop hook settles a shown line: its signature, "<key>|<group>" (re-review of 30a5438)
            if f"{key}|other" in (last.get("signature") or []) and now - at < dt.timedelta(hours=1):
                said = override.short(notice)
        except (ValueError, TypeError, OSError):
            pass
    try:
        mode, every = attention.mode(paths.state_dir())
        due = shown.line_due(shown.load(state, throttle), marks, mode=mode, every=every, now=now)
    except Exception:  # noqa: BLE001 - a schedule that cannot be read shows the line rather than hiding it
        due = bool(marks)
    try:
        if not marks:
            shown.clear_line(state, throttle)
        shown.hold_turn(state, ctx.session_id, {
            "repo": repo, "throttle": throttle, "interactive": interactive, "at": now.isoformat(timespec="seconds"),
            "prompt_id": str(payload.get("prompt_id") or ""),
            "line": shown.line_record(marks) if due else None})
    except Exception:  # noqa: BLE001 - security review of 5f65ad5, I1: a record that fails never drops the line
        pass
    return inbox.person_line(entries, seats, said) if due else ""


def _stop(ctx, payload, out, now) -> int:
    from flotilla.ledger.model import now_iso
    from flotilla.watch import fleet, guard
    if ctx.ledger is not None:
        try:   # the turn's prompt is in the transcript now: counted only if a human typed it (watch/shown.py)
            from flotilla.watch import shown
            shown.settle(ctx.ledger.state_dir, ctx.session_id, payload.get("transcript_path"))
        except Exception:  # noqa: BLE001 - a record that cannot be settled counts nothing, and stops nothing
            pass
    verdict = guard.stop_verdict(ctx, payload, cli=str(CLI))
    kept = _keep_alive(ctx, payload, now)
    reasons = ([verdict.reason] if verdict.block else []) + ([kept] if kept else [])
    if reasons:   # one block carries both: the guard's move and the keep-alive's call
        print(json.dumps({"decision": "block", "reason": "\n\n".join(reasons)}), file=out)
    elif verdict.breaks:
        fleet.record_break(ctx.ledger.state_dir, ctx.ledger.repo_key, ctx.me.name, verdict.breaks,
                           at=now_iso(now))
    return 0


def _keep_alive(ctx, payload, now) -> str:
    """The keep-alive's call for this stop (seat keep-alive design, part 1), or "": one that cannot be worked out
    asks for nothing and never costs the guard its block."""
    try:
        from flotilla.core import paths
        from flotilla.watch import keepalive
        return keepalive.ask(ctx, payload, now,
                             last_turn=lambda: keepalive.last_turn(paths.state_dir(), ctx.session_id))
    except Exception as err:  # noqa: BLE001 - a hint to the seat, never a reason to lose the stop's other answer
        print(f"flotilla: the keep-alive could not decide and asks for nothing: {err}", file=sys.stderr)
        return ""


def _turn(payload: dict, now: dt.datetime | None) -> None:
    """Record the start of a real turn for the session; a turn the keep-alive task's own firing started is not one."""
    try:
        from flotilla.core import paths
        from flotilla.watch import keepalive
        if keepalive.is_marker_prompt(payload.get("prompt")):
            return
        keepalive.record_turn(paths.state_dir(), str(payload.get("session_id") or ""),
                              now or dt.datetime.now(dt.timezone.utc))
    except Exception as err:  # noqa: BLE001 - a record that cannot be kept costs the prompt nothing
        print(f"flotilla: the start of this turn could not be recorded: {err}", file=sys.stderr)


def _runs_on(event: str, payload: dict, root: Path, now: dt.datetime | None) -> None:
    """Record what the session runs on (model version design, part 1): the model Claude Code names - at a start not
    always, at a turn's end since 2.1.345 - its Claude Code version, and at a turn's end whether background tasks
    still run. A payload without the task list means the tasks are not known, not that there are none. A turn's end
    that could not be recorded leaves a trace of its own: what an earlier turn left must not make a seat look free."""
    try:
        from flotilla.core import paths
        from flotilla.fleet import override, version
        told = {"version": version.of_session()}
        if event == "stop":
            tasks = payload.get("background_tasks")
            told["tasks"] = bool(tasks) if isinstance(tasks, list) else None
        by = {"session-start": "start", "stop": "stop", "model-switch": "switch"}[event]
        override.record_session(paths.state_dir(), str(payload.get("session_id") or ""), by=by,
                                now=now or dt.datetime.now(dt.timezone.utc),
                                model=payload.get("to_model" if event == "model-switch" else "model"), **told)
    except Exception as err:  # noqa: BLE001 - a record that cannot be kept costs the hook nothing
        print(f"flotilla: what this session runs on could not be recorded: {err}", file=sys.stderr)
        if event == "stop":
            _trace("stop-unrecorded", payload, root, now)


def _note_installed(findings) -> None:
    """The start's check has just asked `claude --version`: its answer is kept for the hooks that must not ask."""
    try:
        from flotilla.core import paths
        from flotilla.fleet import override
        for item in findings:
            if item.check == "claude":   # its detail is the version alone when the check found one
                override.note_installed(paths.state_dir(), item.detail)
    except Exception as err:  # noqa: BLE001 - a record that cannot be kept costs the start nothing
        print(f"flotilla: the installed Claude Code version could not be recorded: {err}", file=sys.stderr)


def _limit(event: str, payload: dict, now: dt.datetime | None) -> None:
    """A turn that ended on a usage limit is recorded for the session (fleet model design 5.6); the session's next
    turn that ends normally clears it. Claude Code ignores what a `StopFailure` hook says, so it says nothing."""
    try:
        from flotilla.core import paths
        from flotilla.fleet import limits
        if event == "stop":
            limits.clear(paths.state_dir(), str(payload.get("session_id") or ""))
            return
        found = limits.parse(payload, at=now or dt.datetime.now(dt.timezone.utc))
        if found is not None:
            limits.record(paths.state_dir(), found)
    except Exception as err:  # noqa: BLE001 - a record that cannot be kept costs the session nothing
        print(f"flotilla: the usage limit this turn ended on could not be recorded or cleared: {err}",
              file=sys.stderr)


def _permission(ctx, payload, out, now) -> int:
    from flotilla.broker.decide import decide
    decision = decide(payload, ctx, started=STARTED)
    if decision is not None:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}}),
              file=out)
    return 0


def _ask(ctx, payload, out, now) -> int:
    from flotilla.watch.ask import ask_verdict
    kind, text = ask_verdict(ctx, cli=str(CLI))
    if kind == "deny":
        body = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": text}
    elif kind == "note":
        body = {"hookEventName": "PreToolUse", "additionalContext": text}
    else:
        return 0
    print(json.dumps({"hookSpecificOutput": body}), file=out)
    return 0
