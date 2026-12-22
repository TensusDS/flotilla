# Seat keep-alive, the reason a seat is gone, and reviving it (issue #12)

## The problem

The Claude Code daemon retires a background session (`claude --bg`) after it has stood idle for a while. A
flotilla seat spends most of its life waiting - for a letter, a reader, the person - and the daemon counts that as
idle. On the machine the issue was filed from, `~/.claude/daemon.log` holds hundreds of `bg retire <id>: settled,
idle 8h` and `idle-prompt, idle 8h` lines: whole fleets retired eight hours to the minute after their last move,
while the ledger still held their work. The ledger survives; the seat's context (what it read and decided) does
not, a letter sent to a retired seat is never read, and `flotilla fleet` says only `not running`.

## What was measured (Claude Code 2.1.350-2.1.351, Linux, 2026-12-16/17)

- **A pending session-scoped scheduled task keeps a background session from being retired.** Two Haiku background
  sessions were raised at the same minute. The one with nothing scheduled was retired at exactly 8 h
  (`bg retire <id>: settled, idle 8h`). The one holding a one-shot `CronCreate` task due 20 h later was alive and
  untouched at 10 h. The task costs nothing until it fires.
- **`claude respawn <short id>` brings a retired session back with its context**: the same short id, name and
  `sessionId`, a new pid; asked what its first prompt was, it answered correctly.
- **The Stop hook's input lists the session's scheduled tasks**: `session_crons` is a list of
  `{"id", "schedule", "recurring", "prompt", "next_fire_at"}` (milliseconds since the epoch). A hook can therefore
  see whether a seat holds a keep-alive task, and tell one from the seat's own tasks by its prompt.
- **`claude agents --json --all` keeps stopped sessions**, with their short `id`, `name` and `sessionId` and no
  `pid`. A retired seat can be found by name and matched to its `bg retire <id>` line in the daemon log.
- **Session-scoped tasks are in memory only**: a respawned session starts with none. (Corrected 2026-12-22: on
  2.1.354 a task survives `claude respawn`, of a running session and of one stopped with `claude stop`.)
- **A task due days ahead counts too**: a probe holding a one-shot task due six days later, raised 2026-12-17
  18:17 UTC, was still alive and unretired at 03:07 UTC the next day, 8 h 50 m on, while the daemon kept running.
  The horizon stays a constant that a later measurement can change in one place.

## The person's rulings (2026-12-17)

- Keep-alive is **on by default**: it is free, as measured above.
- It is **a setting in the project's profile**. The default keeps a seat alive **while it has open work in the
  ledger or waits on the person**; a time limit can be set instead.
- Issue #12's original proposal (a message every 30 min) is not built: a message wakes the seat and re-reads its
  whole context, a scheduled task does not until it fires.

## Part 1: the keep-alive

### The setting

In `.flotilla/project.toml`, section `[watch]`, next to `stop_guard`:

```toml
[watch]
keep_alive = "work"        # "work" (default, or true): while the seat has open work or waits on the person;
                           # "off" (or false)
keep_alive_hours = 0       # 0 (default): no time limit; N: retired about N hours after the seat's last real turn
```

A TOML boolean reads as `true` = `"work"`, `false` = `"off"`, the way `stop_guard = false` is written beside it.
Another unknown value of `keep_alive` falls back to `"work"` and the fleet view says so once (the way `whole_number`
falls back); a `keep_alive_hours` that is not a whole number falls back to 0 the same way, and one above 30 days
(`MOST_HOURS`, as long as a turn's record is kept: `TURNS_KEPT`) reads as 30 days, so a limit never outlives the
record it is measured from and the date arithmetic cannot overflow.

### Which seat is kept alive

Only a **background** session that holds a post in this project's fleet (an interactive session has a person in
front of it and is never retired). It is kept alive while it **has open work**:

- **a seat other than the orchestrator:** an open row that is not a post row (`reserved`) and names it as the
  owner, the named reader (while the row is handed or returned for fixes), the one who holds the move
  (`whose.holds_move`), or the one its recorded wait names, waits included. The owner counts so that a builder
  whose work is in review is still there when the review sends it back; the reader counts so that a reviewer named
  on handed work is there when the letter comes; the one a wait names, so that a builder waiting on it for an
  answer gets one.
- **the orchestrator:** any open row in the project's ledger that is not a post row, or a question waiting on the
  person in the broker's queue. The orchestrator answers for the whole fleet, and the longest waits are the
  person's.

### How the seat keeps itself alive

The seat holds one **keep-alive task**: a one-shot `CronCreate` job whose prompt starts with the marker
`flotilla keep-alive:`. The flotilla Stop hook does the deciding; the seat only runs the call the hook names.

At each Stop of such a seat, the hook reads `session_crons`:

1. **The seat has open work, and no scheduled task at all** (any pending task keeps the daemon away, flotilla's or
   the seat's own): the hook blocks the stop once, with a reason that names the exact call:
   `CronCreate(cron="M H D Mon *", recurring=false, prompt="flotilla keep-alive: ...")`. The fire time is computed
   by the hook (below), in the machine's local time (the hook is the session's child and shares its time zone),
   never at minute 0 or 30.
2. **The seat has no open work, and holds flotilla's keep-alive task:** the hook blocks the stop once, naming
   `CronDelete(id="<id>")`, so the daemon may retire a seat with nothing to do. The seat's own tasks are never
   named.
