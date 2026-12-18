"""What a push would carry to trunk, and whether a verdict covers every commit in it (spec, sections 6.2-6.3).

A direct-push sender merges accepted work into the local trunk and pushes. Before `land` is recorded, every commit
the push would carry is asked one question: whose verdict covers it? A commit is accounted for when it lies in a
reviewed row's range (after its base, up to the revision read), is a merge that adds nothing of its own (its tree
is the one git would make from its parents), carries no change, is a release (version lines only), was recorded as
work born in the batch, or carries the same change as reviewed work (a squash or a cherry-pick, recognised by
`git patch-id`). Anything else is unread work riding along. A question git cannot answer counts as not accounted
for: doubt errs towards a refusal, never towards a pass. What the reviewed rows vouch for is gathered once per
question (`Accounting`), so a batch costs rows plus commits in git calls, not rows times commits.
"""

from __future__ import annotations

import re

from flotilla.ledger import approval, gitq
from flotilla.ledger.model import Row, delivered

REVIEWED = frozenset({"accepted", "queued", "landed", "shipped", "walked", "closed"})
LOCK_COMPANIONS = frozenset({"uv.lock", "package-lock.json", "Cargo.lock", "poetry.lock"})
# A version value is a version and nothing else: no quotes, spaces, shell or control characters can ride in it.
VALUE = r"v?[0-9][0-9A-Za-z.+-]*"
VERSION_LINE = re.compile(r'[ \t]*"?version"?[ \t]*[=:][ \t]*(["\'])(' + VALUE + r')\1[ \t]*,?[ \t]*', re.ASCII)
BARE_VERSION = re.compile(r"[ \t]*(" + VALUE + r")[ \t]*", re.ASCII)
HUNK = re.compile(r"@@ -[0-9]+(,[0-9]+)? \+[0-9]+(,[0-9]+)? @@( .*)?", re.ASCII)
NO_NEWLINE = "\\ No newline at end of file"
# The header lines a version file's own diff may carry before its first hunk. A created or deleted file, a mode
# change, a binary or submodule summary, or anything else is not on this list and makes the commit not a release.
DIFF_HEADER = ("--- ", "+++ ", "index ")
# Everything git is told here keeps the output to plain text hunks, whatever the person's git config says.
SHOW_RELEASE = ("show", "--format=", "-U0", "--inter-hunk-context=0", "--text", "--no-color", "--no-ext-diff",
                "--no-textconv", "--no-show-signature", "--no-notes", "--submodule=short", "--ignore-submodules=none",
                "--no-renames")


def _git(ledger, *args: str) -> str | None:
    done = ledger.run(["git", "-C", str(ledger.root), *args], capture_output=True, text=True, check=False)
    return done.stdout if done.returncode == 0 else None


def approved(row: Row) -> bool:
    """Whether the person approved this row at the revision it carries (its merge, for work born in the batch)."""
    target = row.merge if row.state == "inbatch" else revision_of(row)
    return bool(row.approved) and row.approved == target


def person_must_approve(ledger, row: Row, revision: str = "") -> bool:
    """Whether this row's work waits for the person's yes (`approval`): every row where the person authorizes every
    merge, only work touching `approve_paths` where the profile names them (alpha B1). What origin's trunk already
    holds is no part of undelivered work; a delivered row is judged by all it carried."""
    profile = ledger.profile
    if (profile.get("flow") or {}).get("merge_authorized_by") != "human":
        return False
    if not (profile.get("flow") or {}).get("approve_paths"):
        return True
    if row.state == "inbatch":
        revision, base = revision or row.merge, f"{row.merge}^1" if row.merge else ""
    else:
        revision, base = revision or revision_of(row), row.base
    if not base and row.vouched:   # a vouch on trunk carries no range: its commits are what it carries (review, I3)
        return any(commit_needs_person(ledger, sha) for sha in row.vouched)
    if delivered(row, profile):
        return approval.needs_person(ledger.root, profile, base, revision, run=ledger.run)
    # nothing is excluded by a local ref: a seat can repoint refs/remotes/origin/<trunk> at code it wants past the
    # person (final review of 0.21.0, C1). The landing diff only adds what to ask about, so a local ref may name it.
    against = gitq.trunk_ref(ledger.root, ledger.trunk, run=ledger.run)
    return approval.needs_person(ledger.root, profile, base, revision, run=ledger.run, against=against)


