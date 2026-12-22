# flotilla

Run a fleet of Claude Code sessions on one project, on one machine, without them stepping on each other.

**Claude Code only.** flotilla needs the Bash tool, git worktrees and background sessions (`claude --bg`), so it
runs in the Claude Code CLI, the IDE extensions and the desktop app's Code tab. claude.ai chat and Cowork do not
install it.

flotilla gives each session a **post** (a role with a name and a fixed set of moves), its own **git worktree**, and a
shared **work ledger** where every handover, review verdict and merge is recorded with the evidence that makes it
true. It books the machine for long test runs so two suites do not starve each other, guards a few commands that do
silent damage, and routes the questions only a person can answer to one place.

- **What it is for:** a project with more work in flight than one session can hold - several features at once, each
  reviewed by a session that did not write it, merged by one session that owns trunk, and checked on the running
  build by another.
- **What it is not:** a framework for agents inside your product, a CI system, or a sandbox. Every session is an
  ordinary Claude Code session running as you.

**Why not Claude Code's agent teams?** Agent teams (experimental, off by default as of Claude Code 2.1.289) are
teammates spawned by one lead session: they share its working tree, in-process teammates are not brought back when the
lead is resumed, and a session has one team. flotilla coordinates **independent sessions** instead - each started on its
own with `claude --bg`, in its own git worktree, with its own permission mode, settings and plugins - through the work
ledger and Claude Code's cross-session messaging. A seat outlives the orchestrator, can be attached to and talked to
directly, and keeps the project context it built up over many tasks. Its post is enforced by the ledger, not only
described in a prompt: nobody accepts their own work, and nothing reaches trunk unaccepted.

Short reference of every command and skill: [USER_MANUAL.md](USER_MANUAL.md).

**Status:** pre-1.0. It has run three field fleets on real projects, the largest about a dozen sessions over two
days; each finding became a fix that landed with a test that failed first (the reports name the projects they ran
on, so they are not kept here). Interfaces may still change between minor versions.

## Requirements

- Linux or macOS (both run in CI on every commit). Two protections need Linux's `/proc` and are skipped on macOS,
  saying so: the memory floor before raising seats and before long runs, and stopping the processes a retired seat
  left running.
- Python 3.11 or newer as `python3` on your PATH - the hooks run through it
- git
- Claude Code 2.1.280 or newer, with background sessions (`claude --bg`)
- `gh` (the GitHub CLI), only if your project ships through GitHub pull requests or CI
- Enough memory for the fleet you raise - see [What it costs](#what-it-costs)

## Install

flotilla is its own marketplace. In the project a fleet will work on:

    claude plugin marketplace add TensusDS/flotilla#stable --scope project
    claude plugin install flotilla@flotilla --scope project

`--scope project` on both lines records flotilla in the project's `.claude/settings.json`, so every session started in
the main checkout - the ones `flotilla spawn` raises included - loads it. That file enables flotilla and commits a
marketplace entry that points at this repository, so everyone who opens the project and trusts it installs flotilla
from here. Without `--scope project` on the first line the marketplace goes into your own settings only, and the
project's file names a plugin nobody else can find.

**`stable` is the release channel.** It is a branch that only ever points at a released version, so following it
brings releases and never the commits between them - flotilla's hooks run on every Bash call of every session. Then,
in a Claude Code session, turn on automatic updates for the machine:

    /flotilla:update

It shows every flotilla install on the machine - yours and each project's - with its version, and on your yes moves
the machine to `stable` with automatic updates and brings every install up. A project whose fleet is working is
stood down first, or its update deferred, as you choose. With automatic updates on, Claude Code updates the copies
on disk by itself; sessions already running keep the release they loaded, and the next session started runs the
new one. Before raising a seat, `flotilla spawn` checks that it would load the same release as the rest of its
fleet.

**Pin a release** instead, to choose when you move: name a tag on the first line (the tags are listed in
[CHANGELOG.md](CHANGELOG.md)):

    claude plugin marketplace add TensusDS/flotilla#v0.36.0 --scope project
    claude plugin install flotilla@flotilla --scope project

That writes `"ref": "v0.36.0"` into the project's settings and installs that release; `claude plugin update` stays on
it. A machine keeps one marketplace of a name for all its projects, so give the projects on one machine the same
channel or pin; `/flotilla:doctor` names a pin the machine does not follow. And a tag can be moved on GitHub, so a pin
chooses when you move, not who can change what the tag names.

**If the first line is refused** with *Cannot add marketplace "flotilla": its source doesn't match its
extraKnownMarketplaces entry in user or managed settings*, your own settings (`~/.claude/settings.json`) already
declare the flotilla marketplace at another release, and a project cannot follow a different one while that entry
stands. The second line then succeeds and installs the release your settings name, without saying so. From 0.29.0
on, a session's start and `/flotilla:doctor` say this themselves, and `/flotilla:update` moves your settings on your
yes. A machine still on an older copy has no `/flotilla:update`; move it once by hand:

1. In `~/.claude/settings.json`, under `extraKnownMarketplaces` -> `flotilla` -> `source`, set `"ref": "stable"`.
2. `claude plugin marketplace add TensusDS/flotilla#stable` - the same source the entry now names, which moves
   the machine's marketplace and keeps every install (editing the entry alone makes `claude plugin update` say the
   marketplace is not found).
3. Add `"autoUpdate": true` beside `"source"` in that entry again: the command in step 2 rewrites the entry without
   it.
4. `claude plugin update flotilla@flotilla --scope user`, and `claude plugin update flotilla@flotilla --scope
   project` in each project - or `/flotilla:update`, which is there now.

