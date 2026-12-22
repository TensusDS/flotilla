# Seats on an old model version: seeing them, and moving the fleet over (issue #17)

## The problem

The profile names a model family (`[fleet] model = "opus"`), and every seat is launched with `--model opus`. Claude
Code decides which version that is, and the answer changes with its own updates: from 2.1.354 on, `opus` is Opus
5.6. A seat learns of it only when its process starts again. So after a release a fleet runs on two versions at once,
for days, while `flotilla fleet` shows `model opus` for every seat. The keep-alive (0.35.0) keeps seats with open
work from being retired, which was the way they used to come back on the new version.

## What was measured (Claude Code 2.1.354, Linux, 2026-12-22)

- **A restarted seat takes the new version.** A reviewer seat raised with `--model opus` answered on Opus 5.5 under
  2.1.353, was retired by the daemon, and after `claude respawn` answered on Opus 5.6 with its context.
- **`claude respawn <short id>` works on a running session**: 1.5 s, the same short id, name and `sessionId`, a new
  pid and `startedAt`.
- **Scheduled tasks survive it**, on a running session and on one stopped with `claude stop`: `CronList` lists the
  same task id afterwards. (On 2.1.350-2.1.351 a respawned session was seen to start with none.)
- **A restart in the middle of a turn cuts it.** The running command is killed and the turn does not go on; the
  session stands idle with the state `blocked`.
- **The `Stop` hook's input names the model in use** (`"model": "claude-haiku-5-5"`), and lists `background_tasks`
  and `session_crons`. `SessionStart` named no model in the same run.
- **A hook can tell its session's Claude Code version**: `AI_AGENT=claude-code_2-1-354_harness` and
  `CLAUDE_CODE_EXECPATH=<...>/versions/2.1.354` are in its environment.
- **`SessionStart` runs on `claude respawn`**, with the source `resume` and without a model: until its next turn ends,
  the model a restarted seat runs on is not known.
- After an update Claude Code moves some idle background sessions over by itself; its log then said `respawned 1/4
  stale workers, 3 refused`, with no reason given. flotilla does not count on it.

## The person's rulings (2026-12-22)

- `flotilla fleet` shows the real version and marks the seats left behind; the design below is approved.
- **The fleet is restarted only on the person's yes.** When new model versions are noticed - by the orchestrator, or
  by the person who tells it when flotilla did not pick them up - the seats left behind are checked for unfinished
  work, and the orchestrator reports to the person. On an answer such as "yes, update the fleet", and where there is
  no unfinished work, the orchestrator restarts the fleet by itself.
- Moving to another model family stays the person's choice, by name (decision 252).

## Part 1: what a session runs on, recorded

The record of a session's model (`override.json`, `sessions`) is kept by three hooks:

- `SessionStart`, as today, when the input names a model;
- `Stop`: the model in use, the session's Claude Code version, and whether background tasks were still running;
- `PostModelSwitch` (new; Claude Code 2.1.251, below our floor): the model switched to.

What a hook says replaces what the session said of itself (`fleet model --running`): the hook reads it from Claude
Code. The file is written only when something in the record changed, since every seat's every turn passes here. This
is also the fix for #7: the note compares the model in use now, not the one recorded at the start.

*Added after the review (2026-12-22).* A seat raised before this release keeps its old hooks for as long as it runs, so
nothing of the above is recorded for it - and that is every seat at the first update. Where a running session has no
recorded version, it is read from its process: `/proc/<pid>/exe` ends in `versions/2.1.353` with the native install
(` (deleted)` after it when that version was pruned). Read only, by the census's pid; elsewhere, or when it cannot be
read, the version stays not known. `flotilla restart` and `flotilla revive` record the version of the process that came
back, for it runs no turn, and so no `Stop`, until it is sent a message. On Claude Code below 2.1.345 `Stop` names no
model: `flotilla fleet model` then says that the orchestrator's is not known, and the post has it say so itself.

## Part 2: who is behind

Two separate facts, never mixed:

