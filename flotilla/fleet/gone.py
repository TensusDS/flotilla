"""Why a seat is gone, in the Claude Code daemon's own words (seat keep-alive design, part 2).

The daemon writes a line to `daemon.log` in Claude Code's config directory (`$CLAUDE_CONFIG_DIR`, else `~/.claude`)
each time it retires a background session:

    [2026-12-17T07:09:12.947Z] [bg] bg retire f0654558: settled, idle 8h
    [2026-09-30T22:33:08.973Z] [bg] bg retire ca50b121: idle-prompt, idle 2m [low memory]
    [...] [bg] bg retire <id>: idle-prompt, idle 8h, worker 2.1.322 (daemon 2.1.323)

`claude agents --json --all` keeps stopped sessions with their short `id`, `name`, `cwd` and `startedAt` (measured
on 2.1.350). A seat's last session in this project, matched by name, gives the short id its last `bg retire` line is
written under. A session is this project's when it worked in a root of the repository (`git worktree list`) -
`flotilla spawn` starts every seat in the main checkout - or in a seat tree beside it (`<main>-<post>-<n>`, as
`launch.seat_for` names them), which counts by its path after it is removed; a repository nested inside the checkout
does not count. Whether a seat's tree is gone is judged by the tree its post row records - never by the session's
directory, and not at all when the row records none. Only the log's tail is read, and nothing of Claude Code's is
written. This is a hint: a log that is missing, unreadable or silent about the seat changes nothing in what flotilla
says.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

from flotilla.core.census import CensusUnavailable, Session, parse_census

LOG_NAME = "daemon.log"
#: How much of the log's end is read: it reaches hundreds of KB, and the line asked for is a recent one.
TAIL_BYTES = 256 * 1024
#: Seconds `claude agents --json --all` may take where a command, not a hook, asks it.
ALL_TIMEOUT = 20
_LINE = re.compile(r"^\[(?P<at>[^\]]+)\](?:\s*\[[^\]]*\])*\s*bg retire (?P<id>[^\s:]+):\s*(?P<rest>.*)$")
_IDLE = re.compile(r"\bidle\s+(?P<idle>(?:\d+\s*[a-z]+\s*)+?)(?=$|[,\[\s])")
_UNITS = {"d": "d", "h": "h", "m": "min", "min": "min", "s": "s"}


@dataclass(frozen=True)
class Retired:
    short_id: str
    at: dt.datetime | None
    how: str
    idle: str
    low_memory: bool


def config_dir(env=os.environ) -> Path:
    found = env.get("CLAUDE_CONFIG_DIR")
    return Path(found) if found else Path.home() / ".claude"


def log_path(env=os.environ) -> Path:
    return config_dir(env) / LOG_NAME


def read_tail(path: Path, limit: int = TAIL_BYTES) -> str:
    """The last `limit` bytes of the log, from its first whole line; "" when it cannot be read."""
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - limit))
            data = handle.read(limit)
    except OSError:
        return ""
    if size > limit:
        data = data.split(b"\n", 1)[1] if b"\n" in data else b""
    return data.decode("utf-8", errors="replace")


def _moment(text: str) -> dt.datetime | None:
    try:
        found = dt.datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo is not None else found.replace(tzinfo=dt.timezone.utc)


def parse(text: str, short_id: str) -> Retired | None:
    """The last `bg retire <short_id>` line of the log text, read; None when there is none."""
    if not short_id:
        return None
    found = None
    for line in text.splitlines():
        if "bg retire" not in line or short_id not in line:
            continue
        match = _LINE.match(line.strip())
        if match is None or match.group("id") != short_id:
            continue
        rest = match.group("rest")
        idle = _IDLE.search(rest)
        found = Retired(short_id=short_id, at=_moment(match.group("at")), how=rest.split(",", 1)[0].strip(),
                        idle=idle.group("idle").strip() if idle else "", low_memory="[low memory]" in rest)
    return found


def duration(idle: str) -> str:
    """`8h` as `8 h`, `19m` as `19 min`, `1h30m` as `1 h 30 min`; what it cannot read, as written."""
    parts = re.findall(r"(\d+)\s*([a-z]+)", idle)
    if not parts or any(unit not in _UNITS for _, unit in parts):
        return idle
    return " ".join(f"{number} {_UNITS[unit]}" for number, unit in parts)


def when(at: dt.datetime | None, now: dt.datetime) -> str:
    if at is None:
        return ""
    at = at.astimezone(dt.timezone.utc)
    if at.date() == now.astimezone(dt.timezone.utc).date():
        return f" at {at:%H:%M} UTC"
    return f" at {at:%Y-%m-%d %H:%M} UTC"


#: The way on for a seat whose tree is gone: nothing is left for its session to resume in.
NO_TREE = ("its tree is gone, so it cannot be revived: raise a new seat (`flotilla spawn --fill`) and hand its work "
           "over (`flotilla work adopt`)")


def reason(name: str, retired: Retired, now: dt.datetime, tree_gone: bool = False) -> str:
    """What the daemon did to the seat, said plainly, and the way back."""
    idle = f" after {duration(retired.idle)} idle" if retired.idle else ""
    what = ("stopped by the Claude Code daemon for low memory" if retired.low_memory
            else "retired by the Claude Code daemon")
    if tree_gone:
        return f"{what}{idle}{when(retired.at, now)}; {NO_TREE}"
    return (f"{what}{idle}{when(retired.at, now)}; `flotilla revive {shlex.quote(name)}` brings it back with its "
            "context")


def stopped_sessions(run=subprocess.run, claude: str = "claude", timeout: float = ALL_TIMEOUT) -> list[Session]:
    """Every session Claude Code lists, stopped ones too (`claude agents --json --all`)."""
    try:
        done = run([claude, "agents", "--json", "--all"], capture_output=True, text=True, timeout=timeout,
                   check=False)
    except FileNotFoundError as err:
        raise CensusUnavailable(f"`{claude}` is not on PATH") from err
    except OSError as err:
        raise CensusUnavailable(f"`{claude}` cannot be run: {err}") from err
    except subprocess.TimeoutExpired as err:
        raise CensusUnavailable(f"`{claude} agents --json --all` did not answer within {timeout:g}s") from err
    if done.returncode != 0:
        raise CensusUnavailable(f"`{claude} agents --json --all` exited {done.returncode}: "
                                f"{(done.stderr or '').strip()[:200]}")
    return parse_census(done.stdout)


def _under(path: str, top) -> bool:
    """`path` is `top` or inside it, and no repository nested between them holds it (as `project._inside`). A path
    that no longer exists holds no `.git`, so a removed tree still counts by its path."""
    here, top = Path(os.path.normpath(path)), Path(os.path.normpath(str(top)))
    if here != top and top not in here.parents:
        return False
    for place in (here, *here.parents):
        if place == top:
            return True
        if (place / ".git").exists():
            return False   # a repository of its own, nested inside this one
    return False


@dataclass(frozen=True)
class Places:
    """Where this project's sessions work: the repository's roots, and seat trees beside the main checkout
    (`<main>-<post>-<n>`, `launch.seat_for`), which count by their path after they are removed. Also what the ledger
    knows of each seat: the tree its post row records (`trees`) and the sessions it names for it (`ids`: the post
    row's recorded session, the person's session recorded as leading under that name)."""
    roots: tuple = ()
    main: Path | None = None
    posts: dict | None = None
    trees: dict | None = None   # session name -> the tree its open post row records
    ids: dict | None = None     # session name -> the session ids the ledger names for it

    def _named_tree(self, name: str) -> Path | None:
        if self.main is None or not self.posts:
            return None
        from flotilla.fleet import launch
        from flotilla.posts import PostError, post_for_session
        try:
            post = post_for_session(self.posts, name)
            return launch.seat_for(Path(self.main), post, name).tree if post is not None else None
        except (PostError, launch.LaunchError):
            return None

    def _seat_shaped(self, tree: Path) -> bool:
        """A path where `launch.seat_for` puts some seat's tree: beside the main checkout, `<main>-<post>-<n>`."""
        if self.main is None or not self.posts:
            return False
        main = Path(os.path.normpath(str(self.main)))
        tree = Path(os.path.normpath(str(tree)))
        posts = "|".join(re.escape(name) for name in self.posts)
        return tree.parent == main.parent and re.fullmatch(rf"{re.escape(main.name)}-({posts})-\d+", tree.name) \
            is not None

    def seat_tree(self, name: str) -> Path | None:
        """The tree the seat's post row records; None when it records none (a row reserved by hand): what
        `launch.seat_for` would name may never have existed, so it says nothing about a tree gone."""
        recorded = (self.trees or {}).get(name)
        return Path(recorded) if recorded else None

    def tree_gone(self, name: str) -> bool:
        tree = self.seat_tree(name)
        return tree is not None and not tree.exists()

    def named_ids(self, name: str) -> set:
        return set((self.ids or {}).get(name, ()))

    def holds(self, session: Session) -> bool:
        if not session.cwd or not Path(session.cwd).is_absolute():
            return False
        tops = list(self.roots)
        named = self._named_tree(session.name)
        if named is not None:
            tops.append(named)
        recorded = (self.trees or {}).get(session.name)
        if recorded and Path(recorded).is_absolute() and self._seat_shaped(Path(recorded)):
            tops.append(Path(recorded))   # a free-text record widens nothing unless it is seat-tree shaped
        return any(_under(session.cwd, top) for top in tops)