If flotilla is also installed for your user (`--scope user`, which `flotilla rig` suggests), Claude Code has been
seen loading that copy in place of the project's own. Keep both at the same version - `/flotilla:update` brings
both up. From 0.23.2 on, `/flotilla:doctor` and a session's fresh start name a mismatch, with the copy that runs,
the project's, and which install to bring up or remove - but only the copy that runs can say so: a user install
older than 0.23.2 says nothing, so bring it to 0.23.2 or newer first. Start sessions in the project's root: `claude
plugin list` has been measured not to apply a project's install in a directory below it.

Then check the machine:

    /flotilla:doctor

It names anything missing (an old Python, an old Claude Code, a state directory it cannot write) and the fix.

## Your first fleet, step by step

A word you do not know yet (trunk, seat, receipt, tier) is in [Words used here](#words-used-here).

### 1. Onboard the repository (once)

In an interactive Claude Code session in the project's main checkout:

    /flotilla:onboard

flotilla reads what the repository already declares - test commands, CI workflows, the trunk branch, version files -
and then asks one question: **quick or custom**.

- **Quick** takes what it found and the recommended answer to everything else: every branch reviewed by another
  session, Claude Code's auto mode for background sessions (its classifier decides each call; no question waits on
  you),
  every guard on, every seat on Opus. It says in plain words what that means - who merges into trunk, what is
  reviewed, what you are asked - shows every shell command the profile will run, and asks for one yes.
- **Custom** asks the few things it cannot read, one at a time: how work reaches trunk (pull requests, direct push, or
  local only), who authorizes a merge, how much work is reviewed, how background sessions get permission for their
  tools, which test commands must be green before shipping, which models the seats run, and how hard each post
  thinks (Claude Code's effort level).

Either way nothing is written before your yes. Then it runs each test tier once on this machine, so a tier that is red
today is caught now and not by the first session that hands work over, and writes `.flotilla/project.toml` plus the
post templates in `.flotilla/posts/`.

Next it offers to publish them: commit `.flotilla/`, run the tiers over that commit, and push it to trunk on origin.
That step matters: **every session reads its rules from origin's trunk**, not from its own tree, so a session cannot
change the rules it works under - and until the profile is there, every ledger move is refused with that reason. It
pushes the profile and nothing else: if your tree has uncommitted work of your own, trunk has commits origin has not
(or the reverse), or trunk only takes pull requests, it says so and pushes nothing.

**Work already here.** A project rarely meets flotilla empty: open pull requests, branches, commits on your local
trunk, edits never committed. Onboarding walks them with `/flotilla:organize`, in two halves - before publishing what
would stand in its way (a tool's cache, your local trunk's own commits, commits riding beside the profile on
onboarding's branch, this tree's edits), after publishing the rest - and asks you about each piece of **your own**
work: take it in, ignore it, or say in your own words what you want. A chain of pull requests is asked about once, as
a whole: separate works, one work in parts, one work whole, or Claude works it out and proposes one. A native GitHub
stack is offered the same, and taking it in turns it into a plain chain on GitHub first. Other people's work, and
other AIs', is listed and never touched unless you name it. Nothing leaves the ledger but through `flotilla organize
apply`, from your recorded answer: no answer, or a question that timed out, changes nothing. Taken-in work enters the
ledger as work in progress under `(taken in)`; the orchestrator gives it to a seat, and it is reviewed like any other.
Run `/flotilla:organize` again at any time.

The permission question matters most:

| answer | what background sessions do | when to choose it |
|---|---|---|
| **auto** (recommended) | run in Claude Code's auto mode; its classifier decides each call, and no question waits on you | most projects: the fleet works without a question per command |
| **ask** | stop at every permission prompt; flotilla routes the question to you through the orchestrator - flotilla's own commands (status, fleet, ledger moves) included, unless you opt in (below) | you want to see every command the fleet runs, and will answer often |
| **rules** | run what your Claude Code allow rules permit, and are refused the rest | you have rules for the commands your project needs |

Auto mode is not offered for every model: Claude Code has said "auto mode unavailable for this model" for Haiku, and
`flotilla spawn` warns when a seat would run auto mode on such a model.

**Letting checked commands past auto mode's classifier - off unless you turn it on.** In auto mode Claude Code's
classifier judged flotilla's own commands by the conversation around them and refused some - a sender's push of
reviewed work as "Merge Without Review", then a plain ledger record. flotilla can answer "allow" for these itself,
which skips the classifier for them. It does so only when you opt in, in the profile on trunk: in the
`[permissions]` table onboarding wrote, change

```toml
skip_classifier_for_checked = false
```

to `true` (a profile written before 0.7.0 has no such line: add it under `[permissions]`, beside `mode` - never a
second `[permissions]` header, which makes the profile unreadable), commit, and bring it to trunk.

**Not recommended if you are new to Claude Code or to auto mode.** The classifier is one of Claude Code's own
safety checks; this replaces it, for these commands only, with flotilla's checks. Turn it on once you know what the
fleet does and want it to run without those refusals. With it off, a refused command waits for you as before.

The same opt-in governs `ask` mode: with it, flotilla answers the permission question for its own commands itself
instead of putting it to you; without it, those questions reach you like any other - a fleet makes dozens of
ledger moves an hour, so expect many.

When you have opted in, flotilla's guard hook, which runs before every Bash call, answers "allow" in auto mode only,
after every guard has run and found nothing, and for two things:

- one of flotilla's own commands, judged as flotilla's parser reads it: a listed subcommand on this project's own
  repository, no character a shell would expand, no option that steps around a check - never `approve`, `spawn`,
  `fleet down`, `lane` or a run of an arbitrary command;
- the sender's push of accounted work: typed as exactly `git -C <its tree> push origin HEAD:<trunk>` by the session
  that owns that tree, in a repository whose own git config holds nothing that runs code or sends a push elsewhere,
  with a green receipt and every commit past origin's trunk accounted for by the ledger. The rules that grant it -
  the flow, the posts, whether a person approves merges - are read at the revision origin names as its trunk, and
  the checkout's `origin/<trunk>` must be that revision. A reviewed row counts only if every move on it was made
  under that same `.flotilla` (so work recorded before 0.6.11, or before the last change to `.flotilla`, is the
  classifier's to judge). It runs rewritten: the commit that was checked, pushed with no repository hook.

Anything else is the classifier's to decide, as before; unreviewed work still meets it. The opt-in counts only as
origin's trunk carries it: before each such allow flotilla asks origin for its default branch and that branch's
revision (`git ls-remote`, with no repository hook) and reads the profile there, so a session cannot switch it on by
editing its own tree or moving a local ref. Offline, or with a repository config that could run code on that call,
nothing is allowed and the classifier decides. Your own `deny` rules still
win over this allow, and in `ask` mode nothing changes. This leans on Claude Code honouring a hook's allow, deny and
rewritten input, measured on 2.1.288.

You can change any answer later by editing `.flotilla/project.toml`; a change takes effect once it is on trunk.

### 2. Raise the fleet

Onboarding ends by offering to raise the fleet now, three ways:

- **This session leads it** (recommended). The session you onboarded in becomes the orchestrator: flotilla gives it
  the orchestrator's name (`flotilla spawn --lead`; Claude Code shows the name with your next message) and, on that
  message, raises the rest of the fleet in the background with `flotilla spawn --fill`. You talk to the fleet and answer its permission
  questions right here.
- **A background orchestrator.** Every seat, the orchestrator included, starts in the background; you attach to talk.
- **Not now.** Raise it later:

      /flotilla:spawn

With no arguments, and no live leader, it first asks who leads - this session (`flotilla spawn --lead`, then the rest
on your next message) or a background orchestrator - and raises the composition onboarding suggested (`[fleet] default`
in the profile: one orchestrator, one sender, one main session, and a reviewer when work is reviewed); when this
session leads, it is that orchestrator. When the fleet would have nobody to lead it or nobody to merge - a profile
written by an older flotilla may lack both - `flotilla spawn` prints a `gap:` line, and `/flotilla:spawn` asks you how
to fill it. `--fill` raises only the seats of that composition
this project's live sessions do not hold yet. You can name one: `-o 1 -s 1 -r 1 -M 2` is one orchestrator, one sender, one reviewer and two main
sessions. Add `--dry-run` to see the names, trees, commands and the plugins each seat will have turned off, without
raising anything.

Each session is a background Claude Code session (`claude --bg`), named by the project and its post
(`beta-main session 3`, `beta-review session 1`), with its own worktree beside the repository
(`<repo>-main-3`). Numbers run per project. Session names are addresses on the whole machine - messages between
sessions are delivered by name - so the project word (`[fleet] name`, set at onboarding from the directory) is unique
on the machine: a second project that wants a word already taken gets `beta-2`, and flotilla says so. Plugins that bring MCP servers are turned
off for a seat unless its post declares them, so a reviewer does not carry a browser it never uses; MCP servers you
configured outside plugins still start in every seat. `flotilla spawn` refuses to raise seats when free
memory would fall below `fleet.memory_floor_mb` (2000 MB by default) or the lane's floor, whichever is higher,
counting about 800 MB per seat it is about to raise and the project's handover run at its measured peak; `--anyway`
overrides.

**How big a fleet.** `flotilla fleet size` recommends one from this machine and this project, and names the cap that
set it; `/flotilla:spawn` with no composition shows it and asks before raising anything:

```
recommended: orchestrator 1 (this session), main 2, minor 1, reviewer 1, sender 1
authors 3 = max(1, min(backlog 3, memory 3, test runs 3, disk 200)) - limited by backlog
```

Authors are the smallest of five caps: the **backlog** (ledger rows claimed or being fixed, tasks the orchestrator
names with `--tasks N` or `--tasks-file`, open GitHub issues when `[fleet.sizing] tracker = "github"`, and open items
in TODO files), **memory** (free memory above the floor, plus what this project's running seats already hold, a
seat's cost for each seat the fleet brings, and room for one test run), **test runs** (how many handovers the lane can
verify in an hour - from the time and peak memory the receipts recorded on this machine, the peak counting every
process a tier starts, a browser in its own process group included - against how fast an author hands over,
measured from the ledger), **disk** (half the free disk, in seat trees) and **max seats** (12 seats on a machine
unless `max_seats` in `machine.toml`, the person's own file, says otherwise; a profile may only lower it). Reviewers
grow with the authors and the measured review time, never past the number of authors; a judge comes when the profile
requires one or has a deploy target. Free memory is the room under a container's or systemd slice's memory limit
where that is smaller than the host's - for the sizing, for spawn's seat check and for the lane's floor alike. A signal
that could not be read is named and left out, never guessed; with free
memory unknown, `spawn --recommended` raises nothing without `--anyway`. An item counts as minor only where its source
says so (a `[minor]` prefix, a `size:small` label). The recommendation is the whole fleet: `flotilla spawn
--recommended` raises it less the posts live sessions already hold. Not measured yet: how the code splits into
independent areas, and subscription limits - later releases.

`[fleet.sizing]` in the profile: `tracker` (`"github"`), `labels` (issues with any of them), `minor_labels`
(`["size:small"]`), `backlog_files` (globs from the repository root over the files git tracks or would track,
`["TODO.md"]` by default, `[]` for none), `minor_prefix` (`"[minor]"`), `max_seats` (lower than the machine's
ceiling, never higher).

### 3. Talk to the orchestrator

If this session leads the fleet, you are already talking to it. Otherwise:

    claude attach <the orchestrator's id>

`flotilla spawn` prints the id; `flotilla fleet` lists every seat with its id later. Tell it what to build. It assigns tasks, raises helpers when a session needs one,
relays your answers, and tells you when the queue is empty and the work is ready for you to check.

### 4. Watch

    /flotilla:status     who is idle, working, waiting on whom; whose move each open row is
    /flotilla:watch      what needs attention: dropped balls, deviations, a move nobody alive can make
    /flotilla:lane       who holds the machine for long runs, and why a run waits

### 5. Stand it down

    /flotilla:down

It retires every session but your own and names the work left open so the next fleet can pick it up with
`flotilla work adopt`. Then it cleans up: a tree goes when it holds nothing that exists nowhere else - nothing
uncommitted, untracked or stashed, nothing ignored but what an install or a build makes again, its commits on a ref
that stays - and its branch goes when its work has landed (origin's trunk, a squash whose exact tip the ledger
shipped, or a line declared under `[gc] trunks`). Commits only a reflog reaches are parked under
`refs/flotilla/parked/`, not lost. A file with a byte-identical copy that stays (a file git holds as it is in the main
checkout or in a tree that stays, a folder you declare, a commit; never an empty file, an untracked file another
tool keeps, or an edit over a tracked file) lets its tree go; small unique outputs move to `<project>-gc-archive/` and you are told, with the
command that restores them. What only you can settle - uncommitted work, your own files, large outputs - waits for
`/flotilla:gc`: one question per piece of work, and only your recorded answer is carried out. `flotilla fleet clean` sweeps the same
way for what a forced stop or an older fleet left - only what the fleet made, never a tree or branch of your own: a
plan first, `--yes` to act.

The collector also runs without being asked. Shipping, releasing work and a helper's `done` mark its next pass due,
and so does a day without one; the orchestrator's watch names the due pass, and the orchestrator runs
`flotilla fleet clean --daily`. That pass retires seats whose session died - seen gone on two looks at least ten
minutes apart, never while one is still launching - when nothing works in their tree, and asks you - stop or keep,
with each process's age, CPU and memory - when something does. A seat whose processes
cannot be read (no `/proc`, as on macOS) is asked as retire or keep. Released work whose branch holds commits on no
trunk is asked as park or keep. A disk under the smaller of 10 % and 20 GB free is low (`[gc] disk_low_percent`,
`[gc] disk_low_mb`): idle trees - no live session, no process, no git activity for a day - give up what an install
makes again, such as `node_modules` and `.venv`. Under 2 GB (`[gc] disk_no_room_mb`) no new session, helper or lane
run starts, and `--anyway` does not change that. A live session whose tree holds more than 1 GB of ignored outputs
(`[gc] outputs_mb`) gets one letter a day naming the largest. The archive keeps everything a month; three days
before, you are asked whether its media (video, audio, images, renders) may go. Nothing leaves without your yes,
and you carry the yes out yourself with `/flotilla:gc` once the day named has come - the daily pass only says it is
ready. Three unanswered days keep everything another month, and scripts, logs, notes and parked commits never
expire.

## Examples

Four things to try once the repository is onboarded. Each is typed in Claude Code; what happens is what flotilla
does today.

1. **Raise a fleet.** Type `/flotilla:spawn`. It asks who leads - this session or a background orchestrator - shows
   the plan first (seat names, worktrees, branches, the permission mode, any warning), asks about anyone the fleet
   would lack, and raises the seats on your yes. Each gets its own worktree and its post's instructions.
2. **Hand the fleet a feature.** To the orchestrator: *"Add CSV export to the reports page. Build the API and the UI
   in parallel, and have each reviewed by a session that did not write it."* It assigns the parts; each builder
   claims a branch in its own tree, hands it over with the revision it handed, a reviewer reads exactly that
   revision, and the sender ships what was accepted. Every step lands in the ledger with its evidence.
3. **Ask where things stand.** Type `/flotilla:status`, or ask the orchestrator *"Who is waiting on whom?"*. You get
   each session's state - idle, working, waiting and on whom, blocked - and whose move each open piece of work is.
4. **Answer once for a batch.** Type `/flotilla:brief`. It shows every piece of work ready to ship, who accepted it
   over which revision, what is held back and why, and what verifies it. Answer yes once; where your profile has
   you approve merges, each branch's approve command is printed ready to type.

---

## Contents

Setup is above. The rest of this file:

1. [How a fleet works](#how-a-fleet-works)
2. [Words used here](#words-used-here)
3. [The posts](#the-posts)
4. [The work ledger](#the-work-ledger)
5. [The person's part](#the-persons-part)
6. [Long runs and the lane](#long-runs-and-the-lane)
7. [Rented machines (rig)](#rented-machines-rig)
8. [Guards](#guards)
9. [What it costs](#what-it-costs)
10. [What flotilla does on your machine](#what-flotilla-does-on-your-machine)
11. [Known limitations](#known-limitations)
12. [Security model and its limits](#security-model-and-its-limits)
13. [Updating, and removing flotilla](#updating-and-removing-flotilla)
14. [Development](#development)
15. [Support, privacy and security](#support-privacy-and-security)
16. [License](#license)

---

## How a fleet works

A typical day, in a project onboarded to flotilla:

1. You raise the fleet with one command: an **orchestrator**, two or three **main** sessions to build, a
   **reviewer**, a **sender** that owns trunk, and, if your project has a running build, an **acceptance judge**.
2. You tell the orchestrator what you want built. It splits the work into tasks, hands them out, and raises more
   sessions if the work needs them.
3. A main session **claims** a branch in its own worktree, builds, runs the project's tests, and **hands** the branch
   over at its tip.
4. The reviewer **takes** it, reads it, and either **accepts** that exact revision or returns it with what must change.
5. The sender **queues** accepted work, merges it, pushes it, and the ledger asks origin whether it **shipped**.
6. The judge **walks** the shipped work on the deployed build, the way a person would, and records what broke.
7. When a session needs you - a permission it cannot get, a decision only you can make, a batch you must approve -
   the orchestrator puts it to you, one question at a time. flotilla also puts one line on your own screen, past
   the model, with how many things wait on you; `flotilla inbox` lists them by number, and `flotilla attention
   digest` collects them into one line per half hour, with what holds the fleet up shown at once.

Nobody keeps state in their head or in chat. "Where does this stand" is answered by `flotilla status`, read from the
ledger, and every move is refused unless its evidence holds: you cannot hand work over without a green test receipt
over its tip, accept a revision you did not read, or say "shipped" before origin says so.

## Words used here

- **trunk** - the branch work is delivered to (`main`, usually).
- **seat** - one fleet session holding one post, with its own worktree.
- **post** - a role: what a session is for and which ledger moves it may make.
- **ledger** - the shared record of every piece of work and every move on it.
- **row** - one piece of work in the ledger: a branch, its owner, its state.
- **test tier** - one of the project's test commands that must be green, named at onboarding.
- **receipt** - a record that the tiers ran green over one exact revision; a move that needs one asks for it.
- **census** - Claude Code's list of live sessions (`claude agents`), which flotilla asks to tell who is calling.
- **walk** - the judge using shipped work on the running build the way a person would.

## The posts

A post is a file in `.flotilla/posts/`: a name pattern, the ledger moves the post may make, the model it runs, and the
instructions its session starts with. The templates:

| post | name | what it does | moves it may make |
|---|---|---|---|
| orchestrator | `orchestrator N` | splits work into tasks, assigns readers, relays the person's answers, raises and retires seats | assign, hold, unhold, adopt, release, urgent, walkable, requires, wait |
| main | `main session N` | builds large work in its own tree, hands it over green | claim, hand, moved, close, release, wait |
| minor | `minor session N` | small fixes, the same moves as main | claim, hand, moved, close, release, wait |
| reviewer | `review session N` | reads handed work and accepts a revision or returns it | take, accept, fix, recuse, vouch, wait |
| sender | `sender N` | the only session that writes trunk, the version counter and the CI queue | queue, land, ship, inbatch, offledger, return, release, wait |
| acceptance judge | `acceptance judge N` | walks shipped work on the running build, records what broke | walked, broke, unbroke, wait |
| helper | `helper N` | a short-lived session raised by another for a piece of its work, in its own tree | release, wait |

That the sender alone writes trunk is checked, not only written here: where the push guard is on, it refuses a
push to trunk or a tag, and a pull-request merge, from any seat whose post lacks `land` ([Guards](#guards)).

Every post may also `reserve` its home branch. A post's file is yours to edit: change its instructions, its `model`,
the `plugins` it keeps, or narrow its permission mode (a post can narrow the profile's mode, never widen it).

**The fleet's model.** The profile names it (`[fleet] model`), and every seat is launched on it with `--model`,
whatever Claude Code itself was last switched to: a `/model` switch for one task saves itself as Claude Code's
default, and must not carry the fleet with it. `[fleet] reviewers` names the model the posts that may accept work run
on; a post's own `model` wins over both. `flotilla fleet model` says which model the fleet runs on and where that is
read; `! flotilla fleet model <name>` is your line to name it - it writes the profile, for you to land, and holds on
this machine until trunk names it. A profile from before 0.32 that names no model (`one`) raises no seat until you
name one: the orchestrator puts the question to you, and `flotilla fleet` shows the model each seat runs on.

**A new model version.** `opus` names a family; which version it gives is decided inside Claude Code, and a session
keeps the Claude Code it was started on for as long as it runs. So after an update a fleet runs on two versions at
once. `flotilla fleet` shows the version behind the name, as each seat's hooks last read it from Claude Code, and
marks the seats left behind:

```
app-main session 57  (main)  alive (working), claude attach 3f2a9c10, model opus (claude-opus-5-6), compacts near 200k
app-main session 55  (main)  alive (working), claude attach 91be0d44, model opus (claude-opus-5-5), compacts near 200k, behind: a restart gives claude-opus-5-6
app-sender 26  (sender)  alive (working), claude attach c07e5512, model opus (claude-opus-5-5), compacts near 200k, started on Claude Code 2.1.353 (2.1.354 is installed)
```

`behind` needs evidence: a session of the same family that has answered on the installed version with a higher model -
one of this fleet's own seats raised on the same name, when there is one. Until there is any, a seat on an older Claude
Code shows the two versions instead. A seat raised on a full id (`claude-opus-5-5`) asked for that version and is never
behind.

The orchestrator is told once per update and asks you once; its post has it restart nothing without your yes. On a no
it runs `flotilla restart --fleet --no`, and the watch says nothing more of that version.
`flotilla restart --fleet` changes nothing: it lists each seat on an older Claude Code as free or busy, and with what.
With your yes, `flotilla restart --fleet --yes` restarts the free ones one after another (`claude respawn`), each
checked again right before; a seat keeps its context, name, tree and rows. A seat in a turn, with a background task,
a place in the lane or a permission question waiting is busy, and so is one flotilla cannot tell about: a restart would
cut its work. Your yes covers those too: the watch names each once it is free, and the orchestrator restarts it
without asking again. `flotilla restart "<seat>"` takes one seat under the same check. If a seat does not come back,
the rest are left alone and you are told. Your own sessions are never restarted; the list names them for you. An
orchestrator that runs in the background cannot restart itself: it ends its watch and its turn, and gives you the line
to run from a terminal or, with `!` in front, in a Claude Code session of your own. A model has a prompt cache of its
own, so a restarted seat's next turn reads its context uncached - as it does anyway after a long wait. flotilla never
updates Claude Code: that is `claude update`, yours to run.

**Coming from a flotilla before 0.36.0**, move the orchestrator over first: a running session keeps the flotilla it
started with, so it has neither these commands nor the instructions for them. Once the project's install is on 0.36.0,
start with a new session in the project's main checkout; if your own session leads the fleet, leave it and open it
again (`claude --resume`). A session from before the update still compares the posts with the old templates and finds
nothing to do. In the new one, `/flotilla:doctor` names the posts that are older: bring
`.flotilla/posts/orchestrator.md` up to template 36 and land it with `flotilla onboard publish`, for the fleet reads
its posts from trunk. Then tell your own leading session to read that post on trunk again. An orchestrator that runs
in the background was given its post when it was raised: retire it and start a new one from the new session; the
ledger keeps the work. If you let `/flotilla:update` stand the fleet down, do all this before you raise it again.

A seat raised by an earlier flotilla keeps the hooks it started with, and those recorded none of this. Its version is
read from its process (on Linux, with Claude Code's native install; elsewhere the list says it is not known), but not
always the model it answers on, so the orchestrator may not be told of it by itself: say that a new model is out, and
it looks. What such a seat runs in the background only the seat can tell. With your yes the orchestrator asks it by
letter, once, and restarts it with `flotilla restart "<seat>" --asked` when it answers that nothing does; from then on
its hooks record.

**A seat stopped on a usage limit** reads `limited until <time>` in `flotilla fleet` and `flotilla watch`, not
idle: a hook records the limit when Claude Code ends a seat's turn on it, and the seat's next normal turn clears it.
`flotilla status` marks the rows waiting on such a seat, and when every seat of the fleet is limited the
orchestrator's watch puts one urgent item in your queue - wait for the reset, or name another model. `spawn`
refuses a seat that would stop at once - on any model under the account's session or weekly limit, on
the limited model under a model's limit - unless you pass `--anyway`. The limit's model and reset are read from
Claude Code's own message. With no reset in it, the mark lasts as long as the window the message names (five hours
for a session limit, a week for a weekly or a model's limit); a limit the message does not name only warns, and with
no reset either it is forgotten after an hour - mostly a burst of rate-limited requests, after which the seat is just
quiet.

**A seat that waits is kept alive.** Claude Code's daemon retires a background session after it has stood idle
for hours (eight, in the daemon logs seen so far), and a seat spends most of its life waiting - for a letter, a
reader, you. A retired seat loses its context, and a letter sent to it goes unread. So while a seat has open work -
a row it owns, reads or holds the move on, or whose wait names it, waits included; for the orchestrator, any open row or a question waiting
on you - it holds one scheduled task of Claude Code's (`CronCreate`, kept in the session's memory), which keeps the
daemon away and costs nothing until it fires, six days on (measured: a seat holding a task due six days ahead
was kept past the daemon's 8 hours). flotilla's Stop hook names the exact call for the seat
to make, and asks it to delete the task (`CronDelete`) once its work is done, so an idle seat with nothing to do may
still be retired. When the task fires, the seat ends that turn at once and the hook asks for the next one. A seat
that holds a scheduled task of its own is asked for nothing: any pending task keeps the daemon away. It is set in
the profile:

```toml
[watch]
keep_alive = "work"        # "work" (default): while the seat has open work or waits on you; "off": never
keep_alive_hours = 0       # 0 (default): no time limit; N: retired about N hours after its last real turn
```

`"off"` (or `false`) asks for nothing and leaves a task already there alone; `true` means `"work"`. With a limit,
the seat is retired about N hours after its last real turn: the last task fires 8 hours before that, and the
daemon's own idle clock, which starts again after the firing, retires it. A limit of 8 hours or less has no effect
beyond the daemon's own: no task is asked for. A limit set while a keep-alive task is already pending replaces that
task when it fires later than the limit allows. A limit above 30 days (720 hours, as long as flotilla keeps a turn's
record) reads as 30 days. A value flotilla cannot read falls back to the default, and `flotilla fleet` says so.

**A seat that is gone says why.** Where `flotilla fleet`, `flotilla status` and `flotilla watch --once` say a seat
is not running, they add what Claude Code's daemon did to it, when its log says: `not running: retired by the Claude
Code daemon after 8 h idle at 07:09 UTC`, or `stopped by the Claude Code daemon for low memory`. flotilla finds the
seat's last session in `claude agents --json --all` and reads the end of Claude Code's `daemon.log` for its last
`bg retire` line; it writes nothing there. Without such a line it says what it said before.

**A retired seat comes back with its context.** `flotilla revive "<seat>"` - the orchestrator's move, and yours -
finds the seat's last stopped session in this project and runs `claude respawn` on it: the same session, name and
context. It waits up to a minute for the census to list that same session alive, and says so or says what it saw.
A revived seat runs no turn until it gets a message, so the orchestrator sends it a letter saying what to resume;
if the seat has open work, that turn also sets its keep-alive. It refuses a seat that is running, a name no post of
the fleet matches, a seat that holds no post (never raised, or retired on purpose with `flotilla retire` or `fleet
down`), and a seat with no stopped session in this project or whose tree is gone - raise a new one then
(`flotilla spawn --fill`) and hand its work over (`flotilla work adopt`). A seat of another project with the same
name does not count. The orchestrator revives a gone seat before it does either.

**A model lent to one task.** Ask the orchestrator for a session on another model - a stronger one for a hard
problem - and it raises one new seat on it: `flotilla spawn <post> --model <name> --for <task> --task "<brief>"`,
where the task is a row's branch or a short text, and the brief is your words about the problem and what to do. The
seat works beside the row in a tree cut from its tip (from trunk for a question), owns no row, and its subagents
run on the fleet's model. Only the orchestrator or you may raise it. While it is up, your line counts it ("1 seat on
fable for <task>"); `flotilla fleet` shows it `borrowed for <task>`. When it says it is done (`flotilla helper
done`), or the row it is for closes, the orchestrator's watch tells it to close the seat; flotilla never closes it
by itself.

**A switch noticed.** Claude Code saves a `/model` choice as the model every new session starts on. While a fleet
works, flotilla reads - never writes - Claude Code's `model` setting and the model the orchestrator runs on, which
its hooks record at its start, at the end of each turn and at a switch. When either is not the fleet's model, the
orchestrator and your line say so, at most once an hour, with three ways out: make it the fleet's model (`! flotilla
fleet model <name>`), mute the note (`! flotilla fleet model --mute <hours>`, until what differs changes), or switch
back with `/model <default>` in the orchestrator's session (`s` in the picker keeps it to that session), which ends
the note at the next prompt. Claude Code below 2.1.345 names no model at a turn's end: `flotilla fleet model` then says
that the orchestrator's is not known, and it says so itself with `--running <name>`. With no orchestrator
alive nothing is said: a session outside the fleet takes Claude Code's own setting. Only the user settings are
read: a project's `.claude/settings.json` `model` or `ANTHROPIC_MODEL` is not seen.

A post may also say `effort:` - `low`, `medium`, `high`, `xhigh` or `max` - and its seats start with
`claude --effort` at that level; a higher level thinks longer and costs more tokens. Without the key a seat takes
Claude Code's default; the templates name none. Onboarding asks once and writes the answer to the profile, one level
per post (`[fleet.effort]`, such as `reviewer = "max"`; `review` means the reviewer, as in `[fleet.default]`); a post's
own `effort` wins over it. Claude Code runs a level it does not know at its default, with a warning nobody sees in a
background session, so flotilla checks instead: a post whose `effort:` is outside the list does not load - like any
post that cannot be read, which refuses ledger moves until it is fixed - and a `[fleet.effort]` level outside the list,
or a key naming no post, refuses `spawn` and `helper raise` before any seat is raised. `flotilla spawn --dry-run` shows
the level each seat would run at. The flag came with Claude Code's effort levels; 2.1.302 has it.

**Plugin updates change the templates, not your posts.** When you update flotilla, compare `.flotilla/posts/` with the
new templates (`template_version` in each file's header says which you have) and bring them up to date, keeping your
own edits. A post older than the plugin may lack moves the plugin now expects.

## The work ledger

Every piece of work is a **row**: a branch, its owner, its state, and the history of moves that brought it there. The
states, in order:

    claimed -> handed -> accepted -> queued -> landed -> shipped -> walked -> closed

with `fixing` when a reviewer returns work, and `released`, `offledger` and `inbatch` for work that will not happen,
reached trunk outside the ledger, or was born while merging a batch.

Each move asks for the evidence that makes it true:

- **hand** needs a green **receipt**: `flotilla receipt run --purpose handover`, which runs the project's test tiers
  over exactly that revision. A receipt over another revision does not count. The tiers are trunk's, plus any tier
  the revision's own profile adds - a branch that brings a `server` tier is receipted with it - and a tier trunk
  names keeps trunk's command, so a branch can add a tier but never weaken or drop one.
- **accept** names the revision the reviewer read; if the branch moves afterwards, the verdict no longer stands.
- **queue** needs the accepted revision, and - where a person authorizes merges - your approval of it.
- **land** names the trunk commit that carries the work, and is refused when the batch carries commits nobody read.
- **ship** asks origin or the pull request; nobody types "shipped".
- **close** belongs to the owner, once the work is delivered.

`flotilla work show <branch>` prints a row, what it requires and goes after, and its history. `flotilla status
--stalled 2` adds the rows that have not moved for two hours. The ledger lives in the state directory, not in git, and
every session reads the same one.

A row names the rows it builds on at its claim, `--requires a b --requires c` keeping all three. When a link turns out
wrong - a row from an early plan whose commits the tip never carried - its owner or the orchestrator changes it on the
record, without a re-cut: `flotilla work requires <branch> --drop <row> --why "<why>"`, or `--add <row>`. A drop is
refused while the tip still carries commits of that row that are not on trunk.

A wait names whom it waits on. A short name - `--on "orchestrator 4"` where the live session is `myapp-orchestrator
4` - is recorded as the one live session it means, and the move says so; a name the ledger knows that is no longer
alive is refused with the live names, since a wait on it would never be seen to end. Words that name no session (`the
lane`, `CI`) are recorded as written.

**When a builder is stuck.** A main or minor session stuck on a technical problem - one goal has not given way to
three different approaches, or 45 minutes brought no new result from a probe - marks its row `wait --on "consult"`
and writes down the facts: each command it ran and the tail of its output, no guesses. It raises two in-session
subagents that get those facts and its tree and nothing of its guesses: an expert, who returns up to three
explanations, each with a command that would confirm or refute it, and a researcher, who names the failure and the
usual cure. The builder runs the probes itself, goes on from the explanation that held and names it in the fix's
commit message; after two rounds without one, the question comes to you through the orchestrator. A second opinion
that has read the builder's reasoning tends to agree with it, which is why the helpers start from facts. The mark
silences no watch: a builder idle under it has dropped the ball. The thresholds are a first guess, not yet measured on
live work.

## The person's part

flotilla is built so that you are asked as rarely as possible, and so that what you are asked is exactly what you
approve.

- **Permission questions.** In `ask` mode a background session cannot show you a prompt; its question goes to the
  orchestrator, which shows it to you with `/flotilla:permit`: who asks, the full command or input, the directory it
  runs in, and three answers - allow once, allow for the session (what that adds is said in words), or deny with a
  reason. Everything a question shows was written by another session, so it is printed as data: control characters
  and hidden Unicode are made visible, and nothing is cut. An allow carries a mark over exactly what you were shown, so
  it cannot be recorded for another question, or for this one changed since. A question nobody answers in nine
  minutes (`[broker] wait_seconds`) is refused on its own.
- **Approving merges.** If onboarding recorded that a person authorizes merges, no work reaches trunk until you run
  `flotilla work approve <branch>` yourself, for the revision the reviewer accepted. The orchestrator shows you the
  batch (`/flotilla:brief`) and the exact command; you type it with `!` in front in your own Claude Code session -
  the orchestrator's session too, when it is yours - or run it in a terminal. Claude never runs it for you: the
  guard refuses it as a tool call, because a model in your session would otherwise pass for you. A background
  orchestrator's prompt is not yours: `!` there runs in a background session and is refused. The sender's queue, the merge check, the push guard and the
  pre-push hook all ask for your approval, and there is no override for it.
- **Onboarding.** Only you record onboarding answers and write the profile; a background session is refused.
- **Questions of judgement.** A session that needs your decision records `flotilla work wait <branch> --on "the
  person" --why "<what>"` and tells the orchestrator, which brings it to you.

