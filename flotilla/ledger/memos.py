"""Working notes: what a session wrote down about its own work, kept beside the ledger (seat compaction design 2).

A seat's context is compacted near its post's window; the summary Claude Code writes is lossy. A memo is the part
the seat wrote itself, shown back to it verbatim after each compaction. It lives in its own log, not as a ledger
event: a row's last event and its update time drive the dropped-ball and late-row clocks and a release's
`settled_by`, so a note written there would reset a stalled row's age. A memo changes no row.

The latest memo per (row, writer) counts. A person at a terminal can set one for a seat with `--as`.
Wherever a memo is shown, every line is quoted as data and a terminal assertion is labelled.
"""

from __future__ import annotations

import datetime as dt
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from flotilla.core.storage import LocalLogStore
from flotilla.core.text import has_hidden, visible
from flotilla.ledger.errors import MoveRefused

MAX_CHARS = 1500
MAX_LINES = 8
QUOTE = "  | "


@dataclass(frozen=True)
class Memo:
    row: str      # a ledger row id, or `lead:<name>` for a leading session with no post row
    writer: str   # the seat whose note this is
    text: str
    at: str
    via: str = ""  # earlier logs did not record how the writer was identified
    by_person: bool = False


def _checked_stored(text: str) -> str:
    """The original storage rules, so a stricter check on new notes never hides an earlier one."""
    text = (text or "").strip()
    if not text:
        raise MoveRefused("a working note says something: what is done, in flight and next")
    if len(text) > MAX_CHARS:
        raise MoveRefused(f"a working note holds at most {MAX_CHARS} characters ({len(text)} given); keep what the "
                          "next step needs")
    lines = text.split("\n")
    if len(lines) > MAX_LINES:
        raise MoveRefused(f"a working note holds at most {MAX_LINES} lines ({len(lines)} given)")
    if any(has_hidden(line) for line in lines):
        raise MoveRefused("a working note holds visible text and line breaks only: no tabs, carriage returns, "
                          "terminal sequences or invisible characters")
    return text


def checked(text: str) -> str:
    """Validate a new working note before writing it or making the move it rides on."""
    text = _checked_stored(text)
    # Keep the text and emoji presentation selectors U+FE0E and U+FE0F after a base character.
    for ch in text:
        if ch == "\u034f" or "\ufe00" <= ch <= "\ufe0d" or "\U000e0100" <= ch <= "\U000e01ef":
            raise MoveRefused(f"a working note cannot contain the invisible mark U+{ord(ch):04X}")
    for line in text.split("\n"):
        content = line.lstrip(" ")
        if content and unicodedata.category(content[0]).startswith("M"):
            raise MoveRefused("a working note line cannot start with a combining mark")
    return text


def checked_for(actor, text: str) -> str:
    if actor.name_count > 1:
        raise MoveRefused(f"{actor.name_count} live sessions are named `{visible(actor.name)}`; "
                          "give each a distinct name before writing a working note")
    return checked(text)


def former_owners(row) -> list[tuple[str, dt.datetime]]:
    """The owners a row was adopted from, the last first, as each adopt event names it (`evidence.from`): the
    `adopted_from` trail, `B <- A`, cannot be split when a project's own name pattern holds ` <- ` (review of
    3a6ffa2, minor 1)."""
    owners = []
    for event in reversed(row.history or []):
        if event.get("move") != "adopt":
            continue
        name = (event.get("evidence") or {}).get("from")
        at = _aware_time(event.get("at"))
        if isinstance(name, str) and name and at is not None:
            owners.append((name, at))
    return owners


def inherited(found: dict, row) -> Memo | None:
    """Try each former owner's last note as of the adoption, newest adoption first."""
    for name, cutoff in former_owners(row):
        if name == row.owner:
            continue
        for memo in reversed(found.get((row.id, name), [])):
            # Times have second precision. A note just after adoption in the same second is indistinguishable.
            if dt.datetime.fromisoformat(memo.at) <= cutoff:
                return memo
    return None


def lead_key(name: str) -> str:
    return f"lead:{name}"


def _store(state_dir) -> LocalLogStore:
    return LocalLogStore(Path(state_dir) / "memos")


