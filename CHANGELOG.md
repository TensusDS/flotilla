# Changelog

Every release is a tagged commit on GitHub. flotilla is pre-1.0: a minor version may change an interface. Why
each change was made is in [docs/specs/2026-09-22-decisions-log.md](docs/specs/2026-09-22-decisions-log.md).

## 0.36.1 - 2026-12-25

A security fix to the check that tells a release from any other commit (see 0.35.1).

- **A dependency with a name like the project's is not the project.** In `Cargo.lock` and `uv.lock` the check took every
  package under the project's name for the project itself. So a commit that moved such a dependency from the same old
  version to the same new one together with the project passed for a release, and a direct-push project landed it
  without a reader. That held for `my_app` beside the project `my-app` in `Cargo.lock`, and in both locks for a package
  from elsewhere under the very name of the project.
- **Now one entry at most is the project**: in `Cargo.lock` the one with the name as `Cargo.toml` writes it and no
  `source`, in `uv.lock` the `editable` or `virtual` one with the name from `pyproject.toml`. The commit must move the
  version in that file too. When no entry fits, or more than one, the commit needs a reader.
- **An honest release may need a reader where it did not before**:
  - the version of a Cargo workspace stands in `[workspace.package]` of a `Cargo.toml` that names no package, beside a
    `pyproject.toml` (without one it needed a reader already);
  - `pyproject.toml` takes its version from `Cargo.toml` (`dynamic = ["version"]`), and an older uv wrote that version
    into `uv.lock`;
  - `uv.lock` records the project in another way, such as `directory` for a workspace package with `editable = false`.

## 0.36.0 - 2026-12-22