Never answer Claude Code's prompt for `flotilla permit answer` or `flotilla work approve` with "don't ask again":
that turns every later answer into the model's.

## Long runs and the lane

Two full test suites at once can exhaust a machine's memory, and a run killed that way can look green to the command
that started it. The **lane** books the machine for long runs:

    flotilla lane run --for <branch> -- <command>

It waits its turn, runs the command, releases the booking and records the run on the row. `/flotilla:lane` shows who
holds it and who waits and why - an unbooked run computing is listed too, with its directory, since its memory is
simply not free - low memory, and CI using this machine; a booking whose process is gone is swept when the lane is
shown. The lane is a booking, not a lock: a run started outside it is not stopped - the command guard warns about it.

**The lane keeps memory free above Claude Code's own line.** Claude Code stops the background commands of a session
idle for 30 minutes once the machine's free memory is under a tenth of it and under 4 GiB - a lane run with them,
waiting or running. The lane's floor (`[lane] memory_floor_mb` in the profile) is by default 512 MB above that line
on the host (on a 16 GB machine about 2.1 GB; at least 1500 MB, or a quarter of a small machine); a floor you set
under the line is kept, and `flotilla lane` says so. `flotilla lane` also shows what Claude Code's own processes
hold, every project's, and when free memory falls under the floor the orchestrator of each project with a run booked
is told which of its runs Claude Code would stop if their seats sit idle.

