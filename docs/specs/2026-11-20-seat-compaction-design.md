# Seats compact early and carry their working memory across (issue #9, items 1 and 2)

Status: design, 2026-11-20. Target release: 0.34.0. Updated for the 0.34.1 review.

## Why

A fleet's seats live for days and their context grows until Claude Code compacts it near the 1M window. Every step a
seat takes re-reads that context from cache. Measured on one machine over three days (issue #9, 16-21 live seats,
flotilla 0.31.0): 91.5% of the machine's spend was in seats; context per request had a median of ~530k tokens and a
p90 of ~850k; cache reads were 76% of the spend; the same requests with context capped at 200k would have cost ~58%
less. 825 turns were acknowledgements of another session's message, ending within two requests and costing almost
nothing but the re-read of that context.

The person accepts that a fleet costs more than one session: inter-session communication is the product. What must
not happen is a fleet using up a week's limit of the top subscription plan in a few days. The person's second
concern is quality: frequent compaction must not leave seats forgetting what they were doing.

## Goals

1. **A seat compacts at a window its post sets**: 200k tokens for every post, 400k for the orchestrator, whose
   memory holds the fleet together. The person can change it per post, or turn it off.
2. **What a seat knows about its work survives compaction**, from three sources:
   - what flotilla already re-injects (the seat's name, post and the rows in its name: the SessionStart hook runs on
     every source, `compact` included, and the post text rides in the system prompt, which compaction keeps);
   - a compaction summary that flotilla steers with its own instructions (`PreCompact`);
   - **working notes kept beside the ledger**. The seat sees whole notes after compaction, within the budget
     in section 4. Their text does not depend on the summary's quality.