def write(state_dir, repo_key: str, memo: Memo) -> None:
    _store(state_dir).append(repo_key, {"row": memo.row, "writer": memo.writer, "text": memo.text, "at": memo.at,
                                       "via": memo.via, "by_person": memo.by_person})


def _records(state_dir, repo_key: str) -> list:
    """Every line of the log that parses, one by one: a damaged line - a hand edit, an outside writer, a disk fault -
    costs itself, never the notes around it (review of d0517a3, I2)."""
    import json
    try:
        data = _store(state_dir)._path(repo_key).read_bytes()
    except (OSError, ValueError):
        return []
    found = []
    for raw in data.split(b"\n")[:-1]:   # a line counts once its newline is on disk, as in the store
        try:
            found.append(json.loads(raw.decode("utf-8")))
        except (UnicodeDecodeError, ValueError, RecursionError):
            continue
    return found


def _aware_time(moment: str | None) -> dt.datetime | None:
    try:
        at = dt.datetime.fromisoformat(moment)
        return at if at.tzinfo is not None else None
    except (TypeError, ValueError):
        return None


def history(state_dir, repo_key: str) -> dict[tuple[str, str], list[Memo]]:
    """Memos in log order for each writer on each row; a record that cannot be read, has no time with its zone, or holds
    text that breaks the original storage rules is left out, never raised."""
    found: dict[tuple[str, str], list[Memo]] = {}
    for record in _records(state_dir, repo_key):
        if not isinstance(record, dict):
            continue
        fields = [record.get(key) for key in ("row", "writer", "text", "at")]
        if not all(isinstance(value, str) for value in fields) or _aware_time(fields[3]) is None:
            continue
        try:
            if _checked_stored(fields[2]) != fields[2]:
                continue
        except MoveRefused:
            continue
        via = record.get("via")
        memo = Memo(*fields, via=via if via in ("as", "census") else "",
                    by_person=via == "as" and record.get("by_person") is True)
        found.setdefault((memo.row, memo.writer), []).append(memo)
    return found


def latest(state_dir, repo_key: str) -> dict[tuple[str, str], Memo]:
    return {key: notes[-1] for key, notes in history(state_dir, repo_key).items()}


def render(memo: Memo, *, label: str, now: dt.datetime) -> list[str]:
    """A header naming whose note it is and its age, then every line quoted: no line of a memo can pass for a line
    flotilla printed, or for an instruction."""
    from flotilla.watch.render import age
    said = age(memo.at, now)
    when = said if said == "age unknown" else f"{said} ago"
    if memo.by_person:
        label += " (set by the person)"
    return [f"{visible(label)}, {when}:"] + [QUOTE + visible(line) for line in memo.text.split("\n")]


def _post_key(rows: dict, name: str, post_name: str) -> str:
    """Where a session's seat-level note lives: its open post row; for the orchestrator leading from the person's
    own session, which has none, a key of its own (design 2a); else refused."""
    mine = [row for row in rows.values() if row.is_open and row.state == "reserved" and row.owner == name]
    if mine:
        return mine[-1].id
    if post_name == "orchestrator":
        return lead_key(name)
    raise MoveRefused(f"{name} holds no post row, so it has no seat-level note; name the branch the note is about")


def may_keep(rows: dict, branch: str, name: str, *, move: str = ""):
    """The open row of `branch` when `name` owns or reads it - or is about to read it, by a `fix` on a row nobody
    reads yet, which makes it the reader (re-review of 76c078a, 1); else MoveRefused. Each session's note is its own,
    and only on a row it works on: a mover that records a wait keeps no note there (review of d0517a3, I3)."""
    found = [row for row in rows.values() if row.branch == branch and row.is_open]
    if not found:
        raise MoveRefused(f"no open row for `{branch}`")
    row = found[-1]
    reads_by_fixing = move == "fix" and not row.reader and name != row.owner
    if name not in (row.owner, row.reader) and not reads_by_fixing:
        raise MoveRefused(f"only the owner ({row.owner}) or the reader of `{branch}` keeps a working note on it; "
                          "each session's note is its own - make the move without --memo")
    return row