**Runs share the machine by memory and priority** (0.30). A run starts when the memory it needs is free now: its
history's peak, or, for a command never measured, the 75th percentile of the first runs measured on this machine
(1 GB until 20 are). A run that needs a fifth or more of the memory the lane can give is heavy. Heavy runs together
stay within 1.5 x the machine's cores by their measured busiest stretch, and leave 20 % of the memory to light
runs; at most 10 runs hold the lane at once. The line is ordered by priority - a run's purpose (push 1.0, handover
0.7, a reviewer's run 0.5, any other 0.3), how long it has waited (full at 10 minutes) and how long it has run (full
at 15):

    P = 0.2 * purpose + 0.3 * wait + 0.5 * run time

A light run passes a heavy one that does not fit; no heavy run passes a higher heavy one that does not fit. A heavy
run that has waited ten minutes and still does not fit **drains the lane**: no new run starts behind it, light ones
neither, until the runs ahead of it end and it fits - save a light run that takes none of its room: one that by its
estimate ends before the heavy run fits, by the estimates of the runs ahead, or that fits beside it then (with no
measured estimate in the way, none passes) - but not while a run that looks hung, or one taken by hand, holds the
lane, since no wait ends those. Nor when it would not fit in an empty lane either - the memory it needs is held
outside the lane, by Claude Code's sessions most often: the other runs pass it, and its orchestrator is told what it
needs and what holds the memory. A heavy run starts in an empty lane only once its memory is free, or held by the
lane's own runs (a run larger than what retiring the sessions could free still starts alone, and its orchestrator is
told it may be killed - split or narrow it - where a lane daemon runs; where Claude Code's processes cannot be read,
on macOS, the rule is off). Each waiter's reason says, where the runs ahead of it have estimates, when it should fit
by them at the earliest ("it fits in ~12 min at the earliest").