3. Otherwise nothing.

**The fire time.** `HORIZON` is a constant of 6 days (measured to keep a seat; one place to change it).
`DAEMON_IDLE` is the daemon's idle threshold, 8 hours as measured on 2.1.350. A fired task is itself a turn, and
the daemon's idle clock starts again after it (review of a056ca0).

- `keep_alive_hours = 0`: now + `HORIZON`.
- `keep_alive_hours = N`: the seat's last real turn + N hours - `DAEMON_IDLE`, capped at now + `HORIZON`; the
  daemon's own clock then retires the seat about N hours after its last real turn. If that time has passed, the
  window is over: no task is asked for. With N of `DAEMON_IDLE` or less no task is ever asked for: the daemon's own
  clock already retires the seat by then, so such a limit has no effect beyond the daemon's own.
- **A limit set after a task was armed:** with a limit, a keep-alive task already pending that fires more than a few
  minutes (`LATE_SLACK`) after the limit's fire time - one armed six days ahead before the limit was set - is
  replaced in the same single block: `CronDelete` it, then `CronCreate` the right one (none when no task is allowed,
  or when the seat's own task remains and keeps the daemon away). With no recorded turn the hook cannot tell, and
  asks for nothing - except with N of `DAEMON_IDLE` or less, where no task is ever allowed, so a pending marked
  task is deleted whatever the record says.

**The last real turn** is the start of the last turn that was not started by the keep-alive task's own firing:
a letter, the person's message, a task's end. The UserPromptSubmit hook records it per session in the fleet's
state directory; a prompt that starts with the marker is not recorded.

**When the task fires** (the horizon or the window is reached with the seat still idle), its prompt tells the seat
that this is flotilla's keep-alive, that there is nothing to do, and to end the turn at once with no tool call and
no text. At that turn's Stop the hook decides again: with work still open and the window not over (or no limit),
it asks for the next task; otherwise it asks for nothing, and the daemon retires the seat in its own time.

### What it must not break

- **The existing Stop guard** (a seat that holds a move must not fall silent) treats any scheduled task as
  "something will wake you" and lets the seat stop. **flotilla's keep-alive task must not count as that**: it
  does not bring a letter or a move. The guard ignores jobs whose prompt starts with the marker.
- **One block per stop, never a trap.** When both the guard and the keep-alive ask for something, one block
  carries both. A second stop in a row (`stop_hook_active`) is let through, as the guard already does; the next
  stop asks again.
- **A hook that cannot tell** (no `session_crons` in the input, the ledger unreadable, the census unavailable) asks
  for nothing.
- `keep_alive = "off"` asks for nothing, and does not delete a task that is already there (the person may have
  set it by hand).

## Part 2: say why a seat is gone

Where `flotilla fleet`, `flotilla status` and the `mover_gone` / `wait_gone` items say a seat is not running, they
add the reason when the daemon log has one:

- Find the seat's last session in `claude agents --json --all` (by name, in this project, the latest
  `startedAt`), take its short id, and read the last `bg retire <short id>: <how>, idle <duration>` line of
  Claude Code's `daemon.log` (in Claude Code's config directory: `$CLAUDE_CONFIG_DIR`, else `~/.claude`). Read only
  the tail of the file (it reaches hundreds of KB), never write it.
- Say it plainly: `retired by the Claude Code daemon after 8 h idle at 07:09 UTC; \`flotilla revive <seat>\`
  brings it back with its context`. A `[low memory]` line says `stopped by the Claude Code daemon for low memory`.
- No line, or the log cannot be read: say what is said today. This is a hint; nothing waits on it.

## Part 3: revive a seat with its context

`flotilla revive <seat>`, a move of the orchestrator (and of the person):

- Finds the seat's last stopped session in this project as in part 2: one that worked in a root of the
  repository (`flotilla spawn` starts every seat in the main checkout) or in a seat tree beside it, never a
  repository nested inside it.
- Judges the seat by that session's own `sessionId` and short id, never by its name alone: the census is
  machine-wide, and another project's seat may carry the same name. The fleet's census asks after this project's
  seats held at start on a question the same way.
- Refuses, saying why and what to do instead (raise a new seat with `flotilla spawn --fill`, hand its work over
  with `flotilla work adopt`), when the name belongs to no post in this fleet; when it holds no open post row
  (never raised, or its post released: `flotilla retire`, `fleet down`, a helper's `helper done`); when that
  session runs or is held at start; when a live session this project knows under that name runs (in the
  repository, or one the ledger names for the seat: its post row's recorded session, the person's session
  recorded as leading under that name); when no stopped session of that name belongs to this project; or when
  the tree its post row records is gone (a row reserved by hand records none, and its tree is not judged).
- Runs `claude respawn <short id>`, then waits (bounded) for the census to show that same session live, and says
  so - or says what it saw instead.
- A respawned session runs no turn until it gets a message, so it has no Stop and no keep-alive yet: the report
  tells the orchestrator to send it a letter saying what to resume. If the seat has open work, that turn's stop
  asks for the keep-alive.

The orchestrator's post template and the flotilla skill name `revive` where they say what to do about a seat that
is not running, before raising a new seat and `work adopt`.

## Out of scope

- The daemon's low-memory retirements (minutes, not hours): a pending task is not known to stop them; part 2 names
  them and part 3 revives them.
- A setting in `flotilla onboard`: the default is the one the person chose; the profile setting is documented in
  the README and the user manual.
