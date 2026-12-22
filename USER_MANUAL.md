# flotilla - user manual

The short reference. What flotilla is and why it works the way it does: [README.md](README.md).

## Skills (slash commands)

You run these in an interactive Claude Code session in the project's main checkout.

| command | what it does |
|---|---|
| `/flotilla:doctor` | checks Python, git, Claude Code, the session census, the state directory and the project profile |
| `/flotilla:organize` | asks about the work made before flotilla - open pull requests, chains and stacks, branches, local trunk commits, uncommitted edits - and takes in, ignores or does what you answer; others' work is shown, never touched |
| `/flotilla:onboard` | sets the project up: reads what it declares, takes the recommended answers (quick) or asks you each one (custom), shows the profile, writes `.flotilla/`, pushes it to trunk, and offers to raise the fleet with your session as orchestrator |
| `/flotilla:check` | reports drift between the profile and the repository as it is now (CI, trunk, test tiers) |
| `/flotilla:spawn` | raises background sessions, each with a post and its own worktree |
| `/flotilla:status` | who is idle, working, waiting, blocked; whose move each open row is; what deviates |
| `/flotilla:watch` | what needs attention now: dropped balls, deviations, a move nobody alive can make |
| `/flotilla:brief` | the batch ready to ship, in one block, for one yes |
| `/flotilla:permit` | background sessions' permission questions, one at a time |
| `/flotilla:lane` | who holds the machine for long runs and why a run waits |
| `/flotilla:guard` | which command guards are on; installs the git hooks, one yes each |
| `/flotilla:retire` | stops one session and releases its post; its worktree and work stay |
| `/flotilla:down` | retires the whole fleet but your own session |
| `/flotilla:update` | shows every flotilla install on the machine and the channel it follows; on your yes moves the machine to the `stable` channel with automatic updates (or pins a release) and brings every install up, a working fleet stood down first or its update deferred |

`flotilla:flotilla` is not for you: it is the arrangement every fleet session follows.

## Command line

The CLI is `${CLAUDE_PLUGIN_ROOT}/bin/flotilla`. Every command takes `--help`.

**Fleet**

    flotilla spawn [-o N] [-s N] [-r N] [-j N] [-M N] [-m N] [--post NAME=N] [--dry-run] [--anyway]
    flotilla spawn --default | --fill    the profile's composition; --fill raises only the seats nobody here holds
    flotilla spawn --lead                your own session leads the fleet; its name comes with your next message
    flotilla fleet                 the seats, their trees and their work
    flotilla fleet down            retire every seat but your own
    flotilla fleet clean [--yes]   remove trees holding nothing of their own, branches that landed (plan without --yes)
    flotilla retire "<name>"       stop one session, release its post
    flotilla revive "<name>"       bring back a seat Claude Code's daemon retired, with its context
    flotilla restart --fleet [--yes]   the seats on an older Claude Code, free or busy; --yes restarts the free ones
    flotilla restart --fleet --no      you do not want this version now: nobody asks until another is installed
    flotilla restart "<name>"      restart one of them onto the installed Claude Code, with its context
    flotilla restart "<name>" --asked  the same, for a seat that answered by letter that nothing of its runs

**Updates**

    flotilla update                       every install, the channel, the newest release, working fleets; a plan and its mark
    flotilla update --stop DIR | --defer DIR | --skip DIR    what to do with a project whose fleet works, or leave one out
    flotilla update --pin vX.Y.Z | --keep-channel             pin a release instead of the stable channel, or leave the channel
    flotilla update ... --confirm MARK    carry out the plan printed with that mark (the person only)
    flotilla helper raise --for <branch> --task "<what>"     a helper in its own tree (from a working session)
    flotilla helper done --summary "<what was done>"         finish as a helper

**Looking**

    flotilla status [--stalled HOURS]
    flotilla watch [--once]        exit 0: nothing needs attention, 1: something does, 2: could not ask
    flotilla inbox                 everything that waits on you, grouped and numbered (exit 0 none, 1 some)
    flotilla attention [all|digest [--every MIN]]   how you are asked; only you set it (`!` or a terminal)
    flotilla brief
    flotilla work show <branch>
    flotilla metrics

**The work ledger** (`flotilla work <move> <branch>`; each post may make only its own moves)