**A younger run is frozen, never killed.** When a run of higher priority does not fit, the lane may freeze a lower
one to make room: never one in its first minute, never one that has run 15 minutes, never a heavy run for a heavy
one, and never a receipt whose tier says `freeze = false` in `.flotilla/project.toml` (a test that times itself or
holds a lease). On Linux with a user systemd each run starts in a scope of its own; a freeze stops it and moves only
the memory the waiter needs to swap, so the run comes back in seconds (about 13 s for each gigabyte moved). On macOS,
and on Linux without a user systemd, a freeze is a stop by signal; the waiter starts only when the memory shows free,
and any freeze held two minutes for a waiter that still has not started is let go. A frozen run waits again keeping its first ask and its run time,
its ceiling stops while it is frozen, and a red after a freeze says so. A freeze never leaves the machine's swap more
than 80 % used. A frozen command never stays frozen for a wrapper that died or hung: the next grant thaws it.

| key (`machine.toml` in the state directory, yours) | default | meaning |
|---|---|---|
| `lane_cpu_factor` | 1.5 | heavy runs' combined cores, times the machine's cores (1-4) |
| `lane_light_reserve` | 0.2 | the share of memory heavy runs leave to light ones (0-0.5) |
| `lane_heavy_mb` | unset | the memory heavy runs take together, in MB (256 and up), in place of the share `lane_light_reserve` leaves; it never gives memory the machine lacks |
| `lane_immortal_minutes` | 15 | run time after which a run is never frozen (1-240) |
| `lane_freeze` | on | `false`: admission and order only, nothing is frozen; `flotilla doctor` recommends keeping it on |
| `lane_max_runs` | 10 | runs holding the lane at once (1-64) |
| `lane_freeze_ceiling_minutes` | 10 | the longest one freeze lasts, whatever holds its room (2-240); then the run is thawed - it may run beside the run that took its room, so memory may overcommit - and its own process freezes it no more |
| `lane_freeze_total_minutes` | 10 | the longest a booking stands frozen in all, over every freeze and whoever ordered it - the lane daemon or a forged order (2-240); then it is thawed and never frozen again - it may run beside the run that took its room, so memory may overcommit; it keeps a ceiling that grows with it, and lower runs are frozen for it when it is pressed |