def _places(places) -> Places:
    return places if isinstance(places, Places) else Places(roots=tuple(places))


def in_project(session: Session, places) -> bool:
    """Whether the session worked in this repository (`Places`; a plain list is its roots)."""
    return _places(places).holds(session)


def of_project(sessions, places) -> list[Session]:
    """The sessions of this project: those that work in it, and those the ledger names for their seat by id. The
    census is machine-wide, and another project's seat may carry the same name."""
    places = _places(places)
    return [item for item in sessions if in_project(item, places) or item.session_id in places.named_ids(item.name)]


def seat_session(row, sessions, *, kind: str = "") -> Session | None:
    """The post row's own session among this project's (`of_project`): the one it records, else the first of its
    name; `kind` asks for one of that kind."""
    named = [item for item in sessions if item.name == row.owner and kind in ("", item.kind)]
    return next((item for item in named if item.session_id == row.session_id), named[0] if named else None)


def last_session(sessions: list[Session], name: str, places) -> Session | None:
    """The seat's latest session in this project, by `startedAt`; None when it has none."""
    places = _places(places)
    mine = [session for session in sessions if session.name == name and session.short_id and places.holds(session)]
    return max(mine, key=lambda session: session.started_at_ms or 0) if mine else None


class Explainer:
    """Why each named seat is gone, asked once - one `claude agents --json --all` and one read of the log's tail -
    and only when a view first asks about a seat. Every failure gives "", never an exception."""

    def __init__(self, roots, *, now: dt.datetime | None = None, sessions=None, log: str | None = None,
                 env=os.environ):
        self.roots = roots   # Places, the repository's roots, or a callable that gives either when first needed
        self.now = now or dt.datetime.now(dt.timezone.utc)
        self._sessions = sessions
        self._log = log
        self._env = env
        self._said: dict[str, str] = {}

    def _load(self) -> None:
        if callable(self.roots):
            self.roots = self.roots()
        if self._sessions is None:
            from flotilla.ledger.actor import NO_CENSUS
            try:
                self._sessions = [] if self._env.get(NO_CENSUS) else stopped_sessions()
            except Exception:  # noqa: BLE001 - a hint that cannot be asked is not given
                self._sessions = []
        if self._log is None:
            self._log = read_tail(log_path(self._env))

    def __call__(self, name: str) -> str:
        if name in self._said:
            return self._said[name]
        said = ""
        try:
            self._load()
            session = last_session(self._sessions, name, self.roots)
            retired = parse(self._log, session.short_id) if session is not None else None
            started = session.started_at_ms if session is not None else None
            if retired is not None and not (retired.at is not None and started
                                            and retired.at.timestamp() * 1000 < started):
                # a line from before this session started is an older one's
                said = reason(name, retired, self.now, tree_gone=_places(self.roots).tree_gone(name))
        except Exception:  # noqa: BLE001 - a hint; the view says what it said before
            said = ""
        self._said[name] = said
        return said


