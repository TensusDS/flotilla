"""Who is making a move, and whether their post allows it.

The caller is the live session the census lists as an ancestor of this process, or the name given with `--as` (a
person in a terminal, or a tool acting for a named session); the event records which. When neither answers, the
move is refused: nothing is recorded under a guessed name.

`--as` does not stop the census from being asked. A process inside a listed session may act only under that
session's own name, so an author cannot accept their own work under a reviewer's name. Outside any listed session
`--as` is accepted, and the event records who really called: the session's name, `none: …` or `unknown: …`. The
ledger is accounting, not a lock; what it guarantees is that the record says who acted.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from flotilla.core import platform as plat
from flotilla.core.census import CensusUnavailable, read_census
from flotilla.core.identity import find_calling_session
from flotilla.ledger.errors import ActorMismatch, ActorUnknown, MoveRefused
from flotilla.posts import Post, PostError, post_for_session


NO_CENSUS = "FLOTILLA_NO_CENSUS"


@dataclass(frozen=True)
class Actor:
    name: str
    post: Post | None
    via: str
    caller: str = ""
    name_count: int = 0
    by_person: bool = False


def name_count(sessions, name: str) -> int:
    # This census detects concurrent namesakes only. It cannot detect later reuse of a seat name.
    return sum(session.name == name for session in sessions)


def _post(posts: dict, name: str) -> Post | None:
    try:
        return post_for_session(posts, name)
    except PostError as err:
        raise MoveRefused(str(err)) from err


def _named_by_a_person(as_name: str, why: str) -> None:
    """`--as` without the census's word is a person's word or nobody's: a session can detach a process that no
    census places, and that process must not name who acts (decision 173, here for the ledger)."""
    from flotilla.core import caller
    if not caller.has_terminal():
        raise ActorUnknown(f"`--as {as_name}` is taken only from a person at a terminal when the census cannot place "
                           f"the caller ({why}); run the move from the session itself")


def resolve_actor(posts: dict, *, as_name: str | None = None, census=None, parent_of=None,
                  start_pid: int | None = None) -> Actor:
    if census is None and os.environ.get(NO_CENSUS):
        if not as_name:
            raise ActorUnknown(f"{NO_CENSUS} is set, so the calling session is not asked; pass --as <session name>")
        _named_by_a_person(as_name, f"{NO_CENSUS} is set")
        return Actor(as_name, _post(posts, as_name), "as", f"unknown: {NO_CENSUS} is set", by_person=True)
    try:
        sessions = (census or read_census)()
    except CensusUnavailable as err:
        if as_name:
            _named_by_a_person(as_name, f"the census could not be asked: {err}")
            return Actor(as_name, _post(posts, as_name), "as", f"unknown: {err}", by_person=True)
        raise ActorUnknown(f"could not identify the calling session: {err}; pass --as <session name>") from err
    found = None
    if sessions:
        if parent_of is None:
            source = plat.probe().parent_pid_source
            parent_of = lambda pid: plat.parent_pid(pid, source)  # noqa: E731
        found = find_calling_session(sessions, parent_of=parent_of, start_pid=start_pid)
    real = found.name if found is not None and found.name else ""
    if as_name:
        if real and real != as_name:
            raise ActorMismatch(f"this process runs inside `{real}`, which cannot act as `{as_name}`")
        if not real:
            _named_by_a_person(as_name, "this process is inside no session the census lists")
        return Actor(as_name, _post(posts, as_name), "as", real or "none: not inside a session the census lists",
                     name_count=name_count(sessions, as_name), by_person=not real)
    if not real:
        raise ActorUnknown("this process is not inside a Claude Code session the census lists; "
                           "pass --as <session name>")
    return Actor(real, _post(posts, real), "census", real, name_count=name_count(sessions, real))


def require_may(actor: Actor, move: str, posts: dict) -> None:
    if not posts:
        raise MoveRefused("this project has no posts in .flotilla/posts/; run `flotilla onboard write`, or add them")
    if actor.post is None:
        raise MoveRefused(f"`{actor.name}` matches no post's name pattern; posts: {', '.join(sorted(posts))}")
    if move not in actor.post.may:
        allowed = sorted(post.name for post in posts.values() if move in post.may)
        who = f"posts that may: {', '.join(allowed)}" if allowed else "no post may"
        newer = (f"; it also names moves this flotilla does not know ({', '.join(actor.post.unknown)}): if a newer "
                 "flotilla wrote the post, update this one (`/flotilla:update`)" if actor.post.unknown else "")
        raise MoveRefused(f"post `{actor.post.name}` may not `{move}`; {who}{newer}")