`lane_capacity` no longer has an effect; `flotilla lane` and `flotilla doctor` say so while it is set. While a seat
of a flotilla before 0.30 waits, the lane counts every run against `lane_capacity` as before, until it goes. A
booking taken by hand (`flotilla lane take`) is a heavy run of every core: it takes the heavy room and is never
frozen. A booking whose `--wait` ran out and that the same session makes again for the same command within 10
minutes keeps its place. A waiter notices a release within a second. `flotilla lane` shows each run's priority and
its parts, whether it is heavy and its memory now, when it becomes immortal, and for each frozen run by whose order.

**Projects sharing a machine.** `lane_share = "fair"` in `machine.toml` breaks ties between runs of equal priority
by project: the project holding the fewest runs and served least recently in the last day goes first, and when
several runs start at once each one counts as its project's turn before the next is chosen; within a project the
order is unchanged. A waiter its own project's checks hold back (CI on this machine, a memory floor) is passed over
until they let it through. Only seats on flotilla 0.25 or later take part - an older seat keeps its
place in line and is never left waiting for a seat that yielded to it - so the protection reaches a project once its
fleet is updated.
`flotilla lane` shows the mode and each project's waiters and last turn.

The lane is also where a fleet loses its time. Measured on a fleet that ran three days: the way from "handed over"
to "on trunk" grew about tenfold after the first hours, almost all of it waiting for the lane, while the model's own
turns slowed about twofold as sessions' contexts grew. So flotilla spends the lane carefully:

- **nothing is tested twice** - a test tier already green over the same files (an author's tip and a sender's merge
  that changes no file) is reused, and a receipt with nothing left to run does not queue at all. A tier that reads
  the history and not only the files - commit messages, what a merge commit carries - says `reuse = false` in its
  `[[tests.tier]]` and runs over every commit;
- **a run has a ceiling** - for a receipt, ten times the slowest tier measured on this machine and at least ten
  minutes; for any other run, at least half an hour; `[lane] max_run_seconds` in the profile or `--max` for one run
  set another. Past it the run is stopped with every process it started and recorded as killed. `flotilla lane stop`
  stops your own run sooner. A process that left the run's group and still holds its output - an editor started in
  a session of its own - is ended too once the command is gone (Linux; elsewhere the run is let go and says that
  something may still run). A server the run started that closed its output is left alone;
- **a run that looks hung is named** (Linux) - held ten times its estimate (and at least ten minutes) while its
  processes used next to no CPU for ten minutes: `flotilla lane` marks it, and the orchestrator of its project is
  told. It is its owner's to stop - a run waiting on a network or a licence computes nothing either;
- **a run cut short is named** - when its `lane run` was killed (Claude Code ends background shells under memory
  pressure), the lane daemon releases its booking as killed with no verdict, and the orchestrator of its project is
  told to have it booked again, for six hours or until it is. On Linux the daemon also ends what is left of its
  command - only processes whose own environment names that run and its client, never on a journal's word;
- **a fresh tree is set up once** - the profile's `tests.setup_command` (`npm ci` beside a `package-lock.json`, found
  at onboarding) runs before a tree's first receipt and again only when its lockfile changes.

**Every run in the lane is measured.** A `lane run` or a receipt records how long it took, its peak memory (every
process it started, a browser in its own process group included), the cores it used and how busy the machine was
meanwhile. Runs of one command are joined by a ladder of signatures - the exact command with the seat's tree path
replaced, then with hashes, ports and temporary files removed, then the program, then the project - and `flotilla
lane` shows each booking's estimate and where it comes from (`estimate: 40 s, 6.9 cores, 1.7 GB (5 runs (exact
match))`). This is the first stage of admission by resources (`docs/specs/2026-10-05-lane-resource-admission-design.md`):
admission itself is unchanged, and the next stages admit by a budget of cores and memory and let short runs overtake
long ones.

## Rented machines (rig)

Some runs need more than this machine - a GPU for WebGL screenshots, cores a laptop lacks. `flotilla rig` keeps
the safeguards for machines rented by the hour. **It is off** until you turn it on. A seat runs a command on a
rented machine with `flotilla rig run` and gets its output, its exit code and its artifacts back.

- **Rental services are adapters chosen by name**; this version carries `vast` (vast.ai). A new service is one
  adapter file under `flotilla/rig/providers/` passing the shared contract suite.
- **Turning it on is yours alone:** put the service's key in `~/.config/flotilla/rig/<service>.key` with `chmod 600`
  (for vast.ai a scoped key with `instance_read`, `instance_write`, `misc`), then type
  `! flotilla rig enable --provider vast` in your own session (or run it in a terminal). `flotilla rig disable` turns it off. Claude's tool calls cannot run either,
  and cannot edit `machine.toml`, the key or the rig's state directory with their edit tools.
- **Money is spent only inside a session you open.** A seat that needs a machine and finds no session open is
  refused, and its request goes to the orchestrator, which relays a ready line to paste:
  `! flotilla rig open --hours 2 --budget 1 --for r3`. The line carries the request's id, never a session's text;
  `--for` reads the reason back from the journal. Its hours and budget are your suggestions in `machine.toml`,
  `rig_default_hours` (2, never above `rig_max_hours`) and `rig_default_budget` (1 $); they only fill in the line,
  so you still name the money each time you paste it, and you change the numbers before pasting when one task
  needs more. `flotilla rig close` ends the session and the reaper drains its
  machines. Requests belong to the project that made them and expire after a day.
- **A session serves the projects you share it with.** It starts with the project whose request opened it (or the
  repository you opened it in; outside one, every project). Another project's seat is refused before anything is
  rented - `rig run`, `rig up` and `rig down` alike - and its orchestrator relays the line
  `! flotilla rig share <project>`; `! flotilla rig unshare <project>` takes one off - both are the person's moves, refused
  to a Claude tool call. `flotilla rig` shows whom the
  session serves, what each project's runs cost of it and the machines' idle time; runs that share a machine split
  its minutes.
- **Images are yours to allow.** `rig enable` writes `rig_images` into `machine.toml` with one default
  (`mcr.microsoft.com/playwright:v1.64.0-noble`, Node 24); a project's `[rig] image` is only a wish. A seat asking for another
  image is refused and its request relayed as `! flotilla rig allow-image <image> --for rN`.
- **Inside a session a seat raises a machine with `flotilla rig up`** - short calls (`--wait`, 90 seconds by default) that
  resume the machine coming up rather than make a second one. It refuses an image you have not allowed and a machine
  that would pass the session's budget. vast datacenter hosts only. It takes the cheapest offer within your
  ceilings, and when vast answers that the offer can no longer be rented - its listing lags behind its market - the
  next one, up to five, all within the same ceilings; any other failure is refused at once, since it may come after
  the machine was made. A try that rented nothing frees the machine ceiling at once rather than at the next reap.
- **A watchdog runs on the machine** and asks the service to destroy it (or, failing that, to stop it)
  `--watchdog-minutes` (default 45, 5 to 45) after our last heartbeat. `rig run` renews the heartbeat and the lease every 5
  minutes while it runs; an idle machine is given back after 15 minutes. It needs curl, node or python3 in the image. On vast the destroy is allowed (live check, 2026-10-07).
- **`flotilla rig run [--put P]... [--get P]... [--env NAME=VALUE]... [--exclusive|--shared] -- COMMAND`** runs one
  command there:
  - nothing is spent before the gate: rig on, a session open, `--root` this very tree, a committed HEAD (a tracked
    file changed since must be committed or passed with `--put`);
  - **several runs share a machine, packed by estimates:** what a run will take comes from the runs of the same
    command measured before it (a command never measured: 4 cores, 2 GB, 2 GB of GPU memory); a run starts when its
    memory and GPU memory fit what the running runs leave (and past two runs, its cores), the longest first and
    short ones filling the rest; a run waiting 10 minutes is senior, and later runs leave it the room it needs.
    Past two runs the machine's live free memory and GPU memory must agree too. A waiting run says why it waits,
    its place in the session's line and, by estimates, when it starts and ends, and keeps waiting until the session
    ends (`--wait` lowers it) - for an offer too: with nothing to rent within your ceilings it asks the market again
    every minute, spending nothing until something is rented and never trying again an offer it found gone. A run
    that by estimates ends after its session is told so before it starts, not refused;
  - **an exclusive run is alone on its machine** (`--exclusive`, or `[rig] exclusive = true` for every run of a
    project; `--shared` overrides the profile): it starts only on a machine with nothing on it, nothing starts beside
    it, and while it waits every run that came after it waits too, so shared runs cannot starve it. Only for runs whose
    result is a measurement in real time (fps, frame timing, audio captured as it plays, a benchmark): a neighbour
    skews the measurement, not the work. Tests, builds and frames rendered one by one share the machine as usual, and
    `[rig] exclusive` is for a project whose rig runs are almost all such measurements;
  - the revision travels once per machine (`git archive`, checked by sha256 there); each run works in its own copy
    and runs the profile's setup (`[rig] setup_command`, else `[tests] setup_command`) itself, with download caches
    shared on the machine;
  - `--put` sends untracked files and never `.env*`, `*.pem`, `id_*`, `credentials*`, `.npmrc`, `.netrc`,
    `.pypirc`, `.git`, a symlink, or anything under `~/.ssh`, `~/.claude`, `~/.config/flotilla` or flotilla's state;
  - `--get` brings paths back after the run, red runs and stopped ones too (a stop spends at most 120 s on it),
    through a temporary directory, at most 500 MB, and only
    artifact types (images, video, sound, `json`, `csv`, `tsv`, `txt`, `log`, `md`, `pdf`; more with
    `[rig] get_types`) - any other file is left on the machine and named; each path replaces the local one whole
    (untracked files in it go); never
    into `.git`, `.claude`, `.flotilla`, `.github`, `.vscode`, `node_modules`, `.venv`, `.envrc` or a tracked path;
  - `--env` sets a variable there; names holding `KEY`, `TOKEN`, `SECRET` or `PASSWORD` are refused, and values are
    expanded by your own shell before flotilla sees them;
  - ssh reads none of your ssh config (no agent forwarding to a stranger's host);
  - the exit code is the command's; `124` its ceiling (`[rig] max_run_seconds`, default 1800); `75` the connection
    broke (the machine is asked how the run ended; one that cannot be asked for two minutes is drained, under every
    run on it); `130` stopped by a signal; `2` refused (with no offer within `--wait`, it says so); `3` no room
    within `--wait`. The last line, on stdout and
    stderr, names the verdict; `flotilla rig` keeps it;
  - each run is measured on the machine (seconds, peak memory, cores, GPU memory), and those measurements are the
    estimates the next runs are packed by; the machine's size is its container's, not its host's.
  It takes minutes: seats call it in the background and confirm the verdict with `flotilla rig`. `--max S` lowers one
  run's ceiling; `flotilla rig stop jN` stops your own run (the person may stop any) - it ends on the machine and is recorded
  `stopped`, or `gone` with exit 1 when the machine cannot be reached.
- **`flotilla rig down`** gives the session's idle machine back at once instead of after 15 idle minutes: one reaper
  pass destroys it, then the provider's listing is asked (about 30 s) until it is gone, else the reaper confirms it
  within 5 minutes. It is refused while a run is on the machine or waits for one, within 5 minutes of the machine
  coming up unused (a seat may be about to run), and within 5 minutes of another seat's run ending on it; exit 2 when
  any machine was refused. The session stays open; a `rig run` meanwhile waits for the machine to go and raises a
  new one. Seats call it when they foresee no rig run within five minutes.
- `flotilla fleet` shows rig lines first: the open session, each machine, and loud lines for a STUCK machine, a
  silent reaper or a failed one, repeated every half hour until they clear.
- Ceilings, yours too, in `~/.local/state/flotilla/machine.toml`: `rig_max_machines` (1), `rig_max_hourly`
  (0.60 $), `rig_max_hours` (8). A value that is not a positive finite number reads as its default; `flotilla
  rig` names such a key, and a refusal at the hours ceiling says the default stands in for it.
- `flotilla rig` shows sessions, machines, what they cost at least, and when the reaper last ran. Beside the local
  count it shows the account's credit at the session's open and now, and how far it moved, read when the session
  opens and at the end of every reaper pass. The local count is a floor for the session (traffic and storage are
  billed apart); the credit moves with everything the account is billed for - this session's machines and anything
  else on the same account - and a top-up shows as the credit going up. A key that may not read the account says
  so, and the rest works as before. Nothing of the account but that one number leaves the adapter - vast's answer
  also carries the account's own key, session and address.
- `flotilla rig reap` runs from your crontab every 5 minutes while anything is rented, under a line marked
  `# flotilla rig reaper` that removes itself when nothing is. The line runs a small launcher kept in flotilla's state
  directory, so it survives plugin updates; with flotilla uninstalled, the launcher itself destroys the instances
  this machine labelled. The reaper drains a machine whose lease expired, that sat idle 15 minutes, whose session
  ended or neared its budget, that the service stopped or no longer lists (two passes agreeing), or that took over
  15 minutes to come up; destroys it only when vast lists it under the label flotilla gave it; and calls it gone
  only when a later listing no longer shows it. After three passes it says STUCK. An instance without this machine's
  flotilla label - one you made by hand - is never touched.