- **older**: the seat's recorded Claude Code version is lower than the installed one (`claude --version`);
- **behind**: the seat is older, it was raised on an alias, and a session of the same family recorded on the
  installed version runs on a higher model version. That model is what a restart is expected to give.

flotilla keeps no table of versions: it would be wrong after every release. The first session to answer on the new
Claude Code is the evidence. A seat raised on a full id (`claude-opus-5-5`) asked for that version and is never
behind. A seat on the installed version is never behind, whatever model it runs on: a restart would change nothing.
What cannot be read (no record, an id of no known shape, no answer from `claude --version`) marks nobody.

*Added after the review.* Which sessions are evidence: this project's running seats that were raised on an alias of the
family. When any of them runs on the installed version, only they count, the newest record first; a session outside the
fleet may run on a full id somebody typed, which says nothing of what the alias gives. With none, every session counts,
as above. A seat is judged by its own session in this project, not by the first of its name on the machine.

`flotilla fleet`:

```
<project>-main session 57  (main)  alive, model opus (claude-opus-5-6)
<project>-main session 55  (main)  alive, model opus (claude-opus-5-5), behind: a restart gives claude-opus-5-6
<project>-sender 26  (sender)  alive, model opus (claude-opus-5-5), started on Claude Code 2.1.353 (2.1.354 is installed)
```

The third form is a seat that is older while nobody has answered on the new version yet.

## Part 3: `flotilla restart`

The orchestrator's move, or the person's; another seat is refused, as `revive` refuses it.

- `flotilla restart --fleet` changes nothing: it lists every older seat as free or busy, and what a busy one is busy
  with. This is the check for unfinished work. No seat is asked by letter: a letter wakes it, and it would re-read
  its whole context to say it is idle.
- `flotilla restart --fleet --yes` restarts the free ones, one after another, and names the busy ones as left.
- `flotilla restart "<name>"` restarts one seat, under the same check.

**Free** means a restart cuts nothing: the census shows the session idle; its last recorded turn ended, with no
background task running; it holds and awaits no lane booking; none of its permission questions waits. An open ledger
row does not make a seat busy, because the seat keeps its context, tree and rows. Whatever cannot be told counts as
busy, and the line says what could not be told. The check is made again right before each restart; a turn that starts
in the moment between is cut, and that gap is accepted.

The restart is `claude respawn <short id>`, then the census until it shows the same session with a new process, as
`revive` waits. A seat that does not come back stops the pass: the rest are not touched, and the report says so. No
letter follows: a free seat was waiting, and still is.

When nothing is older, the command says so and names the installed version. A model the person has heard of may need
a newer Claude Code than the one installed; `claude update` is theirs to run.

An interactive session (the person's own, the orchestrator's among them) is never restarted; the report names it for
the person. Neither is the session that runs the command: it would cut its own turn.

*Added after the review:*

- `flotilla restart "<name>" --asked`. What a seat raised before this release runs in the background was never
  recorded, and only the seat can tell. This is the one exception to "no seat is asked by letter": with the person's
  yes, the orchestrator asks the seats the list names as not recorded, once each, and `--asked` says that this one
  answered that nothing of its runs. It lifts what was not recorded (the background tasks, the version) and nothing
  else: not a recorded task, nor the census, the lane, a question, a namesake or the calling session. One name, never
  `--fleet`. After the restart the seat's own hooks record.
- "Nothing is older", and with it `claude update`, is said only when every seat is known. Else the headline says of how
  many seats it could not be told.
- A background orchestrator's own `flotilla watch` is a background task, so the line it gives the person is refused
  while it runs. It ends the watch, gives the line and ends its turn; the person sends it a message afterwards.
  flotilla's Stop hook does not stand in the way: with no watch it may ask once for a keep-alive task, or for a move
  the orchestrator holds, and never for the watch.
- A seat the census gives no short id counts as busy: `claude respawn` takes nothing else.

## Part 4: the orchestrator's part

- **An item, once per update**: when a seat is behind, `flotilla watch` names an item with the seats, the version
  they run on and the one a restart gives. It is one item per project and installed version, so it does not return at
  every turn or for every seat.