3. **No turn exists only to acknowledge** (issue #9's item 2): a seat does not answer a message that asks nothing
   and gives no task, and starting up does not wake every live peer.

## Non-goals

- Retiring a seat and raising a fresh one with a handoff (full rotation). The working note is built so rotation can
  use it later, but rotation is not in this release.
- Batching watcher notifications, a model per kind of work (#10), Claude Code mods. All are in the backlog.
- Measuring a seat's context size. flotilla reads no transcript; it sets the window and lets Claude Code compact.

## Anti-goals (a failure even if it works)

- A seat stopped by Claude Code's compaction thrash breaker (below) because flotilla set the window too low.
- A working note acting as instructions or a note set by the person passing for the seat's own words.
- flotilla reading a transcript or a compaction summary.
- A note-writing habit that adds turns: every extra request re-reads the whole context, so a note rides on a move
  the seat makes anyway wherever possible.

## What Claude Code gives (2.1.329, checked 2026-11-20)

From the docs (code.claude.com: settings-reference, hooks, model-config, agent-view, changelog) and a headless test
in a scratch project (`claude -p` with `--settings` carrying `autoCompactWindow: 100000`, a `PreCompact` and a
`SessionStart` hook, reading ~140k tokens of files):

- **`autoCompactWindow`** (setting; also `--autocompact`, `CLAUDE_CODE_AUTO_COMPACT_WINDOW`), at least 100k; default
  ~967k on 1M models. Passed in `--settings`, which flotilla already gives each seat (`launch.argv`). A background
  session keeps the flags it was dispatched with across supervisor restarts (agent-view, "Settings and provider").
  A plugin cannot ship default settings, so flotilla must pass it at launch; **a seat raised before this release
  keeps the 1M window until it is raised again.**
- **Compaction starts below the window.** Measured: a 100k window compacted at 71-77k tokens, i.e. ~25-30k below it,
  and left 21-26k after compaction (a scratch session; a seat's system prompt and skills add to that). So 200k means
  compaction near ~170k; 400k near ~370k.
- **`PreCompact`** fires with `{"trigger": "auto"|"manual", "custom_instructions": ...}`. Its stdout (exit 0, up to
  10,000 characters per hook) becomes instructions for the summary. **Verified**: a line the hook asked to keep was
  in each of three summaries.
- **`SessionStart` fires with `"source": "compact"`** after each compaction, and its stdout reaches the session.
  **Verified**: the session saw the hook's text after compaction.
- **The thrash breaker**: when the context refills to the limit within 3 turns of a compaction, three times in a
  row, Claude Code ends the turn with an error ("Autocompact is thrashing ... A file being read or a tool output is
  likely too large"; `terminal_reason: rapid_refill_breaker`). Reproduced at 100k with ~25k-token file reads. With a
  200k window a seat would need roughly 120k+ tokens of tool output within three turns, three times in a row.
- No hook can trigger `/compact` or `/clear`; a message saying `/compact` arrives as text. Each compaction is itself
  a request (reads the context, writes a summary; ~16 s measured).
- **Not verified in a `claude --bg` session**: the test could not run there, because a background session refuses a
  directory whose trust was never accepted, and accepting it writes the person's own Claude Code state. The docs say
  hooks run in every kind of session. flotilla's hook trace (`watch/fired`) records the first real `PreCompact` of a
  seat, which settles it on a live fleet.

## Approaches

- **A. Steered summary only.** PreCompact gives flotilla's checklist for the summary; SessionStart(compact) adds a
  line telling the seat to check its row and `git status`. Cheapest (1-2 days); quality is Claude Code's summary,
  better aimed.
- **B. A plus working notes** - **chosen by the person.** The seat can write a short note with a move it
  already makes. The log preserves the text for compaction and for the next owner if the seat dies.
- Rejected: blocking compaction in PreCompact to make the seat write a note first (a hook cannot make the model act
  and then compact; a blocked compaction only lets the context grow); keeping Claude Code's summary from PostCompact
  (reading session content, against flotilla's policy, and nothing gained over A).

## Design

### 1. The window, per post

- A post's frontmatter may name `compact_window`: a whole number of tokens, or `off` for Claude Code's own default.
  The orchestrator template sets `compact_window: 400000`. The other templates use the built-in default.
  A post that omits the setting gets 400k for the orchestrator and 200k otherwise.
- **flotilla's floor is 150,000** (Claude Code's is 100,000): below it, ordinary tool output in a seat risks the
  thrash breaker. A lower value is refused when the posts are loaded, naming the floor and why.
- **No ceiling is needed** (Q6, answered by the docs): Claude Code caps `autoCompactWindow` at the model's context
  window (settings-reference, `autoCompactWindow`), so a 400k orchestrator on a 200k model compacts at its window.
- The value rides in the seat's `--settings` JSON as `autoCompactWindow`, merged with what that JSON already carries
  (the MCP plugins a post does not keep). Every seat flotilla launches gets it: `spawn`, borrowed seats and helpers
  (a helper's window is its post's). `spawn --lead` names the person's own session, which flotilla does not launch:
  the window cannot reach it, and `spawn --lead` says so, with the command the person can type there
  (`/autocompact 400k`).
- The dry run and the launch table show each seat's window, since `--settings` is hidden from the printed command.
- The reserve event records the launch window. `flotilla fleet` says "window not recorded" when the evidence
  is missing. A direct `work reserve` can also produce such a row.

### 2. The working note

- **Storage.** Each write appends a record to `<state>/memos/<repo key>.jsonl`. Replacing a note leaves
  earlier text in the file until the person deletes it. A memo changes no row's state, age or history.
  Logging a memo as a move would reset a stalled row's age and hide the last move from checks that rely on it.
  The ledger field `note` stays the wait's reason.
- **Writer.** Each record names the row or lead key, writer, text and time. New records also say whether the
  census or `--as` identified the writer and whether the person set the note. Such notes are labelled "set by
  the person". If the census lists multiple live sessions with the writer's name, writes are refused and
  the hook withholds notes until the names are distinct.
- **Size and shape.** A note holds at most 1,500 characters and 8 lines. New notes must contain visible text.
  Line breaks are allowed. Hidden characters and leading combining marks are refused. Earlier notes remain
  readable under the original storage rules. Every line is quoted with `  | ` so it cannot pose as hook output.
- **Writing it.** Use `flotilla work note <branch> --text '<note>'` on an open row the caller owns or reads.
  Use `flotilla work note --post --text '<note>'` for the seat's own note. Neither needs a `may` entry.
- **Riding on moves.** Add `--memo '<note>'` to `work hand`, `work wait` or `work fix` on a row the caller
  owns or reads. A `fix` on a row nobody reads yet makes the caller its reader. A caller who is only the
  mover records a wait without a memo. An empty or disallowed memo causes the whole command to be refused.
- **Adoption.** `work adopt` and the new owner's compaction hook look back through adoptions, newest first.
  For each former owner they take the last note written at or before that adoption. If none qualifies, they
  try the previous owner. Times must include a time zone. A note in the same second counts because the log
  cannot distinguish which came first. A later reviewer note stays visible in `work show` but is never
  inherited from that adoption.
- **What a note holds** (the post templates say it): what is done, what is in flight, the next step, files touched
  and not yet committed, decisions and their reason, who the seat waits on. One to eight lines.
- **When a seat is asked to write one**: with the hand, wait and fix moves; after a decision that changes the plan;
  for the orchestrator, after the person decides something and after assigning work. Not after every step.
- **Where that habit is taught** (Q5 - my call): projects copy their posts once and update them by hand, so a rule
  only in the templates would never reach an existing fleet. The habit and the no-acknowledgement rule (section 5)
  ride in the text every seat's system prompt carries (`launch.py`, beside `REFUSAL`) and in the `flotilla` skill;
  the templates add only what is particular to a post (the orchestrator's moments).
- **Who reads it.** `flotilla work show <branch>` quotes the latest note from each writer. Section 4 describes
  what the seat sees after compaction.

### 2a. The person's own session leading the fleet (`spawn --lead`)

The person talks with the orchestrator a lot, so its memory matters most whichever way it runs. A background
orchestrator is a seat like any other (window 400k, post row, memos). A leading session that is the person's own has
no post row and is not launched by flotilla; its hooks still run, so it gets the steered summary and the re-shown
rows. Its post-level memo (`work note --post`) is kept in flotilla's state directory, keyed by the project and the
leading name, instead of the ledger, and is re-shown after its compaction the same way; `work show` does not list it
(builder check Q3 - my call after the person's answer that the orchestrator is the session they talk to most).
`spawn --lead` tells the person to type `/autocompact 400k` in that session, since flotilla cannot set it there.

### 3. Before compaction (`PreCompact`)

- `hooks/hooks.json` gains `PreCompact` -> `flotilla hook pre-compact` (no matcher: manual and auto).
- In a flotilla project, for a session that holds a post, it prints the summary instructions: keep the open rows
  this seat owns with their branch and state; decisions made and why; files touched and whether they are
  committed; approaches that failed; messages the seat owes or awaits; the exact next step. It also says that the
  working notes will be shown again after compaction, so the summary need not copy them. Kept under ~2,000
  characters: it is read on every compaction.
- Outside a project or for a session with no post, it prints nothing. It never blocks compaction, and a failure
  prints nothing (an empty instruction is Claude Code's default, not a broken session).

### 4. After compaction (`SessionStart`, source `compact`)

- Identity and notes come before the doctor, inherited moves and fleet list. The whole output is limited
  to 10,000 characters. The hook tells the seat to check earlier notes against the tree and ledger.
- The 4,000-character note budget includes headers, quote prefixes, newlines and the omission line. The
  lead note always comes first when present because it has no branch for recovery. Post-row notes come
  next. One fits alongside the lead note even at maximum size. Adoption can give a seat additional post
  rows. The session's own notes on other open rows it owns or reads follow, then inherited notes. Each
  group is ordered newest first. Only the owner sees "left by <session>" on an adopted row.
- Notes are quoted whole. The hook names each omitted branch once, counts names that do not fit and points
  to `flotilla work show <branch>`.
- If the census or ledger fails, the hook still reports compaction. It tells a session that holds a post to
  run `flotilla status`, then `flotilla work show <branch>`. A healthy session without a post gets no notice.

### 5. No acknowledgement turns

- **Starting up** (skill `flotilla`, "When you start"): steps 2 and 3 become one message to the orchestrator - name,
  post, home tree, what was inherited. No message to every live peer: `flotilla fleet` shows the fleet to anyone
  who needs it. The orchestrator itself tells the person, as today.
- **A rule in the skill and in each post template**: a message that asks nothing and gives no task needs no reply;
  never reply only to acknowledge, thank or confirm receipt. A letter is answered by making its move (the ledger
  shows it); a task, by doing it. A message that needs no answer says so in its last line ("no reply needed").
- **The orchestrator template**: it does not acknowledge a seat's report or a moved row; it answers only to give a
  task, a decision or a question's answer.
- Templates move their `template_version`; `tests/fixtures/post-moves.json` follows.

### 6. Seats it does not reach yet

Changing a post's window takes effect the next time a seat is raised. Existing sessions keep their settings.

## What the person sees

- The dry run and launch table show each seat's window (`compacts near 200k`).
- After compaction the seat sees the notes selected in section 4.
- `flotilla work show <branch>` quotes the latest working note from each writer.
- `flotilla fleet` shows the recorded window, Claude Code's default for `off`, or "window not recorded".
- Over days: a smaller context per request, so a slower draw on the plan's limits. Anthropic does not publish how
  cache reads weigh against limits, so the release promises the context size, not a number of days.

## Left to the builder

- The exact CLI shape of `work note` (`--post` vs. a branch argument) and its refusals' wording.
- Whether the doctor's checks still run on `source: compact` (they cost nothing in tokens if they print nothing).
- How the post row records the window (an event field at raise, or the evidence of the reserve move).
- The test layout. The thrash floor and the window defaults are rulings, not choices.

## Open after this release (to TODO.md)

- Verify on a live fleet that `PreCompact` and `SessionStart(compact)` fire in `--bg` seats (the hook trace shows
  it), and the share of context per request before and after.
- What flotilla does when the thrash breaker stops a seat: which hook, if any, sees it, and whether the orchestrator
  should be told.
- The backlog from the research of 2026-11-20 (wake-up batching, full rotation, model per post, output hygiene,
  shared system-prompt cache, mods).