def commit_needs_person(ledger, sha: str) -> bool:
    """Whether one commit - a vouched one - waits for the person's yes by what it touches (security review of the
    code-paths change, 1: a vouch on a docs row must not carry code past the person)."""
    # against its first parent too: a merge whose tree drops that parent's code shows nothing under --cc (review, 3)
    return approval.needs_person(ledger.root, ledger.profile, f"{sha}^", sha, run=ledger.run, against=f"{sha}^")


def vouched_before_approval(row: Row) -> list[str]:
    """The commits vouched for before the person's last approve of this row: a vouch made after it was not shown to
    the person, so it does not ride under that approval."""
    last = max((index for index, step in enumerate(row.history) if step.get("move") == "approve"), default=-1)
    return [str((step.get("evidence") or {}).get("commit", "")) for index, step in enumerate(row.history)
            if index < last and step.get("move") == "vouch" and (step.get("evidence") or {}).get("commit")]


def revision_of(row: Row) -> str:
    """The revision a row's reader vouched for: the verdict, or the tip where the profile skips review."""
    return row.verdict or row.tip


def subject(ledger, sha: str) -> str:
    return (_git(ledger, "log", "-1", "--format=%s", sha) or "").strip()


def outgoing(ledger, upto: str, *, base: str = "", since: str = "") -> list[str] | None:
    """Commits `upto` carries that origin's trunk lacks (or past `base` without an origin), oldest first; with
    `since`, the commits past that revision instead — for a push that already reached origin."""
    remote = f"refs/remotes/origin/{ledger.trunk}"
    stop = since or (remote if gitq.resolve(ledger.root, remote, run=ledger.run) else base)
    if not stop:
        return None
    listed = _git(ledger, "rev-list", "--reverse", upto, f"^{stop}")
    return None if listed is None else listed.split()


def is_merge(ledger, sha: str) -> bool | None:
    listed = _git(ledger, "rev-list", "--parents", "-n", "1", sha)
    return None if listed is None else len(listed.split()) > 2


def is_release(ledger, sha: str) -> bool:
    """Only version files (and their locks) change, and only their version lines."""
    files = set((ledger.profile.get("release") or {}).get("version_files") or [])
    if not files:
        return False
    names = _git(ledger, "diff-tree", "-z", "--no-commit-id", "--name-only", "--no-renames", "-r", "--root", sha)
    if not names:
        return False
    paths = set(names.split("\0")) - {""}
    if not paths or not paths <= files | LOCK_COMPANIONS or not paths & files:
        return False
    moves = [_version_move(ledger, sha, path) for path in sorted(paths)]
    if None in moves:
        return False
    # one release: every file moves from one old value to one new value, the same in every file
    return len({move for move in moves}) == 1