- If cron does not run on this machine (WSL by default), `flotilla rig` and `flotilla doctor` say the reaper is
  silent while anything lives. Silence is counted from the later of the reaper's last pass and the opening of the
  session that needed it again, since its line was gone while nothing needed it.
- Limits of `rig run`: host keys are trusted on first use, per machine; a process that clears its environment
  escapes the run's tag and outlives its stop; the image needs GNU tar and coreutils.
- Limit: every session runs as your user. A shell command that writes these files is not caught; the guards close
  the commands and the edit tools, the honest paths.
## Guards

Before a Bash command runs, flotilla refuses a few commands that do silent damage:

- **revert** - a checkout, restore, reset or clean that would destroy uncommitted work; it names the fix that works
  for that form. It reads `git clean` the way git does (abbreviations, `--no-dry-run`, `-e` values) and lists what
  would be removed without ever running a clean itself.
- **line edit** - an in-place `sed` edit addressed by line number, which lands on the wrong line after any other edit.
- **push receipt** - a push to trunk or a tag, `gh pr create`, `gh pr merge` or `gh workflow run` without a green
  push receipt over exactly what is pushed. `gh pr merge` must name the checked head with `--match-head-commit`, so a
  later push to the pull request cannot be merged in its place. A door is judged by the project it acts on, wherever
  the session stands. `FLOTILLA_GATE_OVERRIDE="<why>"` at the head of a push lets a missing receipt through and
  records the reason; it never waives a missing approval. When the guards themselves fail, a command that may push
  is refused at the hook with no override - neither the command's text nor the session's environment opens it - and
  the person runs it themselves, with `!` or in a terminal.
  The same guard asks **who lands**: a session that holds one of the project's posts pushes to trunk or a tag, or
  runs `gh pr merge`, only if its post has the `land` move - the sender's. A call answers to the session that made
  it and to every seat its process runs under, so a session a seat starts inside itself is that seat's. Anyone
  else in the fleet is refused and told where the work goes: handed over, and landed by the live sender the
  refusal names; with no live sender, the seat tells the orchestrator, and the orchestrator tells you. This
  refusal has no override, and such a seat gets it too where what it pushes or merges could not be told - a
  `gh pr merge` without `--match-head-commit`, a tree named through a variable. A session that holds none of the
  project's posts - your own, another project's seat - is judged by the receipt and the approval alone, and where
  nobody can say which session calls, a push that lands is closed.
- **lane** - a warning, not a refusal, when a long run starts outside the lane.

A tree whose own `.flotilla/project.toml` does not parse leaves the guards on: they follow trunk's rules, trunk named
by origin's default branch, and a command that passes is told the file is broken.

The guards judge every Claude Code session that has flotilla on and works in the repository, not only the fleet's:
a project with its own merge routine keeps it through the sender, or by your own hand after `!`, which the command
guards never see. They read the rules from origin's trunk; until trunk carries a profile - the onboarding's own
branch - they judge by the tree's. Onboarding says both before your yes; work made before flotilla, open pull requests
among it, is organize's to offer. Where you authorize merges, the onboarding's own pull request is yours to merge: no
session can yet. A pull request the ledger or organize tracks is changed only by `flotilla organize apply` and the
sender's own moves: the organize guard refuses `gh pr close`, `gh pr edit --base`, a REST or GraphQL write to it, and
`gh stack` from a session.

Two git hooks back them, installed only with your yes, one each (`/flotilla:guard`): `pre-commit` refuses a rewrite of
a shared file another open row has reserved (appends always pass), and `pre-push` asks git what is actually pushed,
so a push hidden inside a script is judged too.

The command guards read the command line, not the shell: a command inside `eval`, `sh -c`, `$( )` or a script is not
seen. The pre-push hook covers pushes; nothing covers `gh api` calls that merge or move refs directly.

## What it costs

- **Memory.** Each background session is a full Claude Code process. On the field fleets a seat took about 0.8 GB
  with its MCP servers narrowed to what its post declares, and several times that when every seat started every MCP
  server the user had enabled.
- **Usage.** Each session is billed like any Claude Code session you start yourself; a fleet of six costs roughly what
  six sessions cost. Reviews read whole branches; onboarding can put reviewers on the strongest model, which costs
  more per review.
- **Your attention.** In `ask` mode, expect permission questions until your allow rules cover the commands the project
  needs; `/flotilla:permit` answers them one at a time.

Before you start, know plainly:

- **Sessions keep running** after you close the terminal you raised them from; they stop when you retire them or
  stand the fleet down, or when Claude Code's daemon retires one that stood idle for hours - a seat with open work
  holds a scheduled task that keeps it from that. A message sent to a retired background session wakes it again.
- **There is no usage cap in flotilla.** A fleet spends until you stand it down; watch your plan's usage.
- **`auto` mode means unattended commands run as you**, decided by Claude Code's classifier, in your project and with
  your credentials. Start with `ask` until you have seen what the fleet does.

## What flotilla does on your machine

So nothing comes as a surprise:

