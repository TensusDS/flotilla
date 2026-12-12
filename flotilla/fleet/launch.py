"""Where a new session sits and how it is launched (spec, sections 7.1-7.2).

A seat is a sibling worktree of the main checkout, `<checkout>-<post>-<n>`, on branch `fleet/<post>-<n>`: the
session's home. The session is launched from the main checkout, which belongs to nobody (Claude Code's own
background guard refuses edits there and accepts them in any linked worktree), with its tree added by `--add-dir`.
Its name is given at birth (`-n`), its post text and the absolute path of the flotilla command line ride in the
system prompt, and its first prompt sends it to the `flotilla` skill. It is never asked to infer who it is.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from flotilla.fleet.names import number_of

PERMISSION = {"ask": "manual", "rules": "dontAsk", "auto": "auto"}
STRONGEST = "opus"
CLI = Path(__file__).resolve().parents[2] / "bin" / "flotilla"
FIRST_PROMPT = ("Use the flotilla:flotilla skill: take the census, send the orchestrator one message with your name, "
                "post, home tree and what you inherited (the orchestrator tells the person), then wait for a task.")


class LaunchError(RuntimeError):
    """A session cannot be launched as asked; the message says why."""


@dataclass(frozen=True)
class Seat:
    post: str
    name: str
    number: int
    tree: Path
    branch: str


def main_checkout(root: Path, run=subprocess.run) -> Path:
    done = run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
               capture_output=True, text=True, check=False)
    if done.returncode != 0 or not done.stdout.strip():
        raise LaunchError(f"{root}: git could not name the main checkout")
    return Path(done.stdout.strip()).parent.resolve()


def seat_for(main: Path, post, name: str) -> Seat:
    number = number_of(post, name)
    if number is None:
        raise LaunchError(f"`{name}` does not match post `{post.name}`'s pattern `{post.name_pattern}`")
    slug = f"{post.name}-{number}"
    return Seat(post.name, name, number, main.parent / f"{main.name}-{slug}", f"fleet/{slug}")


#: How much a mode lets a session do without a person; a post may narrow the profile's mode, never widen it (F6).
WIDTH = {"plan": 0, "default": 1, "manual": 1, "dontAsk": 1, "acceptEdits": 2, "auto": 3}


def permission_mode(profile: dict, post) -> str:
    answer = (profile.get("permissions") or {}).get("mode", "ask")
    if answer not in PERMISSION:
        raise LaunchError(f"permissions.mode is `{answer}`; it must be ask, rules or auto")
    chosen = PERMISSION[answer]
    if not post.permission_mode:
        return chosen
    if post.permission_mode not in WIDTH:
        raise LaunchError(f"post `{post.name}` asks for `{post.permission_mode}`, which flotilla never launches: a "
                          "post's file can be edited by a session, and that mode skips every permission check")
    if WIDTH[post.permission_mode] > WIDTH[chosen]:
        raise LaunchError(f"post `{post.name}` asks for `{post.permission_mode}`, wider than the profile's "
                          f"`{answer}` (`{chosen}`); a post may narrow the mode, never widen it")
    return post.permission_mode


#: `fleet.model` values of an older profile that name no model (`flotilla.fleet.model.LEGACY`).
FLEET_MODEL_WORDS = ("one", "reviewer-strongest", "")


def model_for(profile: dict, post) -> str:
    """A post's own model; else the reviewers' model for a post that may accept; else the fleet's default (fleet
    model design 5.1). "" only for a profile not resolved by `flotilla.fleet.model.resolved`, which names no model."""
    fleet = profile.get("fleet") or {}
    fleet_model = str(fleet.get("model") or "")
    if post.model != "inherit":
        return post.model
    reviewers = str(fleet.get("reviewers") or "") or (STRONGEST if fleet_model == "reviewer-strongest" else "")
    if reviewers and "accept" in post.may:
        return reviewers
    return "" if fleet_model in FLEET_MODEL_WORDS else fleet_model


#: The values `shown` leaves out: long, and not what a person checks in a dry run.
HIDDEN = ("--settings", "--append-system-prompt")


def shown(command: list[str]) -> str:
    """A launch command as a dry run prints it: every flag, the long values and the first prompt as `<...>`."""
    import shlex
    out, hide = [], False
    for index, word in enumerate(command):
        last = index == len(command) - 1
        out.append("<...>" if hide or (last and index and command[index - 1] not in HIDDEN) else word)
        hide = word in HIDDEN
    return shlex.join(out)


def efforts(profile: dict, posts: dict | None) -> dict[str, str]:
    """The profile's `[fleet.effort]` as {post: level}, its keys read through the composition's aliases (`review`
    beside `[fleet.default] review = 1`). The profile is a file a session can edit, and Claude Code runs an unknown
    level at its default with only a warning a background seat's person never sees: a level outside the list, or -
    given the project's `posts` - a key naming no post, is refused by name. Spawn asks this before any seat."""
    from flotilla.fleet.compose import ALIASES
    from flotilla.posts import EFFORTS
    table = (profile.get("fleet") or {}).get("effort") or {}
    if not isinstance(table, dict):
        raise LaunchError("`fleet.effort` must be a table of post = level, such as reviewer = \"max\"")
    found = {}
    for key, level in table.items():
        name = ALIASES.get(key, key)
        if posts is not None and name not in posts:
            raise LaunchError(f"`fleet.effort.{key}` names no post in .flotilla/posts/; posts: {', '.join(sorted(posts))}")
        if level not in EFFORTS:
            raise LaunchError(f"`fleet.effort.{key}` is {level!r}; it must be one of {', '.join(EFFORTS)}")
        found[name] = level
    return found