Seats are launched on a model's family name (`opus`), and Claude Code decides which version that is. An update of it
can bring a new model, but a seat learns of it only when its process starts again: a fleet ran on two versions for
days, and `flotilla fleet` said `model opus` for every seat (issue #17).

- **`flotilla fleet` shows the model each seat really runs on**, and marks a seat an update left behind:
  `behind: a restart gives claude-opus-5-6`. While no session has shown what the new version gives, the line says
  `started on Claude Code 2.1.353 (2.1.354 is installed)` instead.
- **The orchestrator tells you, once per update, and asks you once.** It is told as soon as some session on this
  machine has answered on the new version with a higher model; before that, tell it yourself. It restarts nothing
  without your yes. A yes to one version is not used for another. On a no it runs `flotilla restart --fleet --no`, and
  the watch says nothing more of that version.
- **`flotilla restart --fleet`** lists the seats on an older Claude Code as free or busy, and with what, and changes
  nothing. With `--yes` it restarts the free ones one after another; each keeps its context, name, tree and rows. A
  seat in a turn, with a background task, a place in the lane or a permission question waiting is left alone: your
  yes covers it too, the watch names it once it is free, and the orchestrator restarts it then. A seat that does not
  come back ends the pass. `flotilla restart "<seat>"` takes one seat under the same check.
- **What to do now: move the orchestrator over.** A running session keeps the flotilla it started with, so an
  orchestrator started before this release has neither these commands nor the instructions for them. Once the
  project's install is on 0.36.0, start with a new session in the project's main checkout; if your own session leads
  the fleet, leave it and open it again (`claude --resume`). A session from before the update still compares the posts
  with the old templates and finds nothing to do. In the new one, `/flotilla:doctor` names the posts that are older:
  bring `.flotilla/posts/orchestrator.md` up to template 36 and land it with `flotilla onboard publish`, for the fleet
  reads its posts from trunk. Then tell your own leading session to read that post on trunk again. An orchestrator
  that runs in the background was given its post when it was raised: retire it and start a new one from the new
  session; the ledger keeps the work. If you let `/flotilla:update` stand the fleet down, do all this before you raise
  it again.
- **At your first update after this release**, seats raised earlier still run the hooks they started with, which
  recorded none of this. The orchestrator may not be told of the update by itself: tell it that a new model is out.
  What such a seat runs in the background only the seat can tell, so with your yes the orchestrator asks it by
  letter, once, and restarts it with `flotilla restart "<seat>" --asked`. Where Claude Code is not its native install
  on Linux, the version of such a seat is not known either, and the list says so.
- An orchestrator that runs in the background cannot restart itself: it gives you the line to run from a terminal or,
  with `!` in front, in a Claude Code session of your own.
- A new hook, `PostModelSwitch`. The hooks now record each session's model, its Claude Code version and whether
  background tasks ran when its last turn ended; [PRIVACY.md](PRIVACY.md) says where that is kept.
- `flotilla revive` records the Claude Code version a seat came back on.
- `flotilla fleet model` says which model the orchestrator runs on, or that it is not known and how the orchestrator
  says it.
- **Fixed:** the note that the fleet's work runs on another model stayed after you switched back; it now ends at the
  next prompt (issue #7).
- The orchestrator template moves to version 36: when to ask about an update, what to do on a yes and on a no, and
  which seats to ask by letter.

## 0.35.1 - 2026-12-18

A security fix. A commit on the trunk that changes only the version is a release: a direct-push project lands it
without a reader, and in any flow it is not reported as a direct commit. That check could be fooled into passing a
commit that carried other content.

- **A release is the project's own version moving, and nothing else.** The check let through, among others:
  - a changed line that looked like a diff header;
  - colour or a submodule summary forced by your git config;
  - a lock file marked binary in `.gitattributes`;
  - a carriage return inside a line;
  - a file name with a space;
  - a payload inside the quoted value;
  - a dependency's `version` moved beside the project's;
  - a key with an unbalanced quote in a sourced shell file.

  The check now reads git's output as bytes and refuses anything it cannot read. Every changed line must be a
  version line replaced in place, with only the value changed, and the value is a version: an optional `v`, a
  digit, then only `[0-9A-Za-z.+-]`.
  A JSON or TOML version file is parsed before and after: it must be equal once the project's own version is
  set to the new one. In `uv.lock` and `Cargo.lock` only the project's own entry may move; in
  `package-lock.json`, the top level and `packages[""]`.
- **What now waits for a reader instead of passing on its own.** Each lands once it is reviewed:
  - a version file in any other format that holds more than the version line (a `build.gradle`, a `Chart.yaml`,
    a multi-line `.env`);
  - a version shared across a Cargo, npm or uv workspace, when the lock moves several members with it;
  - a nested `version` in a JSON version file;
  - a value that does not start with a digit (after an optional `v`), or holds anything outside `[0-9A-Za-z.+-]`;
  - a JSON or TOML version file with a byte-order mark;
  - a created, deleted, symlinked or mode-changed version file;
  - any commit that touches `poetry.lock`, which never lists the project.

  Defaults that onboarding proposes (`pyproject.toml`, `package.json`, a single-crate `Cargo.toml`, with their
  locks) still count, and a TOML version written in single quotes now counts too.

## 0.35.0 - 2026-12-18

Claude Code's daemon retires a background session after it has stood idle for hours; a seat waiting on a letter, a
reader or you lost its context that way, and `flotilla fleet` said only `not running` (issue #12).

- **A seat with open work is kept alive.** Its Stop hook asks it to hold one scheduled task (`CronCreate`, with a
  prompt starting `flotilla keep-alive:`), which keeps the daemon away and costs nothing until it fires - six days
  later (measured: a seat holding a task due six days ahead was kept past the daemon's 8 hours); once the seat's
  work is done, it is asked to delete it. The orchestrator is kept while any row is open or a question waits on
  you. Set it under `[watch]` in the profile: `keep_alive = "work"` (default, or `true`) or `"off"` (or `false`),
  and `keep_alive_hours = N` to have a seat retired about N hours after its last real turn; a limit of 8 hours or
  less has no effect beyond the daemon's own idle clock, and one above 30 days (720 hours) is cut to 30 days. The
  Stop guard does not count this task as something that will wake a seat.
- **A gone seat says why.** `flotilla fleet`, `flotilla status` and `flotilla watch --once` add the daemon's reason
  where they say a seat is not running - `retired by the Claude Code daemon after 8 h idle at 07:09 UTC`, or
  `stopped ... for low memory` - read from the end of Claude Code's `daemon.log`.
- **`flotilla revive "<seat>"`** brings a retired seat back with its context (`claude respawn`), and waits for the
  census to show that session alive; the seat then waits for a letter saying what to resume. It refuses a seat
  retired on purpose, one whose tree is gone, and one with no stopped session in this project. The orchestrator
  template moves to version 35: it revives a gone seat before it raises a new one or adopts its work.

## 0.34.1 - 2026-12-12

- **Remotes on a non-default port get a new repository key.** Repositories on different ports could share a ledger and approvals. If only the old ledger exists, flotilla warns you and shows both keys. Nothing is copied or moved. See [Remotes with a non-default port](USER_MANUAL.md#remotes-with-a-non-default-port).
- **Working notes.** The command guard no longer splits a quoted multi-line note at its line breaks when the whole command is one `flotilla work note`, `hand`, `wait` or `fix`. Any other command is still judged line by line.
- New notes reject invisible marks and lines that start with a combining mark. Earlier notes remain readable.
- An empty `--memo` now stops the move. Seats are told to leave it off a wait on a row they neither own nor read.
- If live sessions share a name, flotilla refuses notes under that name and withholds them after compaction until the names are distinct.
- A note you set for a seat with `--as` is labelled "set by the person".
- An adopted row carries the former owner's last note at handover. A later note they write as a reviewer stays in `work show`.
- The [privacy policy](PRIVACY.md#what-it-stores-where-and-for-how-long) explains where working notes live and why replacing a note leaves its earlier text on disk.
- **After compaction**, the seat sees whole notes up to 4,000 characters. The lead note comes first, then post notes, the seat's other notes and inherited notes, newest first in each group.
- The hook names omitted branches and points to `flotilla work show <branch>`. If the census or ledger fails, it still tells the seat how to recover its notes.
- **Compaction windows.** `flotilla spawn` shows the window each seat was launched with. `flotilla fleet` says "window not recorded" when the post row has no record of it.

## 0.34.0 - 2026-11-20

A fleet's seats lived for days and carried 500k-1M tokens of context, re-read on every step: in one machine's three
days that was about 90% of the fleet's spend (issue #9). Seats now compact far earlier, and what they know about
their work is kept across each compaction.

- **A seat compacts near its post's window: 200k tokens, the orchestrator 400k.** A post sets its own in its
  frontmatter (`compact_window: 300000`, at least 150000, or `off` for Claude Code's default); flotilla passes it to
  each seat it raises. **Seats already running keep the old window until raised again** (retire, then spawn);
  `flotilla fleet` names them. When your own session leads the fleet, `flotilla spawn --lead` asks you to type
  `/autocompact 400k` there.
- **A seat keeps a working note on its row** - what is done, in flight and next, the files touched, decisions and
  why, whom it waits on - with the move it makes anyway (`--memo` on `work hand`, `work wait`, `work fix`) or with
  `flotilla work note`. After each compaction it is shown its notes again, quoted, as data to check before acting;
  before each one, flotilla tells Claude Code what the summary must keep. `work show` quotes a row's notes, and
  `work adopt` hands the notes of a gone seat to the orchestrator for the heir, labelled as the gone seat's.
- **No turn only to acknowledge.** A starting seat sends the orchestrator one message instead of one to every live
  seat, no seat answers a message that asks nothing, and the orchestrator does not acknowledge reports. Each message
  woke a session that re-read its whole context (825 acknowledgements in those three days).
- The orchestrator template moves to version 34; the other posts are unchanged.

## 0.33.3 - 2026-11-18

From the same night's notes: Claude Code stopped lane runs - most of them only waiting - when the machine ran short
of memory, and a heavy run headed its project's line for hours with no word of when it would go.

- **The lane keeps memory free above the line where Claude Code stops idle sessions' runs.** Claude Code (read in
  its own code) stops the background commands of a session idle for 30 minutes once free memory is under a tenth of
  the machine and under 4 GiB: about 1.6 GB on a 16 GB machine, where the lane's floor was 1500 MB. The floor is now
  512 MB above that line by default; one set under it is kept and named. `flotilla lane` shows what Claude Code's
  own processes hold, every project's.
- **The orchestrator knows that rule.** Its post says it, and `watch` tells it, while free memory is under the
  lane's floor, which of its project's runs Claude Code would stop if their seats sit idle. Claude Code's own
  stopping stays on (the person's ruling).
- **`flotilla spawn` and `fleet size` keep room for the project's runs.** Both count the higher of the fleet's floor
  and the lane's; spawn also counts the handover run's measured peak, as the size already did.
- **A heavy run that has waited ten minutes drains the lane**: nothing new starts behind it until it fits, save a
  light run that takes none of its room - one that by its estimate ends before the heavy run fits, or fits beside it
  then - and unless what keeps it out is a run that looks hung or one taken by hand, which no wait ends. **The
  memory heavy runs take together can be set**: `lane_heavy_mb` in `machine.toml`.
- **A heavy run starts in an empty lane only once its memory is free.** One that would not fit even there - the
  memory held outside the lane, by Claude Code's sessions most often - drains nothing: the other runs pass it, and
  its orchestrator is told what it needs, the room it would have and what the sessions hold. One larger than the
  machine gives with every session retired but the orchestrator's and its own still starts alone in an empty
  lane, and its orchestrator is told, while it waits and while it runs, that it may be killed: split or narrow it.
- **A waiter is told when it should fit at the earliest**, by the estimates of the runs ahead: on its line in
  `flotilla lane`, and with each new reason a waiting `lane run` prints.
- The orchestrator's post is template 33.

## 0.33.2 - 2026-11-16

From a night of two fleets on one machine (2026-11-15..16): a run held the lane for 7 hours past its 30-minute
ceiling, and runs killed under memory pressure vanished with no trace.

- **A run past its ceiling is let go though something outside it holds its output.** A child that left the run's
  process group (a Unity editor in a session of its own) kept the run's output open; after the ceiling stopped the
  command, `lane run` went on reading for 7 hours. Now, once the command and its group are gone - or past help after
  the ceiling - the output gets a few seconds; then on Linux the processes still holding the output open are ended
  (found by their open descriptors; a server the run started that closed its output is left alone), and the run is
  let go either way. Its verdict line says what was ended, or that something it could not find may still run.
- **A run cut short is closed and told.** When a `lane run` is killed (Claude Code under memory pressure, a session
  ending), the lane daemon now releases its booking at once as killed with no verdict - before, it stayed held until
  someone ran `flotilla lane` - and the orchestrator of its project gets an item to have it booked again, until it is
  or for six hours. On Linux it ends what is left of the command: only processes whose own environment names that
  run and its client, once the client is provably gone - a line in the lane's journal, which any session writes,
  decides nothing here. A frozen run whose client was killed is ended the same way.
- **A run that looks hung is marked and told, never stopped** (Linux). Held ten times its estimate (at least ten
  minutes), its processes - the `lane run` itself left out - using next to no CPU for ten minutes: `flotilla lane` says `LOOKS HUNG` on its line, and the project's orchestrator
  gets an item. Stopping it stays its owner's move (the person's ruling).
- CI's test jobs may take 40 minutes: on macOS the suite took 23-24 of the 25 allowed.

## 0.33.1 - 2026-11-15

The last part of the fleet model design (scenario C): a `/model` switch made for one task becomes Claude Code's
default for every new session, the orchestrator's among them, and nothing said so.

- **The fleet's work on another model is noticed.** While an orchestrator lives, flotilla compares the fleet's
  model with Claude Code's own `model` setting (read, never written) and with the model the orchestrator started on
  - kept from its start, or said with `flotilla fleet model --running <name>`, which its post now asks for. When one
  differs, the orchestrator's context says so at most once an hour and the person's line carries it, with the
  ways out that fit the cause: make it the default, mute the note, or switch back (`/model <default>` in any
  session for the setting, in the orchestrator's session for its own model).
- **`flotilla fleet model --mute <hours>`** (1 to 168) is the person's move, refused from a tool call like naming
  the model; a mute ends early when the models that differ change, and is gone once nothing differs.
- A seat on a borrowed model is not an override: it stays counted on the person's line, never noted.
- The orchestrator post asks it to say its model at start and to pass the note on (template 32).

## 0.33.0 - 2026-11-15

A stronger model can be lent to one task without moving the fleet onto it (fleet model design, scenario A): the
2026-11-13 fleet ran for hours on a model switched for one problem, until its weekly limit stopped every seat.

- **`flotilla spawn <post> --model <name> --for <task> --task "<brief>"`** raises one seat on that model, for a
  row's branch or a short question. Its tree is cut from the row's tip (trunk for a question); the row stays with
  its owner; the brief is its first prompt. Its subagents are held to the fleet's model (Claude Code's
  `CLAUDE_CODE_SUBAGENT_MODEL`, forced), and `spawn` warns when Claude Code is too old for that, or its version
  cannot be read. Only the orchestrator or the person may raise it; the model its post runs on anyway, a missing
  `--for` or brief, a post that may not claim (the orchestrator, a reviewer, the sender, the judge), and a model a
  live seat is limited on are refused.
- **It takes no other work**: a claim, `tree cut`, `tree switch` or `work reserve` by it, a reading it takes,
  fixes or accepts, an adoption to it and a reading assigned to it are refused, the watch never calls it idle or offers it the next row, and `spawn --fill` does not count it
  as holding its post - so it never runs ordinary work on the costlier model.
- **While it is up, the person's line counts it** - "1 seat on fable for <task>" - on its own, never as something
  that waits on them; `flotilla fleet` shows `borrowed for <task>` beside its model, and keeps listing it - as a
  finished helper too - after `helper done` until it is retired.
- **When its task is handed back** - it ran `flotilla helper done`, whose letter goes to whoever raised it, or the
  row it is for closed - the orchestrator's watch says to close it with `flotilla retire`. flotilla never retires
  it by itself.
- **The orchestrator post says** how to borrow: ask what for, brief the seat with the person's words, never borrow
  on its own choice, close it when done (template 31).

## 0.32.2 - 2026-11-15

On 2026-11-13 every seat of a field fleet hit a model's weekly limit; `flotilla fleet` showed them `alive
(blocked)`, the watch called them idle, the person's yes to land a batch was never acted on, and the orchestrator
replaced two seats on the same model, which stopped at once. This release makes a limited seat visible.

- **A seat stopped on a usage limit reads `limited until <time>`.** A new `StopFailure` hook (matcher
  `rate_limit`) records the limit when Claude Code ends a seat's turn on it; the seat's next normal turn clears it.
  The limit's name and reset are read from Claude Code's own message ("You've hit your Fable limit · resets Nov 18,
  6pm (UTC)"); with no reset in it, the mark lasts as long as the window it names (five hours for a session
  limit, a week for a weekly or a model's limit), and a limit it names neither the scope nor the reset of is
  forgotten after an hour.
  `flotilla fleet` shows it in place of `alive (...)`, and `flotilla status` marks the rows whose next move is a
  limited seat's.
- **The orchestrator's watch names each limited seat once**, instead of a dropped ball or an idle seat, and when
  every live seat is limited it puts one urgent item in the person's queue: the fleet does nothing until the reset
  or a change of model.
- **`spawn` refuses a seat that would stop at once**: on any model while a live seat is under the
  account's session or weekly limit, on the limited model under a model's limit. The refusal names the reset and
  the ways past it, `--anyway` among them; a limit whose scope the message does not name only warns.
- **The orchestrator post says** a limited seat is not gone: do not retire it or replace it on the same model, and
  tell the person (template 30).

## 0.32.1 - 2026-11-15

- **The Bash guard lets go of a reading it cannot end within a second, on any clock.** A reading stuck where no
  signal reaches (a hung network mount) is left behind after a second, as 0.32.0 meant; the wait counted a hundred
  short sleeps, which on a macOS CI runner held the answer five seconds. It is now bounded by the clock.

## 0.32.0 - 2026-11-14

A field fleet ran for hours on a costlier model switched for one analysis - Claude Code saves a `/model` choice as
its default for new sessions - until the model's weekly limit stopped every seat. This release closes the cause.

- **Every seat runs on the model the profile names.** `spawn` launches each seat with `--model`: the post's own
  model, else `[fleet] reviewers` for a post that may accept work, else `[fleet] model`. What Claude Code was last
  switched to no longer reaches a seat. `flotilla fleet` shows the model each seat runs on, and a dry run prints the
  very command a launch runs.
- **The person names the model, once, after the update.** A profile that names no model (`one`, the old "whichever
  Claude Code runs") raises no seat: the orchestrator puts the question to the person, the person's queue holds it,
  `flotilla doctor` names it, and `spawn` says the line - `! flotilla fleet model <name>`. That line is the
  person's own (a session's tool call is refused); it writes the profile, to be landed, and holds on the machine
  until trunk names a model. A strongest-reviewer profile keeps its reviewers on Opus, now named
  (`reviewers = "opus"`), so a newer, costlier model never reaches them unasked.
- **Onboarding asks for a model by name:** Opus, Sonnet, or Sonnet with reviewers on Opus, or one typed.
- **The Bash guard answers within 20 seconds.** Claude Code lets a command run when a PreToolUse hook reaches its
  timeout, and some readings of a long, crafted line took longer than the hook's 30 seconds. The hook now reads in
  a child process and, past its deadline, kills it with the programs it started: a line that holds `push` or `gh`
  is refused unread, any other is put to the person. So is a line whose reading ended before its answer or could
  not start, and a command over 16 000 characters, which is not read at all; a long script or message goes in a file
  the command names.

## 0.31.5 - 2026-11-13

- **`lane_share = "fair"` works again under the lane daemon.** Since 0.31.0 the daemon decides who starts, and it
  never read the setting: waiters of equal priority went first come, first served whatever `machine.toml` said,
  while `flotilla lane` went on printing `share: fair`. Now the daemon reads it each tick, as the waiters did: among
  waiters of equal priority - such as runs of the same kind, each waiting ten minutes or more - the project holding
  the fewest runs and served least recently goes first. Priority still comes first: a project's run that has waited
  one minute does not pass another's that has waited ten. As before 0.31, each waiter started counts as its
  project's turn before the next is chosen, so two projects whose runs held differ by one at most split room freed
  for two runs at once, and a waiter that cannot start yet costs its project nothing. A waiter whose freeze orders
  are out keeps its place ahead of its equals, so another project's run does not take the room its freeze made.

## 0.31.4 - 2026-11-11

- **A push the guards could not judge has no override at all.** When the guards themselves fail, a command that may
  push is refused at the hook, and until now `FLOTILLA_GATE_OVERRIDE` set in the environment the session runs in
  opened it, unrecorded - with whatever the person's approval or the lander's post would have stopped, which a
  judged push never waives. Now nothing a session can set opens it: the person runs the command themselves, with `!`
  in front or in a terminal. The same holds for flotilla's pre-push hook when flotilla is missing: it refuses, and a
  person who knows why pushes from their own terminal with `git push --no-verify`. The hook already installed in a
  repository keeps its old text until `flotilla guard install` writes it again. A push the guards did judge is as
  before: an override waives a missing receipt, recorded, and never the person's approval.
- **A push or merge whose origin could not be asked is closed, override or not.** When the project a push or a
  `gh pr merge` lands in was known but its origin could not be asked which trunk and which rules (a `git` that timed
  out, a profile on origin that could not be read), the guard asked only for the caller's post, never the person's
  approval, and an override let it through, recorded. Now it is closed as a push whose rules cannot be read is; it
  goes through once origin answers. `gh pr create` and `gh workflow run`, which land nothing, keep their override.

## 0.31.3 - 2026-11-11

Four holes in the guards, found by reading them whole: each let a command run that a guard was written to stop. And
two findings of a field fleet: a lane run that waited without end, and a history check answered from another
commit. 0.31.2 was never tagged; its changes ship here.

- **A script run by a shell is estimated by its own runs, not by every script's.** `sh probe.sh` was the program
  `sh` to the lane, so a script never measured took the largest peak of every `sh` run of its project: 5.6 GB for
  a script that takes about 1 GB. Larger than all the lane gives heavy runs, it could start only on an empty lane,
  never came while another project ran, and every heavy run of the line waited behind it. A shell running a script
  is now named by its script, as `node shoot.mjs` is - `bash -euo pipefail x.sh` and `bash -noprofile x.sh` are
  `bash x.sh` - and a script kept in `/tmp` keeps its name too: `sh <tmp>/probe<n>.sh`, where every such script was
  one `<tmp>`, and one `<tmp>/<rand>.sh` for every name made up by tempfile or mktemp. A script never measured
  takes its project's 90th percentile, the second largest of its last ten runs: when two of them (one, in a project
  with five runs or fewer) were larger than the heavy share, it still waits for an empty lane, and now says so.
- **A run that waits is told every bound that holds it, not the first.** The run above was told "heavy runs'
  cores", a wait that ends; what held it was its size. A heavy run larger than the heavy share now says so - "more
  than the 5100 MB heavy runs may take (reserve 1280 MB for light runs): it starts only when the lane is empty" -
  and the heavy runs behind it are told why they wait: "behind heavy b12, which starts only when the lane is empty".
  Which run starts, and which is frozen, is decided as before.
- **A test tier that reads the history can ask never to be reused.** A receipt reuses a tier's green answer over the
  same files, whichever commit carried them, so a sender's merge that changes no file took the author's answer -
  and a field fleet's tiers that check commit messages and what a merge commit carries never read the merge: its
  sender ran them by hand before every push. `reuse = false` in a tier's `[[tests.tier]]` runs it over every
  commit; a value other than true counts as false. Setting it, or taking it off, voids the receipts made before.
  Other tiers are reused as before, and a reused line still says so: `reused: green over the same files at
  1a2b3c4`.

- **The gc guard now sees the commands it judges.** The hook answers at once for a command that names none of a
  short list of words, and `rm`, `worktree`, `branch` and `update-ref` were not on it: `git worktree remove` of a
  seat's tree, `git branch -D` of a fleet branch, `rm -rf` of the archive ran without the guard being asked, unless
  the line happened to name another of the words. They are refused now, as the gc design says. A command holding
  `rm` anywhere in its text takes the guards' full path: about 150 ms where it took 60.
- **A person guard that fails no longer lets the person's own move run.** When the guard that keeps `work approve`,
  the `rig` moves and `attention` for the person raised an error, the line ran with a note that it was unchecked.
  Now the other guards still judge the line, and a line that names flotilla beside one of those words is put to the
  person in Claude Code's own confirmation - and so is a line that holds `$` or a backtick with such a word anywhere
  in it, `origin` included, since bash decides there what the words are. The same holds when the guards fail whole,
  or cannot be imported.
- **A push the guards could not judge is not opened by the command's own text.** On a failure,
  `FLOTILLA_GATE_OVERRIDE=` anywhere in the command - in an `echo`, in a comment - let the push through, unrecorded,
  and with it whatever the person's approval would have stopped. On a failure only the variable set in the
  environment the session runs in opens it at the hook; the person can also run the command themselves with `!`.
  Where flotilla's pre-push hook is installed it judges a `git push` again, by its own rule. A push the
  guards did judge is as before: an override at its head waives a missing receipt, recorded, and nothing else.
- **Rules that cannot be read no longer switch off the gc and organize guards.** Neither reads the project's rules,
  yet both were skipped with the guards that do. Both need the ledger, and while it cannot be read either they
  refuse every door - any `rm -r`, any forced branch deletion, any `gh pr close` - as they always did for an
  unreadable ledger; the refusal now says the person can run the command themselves with `!`.
- **A word split by quotes or a backslash no longer slips past the hook.** `r\m -rf`, `git wor""ktree prune`,
  `g""h pr merge` and `flot""illa rig enable` named none of the hook's words as text, so no guard was asked, though
  each guard reads the words as bash does and would have refused. The hook now looks for its words with quotes and
  backslashes taken out, and the failure rule reads the line the same way. It also looks for `rig` and `attention`
  as whole words - as parts of words in a line that holds `$` or a backtick - so code handed to an interpreter that
  names them reaches the guard that reads such code, and `$F rig open` is refused with nothing else in the line
  naming flotilla. `headless` joins the words, for the lane guard's default patterns.
- **A directory the guards cannot follow no longer fails them whole.** `cd` or `git -C` to a name too long to exist,
  or into a symlink loop, raised inside the guards, and the rest of the line ran under the failure rule.
- **A word continued on the next line is read as the word bash runs.** `r\`, a line break, `m -rf` is `rm -rf` to
  bash and was two unknown pieces to the guards. The joined lines are read beside the typed ones, on the line that
  opens a heredoc too. This is still a matcher and not bash's parser: one rarer shape it does not read is in
  `TODO.md`.
- **`attention` behind a variable program is refused,** as `rig` and `work` were: `$F attention all` ran. The bare
  word is enough, so `$GREP attention notes.md` is refused too.
- On a failure, an escape that code may turn into a blank (`\t`, `\x20`) no longer hides one of the person's words.
- When the person guard fails in one of its readings, a refusal another reading already made stands.

## 0.31.1 - 2026-11-10

Two findings of the field fleets, both in what a session is told about work that changed hands or moved.

- **Adopted work follows its heir home.** `flotilla work adopt` lets go of the gone seat's tree, so the heir switches
  to the branch in its own tree, but the row went on naming the old one. The collector then read the live heir as
  working there and kept the tree: a field fleet held about 35 trees, some 8 GB, while their rows stayed open. The
  row now names the heir's home tree whenever the old one no longer holds the branch; a tree that still holds it -
  uncommitted work kept it there - stays the row's, and so does the tree of an heir with no post row of its own, and
  the tree of an adopted post row.
- **After a rebase, the reader is shown where the work starts now.** `work show` and the reader's letter named the
  base the row was claimed on, so a reviewer's diff carried trunk's own commits that came in with the rebase, and an
  orchestrator corrected its reviewer by hand. Both now name the base the rebase moved the work onto, and the one it
  moved from: `base 1a2b3c4 (rebased from 9f8e7d6)`, and the reviewer's post reads from the base `work show` names.
  The newer base is shown only when every commit it skips is accounted for by another row's verdict - the
  accounting the push guard trusts - since git alone cannot tell a rebase onto trunk from the row's own commits
  reaching trunk unread, and `origin/<trunk>` is a ref a session can repoint; otherwise the recorded base is shown
  as before. What waits for the person's yes is still counted from the recorded base.

## 0.31.0 - 2026-11-09

The lane gets one scheduler per machine. A field test of 0.30 admitted five heavy runs on light estimates and froze
nothing, because only a waiter could order a freeze, and nobody waited: the machine fell to 0.5 GB free with 10 GB
of swap used.

- **One lane daemon per machine decides every start, ceiling, freeze and thaw**, from the whole lane at once, every
  two seconds. Sessions only ask and wait. Any lane client - a `lane run`, a receipt, `lane take`, an orchestrator
  at its start - raises it when it is absent, stuck or older than the newest copy installed; it leaves after ten
  minutes with no booking. `flotilla lane daemon ensure` does the same by hand.
- **A run's memory is held by a soft ceiling** (`memory.high` of its scope) that starts at what its command usually
  takes - the median peak of its last runs - and grows, up to doubling every two seconds, while the machine has room.
  A run still waits until its command's largest peak fits, but once started it no longer holds that largest peak in
  reserve: in the field test one command ran light and heavy, and three light runs under the heavy figure read the
  lane as full while 8 GB stood free. A run predicted wrong grows into the room there is, and is held the moment
  the room ends. The ceiling never kills: the kernel moves the run's cold pages to swap.
- **A run that waits for memory says "of room", not "free"**, with what makes it up: MemAvailable, less the floor,
  less what the runs started or ahead in line are held to. `flotilla lane` shows both figures of a run's estimate when they
  differ: "up to 3.5 GB, usually 220 MB".
- **`flotilla lane stop` withdraws your own booking still waiting in line**, not only a run that holds the lane.
- **`flotilla watch` and `flotilla inbox` give the census 20 s**, not a hook's 3 s, and `flotilla watch --wait` asks
  a census that missed a look again, ending with 2 only after three misses in a row: under load `claude agents`
  answered late, and the orchestrators' watch went blind exactly when the machine was tight.
- **`flotilla work reconcile` names the queued rows origin has said nothing of yet**, beside whatever else it
  prints, instead of "nothing is queued or landed", which it printed while `work show` listed a queued row; a local
  ledger names its rows by their state.
- **A `lane run --for <branch>` on a detached HEAD at that branch's tip is recorded on its row**, so a reviewer
  reading the branch's current tip detached has its runs reach the ledger; a detached HEAD anywhere else - an older
  tip included - is still not, and says where it is.
- **Which release a session loads follows `enabledPlugins`**, not any marketplace's install record: a stale
  record of a marketplace the project turned off no longer reads as the release a seat would load (spawn refused
  "one fleet on two releases" for it), and two enabled marketplaces on two releases are named as the double load
  they are before a seat is raised.
- **The copy a session loads is the first install record that applies to it**, the user's or its own, whatever
  the scope - measured with Claude Code 2.1.319. A project that installed flotilla after the user did runs the
  user's copy: spawn no longer asks for a restart that would change nothing, and `/flotilla:update` holds the
  user's copy for a deferred fleet that rides it, though the project has an install record of its own.
- **A seat Claude Code holds at start on a question is seen, said and stopped.** A project's `.mcp.json`, or one
  in a folder above it, makes Claude Code ask every new session "New MCP server found in this project" before it
  starts; in the background nobody answers. Such a seat is listed with no process, which read as gone: spawn said
  "not yet seen in the census", `flotilla fleet` said "not running", nothing told the person, and `fleet down`
  removed the seat's tree and branch and left the session waiting. Now spawn, `flotilla fleet`, `watch` and `inbox`
  name the question and `claude attach <id>` to answer it; `fleet down`, `retire` and `/flotilla:update` stop the
  session, the collector counts it alive, and `spawn --fill`, `--recommended` and `--lead` count it raised. A seat is told apart from a long-gone job by its screen, asked of
  `claude logs` only for seats the census misses, and only a screen that asks counts.
- **A post naming a move this flotilla does not know is read, and that move is not granted**, where it closed
  every push before: an older flotilla could not read the posts of a project a newer one wrote, so "who may land
  could not be told" refused even the sender (field test 2026-11-07; the session ran a copy older than 0.24.1,
  which knew no `requires`). A refusal names the moves it does not know and says to update; `flotilla doctor` says
  whether a newer flotilla or a typo is the likelier cause, by the post's template_version. Across all 82 releases
  one move was ever added to a template, none dropped or renamed, and a test now holds a template's moves to its
  version. When no post may land and some post names an unknown move, a lander may be among them, so every push
  stays closed, as before.
- **The reviewer post says how to undo its own probe** (template 6): write the file back from the revision read,
  from the tree's root, `git show <tip>:<path> > <path>`, and check it with `sha256sum`. The revert guard is
  unchanged.
- **A booking's "since" is when it began to hold or to wait**, not its last journal line: the daemon writes a held
  run's ceiling every few seconds, and `flotilla lane`, the fair share and the start estimates read a run held for
  minutes as just started.
- **When the machine goes below its memory floor, or a run stalls at its ceiling with no room to give it**, the
  run of lowest priority - among near-equal ones, the one that grew most in the last minute - is squeezed (its
  ceiling lowered under its use) and then frozen, never killed. The first-minute grace does not protect from this;
  immortal and pinned runs are never touched, and when only they are over the line, `flotilla lane` says so and
  nothing new starts. The swap budget of 0.30 (80 % used at most) limits every move that pushes pages out.
- **A wrapper obeys only the live daemon's order**, sealed with a key the daemon makes for itself, and reads the
  machine for itself before it obeys one: an overload order only while memory reads near the floor, a pressure
  order only while the run it names is held at its ceiling and reads its own pages back from swap. What the seal
  does not do: the key is the user's own file, so it stops a writer of the journal alone, not a session that reads
  the user's files. Against such a session the lane promises only what the wrapper reads for itself: a run
  immortal by its own clock is never frozen, an order holds only while the machine's own readings agree, each
  freeze lasts at most the freeze ceiling, and nothing is killed.
- **A booking stands frozen 10 minutes in all at most**, over every freeze and whoever ordered it - the daemon or a
  forged order: `lane_freeze_total_minutes` in `machine.toml` (10 by default, 2-240). Then the run is thawed and
  never frozen again.
- **No daemon, a careful lane:** when none can be started, a run already going goes on, a frozen one thaws by its
  own guards, and a new run starts only into an empty lane. `FLOTILLA_LANE_DAEMON=off` chooses that on purpose.
- `flotilla lane` begins with the daemon's line and shows each run's ceiling and memory pressure; `flotilla doctor`
  reports the daemon and its release. The orchestrator post (template 28) raises the daemon at its start.
- Bookings are rule 5. A booking of 0.30 or older still decides for itself while it waits; the daemon counts its
  memory and never admits it, and a rule-5 wrapper obeys no order such a client writes.

## 0.30.1 - 2026-11-06

Security and hygiene of a public repository.

- **A journal record no longer names a process on its own word.** Any session writes the lane's journal, so a
  record could name a process or a scope that is not a lane run.
  - A frozen command is thawed from outside only when the process itself proves it is the booking's - its own
    environment carries `FLOTILLA_LANE_BOOKING` - or when the scope's name carries the booking. A process that
    gives no word either way (its environment cleared or unreadable) is continued when the process the record
    names - its pid and start mark - still stands stopped, so a lane command is never left stopped; while even that
    cannot be read the booking is kept, never dropped, and `flotilla lane` shows the command that resumes it (a
    write to the scope's `cgroup.freeze`, or `kill -CONT` for a stop by signal).
  - A holder freezes its command only for a fresh order from a waiter with a live process and its start mark that
    the lane's rules let it be frozen for (not immortal, past its first minute, lower in priority; whether it is
    heavy beside a heavy waiter is the waiter's to judge). Any other order lapses, and no waiter orders that run
    again until the answer bound is over.
  - A booking's pid must be a real process number, and `flotilla lane stop` signals only a pid with its start mark:
    a crafted `pid` of `-1` could otherwise have signalled every process of the user.
  - No freeze outlasts its ceiling, `lane_freeze_ceiling_minutes` in `machine.toml` (10 by default, 2-240):
    then the run is thawed whatever holds its room - it may then run beside the run that took its room, so memory
    may overcommit - and is not frozen again. And any freeze, a scope's as well as a
    stop by signal, is let go after two minutes when its waiter still has not started.
  - What this does not do: a line written as the same user can name any live process with its real start mark as a
    waiter, and a run may be frozen for it within the lane's rules - for two minutes, and at most for the ceiling.
    A run that was let go is not frozen again by its own process, whatever a later line says; the ceiling is kept
    by the frozen command's own loop, with no journal, and a watch inside one journal call for 15 s - a held lock -
    is read as gone, its run thawed and not frozen again in that booking; the freeze itself never counts. A crafted
    line can also have a session continue any stopped process of the user whose environment names no other
    booking, by giving its pid and start mark, which are not secret. The lane bounds what a crafted line can do; it
    cannot tell who wrote it. The journal is a booking, not a lock.
- **No project or client names, and no personal paths, in the repository.** Field-test reports are no longer kept
  here (they name the projects they ran on); tests, specs, plans, the changelog and code comments name their
  projects neutrally.

## 0.30.0 - 2026-11-06

The lane shares the machine by value. Before, `lane_capacity` booked one slot per heavy run, predicted from the
command's history - and 40-60 % of runs in the field were commands never seen, so the prediction was a guess. Now a
run is admitted by the memory free now, the line is ordered by what the run is worth, and a younger run is frozen,
never killed, to let a higher one in.

- **Admission by the memory free now.** A run starts when the memory it needs is free; a command never measured is
  expected at the 75th percentile of this machine's first runs (1 GB until 20 are measured). Heavy runs - a fifth or
  more of the memory the lane can give - together stay within `lane_cpu_factor` x the cores by their measured busiest
  stretch, and leave `lane_light_reserve` (20 %) to light runs; at most `lane_max_runs` (10) at once.
- **Priority.** `P = 0.2 * purpose + 0.3 * wait + 0.5 * run time`: push 1.0, handover 0.7, a reviewer's run 0.5,
  anything else 0.3; the wait is full at 10 minutes, the run time at `lane_immortal_minutes` (15).
- **Freezing, never killing.** A run of higher priority that does not fit may freeze a younger, lower one: on Linux
  in a user systemd scope, moving only the memory the waiter needs to swap; elsewhere by a stop signal, let go after
  two minutes held for nothing. Never a run in its first minute, an immortal one, a heavy one for a heavy one, or a
  tier marked `freeze = false`; never past 80 % of the machine's swap. A frozen run's ceiling stops; a red after a
  freeze says so. `lane_freeze = false` turns it off.
- **A frozen command never stays frozen.** The next grant thaws one whose holder died or whose watch went silent; a
  watch that fails thaws its own command; a scope that cannot be made runs the command without one.
- **`lane_capacity` is retired.** `flotilla lane` and `flotilla doctor` say so while it is set; while a seat of a
  flotilla before 0.30 waits, the lane counts runs against it as before. Fleet sizing reads `lane_max_runs`.
- Every run now measures its busiest stretch of cores (`peak_cores`), and the lane's journal records each run's
  purpose, first ask, run time and freeze orders (rule 4).
- The policy was checked against the brainstorm's model on its twenty thirty-run queues, each freeze order answered
  a step later as a real one is: makespan 189.8 min (model 182.8), light runs' 95th-percentile wait 5.5 min (model
  5.5), no run frozen more than twice. Found before release and fixed: a heavy waiter freezing one light run four
  times (free memory was checked before the heavy bounds), and a waiter ordering a second freeze before its first
  had freed the memory.

## 0.29.3 - 2026-11-06

Two ways the person's `machine.toml` lost what they had set.

- **Measuring the machine again keeps every key it does not measure.** `flotilla onboard machine` rewrote the file
  keeping only a fixed list of the person's keys; `lane_share` and `lane_cpu_factor`, added later, were not on it, so
  a re-measure silently put a shared lane back to first come, first served. What the measurement writes is now named,
  and everything else in a readable file stays; a fact the measurement can no longer know is dropped rather than kept
  stale.
- **A test never writes the real state directory.** A test run rewrote the person's `machine.toml` to two lines (alpha
  field notes, item 21): a test file outside `tests/` does not load the suite's conftest, so the rig tests' world
  wrote into the real directory. The state directory is now refused to any test that names none of its own, wherever
  the test file lives (a process the test starts inherits pytest's marker and is not refused), and flotilla's own
  suite fails a run during which the real `machine.toml` changed.

## 0.29.2 - 2026-11-05

0.29.1's code, with its test of a file name that is not UTF-8 skipped where the filesystem refuses such a name
(macOS's APFS): the test, not the collector, failed there, and the `stable` channel moves only to a release whose
checks are green.

## 0.29.1 - 2026-11-05

Two faults from gamma's field notes.

- **The collector counts a copy only where it lasts.** A file in a seat's tree was removed when a byte-identical
  copy survived anywhere in the main checkout - another plugin's log or cache included, which that tool may rewrite
  or remove at any time. An empty build marker's "last copy" was another plugin's empty log. Now a copy in the main
  checkout, or in a tree the pass leaves, counts only when git holds it there as it is - tracked, with its bytes
  its index blob, so neither another tool's file nor an edit `git restore` would take counts; a declared store, the
  archive and a reachable commit count as before. An empty file has no twin and goes to the archive with its name.
  The report says "removed X: an identical copy stays at Y (nothing was moved there)" instead of "the last copy of
  X is now in Y". What it costs: a seat's output that matches only your own untracked output now goes to the
  archive, or waits for `/flotilla:gc` when large, instead of being removed.
- **`work wait --on "the person"` is no longer refused** once the person has approved or taken in work: the
  person's own moves made "the person" read as a session that is not alive.

## 0.29.0 - 2026-11-05

Keeping flotilla current. A machine whose own settings pinned an older release could not install a newer one into a
project, and was not told: the project's `marketplace add` was refused and the next line installed the old release
without a word (field test 2026-11-04).

- **The `stable` release channel.** A branch that only ever points at a released version, checked in CI on every
  push to it. Following it with Claude Code's automatic updates brings each release and nothing between them. The
  README's install now follows it.
- **`/flotilla:update` and `flotilla update`.** Every flotilla install on the machine - the user's and each
  project's - with its version, the channel the machine follows, the newest release, projects pinned off the
  channel (with the edit their owner makes) and every project where a fleet is working. On the person's yes, and
  only for the exact plan shown (a mark), it moves the user entry to `stable` with automatic updates or to a pinned
  release, backing the settings up first, then brings every install up. A working fleet is stood down first (the
  person's own sessions kept) or its update deferred, as the person chooses; a deferred update is said at that
  project's next start and at `/flotilla:down`. A background session is refused.
- **A pin that holds the machine back is named.** `/flotilla:doctor` says which release the user settings follow
  against the newest one, and a session's start says it once a day when a pin is older than the newest release -
  with the refusal it causes and both ways out.
- **One fleet, one release.** Before raising a seat or a helper, `flotilla spawn` checks that the new session would
  load the same release as the fleet; an update on disk does not touch running sessions but reaches every later one.
  `--anyway` raises it beside the rest.

## 0.28.1 - 2026-11-04

The review of 0.28.0 against every problem found since 0.24.0: seven regressions and holes, five of them brought in
by 0.27.0 and 0.28.0.

- **A light run never waits on an empty lane.** Refused by what the heavy runs leave - memory unreadable, a little
  short of its peak, behind a big light run - it still goes by count and arrival, as any run did.
- **Waiters woken by journal writes no longer read the machine each time.** A wake decides on the journal with the
  last look; the process table, CPU samples and `gh` are asked once a poll, so a stream of light runs no longer
  multiplies the load 0.24.2 removed, nor the GitHub API calls.
- **`rig share` and `rig unshare` are the person's moves to the guard,** refused to a Claude tool call however spelled,
  wrapped or built into an argv - the hole 0.26.2 closed for `approve` and `rig open`. `share` is a common word, so
  in code that names flotilla a `share` inside a longer string asks the person rather than being refused.
- **A waiting rig run of a project the person unshared leaves the line,** instead of starting on the session's machine
  hours later.
- **The guard asks about two kinds of code it passed:** a line of nothing but options that carries code
  (`node --eval=...`) and code fed through a process substitution. An attempt to stop it asking about a script's or a
  module's arguments that name flotilla (`python -m pytest -k flotilla`) was withdrawn in review: three rounds found
  ways code handed as text would pass as such arguments, and the guard asks about those lines as before.
- **A second Ctrl-C during a stopped rig run's cleanup is held off and says so,** and the cleanup's ssh calls run
  outside the terminal's reach, so its `--get`, drop and record finish.
- **A heavy waiter is told only what it waits for;** `flotilla lane` says `lane_capacity` counts heavy runs; a wake
  never pushes the next look at the machine back; one count of cores for the grant and for what a waiter is told.

## 0.28.0 - 2026-11-04

The lane: one heavy run, light runs beside it (the person's option B; alpha items 13 and 16, gamma's
lane report; design `docs/specs/2026-11-04-lane-light-runs-design.md`).

- **Light runs take what the heavy run leaves.** A run measured at most 60 s and 2 cores, with a known peak, is light:
  it starts beside whatever holds the lane when its cores fit what is left of 1.5 x the machine's cores
  (`lane_cpu_factor`) and its peak fits the memory left after every holder's peak, and it takes no place.
  `lane_capacity` now counts heavy runs only, so at capacity 1 a one-file test no longer waits behind an 11-minute
  receipt, and two receipts still never choke each other. A run never measured is heavy. While a seat of an older
  flotilla waits, the lane counts as before (rule 3).
- **An expired wait keeps its place** when the same session books the same command again within 10 minutes.
- **A waiter is handed the lane within a second** of a release instead of at its next 15-second look.
- **`flotilla lane`** shows the budget, marks each run light or heavy, says what a light waiter lacks, and when each
  heavy waiter starts by estimates.
- **`rig run --exclusive` is described for what it is:** a run whose result is a measurement in real time (fps, frame
  timing, audio capture, a benchmark); tests, builds and frames rendered one by one share the machine (posts main 12,
  minor 10).

## 0.27.0 - 2026-11-03

The rig queue, part A: runs that keep apart, a line that moves itself (alpha items 3, 4, 6 and 12; design
`docs/specs/2026-11-03-rig-queue-design.md`).

- **Exclusive runs.** `rig run --exclusive` runs alone on its machine: it starts only on an empty one, nothing starts
  beside it, and while it waits every later run waits too. `[rig] exclusive = true` makes every run of a project
  exclusive; `--shared` overrides it. Runs that measure frames, fps or sound no longer skew each other.
- **A rig run stands in line for the whole session.** `--wait` defaults to the session's end instead of 900 s, so a
  seat calls `rig run` once in the background and it starts by itself when its turn comes. While it waits it says
  its place, the run ahead of it and, by estimates, when it starts and ends; a run that would end after the session
  is told so before it starts.
- **`flotilla rig` shows the line:** waiting runs in order with their place, exclusive or shared, expected start, and
  a mark on a run that does not fit the session; running runs with their estimate.
- **A watch item when the handover breaks:** a machine idle two minutes while runs of its session wait.
- **A stopped run brings back its `--get` paths** (at most 120 s), instead of losing what it made.
- **A machine draining from a closed session stops counting against the machine ceiling once the service took its
  destroy,** so the next session's first run is not refused for 15 minutes. For one reaper pass two machines may be
  billed, one of them already told to die.
- Posts: seats queue through `rig run` and never ask the orchestrator for a turn; the orchestrator sends no "go" for
  the rig (main 11, minor 9, orchestrator 27).

## 0.26.2 - 2026-11-03

Two holes in what only the person may do.

- **A move only the person makes, wrapped in code, is refused.** `bash -c '... work approve ...'`, `sh -c`,
  `python3 -c`, a pipe into a shell, a heredoc or a here-string ran approve, rig enable/disable/open/close/allow-image
  or attention from a Claude tool call in the person's own session. They are refused now, like the plain line, under
  any option spelling: the orchestrator hands the person the line and never runs it. A command line's code that runs
  flotilla but whose move the guard cannot read, or a person's move through a program it cannot name, asks the
  person in Claude Code's confirmation, in auto mode too. Paths and names that merely contain "flotilla", and the
  word "approve" alone, are left alone. What the guards still do not
  read - a script the session writes and runs - is named in `flotilla guard --help`.
- **The approval check reads origin's profile.** A push to trunk where the person authorizes merges asked the ledger
  with the profile at the local `origin/<trunk>`, which a seat can repoint at a profile whose `approve_paths` miss
  its work; it reads the revision origin names, as the rest of the push guard does.
- The orchestrator template is version 26.

## 0.26.1 - 2026-11-03

The lane journal stops growing without end.

- **Past 2 MB the lane journal is compacted.** It keeps every live booking and every booking of the last day as
  written, and each other ended booking an estimate reads as one record holding what estimates read; a step no
  estimate can read yet, last seen over a week ago, is not kept. The rest goes to
  `<state>/lane/archive/<YYYY-MM>.jsonl.gz`, written before the journal is replaced. On the field journal of
  2026-11-03: 8.35 MB to 1.63 MB, the first booking after the update paying about a second once, every usable
  estimate unchanged. A journal already over the limit is compacted by the first booking a 0.26.1 seat makes.
- **A booking's number is past the highest taken.** Seats on a flotilla before 0.26.1 number a booking by counting
  them, which a compacted journal makes unsafe: update every fleet on a machine together.

## 0.26.0 - 2026-11-03

What waits on the person reaches the person. On one field fleet 144 questions and approvals waited on the person
over twelve days; the prompt hook folded them into "standing item(s), said before" at the very moment the person
typed, and 104 were never named to them again.

- **One queue for the person, read from the ledger every time.** `flotilla inbox` lists everything that waits on
  you - a yes to ship, a check only you can make, a question, an approval, a pull request only you merge, a
  permission question, a rig request, a session waiting in its own window, and what was put off - grouped, numbered
  to answer by, aged, with when flotilla first showed each to you or "never shown". Nothing but a ledger move takes
  an entry out.
- **A line on your own screen, past the model.** When you type in a session of the project, flotilla shows
  `flotilla: N wait on you (...)` as the hook's system message, which the model neither sees nor can withhold
  (measured on Claude Code 2.1.317); once per project, when what waits changes, and again when you come back after
  an hour away. It counts as shown only when the transcript says a person typed that prompt: a scheduled firing, a
  subagent's report or a background seat's launch shows it without spending it. The orchestrator gets the same count on every prompt, never folded, and is told to answer your
  status questions from `flotilla inbox`.
- **How you are asked is yours alone.** `flotilla attention digest [--every MIN]` collects the line into one per
  period (30 minutes by default) and still shows at once what holds the fleet up; `all` is the default. A tool
  call and a background session are refused.
- **Putting off is a move, and stays visible.** `flotilla work hold <branch> --until "the person"` now takes any open
  row that waits on you - a judge's check on a shipped row, a question on a claimed one - and the inbox lists it as
  put off with its why. A hold's meaning for the batch and the reading queue is unchanged.
- **`flotilla watch --once` counts apart** what waits on the person, moves nobody can make, and gone sessions.
- What counts as shown is flotilla's own display: the line in the person's interactive session, and the listing run
  from a terminal outside every session. Inside a session a model's Bash call and the person's `!` cannot be told
  apart (measured), so neither records it.
- The orchestrator template is version 25.

## 0.25.0 - 2026-11-02

Two projects on one machine need not wait on each other any more, by the person's choice.

- **A fair lane, the person's choice per machine.** `lane_share = "fair"` in `machine.toml` gives a freed slot to the
  oldest waiter of the project holding the fewest slots and served least recently in the last day; within a project
  the order is unchanged, and with one project waiting it is first come, first served. Seats on older flotillas keep
  their place in line and a newer seat never yields to one of them; a chosen waiter its own project's checks hold
  back is passed over after about 30 s.
  `flotilla lane` shows the mode, each project's turn and who goes first, and each admission records its path.
- **A rig session serves the projects the person shares it with.** It starts with the project that asked for it;
  `flotilla rig share` and `rig unshare` are the person's moves. Another project's run, `rig up` or `rig down` is
  refused before anything is spent, with the line its orchestrator relays. `flotilla rig` shows each project's share
  of the spend and the machines' idle time.
- **A stopped rig run is recorded as stopped even when the signal lands as the lease renewer starts** - the cause of a
  verdict CI lost twice in October.
- The orchestrator template is version 23.

## 0.24.2 - 2026-11-02

Two checks that narrowed silently, and the lane's cost to the machine it guards.

- **A waiting lane run no longer burns CPU on the journal.** Each poll read and folded the whole lane journal about
  five times, and the journal only grows: 28 waiters held about 3 of 8 cores on one field machine. A waiter now
  parses only the lines appended since its last read - about 0.03 s on a 25 000-line journal, where a read cost
  0.9 s of CPU, the rest being a hash that notices a journal edited in place - and plain text is no longer walked
  character by character. What anyone is shown is unchanged.
- **A branch that adds a test tier is receipted with it.** A receipt runs trunk's tiers plus every tier the
  revision's own profile adds since it was cut from trunk; the hand, the push guard, the gate and the sender's brief
  ask for the same, naming a tier that did not run. A tier trunk names keeps trunk's command; a revision whose
  profile does not parse, or holds `tests` of the wrong shape, gets no green receipt. While seats on 0.24.1 and 0.24.2
  share a repository, a branch that adds a tier has each version re-run the other's receipt: both refuse, neither
  passes a receipt that lacks the tier.
- **A tree profile that does not parse no longer turns the guards off.** They follow trunk's rules, trunk named by
  origin's default branch (or `main`, said so), and a command that passes is told the file is broken.

## 0.24.1 - 2026-11-02

Fixes two field fleets asked for, each of which cost them hours.

- **A lane capacity change reaches the runs already waiting.** Raising `lane_capacity` used to reach only runs that
  queued afterwards; every waiter now reads it on each poll. Lowering it never stops a run that holds a slot.
- **`flotilla lane` says who really holds the slots.** An unbooked run computing takes a slot, so it is listed under
  `held:` with its pid, command and directory instead of `held: nobody`; each waiter's line ends with why it waits;
  every unbooked run is listed under `machine:`; a booking whose process is gone is swept when the lane is shown.
- **Every `--requires` is kept.** `--requires a b --requires c` used to keep only `c`; `work claim`, `tree cut` and
  `tree switch` now keep all of them (and `--after` the same), and `work show` prints them.
- **`flotilla work requires <branch> --add/--drop <row> --why`** changes what a row builds on, on the record and
  without a re-cut - the owner's move, or the orchestrator's. A drop is refused while the tip still carries commits of
  that row that are not on trunk. The orchestrator template is version 22.
- **A wait on a short name finds the live session.** `--on "orchestrator 4"` is recorded as the one live session whose
  name ends with it; several matches, or a name the ledger knows that is no longer alive, are refused with the live
  names. Free words stay as written; a census that cannot be asked records the name unchecked.

## 0.24.0 - 2026-11-01

- **The collector runs without being asked.** `ship`, `release`, `reconcile` and a helper's `done` say the
  collector's next pass is due; the orchestrator's watch names it (`collector`), and the orchestrator runs
  `flotilla fleet clean --daily`, at least once a day. A pass that is not due does nothing.
- **A seat whose session died stops holding its tree.** Seen gone on two looks at least ten minutes apart, and not
  while it is still launching, with nothing working in the tree it is retired as `flotilla fleet retire` would; a
  session listed again is left alone, never stopped. When a process still works there - a dev server left running -
  you are asked stop or keep, with each process's age, CPU since the last look, memory and an assessment of whether it
  is still needed; stop reaches only the processes you were shown. A zombie holds nothing and does not count. A
  machine that does not show processes (macOS) asks retire or keep. `/flotilla:doctor` names dead seats.
- **A low disk is handled before it is full.** Under the smaller of 10 % and 20 GB free, the daily pass removes
  what an install makes again (`node_modules`, `.venv`, `dist`...) from idle trees - never from a tree a live
  session, a process or a day's git activity holds, never a folder holding a repository or one only your own
  excludes ignore. Under 2 GB no new session, helper or lane run starts, `--anyway` included; the watch says so
  (`disk`). A live session whose tree piles up more than 1 GB of ignored outputs gets one letter a day.
- **Released work's branch is put to you.** Commits on no trunk are parked and the branch deleted on your `park`,
  with the command that brings it back; `keep` leaves it.
- **The archive keeps a month.** Three days before an entry's month ends you are asked whether its media may go; a yes
  removes exactly the files shown, and only when you carry it out with `/flotilla:gc` in your own session once the day
  named has come: the daily pass runs in the background and only says a yes is ready. Three unanswered days keep
  everything another month, unless the disk is low. Scripts, logs, notes and parked commits never expire;
  `flotilla gc restore` names an expired file instead of failing.
- The collector's own `git status` no longer rewrites a tree's index, and a recorded answer is carried out only
  when its question offered it.

## 0.23.3 - 2026-10-29

- **Pin the release your project runs.** The install in the README followed flotilla's default branch, so every
  update brought whatever was there, into hooks that run in all your project's sessions. The README now shows how
  to pin a release tag and how to move the pin. `/flotilla:doctor` says which release the project's marketplace
  follows, and warns when the machine follows another: a machine keeps one marketplace of a name, and after another
  project's `marketplace add` without a pin, `claude plugin update` in a pinned project was measured taking the
  default branch.

## 0.23.2 - 2026-10-29

- **You are told when a session runs another copy of flotilla than the project installed.** With flotilla installed
  both for your user and for a project, Claude Code was seen loading the user's copy - gamma on 0.23.1
  ran 0.21.0, and nothing said so. `/flotilla:doctor` and a session's fresh start, before onboarding too, now name
  the copy that runs, the project's, and which install to bring up: the project's when the user's is newer, the
  user's when it is older, and either one to remove when the two cannot be ordered. A session started below the
  project's root is told so. Only the copy that runs can say any of this: a user install older than 0.23.2 stays
  silent until it is brought to 0.23.2 or newer.
  `flotilla rig`'s advice to install for the user names that cost.

## 0.23.1 - 2026-10-29

- **Your own words are read back to you before anything is done.** The collector's answers are a file any session
  can write, so an answer in your own words could have been planted by a background session and carried out by your
  session with your rights. `/flotilla:gc` now reads each one back to you word for word and acts only on your yes;
  `flotilla gc forget <key>` drops words that are not yours, and the piece is asked again.

## 0.23.0 - 2026-10-28

- **Leftovers are settled, not just kept (garbage collection, stage 2).** A file with a byte-identical copy that
  stays - in the main checkout, in a store you declare under `[gc] stores`, in the archive, in a commit a ref still
  reaches - lets its tree go. Small unique outputs (`[gc] archive_tree_mb`, 100; `[gc] archive_pass_mb`, 500) move to
  `<project>-gc-archive/` while the tree is removed, and the report tells you after, with `flotilla gc restore`;
  identical files from many trees are stored once, and the report keeps space freed apart from space moved.
- **You answer the rest once per piece of work.** Uncommitted work, files only your own excludes ignore, larger
  outputs, a nested repository or a commit no ref holds wait for `/flotilla:gc`: one question per piece of work across
  its trees - archive and remove, junk, keep, or your own words - with "accept all as proposed" for the archive.
  `flotilla gc apply` carries out exactly what you answered and nothing that moved since you were shown it.
  `answer`, `apply` and `restore` are yours: a background session is refused. Orchestrator template 20 sends you
  there instead of answering for you.
- **A guard against removing the fleet's work by hand.** A session's `git worktree remove` of a seat tree,
  `git worktree prune`, forced `git branch` deletion of a fleet branch, deletion of a parked ref or `rm -r` of a seat
  tree, of anything inside another session's tree or of the archive is refused. Inside its own seat's tree, named by
  the ledger row that carries its session id, `rm -rf dist` still works; a `cd` does not make another tree its own.
- Not yet: the dead-session and daily passes, the archive's lifetime, a low disk (stage 3).

## 0.22.0 - 2026-10-27

- **Finished sessions clean up after themselves (garbage collection, stage 1).** A tree goes when it holds nothing
  that exists nowhere else, and its branch is judged on its own: a clean tree of a seat that died on an unlanded
  branch goes, the branch keeps the commits. Every ref holds a commit - tags, the remote's branches, your own
  `refs/attic/*`. Commits only a reflog reaches are parked under `refs/flotilla/parked/` (they never expire) instead
  of keeping the tree. A branch has landed on origin's trunk, on the local trunk in local flow, or on a long-lived
  line you declare under `[gc] trunks`; the sender's batch branches are recognised by the ledger's merge record,
  never by their name; branches on origin are listed, never deleted. An ignored directory is judged by what is in
  it (a folder holding only `__pycache__` no longer keeps a tree); `[gc] regenerable` adds names; Claude Code's
  runtime state under `.claude/` is regenerable, granted permissions are not. A tree is removed under the ledger's
  lock, judged again first; a submodule, a process working in the tree or an operation in progress keeps it.
- **The orchestrator cleans, you never do.** `fleet down` ends with one cleaning pass and its report - what was
  removed, parked and kept, one line per reason. The orchestrator runs it when you ask to stand the fleet down, and
  once more as its own last step before it closes (orchestrator template 19). `flotilla fleet clean` stays as the
  manual sweep.
- Not yet: the archive for unique ignored files, questions to you with recorded answers, the dead-session and
  daily passes, a low disk (stages 2 and 3 of the design). Until then what is not plainly garbage stays, named.

## 0.21.0 - 2026-10-27

- **Your yes is asked only of code.** Where you authorize merges, `approve_paths` under `[flow]` - gitignore-like,
  `!` excludes - narrows it to work touching those paths: `queue` refuses such work without your `approve` and names
  the files, the brief marks which rows ship without your yes, and the push guard counts unapproved work off the
  paths. Every commit of the work counts, not only the net diff; work on `.flotilla/` always waits for you.
  Onboarding offers "a human, for code": everything waits for you but what it finds plainly not code - docs, tests,
  data and assets, text and media - so a directory added later is yours too; CI, hooks, manifests and build files
  always wait.
- **A wait is not a fault.** Work waiting on other work - a dependency not delivered, a part whose whole has not
  shipped - prints `not yet` and says nothing is wrong, instead of a refusal that told the session to report it. A
  guard that cannot read a command says it is a guard; the skill lists what is not a fault, Claude Code's own
  behaviour included.
- **Landing no longer stops on a binary diff.** A file git diffs as text but whose bytes are not UTF-8 (a float16
  table) crashed the batch accounting for every row; diffs and patch ids now travel as bytes, and command output is
  read with replacement.
- **An order behind released work no longer waits for ever.** A row going after a released row is queued; a released
  row settled by delivered work stands for it; work built on released work is refused with the way out.
- **Moves that were missing.** A reader takes back its own acceptance before the queue (`fix` from `accepted`); a judge
  records a walk the person reversed as a break (`broke` from `walked`); a refused `close` or `hand` names `release` or
  `moved --tip`.
- **Adopt frees the gone owner's tree**, as release does, so the heir can switch to the branch.
- **Rig:** `open` passes a session already past its end; `--get` of a type that never comes back is refused before a
  machine is rented, naming `[rig] get_types`.
- **Smaller:** a tree switch held up by untracked files names them and suggests `.gitignore`; a session in a seat's
  tree that holds no post is named as the subagent or fork it most often is.

## 0.20.0 - 2026-10-20

- **Organize: the work already here is taken in.** `/flotilla:organize`, run by onboarding before and after
  publishing and on its own at any time, walks what was made before flotilla - open pull requests, chains and native
  GitHub stacks of them, branches, commits on your local trunk, commits riding beside the profile on onboarding's
  branch, uncommitted edits - and asks you about each piece of your own: take it in, ignore it, or your own words.
  Other people's and other AIs' work is listed and never touched unless you name it. A chain is asked about once:
  separate works, one work in parts, one work whole, or Claude works it out and proposes one, with no answer
  recommended. Nothing leaves the ledger but through `flotilla organize apply`, from your recorded answer; a dismissed
  or timed-out question changes nothing, and an item that moved since you were asked is asked again.
- **Taken-in work is reviewed like any other.** A new person-class move, take-in, opens the row as work in progress
  under `(taken in)`, pinned to the post its review follows, with the adoption point where accounting starts and the
  retarget and closes your answer authorized; the orchestrator gives it to a seat. `queue` retargets its pull request
  to trunk itself, and refuses one whose base is not on origin's trunk (a restack) or that GitHub holds in a native
  stack; `ship` closes the lower pull requests the row records.
- **A native stack is unstacked before it is taken in**, through GitHub's REST endpoint (no extension needed), and
  read back: a member GitHub leaves stacked stops it, said by number. Measured on a scratch repository: a stack
  member can be neither retargeted nor merged with `gh pr merge`.
- **Nothing is lost on the way.** Uncommitted edits are split into branches only by a plan you confirmed: everything
  is kept first under `refs/flotilla/kept/<sha>` (untracked files included), each branch is committed with the
  repository's hooks in a tree of its own and compared byte for byte before anything leaves the tree, and secrets are
  never committed (betterleaks or gitleaks when installed, high-signal patterns otherwise). Dropping commits or
  deleting a branch is kept under `refs/flotilla/dropped/<sha>` and left to you to type after `!`.
- **Publish takes a profile already committed**, by fast-forwarding trunk - the shape a half-finished onboarding
  leaves - and the commits beside it you named; any other commit ahead of origin is still refused. The 0.19.0 warning
  about pull requests outside the ledger is replaced by organize.
- **`gh pr merge` into a base other than trunk is refused** by the push guard: with no retarget such a merge lands
  the work in the lower branch.
- **A guard keeps sessions' hands off tracked pull requests**: `gh pr close`, `gh pr edit --base`, REST and GraphQL
  writes to them, and `gh stack` are refused from a session; a word the shell expands is refused as not told.
- The sender and orchestrator post templates gain one line each (versions 10 and 18). README, the user manual (four
  troubleshooting rows) and both skills say all of this.

## 0.19.0 - 2026-10-19

- **Onboarding says who merges, not only who approves.** The plain words before the yes now name the session that
  runs the merge - of the fleet's seats only the sender runs `gh pr merge` or pushes to trunk, the orchestrator never
  does, and whether the push guard holds them to it - and, where you merge pull requests yourself, that no session
  merges them.
- **It says whom the guards judge.** Every Claude Code session that has flotilla on and works in the repository, your
  own interactive one included, even one that holds no post: with the push guard on, its pushes to trunk or a tag,
  `gh pr create` and `gh pr merge` need a green push receipt, and where you authorize merges a push to trunk and
  `gh pr merge` also need your approval of the work's ledger row - so work no row carries you merge yourself after
  `!`. What you type after `!` is not asked; the `pre-push` hook, where installed, asks your own git pushes.
- **Open pull requests made outside the ledger are named.** Where a session merges pull requests and the push guard is
  on, `onboard write` names the open pull requests on GitHub that no open ledger row knows before the yes, and
  `onboard publish` again once the rules are on trunk, with the ways out: merge them first, have a builder claim the
  branch, or merge it yourself with `!`. A warning, not a refusal; a `gh` that cannot answer is said. Titles are cut
  short and marked as their authors' words; a fork's pull request, a branch named like trunk, or a branch name a
  shell would read gets no suggested command.
- **The onboarding's own pull request.** Until origin's trunk carries a profile the guards judge by the tree's own,
  so a pull request with `.flotilla/` needs a push receipt - and where you authorize merges, no session can merge it,
  since your approval cannot be asked yet: `publish` and the docs now say to merge it yourself. README, the user
  manual (with three troubleshooting rows) and the onboard skill say all of this.

## 0.18.0 - 2026-10-18

- **A post can say how hard its seats think.** `effort:` in a post's header - `low`, `medium`, `high`, `xhigh` or
  `max` - starts its seats with `claude --effort` at that level. Onboarding asks once: Claude Code's default, the
  reviewer at max, every post at high, or your own `post=level` pairs; the answer goes to the profile as
  `[fleet.effort]`, one level per post, and a post's own `effort` wins. The templates name none, so nothing changes
  until you set one. Claude Code runs an unknown level at its default with a warning nobody sees, so flotilla checks
  it: a post naming one does not load, and an unknown level or a key naming no post in `[fleet.effort]` refuses the
  spawn before any seat is raised. `spawn --dry-run` shows each seat's level.
- **A spawn that the launch would refuse raises nothing.** A post asking for a permission mode wider than the
  profile's was refused at its own launch, after the seats before it were already up; spawn and `helper raise` now
  ask every launch check first.

## 0.17.0 - 2026-10-16

- **A stuck builder gets help in a set form.** The main and minor posts say when a session counts as stuck on a
  technical problem - one goal has not given way to three different approaches, or 45 minutes brought no new result
  from a probe - and what it does then: marks its row `wait --on "consult"`, writes down the facts (commands and their
  output, no guesses), and raises two in-session subagents that get the facts and its tree and none of its guesses -
  an expert with up to three explanations, each with a probe, and a researcher who names the failure. It runs the
  probes itself, names the explanation that held in the fix's commit message, and after two rounds without one takes
  the question to the person through the orchestrator. The move stays the builder's under a `consult` mark: the stop
  guard does not let it stop with nothing in flight, and the orchestrator's watch calls it a dropped ball if it sits
  idle. The posts also say which signs a reason in a flotilla command may hold - any other, a question mark too,
  makes the call a permission question for the person. Post templates main v10, minor v8 and orchestrator v17:
  compare your project's posts with them.

## 0.16.2 - 2026-10-16

- **A ceiling you set to something unusable says so.** `rig_max_hours = inf` in `machine.toml` reads as the
  default 8 hours, as any value that is not a positive finite number does - and `rig open --hours 10` then refused
  with "over the 8-hour ceiling (machine.toml rig_max_hours)", pointing at a file that says inf. The refusal now
  says the key is not a usable number and the default applies, and `flotilla rig` lists every such key under its
  ceilings. A key left out is the default by choice and is not listed.
- **A very high hours ceiling no longer crashes `rig open`.** With `rig_max_hours` set high, `--hours 1e8` passed
  the ceiling and the session's end fell past year 9999 (`--hours 1e11` past what a time span holds); `rig open`
  died with a traceback. East of UTC an end in the last hours of 9999 was even written first, and `flotilla rig`
  crashed showing it until the session was closed. `rig open` now refuses an end within a day of the last date
  the journal can write.

## 0.16.1 - 2026-10-15

- **A stopped lane run stops all of it.** Past its ceiling, or on `flotilla lane stop`, the lane sent SIGTERM to
  the run's group and waited for its first process only. A shell script dies on SIGTERM at once, so nothing was
  killed after it, and a process inside that held SIGTERM - a test runner writing to a file - kept computing after
  the lane said the run was stopped; the next run then waited behind it as a foreign run. The lane now waits until
  the whole group is gone and kills what is left after 5 s - and returns only once that is done, where the
  ceiling's stop ran in a thread `lane run` exited without. A `lane stop` that came while the lane waited for a
  command that had closed its output stopped nothing; it now stops the group too, and a second signal during the
  5 s kills what is left at once.
- **A rented machine's run counts only its own machine's runs as neighbours.** A run's GPU figure is marked shared
  when another run is on the machine. Any tagged process on the host counted, which on a rented machine is right,
  but two test suites side by side on one computer saw each other's runs.
- **The test suite no longer swallows SIGTERM**, and a killed rig run whose verdict goes missing in CI now shows
  its own output in the failure (it went missing twice on ubuntu with Python 3.13 and could not be reproduced).

## 0.16.0 - 2026-10-15

- **The hours and budget in the line you paste are yours to set.** When a seat asks for a machine and no session
  is open, the orchestrator hands you `! flotilla rig open --hours 2 --budget 1 --for rN`; the 2 and the 1 were
  written into the code in three places. They are now `rig_default_hours` and `rig_default_budget` in
  `machine.toml`, kept when the machine is measured again, and one function writes the line for all three. The
  suggested hours never go above `rig_max_hours`, and the numbers read back exactly as set, so the line is never
  refused by the ceiling it came from. `rig open` still takes `--hours` and `--budget` from you every time: the
  suggestion fills in the line, it opens nothing.
- **A ceiling or suggestion that is not a positive finite number reads as its default.** TOML spells infinity
  `inf`: `rig_max_hours = inf` was taken as written, so no session was ever too long, and `rig_max_hourly = inf`
  refused every machine with a misleading "would pass 90 % of its budget" (`rig_max_machines = inf` already read
  as 1). Both now read as their defaults, 8 hours and 0.60 $. An integer too large for a float, which TOML also
  allows, made every reader of the settings fail - the orchestrator's attention list among them; it reads as its
  default too.

## 0.15.0 - 2026-10-14

From a field report on alpha (flotilla 0.10.2, 2026-10-14): two runs a minute apart failed on the same stale vast
offer, each leaving a failed machine that held the one-machine ceiling; a run told to wait 900 s was refused in 0 s;
and `flotilla rig` called the reaper silent while cron was firing.

- **A stale offer is passed over.** `rig up` and `rig run` took the cheapest offer and nothing else: when vast
  answered that it no longer rents it ("no_such_ask ... is not available") while its search still listed it, every
  run failed the same way until vast dropped it. Now the next offer is tried, up to five, all within the same
  ceilings, and the refusal says how many were tried. Any other failure is refused at once as before: it may come
  after vast made the machine, and a second try could pay for two.
- **A try that rented nothing frees the machine ceiling at once.** A machine refused for no offer, or for offers
  that were all gone, was left failed until the next reaper pass, holding the one-machine ceiling; vast never made
  it, so it now leaves at once. A failure that may have made a machine still waits for the reaper to look for it.
- **`rig run --wait` waits for an offer too.** It waited only for room on a machine, so an empty market came back
  in 0 s. Now it asks the market again every minute until its `--wait`, says so while it waits, never tries again
  an offer it found gone, and is refused (exit 2) "no offer within the ceilings within --wait" if nothing turned
  up; a run whose last wait was for room still ends "no room within --wait" (exit 3). Both name the seconds waited,
  which the last line's own count leaves out. Nothing is spent while it waits.
- **The reaper is no longer called silent just after it was armed again.** With nothing to guard it removes its own
  crontab line - in the report, at 05:05, when the last session closed - and the evening's session put it back;
  until its first pass, `flotilla rig`, `flotilla doctor` and the fleet's attention list compared now with 05:05
  and asked whether cron was running. Silence is now counted from the later of the last pass and the opening of
  the session that needed the reaper again; a mark from a clock that ran ahead counts for nothing.

## 0.14.0 - 2026-10-13

- **Only a post that may land pushes to trunk or a tag, or merges a pull request.** The sender was "the only
  session that writes trunk" in the README and in its post's instructions, but the push guard asked only for a
  green receipt: any seat holding one could push to trunk. Now a session that holds one of the project's posts
  lands - `git push` to trunk or a tag, `gh pr merge` - only if its post has the `land` move. A call answers to
  the session that made it and to every seat its process runs under, so a session a seat starts inside itself is
  judged as that seat. The refusal names the live sender the work goes to once it is handed over and accepted;
  with no live sender, the seat is told to tell the orchestrator, and the orchestrator to tell you. There is no
  override: you can still push with `!` or from a terminal, raise a sender (`flotilla spawn -s 1`) or have the
  work adopted. The `pre-push` hook asks the same of the background sessions a push hidden in a script runs
  under.
- Not judged by a post: a session that holds none of the project's posts (your own, another project's seat), and
  a project whose trunk carries no post that lands. **If your own Claude Code session leads the fleet as its
  orchestrator, a push the model types there is now refused; you push with `!`.** A push hidden in a script in
  your own session is not told apart from yours. Where the session census cannot be asked, a push that lands is
  closed until it can - at your terminal, `git push --no-verify` is your way through.
- **Fixed: an override could waive your approval of a merge.** Where you authorize merges
  (`merge_authorized_by = "human"`), `FLOTILLA_GATE_OVERRIDE="..." gh pr merge 5` - a merge no revision pins -
  was recorded as overridden and ran: the approval was never asked. Such a merge is now closed until it names
  `--match-head-commit`; so is a push whose tree could not be told, and one whose receipt check fell. For a seat
  whose post may not land, an override no longer opens any push or merge whose revision could not be told.
- A harmless word that is an option's value frees nothing: `gh pr merge 5 -b --help` and `-sb --help` are merges
  with a body of "--help", `git push -o -n origin main` and `--push-o -n` are pushes with an option of "-n",
  `gh pr create --title --dry-run` opens a pull request titled "--dry-run", and each is judged as what it is.
  `-sR o/r` and `-Ro/r` name a repository as `-R o/r` does; `git push -n --no-dry-run` and
  `gh pr create --dry-run --dry-run=false` are what they end as, not dry runs. A merge
  that names its pull request by URL from outside any project is refused rather than let through unjudged.
- A seat's merge made from a directory outside every project - however it names the repository, or without
  naming it - is asked for its post by the project the seat stands in: a merge has no second barrier. Only the
  post: that project's receipts and approval say nothing about work in another repository. Where that project's
  own rules cannot be read from origin, such a merge is closed, as a push to its trunk would be.
- A guard that fell before it could ask who calls - a git that timed out, a project file a seat wrote into a
  subdirectory - is judged like a door whose revision could not be told.
- **A post on origin's trunk that cannot be read now closes every push that lands, for everyone**, as a broken
  profile there already did: who may land is not guessed. You fix it from your terminal with
  `git push --no-verify`.
- `flotilla guard check` asks which seats the call runs under, as the hook does.

## 0.13.0 - 2026-10-10

- **The account's credit beside the local count** (rig design, section 5, promised since 0.9.0): `flotilla rig`
  shows the vast account's credit at the session's open and now, and how far it moved - for the whole account,
  so another machine on it or a top-up moves it too. It is read when the session opens and at the end of every
  reaper pass while a session is open or closing, with a 10-second limit and not at all when the account's listing
  failed in that pass. It decides nothing - the 90 % drain still runs on the local count - so nothing it does fails
  a pass, delays a session's close or becomes the reason a pass is shown failed. Only the number leaves the adapter
  (vast's answer also carries the account's own key, session and address); a key that may not read the account
  (401/403) is said, not an error.

## 0.12.0 - 2026-10-09

- **`flotilla rig down`**: a seat gives the session's idle machine back at once instead of after 15 idle minutes
  (the person's decision). One reaper pass destroys it; then only the provider's listing is asked, so a slow
  provider is never counted as failed destroys. It is refused while a run is on the machine or waits for one, within
  5 minutes of the machine coming up with no run on it, and within 5 minutes of another seat's run ending on it -
  checked under the journal's lock, like starting a run, so no run is handed a machine being given back. The
  session stays open; a `rig run` that needs a machine meanwhile waits for it to go and raises a new one.
- The main and minor posts tell seats to call it when their run has ended and they foresee no rig run of theirs in
  the next five minutes.

## 0.11.1 - 2026-10-09

- 0.11.0 did not import on Python 3.11: an f-string in the packing broke a line inside its braces, which only 3.12
  allows. Found by CI on 0.11.0; the module now compiles on 3.11 to 3.13.

## 0.11.0 - 2026-10-09

Rig stage 2c: runs on a rented machine are packed by estimates (the person's decisions of 2026-10-07 and 2026-10-09).
- **Estimates** come from the runs of the same command measured on rig machines before (the lane's signature ladder,
  never the project-wide step): median duration of green runs, maxima of cores, memory and GPU memory. A command
  never measured takes 4 cores, 2 GB of memory and 2 GB of GPU memory. GPU memory measured beside another run may
  raise an estimate, never lower it.
- **Fit:** memory and GPU memory bind from the first run; cores bind past two runs (the floor of two stays: CPU
  over-commit only slows runs). Margins as before: 2 GB of memory, 1 GB of GPU memory.
- **Order:** the longest run that fits goes first, short ones fill the rest; a run waiting 10 minutes is senior and
  later runs leave it the room it needs (the whole machine, if it is bigger than the machine); a run bigger than the
  machine runs alone once it is empty.
- **The live readings stay** as the second barrier past two runs, now counting reclaimable page cache as free.
- **The machine's size is its container's:** the cgroup's memory limit and CPU quota (v1 and v2), not the host's;
  a GPU whose NVML reports no memory is treated as no GPU, and a machine without `nvidia-smi` measures no GPU.
- **Every waiting `rig run` tries;** only the one the estimates pick reads the machine. A waiting run says why it
  waits, and `flotilla rig` shows each waiting run's reason, estimate and seniority.
- Runs finished before 0.11.0 teach estimates too (a run's end is taken from its first `done` record).
- **The posts say who gives a machine back:** a seat never releases a machine or closes the rig session - a
  machine with no run for 15 minutes goes back on its own, and only the person ends a session sooner
  (`flotilla rig close`). The orchestrator brings that line when the person wants the rig closed.

## 0.10.5 - 2026-10-09

- A `rig run` signalled in the instant between taking its machine and knowing its paths on it ended with no verdict
  in the journal (its cleanup tripped on the missing paths). The paths are now known first, and the cleanup asks
  for both. Found by CI on 0.10.4, reproduced by a test.
- Tests no longer see this machine's own runs as the lane's foreign runs. A test that took its isolated lane read
  the real process table, so a full suite under `flotilla lane run` waited on any pytest queued behind it - which
  waited on the suite. Measured on 2026-10-09: the suite resumed the second the queued run was stopped.

## 0.10.4 - 2026-10-09

From the alpha fleet's field use of 0.10.2:
- **`flotilla rig run --max S`**: one run's ceiling in seconds, at most the profile's `[rig] max_run_seconds`.
- **`flotilla rig stop jN`**: a seat stops its own run (the person may stop any). Its `rig run` ends it on the machine
  and records it `stopped`; when that process is already gone, the run is stopped on the machine through its own
  status files and recorded. A machine that cannot be reached leaves the run `gone`, for the next run there to end,
  and exits 1; a `rig run` still cleaning up after 90 s is left to record its own verdict. Whose run it is comes from
  the census: outside any listed session `--as` proves nothing, and only the person may stop.
- The hang alpha reported (a script's background vite holding ssh's channel until the 30-minute ceiling) was fixed
  in 0.10.3.

## 0.10.3 - 2026-10-08

- **A run's measurements are right for 0.11.0's packing** (live check 2 read cores 0.22 and GPU memory 0 for a
  browser run): CPU now counts helpers that left the run's group; GPU memory is the machine's peak against its start,
  and is not kept as the run's own when another run was on the machine.
- **What a run left running ends with it**: a server or a browser the command leaves behind no longer holds ssh's
  channel open until the ceiling.
- A gone run is stopped on its machine once, then marked swept; the sampler ends with its run however the run ends;
  a `--get` placement that fails midway puts every old path back; a staged rename names both files; a `--put`
  directory covers the changed files under it that exist (a file deleted under it is still refused: the machine would
  keep it from the revision); CPU is read right for processes whose name holds spaces (Firefox's `Web Content`).

## 0.10.2 - 2026-10-08

- **`rig run --get` brings back only artifact types** (the person's decision): images, video, sound, `json`, `csv`,
  `tsv`, `txt`, `log`, `md`, `pdf`. Any other file - code, a config, a file with no extension - stays on the machine
  and is named in the output; a project adds its own types with `[rig] get_types`. A list of names that tools run can
  never be whole, and the files in what comes back are written by the command and everything it installed, not only
  by the host.

## 0.10.1 - 2026-10-08

From a security review of the pushed 0.10.0:
- **What `rig run --get` brings back is checked harder:** a member named as a file tools run by name alone
  (`conftest.py`, `*.pth`, `sitecustomize.py`, `usercustomize.py`, `.npmrc`, `.yarnrc`, `.yarnrc.yml`,
  `.pnpmfile.cjs`) is refused; no file comes back executable; the archive must be plain tar (a compressed one could
  unfold past the 500 MB cap), at most 100 000 members, and no sparse file.

## 0.10.0 - 2026-10-07

- **`flotilla rig run`: a command on a rented machine, its output, its exit code and its artifacts.** Several runs
  share a machine - two always, more when its memory, GPU memory and CPUs leave room - in a line per session. The
  revision travels once and is checked by sha256; each run has its own copy and its own setup with shared download
  caches; `--put` refuses secrets, symlinks and hard links, `--get` refuses tracked paths and places that run code;
  ssh reads none of the person's config. A broken connection is asked about, not assumed; a signal stops the run on the machine; every run renews
  the lease and the heartbeat, is measured there, and leaves its verdict and cost in the journal.
- The person guard reads a rig line with bash's quoting: a live `$(..)`, backtick or process substitution anywhere in
  it, or in an unquoted heredoc of any flotilla line, is refused; what follows `rig run`'s `--` is the remote command's data.
- **The default image is `mcr.microsoft.com/playwright:v1.64.0-noble` (Node 24)**: v1.48's Node 20.18 is too old for
  vite 8 (live check 2). Machines that already allowed the old image allow the new one once with
  `! flotilla rig allow-image mcr.microsoft.com/playwright:v1.64.0-noble`.
- **Existing projects:** posts `main` v7 and `minor` v5 say how seats call `rig run`; `flotilla doctor` names older
  copies.

## 0.9.0 - 2026-10-07

- **`flotilla rig`: a rented machine made, watched and given back.** The person opens a session with
  `rig open --hours --budget` and closes it with `rig close`; a seat that needs a machine outside one is refused and
  its request relayed by the orchestrator as a line carrying only the request's id (`--for rN`). `rig up` raises one
  machine in short calls that resume, from images the person allowed (`rig_images`, grown by `rig allow-image`), on
  vast datacenter hosts, within the session's budget. A watchdog on the machine asks the service to destroy it, or to stop
  it, a set time after our last heartbeat (nothing renews the heartbeat before `rig run`; it needs curl, node or
  python3 in the image). A machine is called ready only once the rig's ssh key is on it and vast
  reports it running, not merely intended to run. A live check on vast (the person's yes, about 0.05 $) measured the
  reaper and the watchdog destroying machines; the spec's section 12 has the numbers. The reaper also drains a machine the service stopped, no longer lists on two passes, or that
  took over 15 minutes to come up. `flotilla fleet` shows the session, the machines and loud lines first.
- From the final review of 0.8.0 and the branch's security reviews: the person guard reads the words bash hands
  flotilla (quotes, escapes, redirections and subshell parentheses resolved, measured against bash) and asks
  flotilla's own parser for the move; it refuses a glob or a variable in a command word, a brace that may expand into
  flotilla or its command, and, beside a program named through a variable, a glob that may be `rig`/`work` or any
  word built at run time next to a guarded move; crontab lines
  split on newlines only; the launcher's last resort keeps its line unless a service was listed; a reap that steps
  aside on the lock is not a miss.
- **Existing projects:** copy the new `orchestrator.md` (template v15) over `.flotilla/posts/orchestrator.md` on
  trunk; `flotilla doctor` names it.

## 0.8.0 - 2026-10-07

- **`flotilla rig`: the safeguards for rented machines, before any machine is rented.** Off by default; the person
  turns it on with `flotilla rig enable --provider <service>`, which a Claude tool call cannot run. Rental services
  are adapters with one contract and one test suite; vast.ai, over its REST API, is the first. A journal of sessions
  and machines whose moves are compare-and-set; a lease renewed only by the work; a reaper in the person's crontab
  (through a launcher in the state directory that survives plugin updates and, with flotilla removed, destroys this
  machine's labelled instances itself) that drains on an expired lease, 15 idle minutes, the session's end or 90 % of
  its budget, destroys only instances listed under the label flotilla gave them, believes "gone" only from a later
  listing, says STUCK after three passes, and is checked for silence by `flotilla rig` and `doctor`. Service answers
  are scrubbed of credentials. Renting and running come next.
## 0.7.17 - 2026-10-06

From a running fleet's notes:
- **`flotilla watch --wait` exits 0 when it wakes on news**, so Claude Code no longer shows each wake as a failed
  task; its first line says `attention (new):` or `nothing new`. `--once` keeps 0/1/2.
- **All the work of a gone session moves in one command**: `flotilla work adopt --from "<gone>" --to "<live>"`,
  naming any row it could not move. The empty-seats line says `flotilla spawn --fill` raises them again.
- **A release the person put off stays out of the batch**: `flotilla work hold <branch> --until "the person"` on an
  accepted branch keeps it out of `flotilla brief`, and `queue`/`land` refuse it until it is unheld.
- **A seat the census calls blocked, with no question in flotilla's queue, reads as idle.**
- **The orchestrator's prompt hook says what is new** and counts the standing items in one line, instead of
  repeating the whole list.
- **Existing projects:** copy the new `orchestrator.md` (template v14) over `.flotilla/posts/orchestrator.md` on
  trunk; `flotilla doctor` names it.

## 0.7.16 - 2026-10-05

- **The lane measures what it held but did not record**: a receipt's setup and its red and timed-out tiers count in
  how long it held the lane; a run stopped mid-way is recorded as killed with its time; a receipt run inside a
  `lane run` teaches its tiers' history; an estimate whose exact command never ran green takes its duration from a
  coarser match and says so.

## 0.7.15 - 2026-10-05

- **Every run in the lane is measured** - its time, peak memory (every process it started), the cores it used and
  how busy the machine was meanwhile - and `flotilla lane` shows each booking's estimate and where it comes from.
  Runs of one command are joined across seat trees and wrappers (`timeout`, `sh -c "cd X && ..."`, `env`). This is
  the first stage of admitting runs by a budget of cores and memory; admission itself is unchanged.
- **The lane's journal survives a bad line**: a hand-written entry of the wrong type no longer stops `flotilla lane`
  for every session, and a command's text is bounded.

## 0.7.14 - 2026-10-05

- **`flotilla fleet size` recommends a fleet for this machine and this backlog, and names the cap that set it.**
  Authors are the smallest of the backlog (ledger rows in flight, tasks the orchestrator names with `--tasks`, open
  GitHub issues when `[fleet.sizing] tracker = "github"`, open items in TODO files), memory, how many handovers the
  lane can verify in an hour, disk, and a ceiling of 12 seats (`max_seats` in `machine.toml`; a profile may only lower
  it). Reviewers follow the authors and the measured review time, never more than the authors. A signal that could
  not be read is named, never guessed. `flotilla spawn --recommended` raises it, less the posts already held, and
  `/flotilla:spawn` with no composition shows it and asks first.
- **Receipts record each tier's peak memory beside its time**, counting every process the tier starts - a browser in
  a process group of its own included.
- **Free memory is the room under a container's or systemd slice's memory limit** where that is smaller than the
  host's, for the sizing, spawn's seat check and the lane's floor alike.
- **The lane no longer waits on a browser an MCP server opened** - a session's tool, not a run with an end - and a
  torn `machine.toml` leaves it at one slot instead of failing every run. Re-measuring the machine keeps the
  `lane_capacity` and `max_seats` you set.

## 0.7.13 - 2026-10-04

- **A seat asking a permission question while the census is down is refused with the reason, not left hanging.**
  Spawn now keeps each seat's Claude Code session id on its post row, so the broker knows a seat without the census.
- **`flotilla doctor` names each post older than the template flotilla ships** under its name, with both versions
  and where the new text is.

## 0.7.12 - 2026-10-04

- **A refusal only you can lift reaches you with what to run.** A seat refused by auto mode's classifier or a
  permission rule sends the orchestrator the refusal's text and a proposal - the command, ready to paste with `!`,
  and the command that checks it worked. The orchestrator shows it as that session's proposal, says what it changes,
  and does not recommend one that widens a permission, disables a guard or skips a check; an approve still comes
  only from its own brief. **Existing projects:** copy the new `orchestrator.md` (template v13) over
  `.flotilla/posts/orchestrator.md` on trunk - post files are copied at onboarding and never overwritten.

## 0.7.11 - 2026-10-04

- **The lane no longer drops a live run when a CPU sample fails**, finds an older CI run still going behind newer
  ones, and reads a `queue_command` that is not text or not found as a lasting unknown instead of crashing or waiting.
- **The permission broker works where hard links are refused** (FUSE, SMB, exFAT): an answer is still written once.
  A pid of 0 is not read as alive, and staged files a killed process left are swept.
- **Two `flotilla spawn` at once raise one sender**: a one-copy post is checked again under the ledger's lock.

## 0.7.10 - 2026-10-04

Delivery says only what it asked:
- **GitHub that could not be asked is "not yet" (exit 3), not "refused".** A PR GitHub says does not exist is still
  refused; gh missing or hanging is "not yet" too.
- **A failed fetch is said, never "(fetched)"**, and a commit git cannot place is "could not tell", not "does not
  have".
- **A PR closed without merging names the legal moves**: release the row, claim the work again.
- **`flotilla work reconcile` exits by its worst line** - 2 for a refusal or a pushed row to `land`, 3 for one not
  proved yet - and takes the `--skip-event` it advises.
- **`flotilla receipt show` exits 1** when no purpose that has tiers holds a green receipt, and takes `--purpose`.
- **The brief holds back an accepted row whose branch git cannot find**, and names `git branch <b> origin/<b>` when
  only origin has it.
- **`vanished` no longer fires for work that reached trunk** (landed, shipped, walked, queued and on origin), where
  its advice would have dropped delivered work.

## 0.7.9 - 2026-10-04

- **`git switch -f` and `--discard-changes` meet the revert guard**, like `git checkout -f <branch>`: they drop
  every change to tracked files. A forced checkout is now read in every spelling git takes (`-qf`, `--for`).
- **A guard hook that fails before judging refuses a push** instead of letting it run unchecked - inside the hook,
  and before flotilla even loads (an interpreter below the floor, an import error).
- **A receipt vouches only for the revision and purpose written in it**, not for whatever its file is named.
- **A symlinked workflow file, or one with a non-ASCII name, no longer refuses every push as a workflow drift.**
  Projects onboarded with one: run `/flotilla:check` once to record the workflow digest again.
- **`gh pr merge [<pr>] --disable-auto` asks no receipt**: it merges nothing.

## 0.7.8 - 2026-10-04

- README says, on its first screen, how flotilla differs from Claude Code's agent teams.

## 0.7.7 - 2026-10-04

- **`flotilla doctor` says when Claude Code changed a record flotilla reads.** Three new lines - `census-shape`,
  `registry`, `trust-record` - compare `claude agents --json`, the session registry and the trust record in
  `~/.claude.json` with the shapes measured on Claude Code 2.1.280 and 2.1.289, and name what goes blind when one
  drifts. Run `flotilla doctor` after updating Claude Code.

## 0.7.6 - 2026-10-04

- **A wait whose object is gone no longer silences the watch.** A row waiting on a branch with no open row left, or
  on a session that is no longer alive, is a deviation with the line that clears the wait, its holder is told, and
  the orchestrator's watch reads it as an ordinary row again.
- **Work piled on one seat is named.** When a live session holds three or more rows in its own hands (claimed, or
  returned for fixes) and a live session of the same post holds none, the orchestrator's watch says so.

## 0.7.5 - 2026-10-03

- The listing icon stands in a terminal window and has four legs.

## 0.7.4 - 2026-10-03

- A listing icon: `.claude-plugin/icon.png`, a brain in an admiral's bicorne, named in `plugin.json`.

## 0.7.3 - 2026-10-03

- The public tree names no person, home directory, email or other project of the people who built it: the field
  tests, plans and tests read "the person", `/home/user` and neutral names.

## 0.7.2 - 2026-10-03

- **A seat number whose tree an earlier fleet left is skipped.** `spawn` and `helper raise` stepped over the numbers of older seats'
  branches, not of their trees: a tree left with no branch beside it (alpha, after an older fleet named without the
  project) stopped the whole spawn. The number is skipped, the plan says so and points at `flotilla fleet clean`,
  and the tree is never touched.

## 0.7.1 - 2026-10-03

Closes the findings of a scan of the fleet, lane, onboarding and guard code:
- **A push is judged by origin's trunk.** The push guard, the `pre-push` hook and the person's approval took trunk's
  name from the tree's own profile and fell back to that file when the ref carried none, so an uncommitted edit
  could turn a push to the real trunk into a push "to another branch". Trunk is now origin's default branch (or the
  trunk the profile there names) and the rules are the profile trunk carries; git's history is read with replace
  refs and grafts off; `pre-push` asks the destination git names, after every URL rewrite. A push that lands on
  trunk is refused with no override when its rules cannot be read; a branch push needs nothing of origin.
- **Where the line is.** README and SECURITY.md now say plainly that the push guards check what a session pushes
  and are not a lock on the repository: protect trunk on your Git host.
- **Text another session wrote cannot forge lines.** A lane booking's note, name and `--for`, and a leftover
  process's command line in `retire`, are shown with control characters made visible.

## 0.7.0 - 2026-10-03

- **Claude Code only, said and enforced.** The command line moves from `scripts/flotilla` to `bin/flotilla`, which
  Claude Code puts on the Bash tool's PATH; claude.ai chat and Cowork do not install a plugin with `bin/`. Every
  skill's `compatibility` says Claude Code only.
- **Skipping auto mode's classifier is opt-in.** flotilla answers "allow" for its own checked commands and the
  sender's checked push only with `[permissions] skip_classifier_for_checked = true` in the profile on trunk; off
  unless set. Not recommended for people new to Claude Code or auto mode.
  Onboarding writes the key, off; the opt-in counts only as origin's trunk carries it (flotilla asks origin), and a
  session is told once when only the missing opt-in keeps a command from the allow. The same opt-in governs `ask`
  mode: without it, flotilla's own commands are put to you like any other call.
- **A permission question keeps the call it asked about only while it waits.** The command or file content is
  dropped as soon as the asking session has its answer or stops waiting.
- **No session transcript is read.** How a session was started comes from Claude Code's session registry.
- Privacy policy ([PRIVACY.md](PRIVACY.md)), support ([SUPPORT.md](SUPPORT.md)) and security reporting
  ([SECURITY.md](SECURITY.md)); the plugin manifest links them for the directory listing.

## 0.6.11 - 2026-10-03

Closes the findings of a security scan of 0.6.10 and of the review of those fixes: the sender's push allow reads
its rules at the revision origin names and counts only moves made under them; a repository a command merely names
is asked of origin only safely; a branch name a shell would expand never reaches the person's approve command.

## 0.6.10 - 2026-10-03

Auto mode lets flotilla's own moves and the sender's checked push past the classifier.

## 0.6.0 to 0.6.9 - 2026-10-01 to 2026-10-03

- 0.6.9: a direct commit on trunk can be read and closed; orphaned work names who can take it.
- 0.6.8: a fleet nobody leads is a question, not a silence; receipts measure tiers.
- 0.6.7: seats rise only once the leading session's name shows; known limitations named.
- 0.6.4 to 0.6.6: a seat's tree and branch go when their work is surely on trunk, never a live seat's.
- 0.6.2, 0.6.3: the lane spent carefully - nothing run twice, a ceiling, a stop, set-up trees.
- 0.6.1: auto mode by default; flotilla's own commands never wait on the person.
- 0.6.0: seat names carry the project, and your own session leads without a rename.

Earlier releases: the tags before `v0.6.0`.