| who | moves |
|---|---|
| main, minor | `claim`, `hand`, `moved --tip <sha>`, `close`, `release`, `wait --on "<whom>" --why "<what>"` |
| reviewer | `take`, `accept --reviewed <sha>`, `fix --why "<what must change>"`, `recuse`, `vouch --commit <sha>` |
| sender | `queue`, `land`, `ship`, `inbatch`, `return --why`, `offledger`, `release` |
| judge | `walked --build <b> --steps "<what>" --saw "<what>"`, `broke --where "<where>" --saw "<what>"`, `unbroke --why "<why>"` |
| orchestrator | `assign --reader "<session>"`, `hold --until <branch or session or "the person"> --why "<why>"`, `unhold`, `adopt --to "<session>"` (or `adopt --from "<gone session>" --to "<session>"` for all the work it owned), `urgent`, `walkable`, `release` |
| the person | `approve` |
| every session | `note <branch> --text '<note>'` on a row it owns or reads, `note --post --text '<note>'` for its seat or leading session |

**Working notes**

A note moves no row. `flotilla work show <branch>` quotes the latest note from each writer. Use single quotes
around the text. Keep it to 1,500 characters and 8 lines. Replacing a note leaves the earlier text in the
[working notes log](PRIVACY.md#what-it-stores-where-and-for-how-long).

You can add `--memo '<note>'` to `hand`, `wait` or `fix` on a row you own or read. A `fix` on a row nobody reads
yet makes you its reader, so you can include a note then. If you are only the mover, record the `wait` without
`--memo`. This applies to a sender waiting for your approval on a row it neither owns nor reads. An empty or
disallowed note causes the whole move to fail.

If the census lists two live sessions with the same name, flotilla refuses notes under that name and withholds
them after compaction. Give the sessions distinct names. When you set a note for a seat with `--as "<session>"`
from a terminal outside a listed session, flotilla labels it "set by the person". An identified session using
`--as` with its own name gets no such label.

Worktrees and receipts:

    flotilla tree cut <branch> --tree <path>     a new tree for a new claim
    flotilla tree switch <branch>                switch your home tree to another of your branches
    flotilla receipt run --purpose handover|push  run the test tiers over the current revision

**Onboarding** (the person only; `/flotilla:onboard` runs these for you)

    flotilla onboard detect | next | check          read-only
    flotilla onboard quick                          the recommended answer to every open question
    flotilla onboard answer <id> <value>            one answer
    flotilla onboard write [--confirm <mark>]       show the profile, then write it after your yes
    flotilla onboard publish                        commit .flotilla/, run the tiers over it, push it to trunk

**Organize** (the person only; `/flotilla:organize` runs these for you)

    flotilla organize next [--only <branch|#n> ...]  the next round of questions, as JSON
    flotilla organize show <key>                     one item as data: titles, commits, files
    flotilla organize answer <id> <value...>         one answer; typed words are your own words
    flotilla organize propose <key> --shape|--plan|--steps   the session's proposal, for your yes
    flotilla organize apply [<key> ...]              carry out what you answered
    flotilla gc next                                 the collector's questions, as JSON
    flotilla gc show <key>                           one piece of work's trees and files, as data
    flotilla gc answer <id> <value...>               one answer; typed words are your own words
    flotilla gc apply [<key> ...]                    carry out what you answered
    flotilla gc restore <entry|tree>                 put archived files back
    flotilla gc archive                              the archive's entries
    flotilla gc forget <key>                         drop a recorded answer that is not yours; asked again

Once the profile is on origin's trunk, its guards judge **every** Claude Code session that has flotilla on and works
in the repository - your own interactive session too, even one that holds no post. With `push_receipt` on, a push to
trunk or a tag, `gh pr create` and `gh pr merge` from a session's tools need a green push receipt; where you authorize
merges, a push to trunk and `gh pr merge` also need your approval of the work's ledger row. Of the fleet's seats only
the sender's post may land, and the orchestrator never merges; a session that holds no post is judged by the receipt
and the approval alone. A project with its own merge routine ("the agent runs `gh pr merge` after my word") keeps it
where the sender authorizes merges; where you do, work no ledger row carries is merged by you after `!`. What you type
after `!` is not asked by the command guards; the `pre-push` hook (`/flotilla:guard`), where installed, asks your own
git pushes too, never a `gh pr merge`, which merges on GitHub. Before the profile reaches trunk the guards already
judge by the tree's own profile, so the onboarding branch is guarded too - and where you authorize merges, no session
can merge the onboarding's own pull request (your approval cannot be asked until the rules are on trunk): merge it
yourself. Work made before flotilla - open pull requests among it - is asked about by `/flotilla:organize`, which
onboarding runs before and after publishing: a pull request taken in becomes a ledger row the fleet reviews and
delivers, with the retarget and the closes your answer authorized recorded on it; one you ignore is left alone and
not asked about again.

**Machine and guards**

    flotilla lane                         who holds the machine
    flotilla lane run --for <branch> [--max SECONDS] -- <command>
    flotilla lane stop                    stop your own run in the lane, or withdraw your waiting booking
    flotilla lane daemon ensure           start the lane's scheduler when it is absent (any lane client does)
    flotilla guard status                 guards on, hooks installed
    flotilla permit next | list | answer <id> allow|session --mark <mark> | answer <id> deny --why "<why>"

**Rented machines** (off until the person runs `rig enable`; the README's "Rented machines (rig)" says what it guards)

    flotilla rig                          sessions, machines, what they cost at least, the account's credit at
                                          the session's open and now, when the reaper last ran; each waiting run
                                          with why it waits and what it is estimated to take
    flotilla rig reap                     drain what should not run, verify it is gone (cron runs it every 5 min)
    flotilla rig enable --provider vast   the person only: turn rented machines on (a Claude tool call is refused)
    flotilla rig disable                  the person only: turn them off; the reaper drains what is still live
    flotilla rig open --hours H --budget USD (--why TEXT | --for rN)
                                          the person only: open a session that may spend; --for answers a request
    flotilla rig close                    the person only: close the open session; the reaper drains its machines
    flotilla rig allow-image IMAGE [--for rN]
                                          the person only: allow one more image for rented machines
    flotilla rig up [--wait S] [--watchdog-minutes M]
                                          a seat raises one machine in the open session; call again to resume
    flotilla rig stop jN                  a seat stops its own run (the person: any); it ends on the machine
    flotilla rig down                     give the session's idle machine back now (refused while a run is on it
                                          or waits); the session stays open
    flotilla rig run [--put P]... [--get P]... [--env N=V]... [--wait S] [--max S] -- COMMAND
                                          a seat runs COMMAND on a rented machine and gets its artifacts back
                                          (minutes: call it in the background; the last line names the verdict)

## Daily operation

1. **Start:** if your own session leads the fleet (onboarding offers it), `flotilla spawn --lead` gives it the
   orchestrator's name - shown with your next message - and after that message you raise the rest with
   `flotilla spawn --fill`, so the seats learn the new name.
   Otherwise `/flotilla:spawn`, then `claude attach <orchestrator id>` (`flotilla fleet` lists the ids). Tell the
   orchestrator what to build. The project's `.flotilla/` must be on origin's trunk first.
2. **While it runs:** `/flotilla:status` for the picture, `/flotilla:watch` for what needs you. Answer permission
   questions with `/flotilla:permit` in the orchestrator's session.
3. **Merges you authorize:** the orchestrator shows the batch and the command; for each branch you agree to, you type
   `! <command>` in your own Claude Code session (the orchestrator's, when your session leads the fleet) or run it in a
   terminal. Claude's own Bash call of it is refused, and so is `!` in a background orchestrator's prompt. Where you
   authorize code only - `approve_paths` under `[flow]`, offered by onboarding as everything less what is plainly not
   code - only work touching those paths waits for you, and the brief says which rows ship without your yes. The
   paths are gitignore-like, `!` excludes; `.flotilla/`, CI, hooks, manifests and build files always wait for you.
4. **A session done or stuck:** `/flotilla:retire "<name>"`. Its open rows are named; the orchestrator adopts them, all
   at once with `flotilla work adopt --from "<name>" --to "<session>"`.
5. **End of day:** ask the orchestrator to stand the fleet down, or run `/flotilla:down`. `fleet down` ends by
   cleaning up: a tree goes when every commit in it is on a ref that stays and every file is committed or made
   again by an install, a branch when its work has landed, and commits only a reflog reaches are parked under
   `refs/flotilla/parked/` - never delete those by hand. What stays is listed once per reason. The orchestrator
   also cleans as its own last step before it closes. Declare long-lived lines branches land on with
   `[gc] trunks = ["<branch>"]`, and the project's own rebuildable outputs with `[gc] regenerable = ["<name>"]`.
   `flotilla fleet clean` is the same pass by hand, a plan until `--yes`. Files a copy of which stays elsewhere
   (the main checkout, a store you declare under `[gc] stores`, a commit) let a tree go; small unique outputs go to
   `<project>-gc-archive/` and you are told (`[gc] archive_tree_mb`, 100, and `[gc] archive_pass_mb`, 500); anything
   larger, uncommitted or yours waits for `/flotilla:gc`, one question per piece of work: archive and remove, junk,
   keep, or your own words. `flotilla gc restore <entry or tree>` brings archived files back.
6. **After a plugin update:** stand the fleet down, update, bring `.flotilla/posts/` up to the new templates, raise
   the fleet again.
7. **Long-lived seats and their context.** Every request re-reads the seat's context. By default a seat compacts
   near 200k tokens and the orchestrator near 400k. Set `compact_window: 300000` in a post's frontmatter to
   change it. The minimum is 150000 to avoid repeated compactions that can stop the seat. Use
   `compact_window: off` for Claude Code's default. Changes apply the next time you raise the seat.
   `flotilla spawn` shows the window in both the dry run and the launch table. `flotilla fleet` shows the
   recorded window or "window not recorded" if the post row has none. When your own session leads the fleet,
   type `/autocompact 400k` in it. Only you can set its window.

   **After compaction**, the seat gets about 4,000 characters of working notes. The lead note always comes
   first when present. Notes on post rows come next. One always fits alongside the lead note. Adoption can
   give a seat more than one post row. The seat then sees its own notes on other open rows it owns or reads,
   followed by inherited notes. Each group starts with the newest note.

   Only the current owner sees a note labelled "left by" a former owner. It is the last note that owner wrote
   by the time of adoption. If they left none, flotilla checks earlier owners.

   Notes are quoted whole. The hook names each omitted branch once and counts any names that do not fit.
   Run `flotilla work show <branch>` to see the row's latest notes. If the census or ledger could not be read,
   the hook still tells you the session was compacted. If you hold a post, run `flotilla status` to find your
   branches, then `flotilla work show <branch>` for each one.

8. **Seats that wait are kept alive.** Claude Code's daemon retires a background session that stood idle for
   hours, and its context goes with it. A seat with open work holds one scheduled task that keeps the daemon away
   (`CronCreate`, prompt starting `flotilla keep-alive:`): the Stop hook names the call, and asks for `CronDelete`
   once the work is done. Set it in the profile under `[watch]`: `keep_alive = "work"` (the default, or `true`)
   or `"off"` (or `false`), and `keep_alive_hours = N` to have a seat retired about N hours after its last real
   turn (0, the default, sets no limit): its last task fires 8 hours before that, and the daemon's own idle clock
   retires it. A limit of 8 hours or less has no effect beyond the daemon's own. A value that cannot be read falls
   back to the default, and `flotilla fleet` says so.

## Troubleshooting

| what you see | why | what to do |
|---|---|---|
| a move is refused with a reason | the ledger checks evidence; the reason names what is missing | do what it names: run the receipt, record the moved tip, ask the reader |
| `post X may not <move>` for a move the docs list | the project's posts are older than the plugin | bring `.flotilla/posts/` up to the templates of the installed version, commit to trunk |
| a seat waits on `tree switch` | another worktree still has that branch checked out | `git -C <old tree> switch --detach` in the old tree (if it is clean), or retire its session |
| `spawn` refuses: memory | free memory would fall below `fleet.memory_floor_mb` | retire idle seats, or `--anyway` if you know better |
| a test run waits a long time | the lane is held, or memory is low | `/flotilla:lane` names the holder and what it waits for |
| `lane daemon: not running` | the lane's scheduler could not be started, or `FLOTILLA_LANE_DAEMON=off` | a new run starts only into an empty lane until it runs; `flotilla lane daemon ensure` says why it does not start, and its log is `daemon.log` in the lane's state directory |
| a run's line says `squeezed` or it stands frozen | the machine was below its memory floor, or the run stalled at its memory ceiling with no room to give it | it goes on when there is room; nothing is killed. `/flotilla:lane` shows its ceiling and pressure |
| a run in the lane says "stopped at the ceiling" | it ran past ten times the slowest measured tier (at least 10 min), or past `--max` | a hang: find it; a long run: `--max <seconds>` or `[lane] max_run_seconds` in the profile |
| a receipt refuses: "the tree setup ... failed" | the profile's `tests.setup_command` (e.g. `npm ci`) failed in that tree | read the lines it prints; fix the dependency or the network, then run the receipt again |
| a run looks green but did not finish | it was killed (often out of memory) and the wrapper returned 0 | read the tail of its output for the passed count; use `flotilla lane run` |
| a permission question is refused after nine minutes | nobody answered within `[broker] wait_seconds` | answer sooner with `/flotilla:permit`, or add an allow rule for that command |
| `permit answer` refused: mark | the answer did not carry the mark of the question shown | run `flotilla permit next` and use the command it prints |
| `onboard`, `approve` or `--as` refused: not a person | it was run from a background session (the orchestrator included) or a process with no terminal | run it in your own Claude Code session or in a terminal |
| every move refused: no profile on trunk | `.flotilla/` is committed locally but not on origin's trunk | `flotilla onboard publish`, or push it to origin's trunk yourself |
| `work approve` refused as a tool call | approving is the person's own move; Claude's Bash call never is | type `! <command>` in your own session, or run it in a terminal |
| `onboard publish` refuses: trunk is ahead or behind origin | publish pushes only the profile | push or move your own trunk commits, or `git pull`, then publish again |
| a taken-in pull request will not queue: it needs a restack | the branch under it was rewritten after it was taken in, so its base is not on origin's trunk | the sender returns it with the `--why` the refusal prints; its builder rebases it onto origin's trunk and hands it over again |
| `apply` says a stack stayed stacked | GitHub leaves a member that is queued or set to auto-merge in its stack | turn off auto-merge or take it out of the queue on GitHub, then `/flotilla:organize` again |
| `git worktree remove --force`, `git worktree prune`, `git branch -D fleet/...` or `rm -r` of a seat tree is refused | only the collector removes fleet trees, branches, parked commits and the archive | answer the tree in `/flotilla:gc`, or type the command yourself after `!` |
| `gh pr close` (or `gh pr edit --base`) is refused | the pull request is one the ledger or organize tracks; only `flotilla organize apply` and the sender's moves change it | answer it in `/flotilla:organize` (own words: "close #43"), or type the command yourself after `!` |
| `apply` says an item changed since you were asked | a head, a base or the tree moved between the question and `apply` | it is asked again: run `/flotilla:organize` |
| `onboard publish` refuses: your own changes | the tree has uncommitted work besides `.flotilla/` | commit or stash it, then publish again |
| `onboard publish` could not push | origin moved meanwhile, or trunk takes pull requests only | pull and publish again, or open a pull request with `.flotilla/` and merge it |
| the orchestrator's own permission request is refused | it cannot put a question to itself | attach to the orchestrator and answer there |
| `onboard write` stops and prints a mark | it shows the whole profile first | read it; if it is right, run `write --confirm <mark>` |
| auto mode refuses the sender's push ("Merge Without Review") or a ledger move | Claude Code's classifier judges it; flotilla lets its own checked commands past only where you opted in | answer the refusal yourself, or - knowing what it means - set `skip_classifier_for_checked = true` under `[permissions]` in the profile and bring it to trunk (README, "Letting checked commands past auto mode's classifier") |
| a push is refused: receipt | no green push receipt over exactly what is pushed | `flotilla receipt run --purpose push` in that tree, then push |
| a push is refused: `holds the post ... which may not land` | only a post with the `land` move (the sender) pushes to trunk or a tag, or merges a pull request; there is no override | hand the branch over (`flotilla work hand`); with no live sender, `flotilla spawn -s 1` - or push it yourself with `!` or from a terminal |
| a push is refused: not approved | a person authorizes merges and has not approved that work | `flotilla work approve <branch>` by the person |
| `gh pr merge` is refused | it does not pin the checked head | add `--match-head-commit <sha>` as the refusal names it |
| your own session's push or `gh pr merge` is refused | the guards judge every session with flotilla on, one that holds no post included | run the receipt (`flotilla receipt run --purpose push`); where you authorize merges, the work needs an approved ledger row (`flotilla work approve`) - work with none you merge yourself after `!` |
| the onboarding branch's push or `gh pr create` is refused before publishing | until origin's trunk carries a profile, the guards judge by the tree's own profile | `flotilla onboard publish` runs the receipt; for a pull request, `flotilla receipt run --purpose push` in that tree first. Where you authorize merges, merge the onboarding's pull request yourself: no session can, since your approval cannot be asked until the profile is on trunk |
| a pull request opened before onboarding cannot be merged: not approved | it has no ledger row, and you authorize merges; `offledger` covers landed work only | merge it yourself with `!`, or a builder claims the branch (`flotilla work claim <branch>`) and it goes through the ledger |
| a retired session is alive again | a message to a stopped background session resumes it | `claude stop <id>`; address letters to the live holder of a post |
| `flotilla fleet` says a seat is `not running: retired by the Claude Code daemon ...` | the daemon retired it after it stood idle with nothing scheduled, or for low memory | `flotilla revive "<name>"` brings it back with its context; it runs no turn until you (or the orchestrator) send it a letter saying what to resume |
| the hooks say nothing | `python3` on PATH is older than 3.11, or the project is not onboarded | `/flotilla:doctor` |
| `could not tell who calls` / census errors | `claude agents --json` did not answer | wait and retry; `/flotilla:doctor` checks the census |

Where to look when something is unclear: `flotilla work show <branch>` (a row's full history), `flotilla status`
(the whole fleet), `/flotilla:doctor` (the machine), and the state directory `flotilla doctor` prints.

### Remotes with a non-default port

Since 0.34.1, the repository key includes a non-default port in the origin URL. For example,
`ssh://git@host:2222/team/app.git` and `ssh://git@host:3333/team/app.git` now have separate ledgers.
An omitted port, a default port and an address like `git@host:team/app.git` keep their old keys.
The defaults are 22 for `ssh`, `git+ssh` and `ssh+git`, 443 for HTTPS, 80 for HTTP, 9418 for Git,
21 for FTP and 990 for FTPS. For any other scheme, an explicit port is part of the key.

If only the old ledger exists, commands that open the ledger and sessions that start or resume show both keys and
the state directory. The old state may belong to another repository on the same host. flotilla copies and
moves nothing. The warning stops once the new ledger exists.

**Only the person decides whether to move state.** The person must do it by hand. A session must not rename or move
these files. It should only tell the person about the warning.

**Stand the fleet down first.** Let runs finish. Check that the old state belongs entirely to this repository.
If it mixes projects or you are unsure, leave it alone. Otherwise back it up. Under the state directory in
the warning, rename the following files and directories where present, replacing only the old key with the
new one. Do not overwrite existing state.

| What | Paths |
|---|---|
| Work and approvals, notes, event failures | `ledger/<key>.jsonl`, `memos/<key>.jsonl`, `events/<key>.jsonl` |
| Reservation grants, guard overrides, watch breaks | `reservations/<key>.jsonl`, `guards/<key>.jsonl`, `watch/breaks/<key>.jsonl` |
| Receipts and permission questions | `receipts/<key>/`, `broker/<key>/` |
| Test measurements and answers | `measurements/<key>.toml`, `onboarding/<key>.json`, `organize/<key>.json` |
| Collector decisions, schedule and cache | `gc/<key>.json`, `gc/<key>-due.json`, `gc/hashes-<key>.json` |

Leave shared files in place. `lane/lane.jsonl`, `rig/rig.jsonl`, `fleet/projects.jsonl` and `override.json`
hold records for multiple projects. Old runs stay under the old key and the fleet may get a new name.
Leave the hashed notification records in `watch/shown/` and any Git worktrees in `organize/trees/<key>/`
in place too. Check `flotilla status` before raising the fleet again.
