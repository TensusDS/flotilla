"""Command-line dispatcher.

Each subcommand imports its module inside its branch, so a hook that exits early never pays
for modules it does not use.
"""

from __future__ import annotations

import argparse
import sys

from flotilla import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="flotilla", description="Coordinate independent peer Claude Code sessions.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("version", help="print the flotilla version")
    doctor = sub.add_parser("doctor", help="check this machine and project")
    doctor.add_argument("--quiet", action="store_true", help="print only what needs attention")
    hook = sub.add_parser("hook", help="entry point for Claude Code hooks")
    hook.add_argument("event", choices=["session-start", "prompt", "stop", "stop-failure", "guard", "permission",
                                        "ask", "edit", "pre-compact", "model-switch"])
    onboard = sub.add_parser("onboard", help="measure, detect, ask and write the project profile")
    actions = onboard.add_subparsers(dest="action", required=True)
    actions.add_parser("machine", help="measure this machine into the state directory")
    for name, text in (("detect", "print what the repository declares"),
                       ("next", "print the next questions"),
                       ("check", "report drift between the profile and the repository"),
                       ("reset", "forget the answers given so far"),
                       ("quick", "answer every remaining question with its recommended answer"),
                       ("publish", "commit .flotilla, run the tiers over that commit, push it to trunk")):
        actions.add_parser(name, help=text).add_argument("--root", default=".")
    answer = actions.add_parser("answer", help="record the answer to one question")
    answer.add_argument("question")
    answer.add_argument("values", nargs="+")
    answer.add_argument("--root", default=".")
    write = actions.add_parser("write", help="run the tiers once and write .flotilla/project.toml")
    write.add_argument("--root", default=".")
    write.add_argument("--force", action="store_true", help="replace an existing profile")
    write.add_argument("--no-run", action="store_true", help="do not run the tiers now")
    write.add_argument("--keep-unmeasured", action="store_true", help="write even if a tier is not green")
    write.add_argument("--timeout", type=float, default=1800.0, help="seconds per tier (default 1800)")
    write.add_argument("--confirm", default="", help="the mark `write` printed with the commands the person agreed to")
    organize = sub.add_parser("organize", help="take in work the ledger never saw: walk, ask, carry out answers")
    organize_actions = organize.add_subparsers(dest="action", required=True)
    organize_next = organize_actions.add_parser("next", help="the next round of questions, as JSON")
    organize_next.add_argument("--only", nargs="+", help="only these branches or #numbers, whoever's they are")
    organize_show = organize_actions.add_parser("show", help="one item as data for the session to read")
    organize_show.add_argument("key")
    organize_answer = organize_actions.add_parser("answer", help="record the person's answer to one question")
    organize_answer.add_argument("question")
    organize_answer.add_argument("values", nargs="+")
    organize_propose = organize_actions.add_parser("propose", help="record the session's proposal for the person's yes")
    organize_propose.add_argument("key")
    organize_propose.add_argument("--shape", default="")
    organize_propose.add_argument("--why", default="")
    organize_propose.add_argument("--plan", default="", help="a JSON file: [{branch, paths}]")
    organize_propose.add_argument("--steps", default="", help="a JSON file: [{do, ...}]")
    organize_apply = organize_actions.add_parser("apply", help="carry out what the person answered")
    organize_apply.add_argument("keys", nargs="*")
    for parser_ in (organize_next, organize_show, organize_answer, organize_propose, organize_apply):
        parser_.add_argument("--root", default=".")
    gc_ = sub.add_parser("gc", help="the collector's questions and its archive: next, show, answer, apply, restore, "
                                    "archive, forget")
    gc_actions = gc_.add_subparsers(dest="action", required=True)
    gc_next = gc_actions.add_parser("next", help="the next round of questions, as JSON")
    gc_show = gc_actions.add_parser("show", help="one piece of work as data for the session to read")
    gc_show.add_argument("key")
    gc_answer = gc_actions.add_parser("answer", help="record the person's answer to one question")
    gc_answer.add_argument("question")
    gc_answer.add_argument("values", nargs="+")
    gc_apply = gc_actions.add_parser("apply", help="carry out what the person answered")
    gc_apply.add_argument("keys", nargs="*")
    gc_restore = gc_actions.add_parser("restore", help="put an archive entry back: its id, or a tree's name")
    gc_restore.add_argument("key")
    gc_archive = gc_actions.add_parser("archive", help="list the archive's entries")
    gc_forget = gc_actions.add_parser("forget", help="drop a recorded answer the person does not own; asked again")
    gc_forget.add_argument("key")
    for parser_ in (gc_next, gc_show, gc_answer, gc_apply, gc_restore, gc_archive, gc_forget):
        parser_.add_argument("--root", default=".")
    work = sub.add_parser("work", help="move a row of the work ledger")
    moves = work.add_subparsers(dest="move", required=True)

    def move_parser(name: str, text: str):
        parser_ = moves.add_parser(name, help=text)
        parser_.add_argument("branch")
        parser_.add_argument("--root", default=".")
        parser_.add_argument("--as", dest="as_name", default=None, help="act as this session (recorded)")
        parser_.add_argument("--skip-event", dest="skip_event", default=None,
                             help="skip one event script, on a person's decision (recorded); needs --skip-why")
        parser_.add_argument("--skip-why", dest="skip_why", default="")
        return parser_

    claim = move_parser("claim", "claim work on a branch")
    claim.add_argument("--tree", default="")
    claim.add_argument("--ref", default="")
    claim.add_argument("--requires", action="extend", nargs="+", default=None,
                       help="rows this one builds on (walked with them); repeat or list several, all are kept")
    claim.add_argument("--after", action="extend", nargs="+", default=None,
                       help="rows this one only goes after (never a part of them); repeat or list several")
    claim.add_argument("--also", default="")
    move_parser("reserve", "hold a post's home branch").add_argument("--tree", default="")
    hand = move_parser("hand", "hand work over at its tip")
    hand.add_argument("--tip", default=None)
    moved = move_parser("moved", "record a tip that moved after handover")
    moved.add_argument("--tip", required=True)
    moved.add_argument("--agreed-by", dest="agreed_by", default="")
    fix = move_parser("fix", "return work with what must change")
    fix.add_argument("--why", required=True)
    move_parser("assign", "name the reader of a handed branch").add_argument("--reader", required=True)
    move_parser("recuse", "step back from reading a branch")
    move_parser("take", "say you are reading a branch")
    move_parser("accept", "accept the handed tip").add_argument("--reviewed", required=True)
    wait = move_parser("wait", "record whom a row waits on")
    wait.add_argument("--on", default="")
    wait.add_argument("--why", default="")
    wait.add_argument("--clear", action="store_true")
    for parser_ in (hand, fix, wait):
        parser_.add_argument("--memo", help="your working note on this row, written with the move")
    note = moves.add_parser("note", help="keep your working note on a row, or (--post) on your seat; moves nothing")
    note.add_argument("branch", nargs="?", default=None)
    note.add_argument("--text", required=True)
    note.add_argument("--post", action="store_true", help="your seat-level note instead of a row's")
    note.add_argument("--root", default=".")
    note.add_argument("--as", dest="as_name", default=None, help="act as this session (recorded)")
    release = move_parser("release", "say the work will not happen, or name the delivered row that fulfilled it")
    release.add_argument("--why", default="")
    release.add_argument("--settled-by", dest="settled_by", default="", metavar="BRANCH")
    move_parser("queue", "put accepted work in the sender's batch").add_argument("--pr", type=int, default=None)
    move_parser("land", "record the trunk commit that carries the work").add_argument("--merge", default=None)
    move_parser("ship", "ask the PR or origin whether the work shipped; record it if it did")
    inbatch = move_parser("inbatch", "record a change born in the batch (BRANCH is a label)")
    inbatch.add_argument("--commit", required=True)
    inbatch.add_argument("--read-by", dest="read_by", required=True)
    inbatch.add_argument("--why", required=True)
    back = move_parser("return", "send an accepted or queued row back to its author (sender)")
    back.add_argument("--why", required=True)
    move_parser("approve", "approve accepted work for trunk where a person authorizes merges (the person only)")
    vouch = move_parser("vouch", "vouch for a batch commit no verdict covers (reader)")
    vouch.add_argument("--commit", required=True)
    offledger = move_parser("offledger", "record work that reached trunk outside the ledger")
    offledger.add_argument("--merge", required=True)
    offledger.add_argument("--witness", required=True)
    offledger.add_argument("--attested", default="")
    walked = move_parser("walked", "record a walk of shipped work on the deployed build")
    walked.add_argument("--build", required=True)
    walked.add_argument("--steps", required=True)
    walked.add_argument("--saw", required=True)
    broke = move_parser("broke", "record where shipped work broke; files the fix row")
    broke.add_argument("--where", required=True)
    broke.add_argument("--saw", required=True)
    broke.add_argument("--fix-branch", dest="fix_branch", default="")
    move_parser("unbroke", "take a broke back: it was the judge's mistake (judge)").add_argument("--why",
                                                                                                required=True)
    close = move_parser("close", "close your shipped work")
    close.add_argument("--ref", default="")
    close.add_argument("--why", default="")
    adopt = moves.add_parser("adopt", help="give work whose owner is gone to a live session")
    adopt.add_argument("branch", nargs="?", default=None)
    adopt.add_argument("--from", dest="from_", default=None,
                       help="every open row this gone session owns, instead of one branch")
    adopt.add_argument("--to", required=True)
    adopt.add_argument("--root", default=".")
    adopt.add_argument("--as", dest="as_name", default=None, help="act as this session (recorded)")
    adopt.add_argument("--skip-event", dest="skip_event", default=None, help=argparse.SUPPRESS)
    adopt.add_argument("--skip-why", dest="skip_why", default="")
    hold = move_parser("hold", "keep a handed branch out of the reading queue, or an accepted one out of the batch, "
                               "with a condition (`--until \"the person\"` for a release put off)")
    hold.add_argument("--until", required=True)
    hold.add_argument("--why", required=True)
    move_parser("unhold", "lift a hold")
    amend = move_parser("requires", "add or drop what a row builds on, on the record (owner or orchestrator)")
    amend.add_argument("--add", action="extend", nargs="+", default=None, help="rows or branches it builds on")
    amend.add_argument("--drop", action="extend", nargs="+", default=None,
                       help="rows it no longer builds on; refused while its tip carries their commits off trunk")
    amend.add_argument("--why", required=True)
    walkable = move_parser("walkable", "mark a part walkable on its own, or take the mark back (orchestrator)")
    walkable.add_argument("--why", default="")
    walkable.add_argument("--clear", action="store_true")
    urgent = move_parser("urgent", "ask for a row to ship out of turn")
    urgent.add_argument("--why", default="")
    urgent.add_argument("--cancel", action="store_true")
    reconcile = moves.add_parser("reconcile", help="ask the PR or origin about every queued or landed row")
    reconcile.add_argument("--root", default=".")
    reconcile.add_argument("--as", dest="as_name", default=None, help="act as this session (recorded)")
    reconcile.add_argument("--skip-event", dest="skip_event", default=None,
                           help="skip one event script, on a person's decision (recorded); needs --skip-why")
    reconcile.add_argument("--skip-why", dest="skip_why", default="")
    move_parser("show", "print a row and its history")

    tree = sub.add_parser("tree", help="worktrees filed in the ledger")
    tree_actions = tree.add_subparsers(dest="action", required=True)
    cut = tree_actions.add_parser("cut", help="cut a worktree from trunk and claim it")
    cut.add_argument("branch")
    cut.add_argument("--tree", required=True)
    cut.add_argument("--expect", default=None)
    cut.add_argument("--ref", default="")
    cut.add_argument("--requires", action="extend", nargs="+", default=None,
                       help="rows this one builds on (walked with them); repeat or list several, all are kept")
    cut.add_argument("--after", action="extend", nargs="+", default=None,
                       help="rows this one only goes after (never a part of them); repeat or list several")
    cut.add_argument("--also", default="")
    cut.add_argument("--root", default=".")
    cut.add_argument("--as", dest="as_name", default=None)
    switch = tree_actions.add_parser("switch", help="move your home tree to a new branch from trunk and claim it")
    switch.add_argument("branch")
    switch.add_argument("--ref", default="")
    switch.add_argument("--requires", action="extend", nargs="+", default=None,
                       help="rows this one builds on (walked with them); repeat or list several, all are kept")
    switch.add_argument("--after", action="extend", nargs="+", default=None,
                       help="rows this one only goes after (never a part of them); repeat or list several")
    switch.add_argument("--also", default="")
    switch.add_argument("--root", default=".")
    switch.add_argument("--as", dest="as_name", default=None)

    receipt = sub.add_parser("receipt", help="test-tier receipts over one revision")
    receipt_actions = receipt.add_subparsers(dest="action", required=True)
    run = receipt_actions.add_parser("run", help="run the tiers for a purpose over this tree's HEAD")
    run.add_argument("--purpose", choices=["handover", "push"], required=True)
    run.add_argument("--tree", default=".")
    run.add_argument("--setup", action="store_true", help="run the profile's tree setup even if it ran here before")
    run.add_argument("--timeout", type=float, default=0.0,
                     help="seconds per tier (default: the lane's ceiling for this project)")
    run.add_argument("--lane-wait", dest="lane_wait", type=float, default=1800.0,
                     help="seconds to wait for the lane (default 1800)")
    run.add_argument("--no-lane", dest="no_lane", action="store_true", help="run without booking the lane")
    show = receipt_actions.add_parser("show", help="which receipts hold over a revision")
    show.add_argument("--tree", default=".")
    show.add_argument("--rev", default="HEAD")
    show.add_argument("--purpose", choices=["handover", "push"], default=None,
                      help="ask about one purpose; the exit code then answers only for it")

    events_ = sub.add_parser("events", help="the project's event scripts")
    event_actions = events_.add_subparsers(dest="action", required=True)
    check_ = event_actions.add_parser("check", help="check every event script on trunk (or in this tree)")
    check_.add_argument("--root", default=".")
    check_.add_argument("--tree", action="store_true", help="check this working tree's scripts instead of trunk's")
    replay = event_actions.add_parser("run", help="run one event script over a row, as a move would")
    replay.add_argument("name")
    replay.add_argument("--row", required=True)
    replay.add_argument("--root", default=".")
    event_actions.add_parser("schema", help="print the event contract")
    status = sub.add_parser("status", help="who does what, whose move, deviations, findings, stalled work")
    status.add_argument("--root", default=".")
    status.add_argument("--stalled", type=float, default=None, metavar="HOURS",
                        help="also list open rows that have not moved for this many hours")
    sub.add_parser("brief", help="the batch ready to ship, for one yes").add_argument("--root", default=".")
    sub.add_parser("metrics", help="time in state, returns, reader throughput, event failures").add_argument(
        "--root", default=".")
    from flotilla.fleet.compose import FLAGS
    spawn_ = sub.add_parser("spawn", help="raise background sessions, each with a post and a home worktree")
    for post, flag in FLAGS.items():
        spawn_.add_argument(flag, dest=f"count_{post}", type=int, default=0, metavar="N", help=f"{post} sessions")
    spawn_.add_argument("--post", action="append", default=[], metavar="NAME=N", help="sessions of any post")
    spawn_.add_argument("--default", action="store_true", help="the profile's fleet.default composition")
    spawn_.add_argument("--fill", action="store_true",
                        help="the default composition, less the posts this project's live sessions already hold")
    spawn_.add_argument("--recommended", action="store_true",
                        help="the fleet `flotilla fleet size` recommends, less the posts live sessions already hold")
    spawn_.add_argument("--tasks", type=int, default=None, metavar="N",
                        help="with --recommended: the tasks you broke the request into, for the backlog")
    spawn_.add_argument("--tasks-file", default=None, metavar="PATH",
                        help="with --recommended: those tasks, one per line (`[minor]` marks a small one)")
    spawn_.add_argument("--lead", action="store_true",
                        help="reserve the orchestrator's name for your own session (you type /rename); raises nothing")
    spawn_.add_argument("--dry-run", action="store_true", help="show names, trees and commands; change nothing")
    spawn_.add_argument("--anyway", action="store_true", help="raise even under the memory floor")
    spawn_.add_argument("borrow_post", nargs="?", default=None, metavar="POST",
                        help="with --model: raise one seat of this post on another model, for one task")
    spawn_.add_argument("--model", default=None, metavar="NAME",
                        help="the borrowed model of one seat (with POST, --for and --task)")
    spawn_.add_argument("--for", dest="for_task", default=None, metavar="TASK",
                        help="the task a borrowed seat is lent for: a row's branch, or a short text")
    spawn_.add_argument("--task", dest="brief", default=None, metavar="BRIEF",
                        help="a borrowed seat's first prompt: the problem in the person's words, and what to do")
    spawn_.add_argument("--root", default=".")
    retire_ = sub.add_parser("retire", help="stop a session and release its post; its work stays")
    retire_.add_argument("name")
    retire_.add_argument("--root", default=".")
    revive_ = sub.add_parser("revive", help="bring back a seat Claude Code's daemon retired, with its context "
                                            "(`claude respawn`)")
    revive_.add_argument("name")
    revive_.add_argument("--root", default=".")
    restart_ = sub.add_parser("restart", help="move seats left on an older Claude Code to the installed one, each with "
                                              "its context (`claude respawn`); only a seat a restart cuts nothing of")
    restart_.add_argument("name", nargs="?", default=None, help="one seat")
    restart_.add_argument("--fleet", action="store_true",
                          help="every seat on an older Claude Code: lists them as free or busy, and changes nothing")
    restart_.add_argument("--yes", action="store_true",
                          help="with --fleet: the person said yes - restart the free ones, leave the busy ones")
    restart_.add_argument("--no", action="store_true",
                          help="with --fleet: the person said no to the installed version - the watch says nothing of it "
                               "until another is installed")
    restart_.add_argument("--asked", action="store_true",
                          help="with one seat's name: the seat was asked by letter and answered that nothing of its "
                               "runs in the background; lifts only what its hooks did not record")
    restart_.add_argument("--root", default=".")
    fleet_ = sub.add_parser("fleet", help="the fleet's sessions, their trees and their work; `down` retires them")
    fleet_.add_argument("action", nargs="?", choices=["down", "clean", "size", "model"],
                        help="down: retire every seat but your own; clean: remove trees and branches whose work is "
                             "surely on trunk (a plan unless --yes); size: the fleet this machine and this backlog "
                             "call for, and why (raises nothing); model: the model the fleet runs on, and where it "
                             "is read")
    fleet_.add_argument("name", nargs="?", default=None,
                        help="with model: name the fleet's default model - the person's own move")
    fleet_.add_argument("--mute", type=int, default=None, metavar="HOURS",
                        help="with model: mute the note that the fleet's work runs on another model - the person's "
                             "own move; it ends early when that model changes")
    fleet_.add_argument("--running", default=None, metavar="NAME",
                        help="with model: the model the calling session runs on (its next hook records it anyway)")
    fleet_.add_argument("--tasks", type=int, default=None, metavar="N", help="with size: tasks you named")
    fleet_.add_argument("--tasks-file", default=None, metavar="PATH", help="with size: those tasks, one per line")
    fleet_.add_argument("--json", action="store_true", help="with size: the recommendation as JSON")
    fleet_.add_argument("--yes", action="store_true", help="with clean: remove what the plan names")
    fleet_.add_argument("--daily", action="store_true",
                        help="with clean: the orchestrator's daily pass when it is due - dead seats, the sweep, a low "
                             "disk's shrinking, the archive's lifetime (acts; asks the person nothing itself)")
    fleet_.add_argument("--root", default=".")
    helper_ = sub.add_parser("helper", help="raise a helper session for a piece of your work, or finish as one")
    helper_sub = helper_.add_subparsers(dest="helper_action", required=True)
    helper_raise = helper_sub.add_parser("raise", help="raise a helper in its own tree, from your branch's tip")
    helper_raise.add_argument("--for", dest="branch", required=True, help="your open branch it helps")
    helper_raise.add_argument("--task", required=True, help="what the helper is to do")
    helper_raise.add_argument("--anyway", action="store_true", help="raise even under the memory floor")
    helper_raise.add_argument("--as", dest="as_name", default=None, help=argparse.SUPPRESS)
    helper_raise.add_argument("--root", default=".")
    helper_done = helper_sub.add_parser("done", help="record what you did as a helper, or a seat on a borrowed "
                                                      "model, and release your seat")
    helper_done.add_argument("--summary", required=True)
    helper_done.add_argument("--as", dest="as_name", default=None, help=argparse.SUPPRESS)
    helper_done.add_argument("--root", default=".")
    watch = sub.add_parser("watch", help="what the fleet needs attention for (--once: exit 0 none, 1 some; --wait: 0 "
                                         "either way, read the first line; 2: could not ask)")
    watch.add_argument("--once", action="store_true", help="check once and exit (v1 has no schedule of its own)")
    watch.add_argument("--wait", type=float, default=0.0,
                       help="block up to this many seconds until something new needs attention; exits 0 either "
                            "way - its first line says `attention (new):` or `nothing new`")
    watch.add_argument("--interval", type=float, default=20.0, help=argparse.SUPPRESS)
    watch.add_argument("--confirm", type=float, default=5.0, help=argparse.SUPPRESS)
    watch.add_argument("--root", default=".")
    attention = sub.add_parser("attention", help="how the person is asked: all (default) or digest - only the person "
                                                 "sets it; with no mode, print it")
    attention.add_argument("action", nargs="?", choices=("all", "digest"), default=None,
                           help="all: the line shows when the queue changes; digest: once per period, blockers at once")
    attention.add_argument("--every", type=int, default=None, help="digest only: the period in minutes (default 30)")
    inbox_ = sub.add_parser("inbox", help="everything that waits on the person, grouped and numbered (exit 0 none, "
                                          "1 some, 2 could not ask)")
    inbox_.add_argument("--root", default=".")
    from flotilla.guards import CEILING
    guard = sub.add_parser("guard", help="the command guards and their git hooks", epilog=CEILING,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    guard_actions = guard.add_subparsers(dest="action", required=True)
    guard_check = guard_actions.add_parser("check", help="what the guards would say about a command, without it")
    guard_check.add_argument("guarded_command", metavar="COMMAND")
    guard_check.add_argument("--cwd", default=".")
    guard_actions.add_parser("status", help="which guards are on, which git hooks are installed").add_argument(
        "--root", default=".")
    guard_install = guard_actions.add_parser("install", help="install the git hooks named, one flag each")
    guard_install.add_argument("--pre-commit", action="store_true", help="file reservation")
    guard_install.add_argument("--pre-push", action="store_true", help="the second push barrier")
    guard_install.add_argument("--root", default=".")
    guard_hook = guard_actions.add_parser("githook", help="entry point for the git hooks")
    guard_hook.add_argument("name", choices=["pre-commit", "pre-push"])
    guard_hook.add_argument("hook_args", nargs="*")
    permit = sub.add_parser("permit", help="permission questions from background sessions, one at a time")
    permit_actions = permit.add_subparsers(dest="action", required=True)
    permit_actions.add_parser("list", help="every question that still waits").add_argument("--root", default=".")
    permit_next = permit_actions.add_parser("next", help="the oldest question and its three answers")
    permit_next.add_argument("--wait", type=float, default=0.0, help="seconds to wait for one (default 0)")
    permit_next.add_argument("--root", default=".")
    permit_answer = permit_actions.add_parser("answer", help="answer a question: allow, session or deny")
    permit_answer.add_argument("id")
    permit_answer.add_argument("choice", choices=["allow", "session", "deny"])
    permit_answer.add_argument("--why", default="")
    permit_answer.add_argument("--mark", default="", help="the question's mark, as `flotilla permit next` printed it")
    permit_answer.add_argument("--root", default=".")
    import argparse as _argparse
    lane = sub.add_parser("lane", help="book the machine for long runs (not a lock)")
    lane.add_argument("--root", default=".")
    lane_actions = lane.add_subparsers(dest="action")
    lane_take = lane_actions.add_parser("take", help="book the machine by hand; release it when done")
    lane_take.add_argument("--note", default="")
    lane_take.add_argument("--wait", type=float, default=0.0, help="seconds to wait for it (default 0)")
    lane_release = lane_actions.add_parser("release", help="release a booking taken by hand")
    lane_release.add_argument("--booking", default=None)
    lane_run = lane_actions.add_parser("run", help="book, run a command, release; record it on a row with --for")
    lane_run.add_argument("--for", dest="for_", default=None, metavar="BRANCH")
    lane_run.add_argument("--note", default="")
    lane_run.add_argument("--wait", type=float, default=1800.0, help="seconds to wait for the lane (default 1800)")
    lane_run.add_argument("--tree", default=".")
    lane_run.add_argument("--max", type=float, default=0.0, metavar="SECONDS",
                          help="stop the run past this many seconds (default: the profile's [lane] max_run_seconds, "
                               "else ten times the slowest measured tier, at least 600)")
    lane_run.add_argument("run_command", nargs=_argparse.REMAINDER, metavar="COMMAND")
    lane_actions.add_parser("status", help="who holds the lane and who waits - the same as bare `flotilla lane`")
    lane_actions.add_parser("sweep", help="remove bookings whose process is gone")
    lane_stop = lane_actions.add_parser("stop", help="stop your own run in the lane, or withdraw your own booking still waiting, by the pid flotilla recorded")
    lane_stop.add_argument("--booking", default=None)
    lane_daemon = lane_actions.add_parser("daemon", help="the lane's scheduler: one per machine, raised by any client")
    daemon_actions = lane_daemon.add_subparsers(dest="daemon_action")
    daemon_run = daemon_actions.add_parser("run", help="run the daemon here (lane clients start it themselves)")
    daemon_run.add_argument("--handover", action="store_true", help=_argparse.SUPPRESS)
    daemon_run.add_argument("--idle", type=float, default=None, help=_argparse.SUPPRESS)
    daemon_actions.add_parser("ensure", help="start the daemon when it is absent, stuck or older than this copy")
    lane_actions.choices["status"].add_argument("--root", default=_argparse.SUPPRESS)
    for item in (lane_take, lane_release, lane_run, lane_actions.choices["sweep"], lane_stop):
        item.add_argument("--root", default=_argparse.SUPPRESS)
        item.add_argument("--as", dest="as_name", default=None)
    rig = sub.add_parser("rig", help="rented machines for heavy runs (off unless the person turned it on)")
    rig_actions = rig.add_subparsers(dest="action")
    rig_actions.add_parser("status", help="sessions, machines, money, the reaper - the same as bare `flotilla rig`")
    rig_actions.add_parser("reap", help="drain what should not run, verify it is gone, destroy orphans (cron runs it)")
    rig_enable = rig_actions.add_parser("enable", help="the person turns rented machines on")
    rig_enable.add_argument("--provider", required=True, help="the rental service's adapter, e.g. vast")
    rig_actions.add_parser("disable", help="the person turns rented machines off")
    rig_open = rig_actions.add_parser("open", help="the person opens a rig session: hours, budget, and why or --for")
    rig_open.add_argument("--hours", required=True)
    rig_open.add_argument("--budget", required=True, help="dollars the session may spend")
    rig_open.add_argument("--why", default="")
    rig_open.add_argument("--for", dest="for_", default="", help="the request id the orchestrator relayed (rN)")
    rig_actions.add_parser("close", help="the person closes the open session; the reaper drains its machines")
    rig_allow = rig_actions.add_parser("allow-image", help="the person allows one more image for rented machines")
    rig_allow.add_argument("image", nargs="?", default="", help="the image, named in full")
    rig_allow.add_argument("--for", dest="for_", default="", help="the request it answers (checked, never trusted)")
    rig_share = rig_actions.add_parser("share", help="the person lets another project use the open session")
    rig_share.add_argument("project", help="its key (`flotilla rig` lists them) or a path into its repository")
    rig_unshare = rig_actions.add_parser("unshare", help="the person takes a project off the open session")
    rig_unshare.add_argument("project", help="its key, or a path into its repository")
    rig_up = rig_actions.add_parser("up", help="raise one machine inside the person's open session (call again to "
                                               "resume one still coming up)")
    rig_up.add_argument("--why", default="a heavy run")
    rig_up.add_argument("--wait", type=float, default=90.0, help="seconds to wait this call (default 90)")
    rig_up.add_argument("--watchdog-minutes", dest="watchdog", type=int, default=45,
                        help="lower the in-instance watchdog's limit (5-45; for the live check)")
    rig_up.add_argument("--root", default=".")
    rig_up.add_argument("--as", dest="as_name", default=None)
    rig_run = rig_actions.add_parser("run", help="run a command on a rented machine and bring back what it made "
                                                 "(takes minutes: call it in the background)")
    rig_run.add_argument("--put", action="append", default=[], metavar="PATH", help="a file git does not track")
    rig_run.add_argument("--get", action="append", default=[], metavar="PATH", help="a path to bring back")
    rig_run.add_argument("--env", action="append", default=[], metavar="NAME=VALUE", help="a variable to set")
    rig_run.add_argument("--wait", type=float, default=None,
                         help="seconds to wait for room (default: until the session ends)")
    alone = rig_run.add_mutually_exclusive_group()
    alone.add_argument("--exclusive", action="store_true",
                       help="run alone on the machine: for runs whose result is a measurement in real time "
                            "(fps, frame timing, audio capture, a benchmark)")
    alone.add_argument("--shared", action="store_true", help="may share the machine, whatever the profile says")
    rig_run.add_argument("--max", type=int, default=None, metavar="S",
                         help="this run's ceiling in seconds, at most the profile's [rig] max_run_seconds")
    rig_run.add_argument("--why", default="a heavy run")
    rig_run.add_argument("--root", default=".")
    rig_run.add_argument("--as", dest="as_name", default=None)
    rig_run.add_argument("run_command", nargs=argparse.REMAINDER, metavar="COMMAND")
    rig_down = rig_actions.add_parser("down", help="give the session's idle machine back now, not after 15 idle "
                                                   "minutes (refused while a run is on it or waits)")
    rig_down.add_argument("--as", dest="as_name", default=None)
    rig_stop = rig_actions.add_parser("stop", help="stop your own run (jN): it ends on the machine and is recorded")
    rig_stop.add_argument("run_id", metavar="RUN")
    rig_stop.add_argument("--as", dest="as_name", default=None)
    update_ = sub.add_parser("update", help="every flotilla install on this machine, the channel it follows, and "
                                            "one plan to bring them up (applied only with --confirm, by the person)")
    channel = update_.add_mutually_exclusive_group()
    channel.add_argument("--pin", default=None, metavar="vX.Y.Z", help="move the user entry to this release, not to "
                                                                       "the stable channel")
    channel.add_argument("--keep-channel", action="store_true", help="leave the user entry as it is")
    update_.add_argument("--stop", action="append", default=[], metavar="DIR",
                         help="stand the fleet working in DIR down, then update it")
    update_.add_argument("--defer", action="append", default=[], metavar="DIR",
                         help="leave the install in DIR as it is while its fleet works")
    update_.add_argument("--skip", action="append", default=[], metavar="DIR",
                         help="leave the install in DIR out of this update")
    update_.add_argument("--confirm", default=None, metavar="MARK", help="carry out the plan this mark was printed for")
    return parser


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "version":
        print(__version__)
        return 0
    from flotilla.core import paths
    paths.ensure_private(paths.state_dir())
    if args.command == "hook":
        from flotilla.hooks import run_hook
        return run_hook(args.event, sys.stdin)
    from flotilla.core import repo
    with repo.port_warnings(sys.stderr):
        return _dispatch(args)


def _dispatch(args) -> int:
    if args.command == "doctor":
        from flotilla.doctor import run_doctor
        return run_doctor(quiet=args.quiet)
    if args.command == "onboard":
        from flotilla.onboard.commands import run_onboard
        return run_onboard(args)
    if args.command == "organize":
        from flotilla.organize.commands import run_organize
        return run_organize(args)
    if args.command == "gc":
        from flotilla.gc.commands import run_gc
        return run_gc(args)
    if args.command in ("work", "tree", "receipt", "events", "status", "brief", "metrics"):
        from flotilla.ledger.commands import run_ledger_command
        return run_ledger_command(args)
    if args.command in ("spawn", "retire", "revive", "restart", "fleet", "helper"):
        from flotilla.fleet.commands import run_fleet_command
        return run_fleet_command(args)
    if args.command == "lane":
        from flotilla.lane.commands import run_lane_command
        return run_lane_command(args)
    if args.command == "watch":
        from flotilla.watch.commands import run_watch_command
        return run_watch_command(args)
    if args.command == "guard":
        from flotilla.guards.commands import run_guard_command
        return run_guard_command(args)
    if args.command == "permit":
        from flotilla.broker.commands import run_permit_command
        return run_permit_command(args)
    if args.command == "rig":
        from flotilla.rig.commands import run_rig_command
        return run_rig_command(args)
    if args.command == "attention":
        from flotilla.watch.attention import run_attention_command
        return run_attention_command(args)
    if args.command == "update":
        from flotilla.update import run_update
        return run_update(args)
    if args.command == "inbox":
        from flotilla.watch.inbox_command import run_inbox_command
        return run_inbox_command(args)
    return 2