def places_of(ledger) -> Places:
    """Where this ledger's project works; asks git for its worktrees and its main checkout."""
    from flotilla.fleet import launch
    from flotilla.ledger import project
    try:
        roots = project.roots(ledger.root, run=ledger.run)
    except Exception:  # noqa: BLE001 - the main checkout alone, rather than nothing
        roots = [Path(ledger.root).resolve()]
    try:
        main = launch.main_checkout(ledger.root, run=ledger.run)
    except Exception:  # noqa: BLE001 - seat trees are then known by their rows alone
        main = None
    trees: dict = {}
    ids: dict = {}
    for row in ledger.rows().values():
        if row.is_open and row.state == "reserved" and row.owner:
            if row.tree:
                trees[row.owner] = row.tree
            if row.session_id:
                ids.setdefault(row.owner, set()).add(row.session_id)
    try:   # the person's own session, recorded as leading under a seat's name (`flotilla spawn --lead`)
        from flotilla.core import paths
        from flotilla.core.storage import LocalLogStore
        from flotilla.fleet import lead
        for item in LocalLogStore(paths.state_dir() / "fleet").read(lead.KEY).records:
            if isinstance(item, dict) and item.get("session") and item.get("name"):
                ids.setdefault(str(item["name"]), set()).add(str(item["session"]))
    except Exception:  # noqa: BLE001 - the rows alone, rather than nothing
        pass
    return Places(roots=tuple(roots), main=main, posts=ledger.posts, trees=trees, ids=ids)


def explainer(ledger, now: dt.datetime | None = None) -> Explainer:
    """An Explainer over this ledger's repository; where it works is asked of git once, when a seat is first asked
    about."""
    return Explainer(lambda: places_of(ledger), now=now)