- **The post says what to do with it, and with the person's own word that a new model is out**: run
  `flotilla restart --fleet`, tell the person who is free and who is busy, ask once (AskUserQuestion), and only on
  their yes run it with `--yes`.
- **The yes covers this update.** The seats left busy are recorded with the version. When one of them is free,
  `watch` names it and the orchestrator restarts it without asking again. The record goes when no older seat is left,
  or when another version is installed.

*Added after the review:*

- **Asked once, across sessions.** That the item was told is kept per project and installed version, with the time. A
  later full list - after a compaction, on a resume, in a new orchestrator - says when it was, and not to ask again if
  the person has answered. A pass that ends the yes because a seat did not come back forgets it: that is asked anew.
- **A no has a place**: `flotilla restart --fleet --no` keeps it for the installed version. The item stays quiet until
  another version is installed; `--fleet` still lists, and says when the no was given; a later `--yes` replaces it.
- **A yes to one version is not spent on another.** Once another version is installed the yes covers nobody, but the
  record stays until the next `flotilla restart "<name>"`, which refuses, says which version the yes was for, and ends
  it: `watch` may have named the seat a moment before the update. Without that, the restart would go through on a yes
  given for something else.
- A seat the yes covers whose background tasks were never recorded is named by `watch` too, with the `--asked` way.

What a restart costs is said with the list: a model has a prompt cache of its own, so the next turn on the new version
reads the seat's context uncached. A seat idle for longer than the cache lives pays that anyway.

**After the second and third reviews.** Where the version is read from the process, a model recorded before that
process started (`at` against the census's `startedAt`) is no evidence of what an alias gives on that version: Claude
Code moves some idle sessions over by itself, and such a pair would say that the alias still gives the old model, and
hide the whole fleet's mark. It still counts for the seat's own mark, as the last word on it: a session started by
`claude respawn` names no model, and the hooks of 0.35.1 recorded one only at a start that did, so a fleet revived once
would otherwise not be seen as behind. A seat whose alias had already risen at that respawn is then marked wrongly; that
costs one needless question. (On this machine `startedAt` was never earlier than the start of the process, over 7 live
sessions.) A restart records that nothing runs in the background of the new process (the seat was free, so nothing was
handed over), unless a turn has ended since; that is what makes the letter a matter of once per seat.

**The live check.** Two background Haiku sessions as the seats of a scratch fleet, the branch's hooks and commands, a
state directory of its own; the older version was written into the records by hand. The idle seat was listed as free
and restarted in 2 s: a new pid, the same short id and `sessionId`, and it still knew what it had been told before.
The seat with a background command was left alone by `--fleet --yes` and by `--asked`; once the command had ended,
the orchestrator's view named it as free and the kept yes covered its restart. Not checked live: the letter and
`--asked` on a seat raised by an earlier release, and an update of Claude Code itself.

## Not built

- Restarting without the person's yes, and a setting for it.
- Updating Claude Code.
- Codex workers: their model and restarts are the Codex branch's.

## Builder's calls

- The yes is asked for by the orchestrator's post, not enforced by a guard: a restart of a free seat loses nothing,
  and the guarded moves are those that ship, spend or delete.
- `--fleet` takes the older seats, not only those behind: when the person knows of a new version before any session
  has answered on it, there is no evidence yet, and the yes is for the update.

## Tests

- The record: `Stop` replaces the start's model and the session's own word; an unchanged record is not written; a
  payload with no model leaves the record be; `PostModelSwitch` ends the #7 note at the next prompt.
- Behind: older with evidence; older without; the same version on another model; a full id; another family's
  evidence; evidence lower than the seat's; ids of unknown shape; no `claude --version`.
- Free: each reason to be busy alone makes the seat busy; each unknown does too; an open row does not.
- Restart: nothing happens without `--yes`; busy seats are left and recorded; the order of check, respawn and wait; a
  seat that does not come back stops the pass; the caller and interactive sessions are never restarted; another
  seat's call is refused.
- The item: once per installed version; again for a left seat that became free; gone when no older seat is left.
