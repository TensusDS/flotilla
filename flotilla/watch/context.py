"""What a hook knows when it starts: which session it serves, that session's post, the census and the ledger.

The session is found by the `session_id` Claude Code passes to every hook, matched to the census `sessionId`
(measured 2026-09-27: they are the same id), and failing that by walking up the process parents to a pid the census
lists. Whatever could not be asked is kept as a reason, never as an empty answer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

#: Seconds per external call inside a hook; the timeouts in hooks/hooks.json leave room for it.
HOOK_CHECK_TIMEOUT = 3
#: A command - `flotilla watch`, `flotilla inbox` - may wait for a loaded machine: at 3 s the orchestrator's watch
#: went blind exactly when the machine was tight (field test of 2026-11-08, item 3).
COMMAND_CENSUS_TIMEOUT = 20


@dataclass
class Context:
    root: Path
    session_id: str
    sessions: list | None = None
    census_error: str = ""
    me: object | None = None
    ledger: object | None = None
    ledger_error: str = ""
    rows: dict = field(default_factory=dict)
    project: list | None = None   # the sessions of this project; None: not narrowed, every session counts
    disk_usage: object = None     # how the disk is asked (shutil.disk_usage when None)
    gone_why: object = None       # why a gone seat is gone (`flotilla.fleet.gone`); a command's, never a hook's

    @property
    def live(self) -> set[str] | None:
        return None if self.sessions is None else {session.name for session in self.sessions if session.name}

    @property
    def project_live(self) -> set[str] | None:
        chosen = self.project if self.project is not None else self.sessions
        return None if chosen is None else {session.name for session in chosen if session.name}

    @property
    def profile(self) -> dict:
        return self.ledger.profile if self.ledger is not None else {}

    @property
    def posts(self) -> dict:
        return self.ledger.posts if self.ledger is not None else {}

    def post(self, name: str):
        from flotilla.posts import PostError, post_for_session
        try:
            return post_for_session(self.posts, name)
        except PostError:
            return None

    def post_or_former(self, name: str) -> str:
        from flotilla.posts import post_or_former
        return post_or_former(self.posts, name)

    def post_of(self, name: str) -> str:
        found = self.post(name)
        return found.name if found is not None else ""

    @property
    def is_orchestrator(self) -> bool:
        return self.me is not None and self.post_of(self.me.name) == "orchestrator"

    def mine(self) -> list:
        from flotilla.watch import whose
        if self.me is None or self.ledger is None:
            return []
        post = self.post(self.me.name)
        return whose.mine(self.rows, self.profile, self.me.name, post=post.name if post else "",
                          may=post.may if post else frozenset(), owner_post=self.post_of, live=self.live)

    def fleet(self, now: float | None = None) -> list:
        from flotilla.broker import queue
        from flotilla.watch import fleet
        if self.sessions is None or self.ledger is None:
            return []
        questions = queue.live(self.ledger.state_dir, self.ledger.repo_key, now=now)
        breaks = fleet.open_breaks(self.ledger.state_dir, self.ledger.repo_key, self.rows, self.profile,
                                   self.post_of)
        found = fleet.question_items(questions) + fleet.fleet(
            self.rows, self.profile, self.project if self.project is not None else self.sessions,
            post_of=self.post_of, former_of=self.post_or_former, breaks=breaks,
            asking={asked.session for asked in questions},
            claimers={post.name for post in (self.ledger.posts or {}).values() if "claim" in post.may},
            census={session.name for session in self.sessions if session.name}, limited=self.limited(),
            gone_why=self.gone_why)
        import datetime as _dt
        from flotilla.core import paths as _paths
        from flotilla.rig import surface
        import time as _time
        try:
            collector = fleet.collector_items(self.ledger.state_dir, self.ledger.repo_key, self.ledger.root,
                                              self.profile, now=now if now is not None else _time.time(),
                                              usage=self.disk_usage)
        except OSError:
            collector = []
        from flotilla.lane import report
        try:   # the lane's word on this project's runs: hung, cut short, or at risk (field notes 2026-11-16)
            lane = report.items(_paths.state_dir(), self.ledger.repo_key, _dt.datetime.now(_dt.timezone.utc),
                                self.profile)
        except Exception:  # noqa: BLE001 - a hint; the fleet's other items never wait on it
            lane = []
        return surface.items(_paths.state_dir(), _dt.datetime.now(_dt.timezone.utc),
                             project=self.ledger.repo_key) + self.owed() + found + collector + lane + self.behind()

    def behind(self) -> list:
        """The seats an update of Claude Code left on an older model version, and the ones the person's yes to a
        restart covers that are free now (model version design, part 4); none when it cannot be worked out."""
        from flotilla.core import paths as _paths
        from flotilla.fleet import gone, override, restart
        from flotilla.watch import fleet
        try:
            installed, behind, free = restart.watched(self.ledger, self.sessions,
                                                      places=lambda: gone.places_of(self.ledger))
            at = override.update_word(_paths.state_dir(), self.ledger.repo_key, installed).get(override.TOLD) \
                if behind else None
            return fleet.behind_items(installed, behind, free, override.moment(at) if at else "")
        except Exception:  # noqa: BLE001 - a hint; the fleet's other items never wait on it
            return []

    def limited(self) -> dict:
        """The usage limit each census session stopped on, by name (fleet model design 5.6); none when the record
        cannot be read - a view never fails on it."""
        import datetime as _dt
        from flotilla.core import paths as _paths
        from flotilla.fleet import limits
        try:
            return limits.of_sessions(_paths.state_dir(), self.sessions, _dt.datetime.now(_dt.timezone.utc))
        except Exception:  # noqa: BLE001 - the record is a hint; the census still says who is alive
            return {}

    def owed(self) -> list:
        """The decisions an update owes the person, as fleet items (fleet model design 5.2)."""
        from flotilla.core import paths as _paths
        from flotilla.fleet import launch
        from flotilla.onboard import owed
        from flotilla.watch import fleet
        try:
            main = launch.main_checkout(self.ledger.root, run=self.ledger.run)
        except Exception:  # noqa: BLE001 - a hook never fails on a question it could not ask
            main = self.ledger.root
        return fleet.owed_items(owed.owed(self.profile, state=_paths.state_dir(), main=main,
                                          settings_model=owed.settings_model()))


def this_session(sessions, session_id: str, *, parent_of=None, start_pid: int | None = None):
    if session_id:
        for session in sessions:
            if session.session_id == session_id:
                return session
    from flotilla.core import platform as plat
    from flotilla.core.identity import find_calling_session
    if parent_of is None:
        source = plat.probe().parent_pid_source
        parent_of = lambda pid: plat.parent_pid(pid, source)  # noqa: E731
    return find_calling_session(sessions, parent_of=parent_of, start_pid=start_pid)


def _with_held(sessions: list, rows: dict, timeout: float) -> list:
    """The census with the seats it misses that Claude Code holds at start on a question (field test 2026-11-07,
    S3): listed with no process, such a seat reads as gone and nobody is told a question waits. Asked by the
    `watch` and `inbox` commands only - a hook does not pay a `claude logs` per missing seat."""
    from flotilla.core import census
    listed = {item.name for item in sessions}
    missing = {row.owner for row in rows.values()
               if row.is_open and row.state == "reserved" and row.owner and row.owner not in listed}
    if not missing:
        return sessions
    try:
        return sessions + census.held_at_start(missing, timeout=timeout)
    except census.CensusUnavailable:
        return sessions   # the first answer stands: the seats read as gone, as before


def gather(root, session_id: str, *, census=None, open_ledger=None, parent_of=None,
           start_pid: int | None = None, census_timeout: float = HOOK_CHECK_TIMEOUT,
           held_seats: bool = False, gone_reasons: bool = False) -> Context:
    """`gone_reasons`: say why a gone seat is gone, from Claude Code's stopped sessions and its daemon's log - a
    command's view only: a hook does not pay the extra `claude agents --json --all` inside its time budget."""
    from flotilla.core.census import CensusUnavailable, read_census
    ctx = Context(root=Path(root), session_id=session_id or "")
    try:
        ctx.sessions = (census or (lambda: read_census(timeout=census_timeout)))()
    except CensusUnavailable as err:
        ctx.census_error = str(err)
    if ctx.sessions is not None:
        ctx.me = this_session(ctx.sessions, ctx.session_id, parent_of=parent_of, start_pid=start_pid)
    if open_ledger is None:
        from flotilla.ledger.commands import open_ledger
    try:
        ctx.ledger = open_ledger(Path(root))
        ctx.rows = ctx.ledger.rows()
    except Exception as err:  # noqa: BLE001 - a hook says what it could not read and goes on
        ctx.ledger, ctx.rows, ctx.ledger_error = None, {}, str(err) or type(err).__name__
    if held_seats and ctx.sessions is not None and ctx.ledger is not None:
        ctx.sessions = _with_held(ctx.sessions, ctx.rows, census_timeout)
    if ctx.sessions is not None and ctx.ledger is not None:
        from flotilla.ledger import project
        roots = project.roots(ctx.ledger.root)
        ctx.project = project.members(ctx.sessions, ctx.rows, roots)
        if gone_reasons:
            from flotilla.fleet import gone
            ctx.gone_why = gone.explainer(ctx.ledger)   # where the project works: asked only when needed
    return ctx