def _version_move(ledger, sha: str, path: str) -> tuple[str, str] | None:
    """The (old, new) version this commit's change to `path` makes, or None unless that is all it does.

    Its diff must be one text section of an existing file whose every changed line is a version line, the removed
    ones all holding one old value and the added ones one new value, as many added as removed - so a dependency's
    `version` line changed beside the project's is not a release. Fails closed: git's output is read as bytes and
    split on "\\n" only (a carriage return or form feed inside a line stays in it), and a line that is not a known
    header before the first hunk, a well-formed hunk header, a changed line, or git's exact no-newline note right
    after a changed line - a binary or submodule summary, a created or deleted file, a mode change - means None."""
    done = ledger.run(["git", "-C", str(ledger.root), *SHOW_RELEASE, sha, "--", path], capture_output=True,
                      check=False)
    if done.returncode != 0 or not done.stdout:
        return None
    try:
        lines = done.stdout.decode("utf-8").split("\n")
    except UnicodeDecodeError:
        return None
    if lines[-1] == "":
        lines.pop()
    pattern = BARE_VERSION if path.rsplit("/", 1)[-1] == "VERSION" else VERSION_LINE
    values: dict[str, list[str]] = {"-": [], "+": []}
    sections = 0
    in_hunk = after_change = False
    for line in lines:
        if line.startswith("diff "):
            if sections:
                return None
            sections, in_hunk = 1, False
        elif not sections:
            return None
        elif HUNK.fullmatch(line):
            in_hunk, after_change = True, False
        elif not in_hunk:
            if not line.startswith(DIFF_HEADER):
                return None
        elif line[:1] in values:
            text = line[1:]
            if text.endswith("\r"):
                text = text[:-1]  # a CRLF file's line ending, not content
            found = pattern.fullmatch(text)
            if not found:
                return None
            values[line[0]].append(found.group(found.lastindex).removeprefix("v"))
            after_change = True
        elif line == NO_NEWLINE and after_change:
            after_change = False
        else:
            return None
    old, new = set(values["-"]), set(values["+"])
    if len(old) != 1 or len(new) != 1 or len(values["-"]) != len(values["+"]):
        return None
    return old.pop(), new.pop()


def _commit_patch(ledger, sha: str) -> str | None:
    return gitq.patch_fingerprint(ledger.root, f"{sha}^", sha, run=ledger.run)


def carries_change(ledger, sha: str, base: str, tip: str) -> bool:
    """Whether commit `sha` carries exactly the change `base..tip` (a squash or a rebase of it)."""
    if not base or not tip:
        return False
    own = _commit_patch(ledger, sha)
    return own not in (None, "empty") and own == gitq.patch_fingerprint(ledger.root, base, tip, run=ledger.run)


def clean_merge(ledger, sha: str) -> bool | None:
    """Whether a two-parent merge holds exactly the tree git makes from its parents: nothing of its own added."""
    parents = (_git(ledger, "rev-list", "--parents", "-n", "1", sha) or "").split()[1:]
    if len(parents) != 2:
        return None
    done = ledger.run(["git", "-C", str(ledger.root), "merge-tree", "--write-tree", *parents], capture_output=True,
                      text=True, check=False)
    if done.returncode == 1:
        return False   # the parents conflict: whatever the merge holds was resolved by hand
    words = done.stdout.split()
    own = (_git(ledger, "rev-parse", f"{sha}^{{tree}}") or "").strip()
    if done.returncode != 0 or not words or not own:
        return None
    return words[0] == own


def _patch_ids(ledger, *log_args: str) -> list[str]:
    # bytes, as in gitq.patch_fingerprint: a diff may carry bytes no codec reads (alpha A1)
    log = ledger.run(["git", "-C", str(ledger.root), "log", "-p", "--no-merges", "--no-color", *log_args],
                     capture_output=True, check=False)
    if log.returncode != 0 or not log.stdout:
        return []
    done = ledger.run(["git", "-C", str(ledger.root), "patch-id", "--verbatim"], input=log.stdout,
                      capture_output=True, check=False)
    return ([line.split()[0].decode("ascii") for line in done.stdout.splitlines() if line.split()]
            if done.returncode == 0 else [])