- **Hooks.** At session start and before each prompt it prints a few lines: who the session is and whose move it
  holds. Before each Bash command it runs the guards, which may refuse the command. When a background session tries to
  stop while it holds a move and records no wait, it is asked once to move or record the wait. A background seat
  with open work and nothing scheduled is asked, at the same stop, to schedule flotilla's keep-alive task, and to
  delete it once its work is done ([The posts](#the-posts)). At a session's start, at the end of each turn and at a
  model switch it records which model and Claude Code version the session runs on. A background session
  other than the orchestrator that tries to ask you a question (`AskUserQuestion`) is refused and told to send it to
  the orchestrator, since nobody is attached to answer it. In `ask` mode a background session's permission request
  goes to the orchestrator; it is refused when nobody answers in nine minutes, at once when no orchestrator is alive,
  and always for the orchestrator's own requests - answer those by attaching to the orchestrator.
- **Background sessions.** `flotilla spawn` starts `claude --bg` sessions with the permission mode your profile names
  and each post's instructions as their system prompt. They run as you, with your credentials.
- **Worktrees.** Each seat gets a git worktree beside the repository (`<repo>-<post>-<n>`). Retiring a seat keeps its
  tree; remove it with `git worktree remove` when nothing in it is needed.
- **Stopping processes.** When you retire a seat, flotilla stops the session, then sends SIGTERM to processes the
  session left running detached - a dev server or a browser started with `nohup` - in its tree or its job directory.
  It spares anything started after the stop, anything another user owns, systemd services, anything with a terminal,
  and anything under a live session, and it names what it stopped and what it spared.
- **State.** The ledger, receipts, permission questions and override records live in `${FLOTILLA_STATE_DIR}` if set,
  else `${XDG_STATE_HOME:-~/.local/state}/flotilla/`, closed to other users (0700). A permission question carries
  the call it asks about (a command, a file's new content); that call is dropped as soon as the asking session has
  its answer or stops waiting, and the rest of the record - who asked, when, the answer - a day later. The directory survives plugin updates and uninstall on purpose; `flotilla doctor`
  prints its path.
- **Git hooks.** `pre-commit` and `pre-push` are written into `.git/hooks/` only when you say yes in `/flotilla:guard`.
- **Network.** `git` to your repository's origin (`ls-remote`, `fetch`, and the one push of `onboard publish`) and
  `gh` to GitHub (pull requests, CI runs), with your credentials; nothing to any other host. The full list is in
  [PRIVACY.md](PRIVACY.md#network).

## Known limitations

What flotilla does not do yet, or does only partly. Each one was met in a field test.

- **No Windows.** Linux and macOS only; see [Requirements](#requirements) for what macOS skips.
- **One lane per machine, shared by every project's fleet.** Runs share it by memory and priority (see
  [Long runs and the lane](#long-runs-and-the-lane)); the numbers behind it - the reservation window, the default
  memory of a new command, the heavy mark, how long a freeze order waits for an answer - await a field test with two
  fleets on one machine.
- **Long-lived seats get slower.** A model turn over 600k tokens of context took about twice as long as one under
  100k. flotilla does not replace a seat by itself yet; after many tasks, retire a seat that holds no open work
  with `/flotilla:retire` and raise a fresh one with `flotilla spawn --fill`. Your own leading session is not
  replaced that way - start a fresh session and lead from it.
- **In `ask` mode, permission questions wait for the orchestrator** - and when the orchestrator is your own session
  and is itself waiting on you, a seat's question waits too and is refused, after about nine minutes by default; an
  answer you give after that is not kept, and the seat has to ask again. `auto` mode, which onboarding recommends,
  routes no such questions.
- **The leading session's name comes through a hook** that measured working on Claude Code 2.1.287. If your version
  does not show the name after three messages, flotilla tells the session to ask you for `/rename <name>`.
- **flotilla reads three of Claude Code's own records**: the session list of `claude agents --json` (a published
  interface), and two files that are not - the session registry in `~/.claude/sessions/` and the trust record in
  `~/.claude.json`. A Claude Code release that changes one of them does not break flotilla with an error; it blinds
  one of its checks. After updating Claude Code, run `flotilla doctor`: its `census-shape`, `registry` and
  `trust-record` lines compare each record with the shape measured on Claude Code 2.1.289 and name what goes blind.
- **Auto mode is not offered for every model.** Claude Code has refused it for some (seen with Haiku);
  `flotilla spawn --dry-run` warns about such a seat, and `flotilla spawn` warns again after raising it - pick
  another model or `ask` mode for that post.
- **Most of a project's rules are read from origin's trunk as this checkout last fetched it** - the local
  `refs/remotes/origin/<trunk>`, or the tree's own profile before onboarding reaches trunk. A session that moves
  that ref, or renames trunk in its own profile, changes the rules the next flotilla command reads: the revert and
  line-number guards, the lane, file reservations, event scripts. The classifier sees the command that does it.
  The push guard, the `pre-push` hook, the person's approval and every allow ask origin instead - but a session can
  still reconfigure its own checkout around a client-side guard; see
  [Security model and its limits](#security-model-and-its-limits) for what protects trunk.
- **A broken profile on trunk closes trunk.** If the profile on origin's trunk cannot be read, every push to trunk
  is refused, the one that would fix it included. The same holds for a post there that cannot be read - who may
  land is then not told for anyone. You fix it from your own terminal with `git push --no-verify`.
- **It does not isolate sessions from you or from each other** - see the next section.

## Security model and its limits

flotilla assumes a fleet session can be **overeager or misled** - it read a malicious file, a web page, or a message
from another session - and keeps such a session from acting for you: it cannot answer permission questions, record
onboarding answers, approve merges, widen its own permission mode, push to trunk without a receipt over what it
pushes, or record a move under another session's name. Text one session writes reaches you and other sessions as
data, never as instructions.

It does **not** defend against a determined program running as your user. Every session runs as you, so a session
that writes the ledger file directly, detaches a process with a pseudo-terminal of its own, or drives the model in
your own interactive session can still pass for you. Against that, the last gate is Claude Code's own permission
prompt in `ask` mode. If you need isolation from the code a fleet works on, run Claude Code inside a sandbox.

**The push guards are a check on what a session pushes, not a lock on your repository.** They read trunk and its
rules from origin, read git's history with replace refs and grafts switched off, and the `pre-push` hook asks the
destination git itself names. They catch a session that pushes unreviewed or unapproved work - or work that is not
its to land - by mistake, or because it was told to. A session set on getting around them still can: it owns its
checkout - its git config, its remotes, its objects, `git push --no-verify` - and a guard running on that checkout
can only judge what it is shown. Who pushes is told the same way, from what the machine shows: a process a seat
detaches from itself is no longer seen as that seat's, a session is known by the name it was started under, a
push or a merge made from a directory outside every flotilla project is judged by no project's rules - a seat's
merge there is still asked for its post -, and in your own session a push hidden in a script is not told apart
from one you typed after `!`. The lock
is on the server: **protect your trunk on GitHub** (Settings → Rules → Rulesets, or Branches → branch protection) so
it accepts changes only through pull requests with the reviews and checks you require. The pull-request flows work
with that on; the `direct` flow pushes to trunk itself, so pick a pull-request flow, or let the ruleset allow the
sender's pushes knowing what that leaves to flotilla. With such protection, the push guards are a second, earlier
line rather than the only one.

The 2026-10-01 security review, its 25 findings and how each was fixed are recorded in
`docs/specs/2026-09-22-decisions-log.md` (decisions 171-189).

## Updating, and removing flotilla

**Update.** Finish or stand down the running fleet first, then:

    claude plugin marketplace update flotilla
    claude plugin update flotilla@flotilla --scope project

With a pinned release, name the new tag instead of updating the marketplace (it would stay on the old tag), and commit
the changed `.claude/settings.json`:

    claude plugin marketplace add TensusDS/flotilla#v<new> --scope project
    claude plugin update flotilla@flotilla --scope project

Restart the sessions so they load the new version, and bring `.flotilla/posts/` up to the new templates (see
[The posts](#the-posts)). What changed in each release: [CHANGELOG.md](CHANGELOG.md).

**Remove.**

    claude plugin uninstall flotilla@flotilla --scope project

then, if you want nothing left: delete `.flotilla/` from the project, remove the seat worktrees (`git worktree list`
names them), delete `.git/hooks/pre-commit` and `.git/hooks/pre-push` if you installed them, and delete the state
directory.

## Development

```bash
uv run --with pytest python -m pytest -p no:cacheprovider tests/                   # the suite
uv run --python 3.11 --with pytest python -m pytest -p no:cacheprovider tests/     # the lowest supported Python
GIT_CONFIG_GLOBAL=/dev/null uv run --with pytest python -m pytest -p no:cacheprovider tests/   # no git config
python3 tools/check_no_cyrillic.py                                                 # the English-only gate
python3 tools/check_version.py                                                     # the version moved with the code
claude plugin validate .                                                           # the manifest
```

What each check is for, the rules every change keeps, how a release is made and how to try a change in a real
Claude Code: [docs/development.md](docs/development.md). The design is in `docs/specs/2026-09-22-flotilla-design.md`;
every decision since, with its reason, is in `docs/specs/2026-09-22-decisions-log.md`.

## Support, privacy and security

- Questions and defects: [GitHub issues](https://github.com/TensusDS/flotilla/issues) - see [SUPPORT.md](SUPPORT.md).
- What flotilla reads, stores and sends - only to your own origin and GitHub: [PRIVACY.md](PRIVACY.md).
- A vulnerability: report it privately - see [SECURITY.md](SECURITY.md).

## License

MIT - see `LICENSE`.