def note(ledger, actor, branch: str | None, *, text: str, post: bool) -> Memo:
    """Write the caller's working note: on a row it owns or reads, or (`post`) its seat-level note. It moves no row."""
    text = checked_for(actor, text)
    rows = ledger.rows()
    if bool(branch) == bool(post):
        raise MoveRefused("name the branch the note is about, or --post for your seat-level note - one of them")
    if post:
        key = _post_key(rows, actor.name, actor.post.name if actor.post else "")
    else:
        key = may_keep(rows, branch, actor.name).id
    memo = Memo(key, actor.name, text, ledger.now(), actor.via, actor.by_person)
    write(ledger.state_dir, ledger.repo_key, memo)
    return memo


def on_row(state_dir, repo_key: str, row_id: str) -> list[Memo]:
    return [memo for (row, _), memo in latest(state_dir, repo_key).items() if row == row_id]


def for_session(state_dir, repo_key: str, rows: dict, name: str) -> list[tuple[str, Memo]]:
    """(label, memo) for what a session should see of its notes: its own on each open row it owns or reads and on its
    post row (or lead key), and on an open row it owns the note a former owner left (`inherited`) - labelled as
    theirs. A reader's or a mover's note on the row is theirs alone (review of d0517a3, I3)."""
    found = history(state_dir, repo_key)
    said: list[tuple[str, Memo]] = []
    for row in rows.values():
        if not row.is_open or name not in (row.owner, row.reader):
            continue
        seat = row.state == "reserved" and row.owner == name
        notes = found.get((row.id, name))
        if notes:
            mine = notes[-1]
            whose = "" if mine.by_person else "your "
            said.append((whose + ("seat note" if seat else f"note on {row.branch}"), mine))
        left = inherited(found, row) if row.owner == name and not seat else None
        if left is not None:
            said.append((f"left by {left.writer} on {row.branch}", left))
    notes = found.get((lead_key(name), name))
    if notes:
        lead = notes[-1]
        said.append(("seat note" if lead.by_person else "your seat note", lead))
    return said


COMPACT_CHARS = 4000
OMITTED = "Omitted notes on {} - run `flotilla work show <branch>`\n"


def _omitted(branches: list[str], space: int) -> str:
    """Drop whole names from the end until the list and the remaining count fit."""
    total = len(branches)
    size = len(OMITTED.format("")) + sum(map(len, branches)) + 2 * (total - 1)
    while branches:
        more = total - len(branches)
        tail = f", {more} more" if more else ""
        if size + len(tail) <= space:
            return OMITTED.format(", ".join(branches) + tail)
        size -= len(branches.pop()) + 2
    return OMITTED.format("1 branch" if total == 1 else f"{total} branches")


def compact_notes(said: list[tuple[str, Memo]], rows: dict, name: str, now: dt.datetime) -> tuple[str, bool]:
    """Render whole notes in priority order. Return the text and whether it includes recovery instructions."""
    # A seat holds at most one post row. Its note and a lead note both fit even at their maximum size.
    seat, own, inherited_notes = [], [], []
    for label, memo in said:
        if memo.row == lead_key(name) or (memo.writer == name and rows[memo.row].state == "reserved"):
            seat.append((label, memo))
        elif memo.writer == name:
            own.append((label, memo))
        else:
            inherited_notes.append((label, memo))
    for group in (own, inherited_notes):
        group.sort(key=lambda pair: dt.datetime.fromisoformat(pair[1].at), reverse=True)

    blocks = [("\n".join(render(memo, label=label, now=now)) + "\n", memo.row)
              for label, memo in seat + own + inherited_notes]
    if sum(len(text) for text, _ in blocks) <= COMPACT_CHARS:
        return "".join(text for text, _ in blocks), False

    # Reserve the count-only form first. Spend any space left after whole notes on branch names.
    reserve = len(OMITTED.format(f"{len(blocks)} branches"))
    remaining = COMPACT_CHARS
    kept = []
    omitted = {}
    for text, key in blocks:
        if len(text) + reserve <= remaining:
            kept.append(text)
            remaining -= len(text)
        else:
            omitted[visible(rows[key].branch)] = None
    return "".join(kept) + _omitted(list(omitted), remaining), True