def effort_for(profile: dict, post) -> str:
    """A post's own effort wins; else the one the profile names for that post; else "", and Claude Code's default
    applies."""
    return post.effort or efforts(profile, None).get(post.name, "")


def system_prompt(seat: Seat, post, *, main: Path) -> str:
    return (f"You are the session named \"{seat.name}\", holding the post `{post.name}` in a flotilla fleet on "
            f"this machine. Your home worktree is {seat.tree} (branch {seat.branch}). The main checkout {main} "
            "belongs to nobody: read it, never edit it. Your home tree is the one directory you may edit"
            + (": take each task there with `flotilla tree switch <branch>`. " if "claim" in post.may else
               ", on its own branch. ") +
            f"The flotilla command line is {CLI}; every ledger move goes through it. Your name and your post are "
            "given here: never infer them from the work. " + REFUSAL + "\n\n" + WORKING_NOTES + "\n\n" + NO_ACKS
            + "\n\n" + post.body.strip())


#: Every seat, every post (alpha update to 0.7.1: the person had to ask what to run). One text, so the posts
#: cannot drift apart on it.
REFUSAL = ("When a call is refused to you and only the person can allow it - auto mode's classifier or a permission "
           "rule - send the orchestrator (a helper: the session that raised it; the orchestrator: the person) the "
           "refusal's text verbatim and your proposal: what the person could run, ready to paste with `!`, or the "
           "exact edit (the file, what to change, what to keep), and the command that checks it worked; never only "
           "that it was refused. Record the wait: `flotilla work wait <branch> --on \"the person\" --why \"...\"`. "
           "Never propose skipping or overriding a check (`--no-verify`, an override variable), disabling a guard or "
           "a hook, or a permission wider than the one call refused: a push a check refused is fixed by running the "
           "check, not by passing it, and a flotilla guard's refusal is reported verbatim, never worked around. An "
           "approve is never yours to propose: say the batch waits for the person's yes.")

#: Every seat (seat compaction design 2): projects copy their posts once, so the habit rides here, not in a template.
#: Its context is compacted near its post's window; the note is what survives without loss.
WORKING_NOTES = ("Keep a working note on the row you work on: what is done, what is in flight, the next step, the "
                 "files touched and not yet committed, the decisions you made and why, and whom you wait on - up to "
                 "8 lines. Add `--memo '<note>'` to `work hand`, `work wait` or `work fix` only on rows you own or read. "
                 "A `work fix` on a row nobody reads yet makes you its reader, so you can include the note then. "
                 "If you are only the mover, record `work wait` without `--memo`. After a decision that changes the "
                 "plan, use `flotilla work note <branch> --text '<note>'`. Use `--post` instead of a branch for your "
                 "seat-level note. Put it in single quotes, with no backticks or braces: the shell runs a backtick "
                 "and the guard refuses a brace. Not after every step. Your context is compacted as it grows, and "
                 "flotilla shows you your notes again after each compaction.")

#: Every seat (seat compaction design 5): each message wakes a session that re-reads its whole context.
NO_ACKS = ("A message that asks nothing and gives you no task needs no reply: never send one only to acknowledge, "
           "thank or confirm receipt. A letter is answered by making its move - the ledger shows it - and a task by "
           "doing it. When you send something that needs no answer, end it with \"no reply needed\".")


def argv(seat: Seat, post, profile: dict, *, main: Path, settings_json: str = "", first_prompt: str = "",
         model: str = "") -> list[str]:
    """`settings_json` (from `flotilla.fleet.plugins`) turns off the MCP plugins the post does not keep; it rides as
    one argv element, never through a shell. `first_prompt` replaces the fleet's first prompt (a helper's task).
    `model` replaces the post's model: a seat on a borrowed model (fleet model design 5.3)."""
    command = ["claude", "--bg", "-n", seat.name, "--add-dir", str(seat.tree), "--permission-mode",
               permission_mode(profile, post)]
    model = model or model_for(profile, post)
    if not model:   # a seat never inherits what Claude Code last saved (fleet model design, 1 and 5.1)
        from flotilla.fleet.model import ModelUnnamed, unnamed_message
        raise ModelUnnamed(unnamed_message())
    command += ["--model", model]
    effort = effort_for(profile, post)
    if effort:
        command += ["--effort", effort]
    from flotilla.fleet import compaction
    settings_json = compaction.with_window(settings_json, compaction.window_for(post))
    if settings_json:
        command += ["--settings", settings_json]
    return command + ["--append-system-prompt", system_prompt(seat, post, main=main), first_prompt or FIRST_PROMPT]