class Accounting:
    """What the reviewed rows and the batch rows vouch for, read from git once per question."""

    def __init__(self, ledger, rows: dict[str, Row], *, rules_tree: str = ""):
        self.ledger = ledger
        self.read: dict[str, Row] = {}
        self.squashes: dict[str, Row] = {}
        self.picks: dict[str, Row] = {}
        self.born: dict[str, Row] = {}
        self.vouched: dict[str, Row] = {}
        profile = ledger.profile
        human = (profile.get("flow") or {}).get("merge_authorized_by") == "human"
        for row in rows.values():
            if not (row.is_open or delivered(row, profile) or row.state in REVIEWED or row.state == "inbatch"):
                continue   # a released row accounts for nothing, so its git questions are never asked (review, M3)
            if rules_tree and any(step.get("rules_tree") != rules_tree for step in row.history):
                continue   # a move checked against other rules - a repointed trunk ref - vouches for nothing here
            asks = human and person_must_approve(ledger, row)
            if asks and not approved(row):   # where a person authorizes merges, only work they approved counts (F24)
                continue
            if row.is_open or delivered(row, profile):   # a released row's vouch accounts for nothing
                if asks:
                    shas = vouched_before_approval(row)
                elif human:   # a row off the code paths vouches only for commits off them too
                    shas = [sha for sha in row.vouched or [] if not commit_needs_person(ledger, sha)]
                else:
                    shas = row.vouched or []
                for sha in shas:
                    self.vouched.setdefault(sha, row)
            if row.state == "inbatch" and row.merge:
                full = gitq.resolve(ledger.root, row.merge, run=ledger.run)
                if full:
                    self.born[full] = row
            revision = revision_of(row)
            if row.state not in REVIEWED or not revision:
                continue
            span = [revision, f"^{row.base}"] if row.base else [revision]
            if row.adopted_at:   # trunk merged in below the adoption point was never this verdict's to read
                span.append(f"^{row.adopted_at}")
            for sha in (_git(ledger, "rev-list", *span) or "").split():
                self.read.setdefault(sha, row)
            if row.base:
                squash = gitq.patch_fingerprint(ledger.root, row.base, revision, run=ledger.run)
                if squash not in (None, "empty"):
                    self.squashes.setdefault(squash, row)
                for patch in _patch_ids(ledger, f"{row.base}..{revision}"):
                    self.picks.setdefault(patch, row)

    def account(self, sha: str) -> str | None:
        """Why this commit is accounted for, or None when no verdict covers it."""
        ledger = self.ledger
        full = gitq.resolve(ledger.root, sha, run=ledger.run)
        merge = is_merge(ledger, sha) if full else None
        if merge is None:
            return None
        vouched = self.vouched.get(full)
        if vouched is not None:   # the reader's own move; an inbatch row only names who was asked to read (F1)
            born = self.born.get(full)
            where = "born in the batch, " if born is not None else ""
            return f"{where}vouched for in `{vouched.branch}` ({vouched.id})"
        if merge:
            row = self.read.get(full)
            if row is not None:   # read in the range, a conflict resolved by hand included (H20)
                return f"read in `{row.branch}` ({row.id})"
            return "a merge that adds nothing of its own" if clean_merge(ledger, full) is True else None
        own = _commit_patch(ledger, full)
        if own == "empty":
            return "carries no change"
        row = self.read.get(full)
        if row is not None:
            return f"read in `{row.branch}` ({row.id})"
        if is_release(ledger, full):
            return "a release"
        if own is None:
            return None
        row = self.squashes.get(own)
        if row is not None:
            return f"a squash of `{row.branch}` ({row.id})"
        row = self.picks.get(own)
        if row is not None:
            return f"a cherry-pick from `{row.branch}` ({row.id})"
        return None


def account(ledger, rows: dict[str, Row], sha: str) -> str | None:
    """Why this commit is accounted for, or None when no verdict covers it."""
    return Accounting(ledger, rows).account(sha)


def unaccounted(ledger, rows: dict[str, Row], upto: str, *, base: str = "", since: str = "",
                rules_tree: str = "") -> list[str] | None:
    """The commits `upto` would carry that no verdict covers; None when what it carries cannot be told. With
    `rules_tree`, only rows every move of which was checked against that `.flotilla` tree count (the push allow)."""
    commits = outgoing(ledger, upto, base=base, since=since)
    if commits is None:
        return None
    accounting = Accounting(ledger, rows, rules_tree=rules_tree)
    return [sha for sha in commits if accounting.account(sha) is None]
