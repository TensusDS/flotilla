"""`flotilla spawn`, `flotilla retire`, `flotilla revive`, `flotilla restart` and `flotilla fleet`."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

from flotilla.core import config, paths, repo
from flotilla.core import platform as plat
from flotilla.core.census import CensusUnavailable, read_census
from flotilla.core.text import visible
from flotilla.core.identity import find_calling_session
from flotilla.core.storage import LocalLogStore, StorageCorrupt
from flotilla.fleet import compaction, compose, launch, names, plugins, retire, spawn, strangers
from flotilla.ledger.actor import NO_CENSUS
from flotilla.ledger.commands import open_ledger
from flotilla.ledger.errors import MoveRefused
from flotilla.posts import PostError


def census():
    if os.environ.get(NO_CENSUS):
        raise CensusUnavailable(f"{NO_CENSUS} is set")
    return read_census()


def census_for(ledger, base=None):
    """The census as the fleet reads it: the seats it misses are asked whether Claude Code holds them at start on
    a question (field test 2026-11-07, S3) - such a seat is listed with no process and reads as gone, so `fleet`
    called it not running and `fleet down` removed its tree and left it waiting. `base` is the census it adds to
    (`census` by default). Only when a seat is missing does it pay a second `claude agents` and a `claude logs`
    per bare row of that name."""
    from flotilla.core import census as census_module

    def ask():
        sessions = (base or census)()
        seats = {row.owner: row for row in retire.post_rows(ledger) if row.owner}
        roots: list = []

        def ours(item) -> bool:
            """The session is this project's seat of its name: its recorded session, or one working in the
            repository - the census is machine-wide, and another project's seat may carry the same name."""
            from flotilla.ledger import project
            row = seats.get(item.name)
            if row is None:
                return False
            if row.session_id and item.session_id == row.session_id:
                return True
            if not item.cwd:
                return True   # a census entry with no directory cannot be placed: by its name, as before
            if not roots:
                roots.extend(project.roots(ledger.root, run=ledger.run))
            return project._inside(item.cwd, roots)
        listed = {item.name for item in sessions if item.name in seats and ours(item)}
        missing = set(seats) - listed
        if not missing:
            return sessions
        return sessions + [item for item in census_module.held_at_start(missing) if ours(item)]
    return ask


def calling_session(sessions):
    """The live session this command runs in, or None."""
    source = plat.probe().parent_pid_source
    return find_calling_session(sessions, parent_of=lambda pid: plat.parent_pid(pid, source))


def caller_line(sessions) -> str:
    source = plat.probe().parent_pid_source
    found = find_calling_session(sessions, parent_of=lambda pid: plat.parent_pid(pid, source))
    return f"by {found.name}" if found is not None and found.name else "outside any listed session"


def counts_from(args, profile: dict) -> dict:
    flags = {post: getattr(args, f"count_{post}") for post in compose.FLAGS if getattr(args, f"count_{post}")}
    for item in args.post:
        name, sep, value = item.partition("=")
        if not sep or not value.strip().isdigit():
            raise MoveRefused(f"--post {item}: write NAME=N, for example --post minor=2")
        flags[name.strip()] = flags.get(name.strip(), 0) + int(value)
    recommended = getattr(args, "recommended", False)
    if sum(map(bool, (args.default, args.fill, recommended, flags))) > 1:
        raise MoveRefused("either --default, --fill, --recommended or counts, not more than one")
    if recommended:
        return {}   # computed by _spawn from `fleet size`, where the census and the machine are read
    if args.default or args.fill:
        return dict((profile.get("fleet") or {}).get("default") or {})
    return flags


#: The person's own session is not launched by flotilla, so its compaction window is theirs to set (seat compaction
#: design 2a): the orchestrator's 400k, typed there.
LEAD_WINDOW = ("Seats compact near their post's window; this session is yours, so flotilla cannot set it: type "
               "`/autocompact 400k` here for the orchestrator's window.")


def _lead(ledger, args) -> int:
    """Reserve the orchestrator's name for the person's own session (decision 191): only a person renames an
    interactive session, so flotilla can only issue the name - from the journal, never reissued (review of 0.5.0, I3)."""
    from flotilla.core import caller
    from flotilla.ledger import project
    if counts_from(args, {}) or args.default or args.fill or getattr(args, "recommended", False) or args.dry_run \
            or any(getattr(args, key, None) for key in ("model", "borrow_post", "for_task", "brief")):
        raise MoveRefused("--lead takes nothing else: it names this session the orchestrator; "
                          "`flotilla spawn --fill` raises the rest afterwards")
    refused = caller.person_refusal("leads the fleet from their own session")
    if refused:
        raise MoveRefused(refused)
    post = next((p for p in ledger.posts.values() if p.name == "orchestrator"), None)
    if post is None:
        raise MoveRefused("this project has no orchestrator post in .flotilla/posts/")
    try:
        sessions = census_for(ledger)()   # a held orchestrator leads already: two would lead once it is answered
    except CensusUnavailable as err:
        raise MoveRefused(f"--lead needs the census to keep the name unique ({err})") from err
    mine = project.members(sessions, ledger.rows(), project.roots(ledger.root))
    held = [item.name for item in mine if item.name and names.number_of(post, item.name) is not None]
    from flotilla.fleet import lead
    import datetime as dt
    waiting = lead.pending(LocalLogStore(paths.state_dir() / "fleet"), now=dt.datetime.now(dt.timezone.utc))
    me_now = calling_session(sessions)
    held += [item.name or item.session_id for item in mine if item.session_id in waiting
             and (me_now is None or item.session_id != me_now.session_id) and item.name not in held]
    if held:   # two sessions routing one fleet's work (review of 0.6.8, I2)
        waiting = [item for item in mine if item.name in held and getattr(item, "held_on", None) is not None]
        attach = "".join(f"; {item.name} has not started, a start-up question waits: `claude attach "
                         f"{item.short_id}` answers it" for item in waiting)
        raise MoveRefused(f"{', '.join(held)} already leads this project's fleet; talk to it, or retire it "
                          f"(/flotilla:retire) and run --lead again{attach}")
    taken = {item.name for item in sessions if item.name}
    taken |= {name for row in ledger.rows().values() for name in (row.owner, row.reader) if name}
    from flotilla.fleet import lead
    store = LocalLogStore(paths.state_dir() / "fleet")
    name = names.next_names(post, 1, taken=taken, store=store, reserve=True, now=ledger.now())[0]
    me = calling_session(sessions)
    if me is not None and me.session_id:   # the prompt hook names it on the person's next message (W9)
        lead.record(store, me.session_id, name, now=ledger.now())
        print(f"{name}: this session leads the fleet. Claude Code shows the name once you send your next message; "
              "raise the rest with `flotilla spawn --fill` after that message, so the seats learn this name and "
              "not the old one.")
        print(LEAD_WINDOW)
        return 0
    print(f"{name}: reserved, but flotilla could not tell which session runs this, so it cannot name it. Type "
          f"`/rename {name}`, then send any message; run `flotilla spawn --fill` after that message.")
    print(LEAD_WINDOW)
    return 0


def _unnamed_leads(ledger, mine) -> list[tuple[str, str]]:
    """(name now, name to come) of this project's live sessions that lead the fleet but whose new name the census
    does not show yet. Seats raised in that gap learn the old name, and their letters go nowhere once it changes
    (W14), so --fill waits for it (review of 0.6.7, I1)."""
    from flotilla.fleet import lead
    import datetime as dt
    waiting = lead.pending(LocalLogStore(paths.state_dir() / "fleet"), now=dt.datetime.now(dt.timezone.utc))
    return [(item.name or item.session_id, waiting[item.session_id]) for item in mine
            if item.session_id in waiting and item.name != waiting[item.session_id]]


def _gaps(ledger, counts: dict) -> list[str]:
    """What the fleet would lack once `counts` rise beside this project's live sessions: someone to lead it, and -
    where the profile has the sender merge - someone to merge (alpha field test of 0.6.7, W3). A profile written
    before both were part of every composition raised seats that waited for work nobody routes, and nothing said so."""
    from flotilla.fleet import lead
    from flotilla.ledger import project
    import datetime as dt
    try:
        wanted = compose.normalise(counts, ledger.posts)
        mine = project.members(census_for(ledger)(), ledger.rows(), project.roots(ledger.root))
    except (compose.CompositionError, CensusUnavailable):
        return []
    held = spawn._live_posts(ledger, mine)
    waiting = lead.pending(LocalLogStore(paths.state_dir() / "fleet"), now=dt.datetime.now(dt.timezone.utc))
    leading = any(item.session_id in waiting for item in mine)
    lines = []
    if "orchestrator" in ledger.posts and not (wanted.get("orchestrator") or held["orchestrator"] or leading):
        lines.append("nobody leads this fleet: no orchestrator is alive or raised, and the seats wait for work only "
                     "an orchestrator routes. Lead it from your own session with `flotilla spawn --lead`, or raise a "
                     "background one with `flotilla spawn -o 1`.")
    merger = str(((ledger.profile.get("flow") or {}).get("merge_authorized_by")) or "")
    if merger == "sender" and "sender" in ledger.posts and not (wanted.get("sender") or held["sender"]):
        lines.append("nobody merges: the profile has the sender merge accepted work to trunk, and no sender is alive "
                     "or raised. Raise one with `flotilla spawn -s 1`.")
    return lines


def _fleet_profile(ledger) -> tuple[dict, str]:
    """The profile with the fleet's model named, and the line saying which and from where (fleet model design 5.1);
    refused when no model is named."""
    from flotilla.fleet import model as fleet_model
    from flotilla.onboard import owed
    main = launch.main_checkout(ledger.root, run=ledger.run)
    blocking = [item for item in owed.owed(ledger.profile, state=paths.state_dir(), main=main) if item.blocks_spawn]
    if blocking:   # a decision an update owes the person (fleet model design 5.2): no seat until it is made
        raise MoveRefused(" ".join(f"{item.question} The person answers with `{item.answer}`." for item in blocking))
    try:
        profile = fleet_model.resolved(ledger.profile, state=paths.state_dir(), main=main)
    except fleet_model.ModelUnnamed as err:
        raise MoveRefused(str(err)) from err
    name, source = fleet_model.default(ledger.profile, state=paths.state_dir(), main=main)
    return profile, f"model: {name} (from {source})"


def _spawn(ledger, args) -> int:
    from flotilla.ledger.commands import fleet_note
    said = fleet_note(ledger.root, ledger.profile)
    if said:
        print(f"note: {said}")
    if getattr(args, "lead", False):
        return _lead(ledger, args)
    profile, model_line = _fleet_profile(ledger)   # before anything is counted: a fleet's model is named
    print(model_line)
    if any(getattr(args, key, None) for key in ("borrow_post", "model", "for_task", "brief")):
        return _borrow(ledger, args, profile)
    counts = counts_from(args, ledger.profile)
    recommended = getattr(args, "recommended", False)
    if (args.tasks is not None or args.tasks_file) and not recommended:
        raise MoveRefused("--tasks and --tasks-file size a --recommended fleet; with counts, name the counts")
    if args.fill or recommended:   # the default, or the recommendation, less the posts live sessions already hold
        from flotilla.ledger import project
        flag = "--recommended" if recommended else "--fill"
        try:
            # the census is the machine's (M3), with the seats held on a start-up question (review of 14c5ff8)
            mine = project.members(census_for(ledger)(), ledger.rows(), project.roots(ledger.root))
            held = dict(spawn._live_posts(ledger, mine))
        except CensusUnavailable as err:
            raise MoveRefused(f"{flag} needs the census to see who is alive ({err}); name the counts instead") from err
        if recommended:
            from flotilla.fleet import sizing
            rec = sizing.gather(ledger, tasks=args.tasks, tasks_file=args.tasks_file, census=census_for(ledger), run=ledger.run)
            for line in sizing.render(rec):
                print(line)
            if rec.raise_nothing and not args.anyway:
                raise MoveRefused(f"{rec.raise_nothing}; `--anyway` raises it all the same")
            if "memory" not in rec.caps and not args.anyway:   # nothing measured it against the machine
                raise MoveRefused("free memory could not be read, so nothing measured this fleet against the machine; "
                                  "`--anyway` raises it all the same, or name the counts")
            counts = {post: n for post, n in rec.counts.items() if post != "orchestrator" and n}
        unnamed = _unnamed_leads(ledger, mine)
        if unnamed:
            now_, coming = unnamed[0]
            raise MoveRefused(f"the leading session `{now_}` does not carry its name `{coming}` yet, and seats raised "
                              f"now would learn the old one; run {flag} after the person's next message, which "
                              f"brings the name (or after they type `/rename {coming}`)")
        counts = compose.fill(counts, held)
        if not counts:
            print(f"nothing to raise: the live sessions already hold the {'recommended' if recommended else 'default'} "
                  "composition")
            for line in _gaps(ledger, {}):   # an old default may be whole and still lack a leader (0.6.8, M1)
                print(f"gap: {line}")
            return 0
    store = LocalLogStore(paths.state_dir() / "fleet")
    if args.dry_run:
        try:
            probe = census_for(ledger)   # a held seat's name is taken (review of 14c5ff8)
            listed = probe()
            live = {item.name for item in listed if item.name}
        except CensusUnavailable as err:
            print(f"census: unknown ({err}); names may collide with live sessions")
            live, probe, listed = set(), (lambda: []), []  # noqa: E731
        refused, limited = _limited(ledger, profile, counts, listed)
        said = "passed under --anyway" if args.anyway else "a launch now is refused"
        for line in ([f"{said}: {refused}"] if refused else []) + limited:
            print(f"warning: {line}")
        seats, warnings = spawn.plan(ledger, counts, census=probe, store=store, reserve=False, strict=False)
        main = launch.main_checkout(ledger.root, run=ledger.run)
        narrow = plugins.narrowing(ledger.run, main)
        warnings = warnings + narrow.warnings([ledger.posts[seat.post] for seat in seats])
        for line in warnings:
            print(f"warning: {line}")
        taken = live | {name for row in ledger.rows().values() for name in (row.owner, row.reader) if name}
        for post_name in dict.fromkeys(seat.post for seat in seats):   # why a number is not 1 (F7)
            said = names.numbered_after(ledger.posts[post_name], taken=taken, live=live, store=store)
            if said:
                print(f"note: {said}")
        for seat in seats:
            post = ledger.posts[seat.post]
            print(f"{seat.name}  ({seat.post})  tree {seat.tree}  branch {seat.branch}")
            command = launch.argv(seat, post, profile, main=main, settings_json=narrow.settings_json(post))
            print(f"    {launch.shown(command)}  (from {main})")   # the command `raise_seat` runs, not a copy
            print(f"    {compaction.of_command(command)}")
            off = ", ".join(narrow.turned_off(post)) or "none"
            print(f"    turns off: {off if narrow.entries is not None else 'unknown, ' + plugins.NOT_NARROWED}")
        print(f"dry run: {len(seats)} session(s) planned; nothing was changed")
        for line in _gaps(ledger, counts):
            print(f"gap: {line}")
        return 0
    try:
        sessions = census()
    except CensusUnavailable as err:
        raise spawn.SpawnRefused(f"spawning needs the census to check names, and it could not be asked: "
                                 f"{err}") from err
    refused, limited = _limited(ledger, profile, counts, sessions)
    if refused and not args.anyway:
        raise spawn.SpawnRefused(refused)
    for line in ([f"raised under --anyway: {refused}"] if refused else []) + limited:
        print(f"warning: {line}")
    gaps = _gaps(ledger, counts)   # asked before the launch: a seat just raised may not be in the census yet
    try:
        raised, warnings = spawn.spawn(ledger, counts, census=census_for(ledger), store=store,
                                       caller=f"spawn {caller_line(sessions)}", anyway=args.anyway)
    except spawn.SpawnStopped as err:
        print("raised before the spawn stopped:")
        _print_raised(err.raised)
        raise
    for line in warnings:
        print(f"warning: {line}")
    _print_raised(raised)
    print("a closed terminal tab does not stop a session; `flotilla fleet` lists the fleet")
    for line in gaps:
        print(f"gap: {line}")
    return 0


def _borrow(ledger, args, profile: dict) -> int:
    """`spawn <post> --model <name> --for <task> --task "<brief>"`: one seat lent another model for one task (fleet
    model design 5.3)."""
    from flotilla.fleet import borrow
    if not args.borrow_post or not args.model:
        raise MoveRefused("a seat on another model is raised one at a time: `flotilla spawn <post> --model <name> "
                          "--for <task> --task \"<brief>\"`")
    if counts_from(args, {}) or args.default or args.fill or getattr(args, "recommended", False) \
            or args.tasks is not None or args.tasks_file:
        raise MoveRefused("a seat on another model is raised alone: no counts, --default, --fill or --recommended "
                          "beside it")
    try:
        post_name = next(iter(compose.normalise({args.borrow_post: 1}, ledger.posts)))
    except compose.CompositionError as err:
        raise MoveRefused(str(err)) from err
    default = str(profile["fleet"]["model"])
    model, for_task, brief = borrow.checked(model=args.model, for_task=args.for_task or "", brief=args.brief or "",
                                            own=launch.model_for(profile, ledger.posts[post_name]), post=post_name,
                                            may=ledger.posts[post_name].may)
    try:
        sessions = census()
    except CensusUnavailable as err:
        raise spawn.SpawnRefused(f"a seat on another model needs the census to tell who asks for it ({err})") from err
    by, refused = borrow.caller_refusal(ledger.posts, calling_session(sessions))
    if refused:
        raise MoveRefused(refused)
    limit, unnamed = _limited(ledger, profile, {post_name: 1}, sessions, model=model)
    if limit and not args.anyway and not args.dry_run:
        raise spawn.SpawnRefused(limit)
    said = "passed under --anyway" if args.anyway else "a launch now is refused"
    for line in ([f"{said}: {limit}"] if limit else []) + unnamed:
        print(f"warning: {line}")
    store = LocalLogStore(paths.state_dir() / "fleet")
    print(f"borrowed: {model} for {for_task}, raised by {by}; its subagents run on {default}")
    if args.dry_run:
        main = launch.main_checkout(ledger.root, run=ledger.run)
        seats, warnings = spawn.plan(ledger, {post_name: 1}, census=census_for(ledger), store=store, reserve=False,
                                     strict=False)
        base, row = borrow.base_for(ledger, for_task)
        narrow = plugins.narrowing(ledger.run, main)
        post = ledger.posts[post_name]
        for line in warnings + narrow.warnings([post]) + [w for w in (borrow.cap_warning(ledger.run),) if w]:
            print(f"warning: {line}")
        seat = seats[0]
        cut = f"the tip of {row.branch} (row {row.id})" if row is not None else "trunk"
        print(f"{seat.name}  ({seat.post})  tree {seat.tree}  branch {seat.branch}, cut from {cut}")
        prompt = borrow.prompt_for(seat.name, seat.post, model=model, default=default, by=by, for_task=for_task,
                                   row=row, brief=brief, tree=seat.tree)   # the command the raise runs (review)
        command = launch.argv(seat, post, profile, main=main, model=model,
                              settings_json=borrow.settings(narrow.settings_json(post), default), first_prompt=prompt)
        print(f"    {launch.shown(command)}  (from {main})")
        print(f"    {compaction.of_command(command)}")
        print("dry run: 1 session planned; nothing was changed")
        return 0
    raised, warnings = borrow.raise_borrowed(ledger, post_name, model=model, for_task=for_task, brief=brief, by=by,
                                             census=census_for(ledger), store=store,
                                             caller=f"spawn {caller_line(sessions)}", anyway=args.anyway)
    for line in warnings:
        print(f"warning: {line}")
    _print_raised([raised])
    print(f"it finishes with `flotilla helper done`; then retire it: `flotilla retire \"{raised.seat.name}\"`")
    return 0


def _print_raised(raised) -> None:
    for item in raised:
        address = f"claude attach {item.short_id}" if item.short_id else "no id yet"
        note = f"  ({item.note})" if item.note else ""
        print(f"{item.seat.name}  {address}  {item.seat.tree}  {compaction.shown(item.window)}{note}")


def _leaders(ledger, sessions, listed: set) -> list[str]:
    """The person's own session leading the fleet: it holds the orchestrator post without a seat row, so the rows do
    not list it (beta field test W15)."""
    import datetime as dt
    from flotilla.fleet import lead
    from flotilla.ledger import project
    from flotilla.posts import post_for_session
    waiting = lead.pending(LocalLogStore(paths.state_dir() / "fleet"), now=dt.datetime.now(dt.timezone.utc))
    lines = []
    for item in project.members(sessions, ledger.rows(), project.roots(ledger.root)):
        if not item.name or item.name in listed:
            continue
        try:
            post = post_for_session(ledger.posts, item.name)
        except PostError:
            post = None
        coming = waiting.get(item.session_id, "")
        if (post is not None and post.name == "orchestrator") or coming:
            later = f"; named `{coming}` with the person's next message" if coming and coming != item.name else ""
            whose = "the person's own session" if item.kind == "interactive" else "a session with no seat row"
            lines.append(f"{item.name} (orchestrator) leads the fleet: {whose}, in the main checkout{later}")
    return lines


def _model(ledger, args) -> int:
    """`fleet model [<name>]`: where the fleet's model is read, or - the person's move - name it (fleet model design
    5.2): the main checkout's profile changes, to be landed, and a local note answers for `spawn` meanwhile."""
    import datetime as _dt
    from flotilla.core import caller
    from flotilla.fleet import model as fleet_model
    main = launch.main_checkout(ledger.root, run=ledger.run)
    if getattr(args, "mute", None) is not None or getattr(args, "running", None):
        return _model_note(ledger, args)
    if not args.name:
        name, source = fleet_model.default(ledger.profile, state=paths.state_dir(), main=main)
        print(f"model: {name} (from {source})" if name else
              f"model: not named; the person names it: `{fleet_model.ANSWER}`")
        try:   # the person's line points here for the ways out (fleet model design 5.5)
            from flotilla.fleet import override, version
            sessions, records = census(), override.sessions(paths.state_dir())
            notice = override.current(ledger, sessions)
            for lead in override.leads(ledger, sessions):
                record = version.known(lead, records.get(lead.session_id, {}))
                running = "" if record.get("earlier") else record.get("model", "")   # told under another process
                print(f"{lead.name} runs on {running}" if running else
                      f"{lead.name}: the model it runs on is not known; it says so itself: `flotilla fleet model "
                      "--running <its model>`")
        except Exception:  # noqa: BLE001 - a reading never fails on the hint
            notice = None
        if notice is not None and notice.text:
            print(f"note: {notice.text}")
        return 0
    name = args.name.strip()
    if not fleet_model.valid(name):
        raise MoveRefused(f"`{name}` is not a model's name; name one, such as `opus` or `sonnet`")
    refused = caller.person_refusal("names the fleet's model")
    if refused:
        raise MoveRefused(refused)
    path = Path(main) / ".flotilla" / "project.toml"
    try:
        text = path.read_bytes().decode("utf-8")   # as written: CRLF stays CRLF
    except (OSError, UnicodeDecodeError) as err:
        raise MoveRefused(f"the profile could not be read ({path}): {err}") from err
    was = str((ledger.profile.get("fleet") or {}).get("model") or "")
    try:   # parsed before it is written: a hand-written profile is never left broken (branch review, I2)
        edited = fleet_model.with_model(text, name)
    except fleet_model.ProfileEdit as err:
        raise MoveRefused(str(err)) from err
    path.write_bytes(edited.encode("utf-8"))
    fleet_model.write_note(paths.state_dir(), main, name, replaced=was,
                           now=_dt.datetime.now(_dt.timezone.utc))
    print(f"model: {name} - written in {path}, and noted on this machine so seats raised here run on it now")
    print("land the profile change for every machine: `flotilla onboard publish`, or the project's own flow; "
          "until trunk names a model, `spawn` here takes the noted one")
    return 0


def _model_note(ledger, args) -> int:
    """`fleet model --running <name>`: the calling session says the model it runs on, until its next hook tells what
    Claude Code says (model version design, part 1). `fleet model --mute <hours>`: the person mutes the note that the
    fleet's work runs on another model, until that changes (fleet model design 5.5)."""
    import datetime as _dt
    from flotilla.core import caller
    from flotilla.fleet import model as fleet_model
    from flotilla.fleet import override
    if args.name or (args.mute is not None and args.running):
        raise MoveRefused("`fleet model` takes one of a name, --mute or --running")
    now = _dt.datetime.now(_dt.timezone.utc)
    try:
        sessions = census()
    except CensusUnavailable as err:
        raise MoveRefused(f"the census could not be asked ({err})") from err
    if args.running:
        name = args.running.strip()
        if not fleet_model.valid(name):
            raise MoveRefused(f"`{name}` is not a model's name")
        me = calling_session(sessions)
        if me is None or not me.session_id:
            raise MoveRefused("flotilla could not tell which session runs this; run it from the session whose model "
                              "it is")
        try:
            override.record_session_model(paths.state_dir(), me.session_id, name, now=now, said=True)
        except override.Busy as err:
            raise MoveRefused(f"{err}; nothing was noted - run it again") from err
        print(f"noted: {me.name or me.short_id} runs on {name}")
        return 0
    if args.mute < 1 or args.mute > 24 * 7:
        raise MoveRefused("--mute takes whole hours, 1 to 168")
    refused = caller.person_refusal("mutes the note on the fleet's model")
    if refused:
        raise MoveRefused(refused)
    notice = override.current(ledger, sessions)
    if not notice.what:
        print("nothing to mute: the fleet's work runs on its default model, or no lead lives")
        return 0
    try:
        until = override.mute(paths.state_dir(), ledger.repo_key, notice.what, hours=args.mute, now=now)
    except override.Busy as err:
        raise MoveRefused(f"{err}; nothing was muted - run it again") from err
    print(f"muted until {until:%Y-%m-%d %H:%M} UTC, or until the models that differ change ({notice.what}); once "
          "nothing differs the mute is gone")
    return 0


def _fleet(ledger, args) -> int:
    if getattr(args, "action", None) == "model":
        return _model(ledger, args)
    if getattr(args, "name", None) or getattr(args, "mute", None) is not None or getattr(args, "running", None):
        raise MoveRefused("a name, --mute and --running go only with `fleet model`")
    if getattr(args, "action", None) == "down":
        return _down(ledger)
    if getattr(args, "action", None) == "clean":
        return _clean(ledger, act=args.yes, daily=getattr(args, "daily", False))
    if getattr(args, "action", None) == "size":
        return _size(ledger, args)
    try:
        sessions = census_for(ledger)()
    except CensusUnavailable as err:
        sessions = None
        print(f"census: unknown ({err}); liveness is not asserted")
    from flotilla.watch import keepalive
    for note in keepalive.settings(ledger.profile).notes:   # once per view, as a floor's fallback is said
        print(f"note: {note}")
    view = retire.fleet_view(ledger, sessions)
    limited = _limits_now()
    leaders = _leaders(ledger, sessions, {item["name"] for item in view}) if sessions is not None else []
    for line in leaders:
        print(line)
    if not view and not leaders:
        print("no post rows: nobody was spawned, or everyone was retired")
    from flotilla.fleet import gone
    why_gone = gone.explainer(ledger)   # asked only for a seat that is not running
    runs_on = _runs_on(ledger, view, sessions)
    for item in view:
        if item["stranger"]:
            stop = f"; `claude stop {item['short_id']}` stops it" if item["short_id"] else ""
            print(f"{item['name']}  {strangers.label(item['stranger'], item.get('started', ''))}{stop}")
            continue
        live = live_text(item, limited.get(item.get("session_id") or ""),
                         gone=why_gone(item["name"]) if item["live"] is False else "")
        if item.get("held_on") is not None:
            live = "has not started: " + spawn.held_note(SimpleNamespace(**item), item["name"])
        dirty = {None: ", its state unknown", 0: ""}.get(item["dirty"], f", {item['dirty']} uncommitted")
        tree = item["tree"] if item["tree_exists"] else f"{item['tree']} (missing)"
        lock = "locked" if item["locked"] else "not locked"
        work = ", ".join(f"{row.branch} ({row.state})" for row in item["work"]) or "no open work"
        running, left_behind = runs_on(item)
        model = f"model {item.get('model') or 'unknown'}{running}"
        if "window" in item:
            model += f", {compaction.fleet_note(item['window'])}"
        if item.get("borrowed_for"):   # fleet model design 5.3: lent for one task, closed when it is done
            model += f" (borrowed for {visible(item['borrowed_for'])})"
        model += left_behind
        if item.get("finished"):   # `helper done`, still running on its model until retired
            work = f"finished; close it: `flotilla retire \"{item['name']}\"`"
        print(f"{item['name']}  ({item['post'] or 'no post'})  {live}, {model}\n    tree {tree}{dirty}, {lock}; {work}")
    import datetime as _dt
    from flotilla.core import paths as _paths
    from flotilla.rig import surface
    for line in surface.lines(_paths.state_dir(), _dt.datetime.now(_dt.timezone.utc)):
        print(line)
    return 0


def _installed() -> str:
    """The installed Claude Code version, asked now and noted for the hooks, which do not ask; "" without an answer."""
    from flotilla.fleet import override, version
    found = version.installed()
    try:
        override.note_installed(paths.state_dir(), found)
    except (override.Busy, OSError):
        pass
    return found


def _runs_on(ledger, view: list[dict], sessions: list | None):
    """For a seat of the view, two pieces of its line: the model its session told it runs on, where that says more
    than the one it was raised on, and what an update of Claude Code left it at (model version design, part 2). The
    session is the seat's own, as `flotilla restart` finds it: the view's is the first of its name on the machine.
    `claude --version` is asked once, and only when a live seat's version is known."""
    from flotilla.fleet import gone, override, version
    records = override.sessions(paths.state_dir())
    live = [item for item in view if item.get("live")]
    ours = gone.of_project(sessions or [], gone.places_of(ledger)) if live else []
    rows = {row.owner: row for row in retire.post_rows(ledger)}
    known = {}
    for item in live:
        session = gone.seat_session(rows[item["name"]], ours) if item["name"] in rows else \
            next((found for found in ours if found.session_id == item["session_id"]), None)   # a finished helper
        if session is not None:
            known[item["name"]] = version.known(session, records.get(session.session_id, {}))
    installed = _installed() if any("version" in record for record in known.values()) else ""
    evidence = [(item.get("model") or "", known[item["name"]]) for item in live if item["name"] in known]

    def said(item: dict) -> tuple[str, str]:
        record, raised = known.get(item["name"], {}), item.get("model") or ""
        running = "" if record.get("earlier") else record.get("model", "")
        shown = f" ({running})" if running and running.lower() != raised.lower() else ""
        gives = version.gives(raised, record, installed, records, evidence)
        if gives:
            return shown, f", behind: a restart gives {gives}"
        if version.older(record, installed):
            return shown, f", started on Claude Code {record['version']} ({installed} is installed)"
        return shown, ""
    return said


def _limited(ledger, profile: dict, counts: dict, sessions, *, model: str = "") -> tuple[str, list[str]]:
    """A refusal when a live seat stopped on a usage limit the seats to raise would stop on at once, and the
    warnings of limits whose scope Claude Code did not name (fleet model design 5.6). `model`: the seats' borrowed
    model, in place of their posts'."""
    import datetime as _dt
    from flotilla.fleet import limits
    from flotilla.fleet import model as fleet_model
    families = {post: fleet_model.family(model or launch.model_for(profile, ledger.posts[post]))
                for post, count in counts.items() if count and post in ledger.posts}
    return limits.for_raise(paths.state_dir(), sessions, families, _dt.datetime.now(_dt.timezone.utc))


def live_text(item: dict, limit=None, gone: str = "") -> str:
    """How a seat of `flotilla fleet` is: alive with the census's state, or stopped on a usage limit its hook
    recorded (fleet model design 5.6) - alive too, and answering nothing until the limit lifts; or not running, with
    why when the Claude Code daemon's log says (`gone`, seat keep-alive design part 2)."""
    from flotilla.fleet import limits
    attach = f"claude attach {item['short_id']}" if item["short_id"] else "no id in the census"
    if item["live"] and limit is not None and item.get("state") != "working":   # working: its limit lifted
        return f"{limits.label(limit)}, {attach}"
    return {True: f"alive ({item['state'] or 'no state'}), {attach}",
            False: f"not running: {gone}" if gone else "not running", None: "liveness unknown"}[item["live"]]


def _limits_now() -> dict:
    """Every session's usage limit in force, by session id; none when the record cannot be read."""
    import datetime as _dt
    from flotilla.fleet import limits
    try:
        return limits.current(paths.state_dir(), _dt.datetime.now(_dt.timezone.utc))
    except Exception:  # noqa: BLE001 - a listing never fails on a hint
        return {}


def _size(ledger, args) -> int:
    """The fleet this machine and this backlog call for, and the cap that set it; raises nothing (fleet sizing)."""
    import json

    from flotilla.fleet import sizing
    rec = sizing.gather(ledger, tasks=args.tasks, tasks_file=args.tasks_file, census=census_for(ledger), run=ledger.run)
    if args.json:
        print(json.dumps({"counts": rec.counts, "authors": rec.authors, "caps": rec.caps, "binding": rec.binding,
                          "lines": rec.lines, "raise_nothing": rec.raise_nothing}, indent=2))
        return 0
    for line in sizing.render(rec):
        print(line)
    if not rec.raise_nothing:
        print("raise it: `flotilla spawn --recommended --dry-run` shows the seats, without --dry-run raises them")
    return 0


def _clean(ledger, *, act: bool, daily: bool = False) -> int:
    """Trees and branches whose work is surely on trunk go; everything else stays, with why (decision 206)."""
    from flotilla.fleet import cleanup
    try:
        sessions = census_for(ledger)()
    except CensusUnavailable as err:
        raise MoveRefused(f"cleaning needs the census to see which trees a live session works in ({err}); "
                          "nothing was removed") from err
    for line in cleanup.sweep(ledger, sessions=sessions, act=act or daily, daily=daily, census=census_for(ledger),
                              caller="fleet clean --daily"):
        print(line)
    if not act and not daily:
        print("plan only: nothing was changed; `flotilla fleet clean --yes` removes what it marks `would`")
    return 0


def _down(ledger) -> int:
    try:
        sessions = census()
    except CensusUnavailable as err:
        raise retire.RetireRefused(f"the census could not be asked ({err}); nothing was stopped or "
                                   "released") from err
    source = plat.probe().parent_pid_source
    found = find_calling_session(sessions, parent_of=lambda pid: plat.parent_pid(pid, source))
    me = found.name if found is not None and found.name else ""
    if not me and os.environ.get("CLAUDECODE"):
        raise retire.RetireRefused("cannot tell which session runs this, and stopping it mid-command would cut the "
                                   "command short; nothing was stopped: run `flotilla fleet down` from a terminal")
    lines, refused = retire.down(ledger, caller=f"fleet down {caller_line(sessions)}", me=me, census=census_for(ledger))
    print("\n".join(lines))
    from flotilla import update
    waits = update.deferred(paths.state_dir(), launch.main_checkout(ledger.root, run=ledger.run))
    if waits:
        print(waits)
    if any("its tree is kept" in line for line in lines):
        print("some trees were kept; `flotilla fleet clean` names why, and removes them once their work is on trunk")
    return 1 if refused else 0


def _retire(ledger, args) -> int:
    try:
        sessions = census()
        caller = f"retire {caller_line(sessions)}"
    except CensusUnavailable:
        caller = "retire, census unknown"
    for line in retire.retire(ledger, args.name, caller=caller, census=census_for(ledger)):
        print(line)
    return 0


def _revive(ledger, args) -> int:
    """Bring back a seat Claude Code's daemon retired, with its context (seat keep-alive design, part 3)."""
    from flotilla.fleet import gone
    from flotilla.fleet import revive as reviving
    try:
        me = calling_session(census())
    except CensusUnavailable:
        me = None
    caller_post = retire._post_name(ledger, me.name) if me is not None and me.name else None
    ok, lines = reviving.revive(ledger, args.name, census=census_for(ledger), look=census,
                                stopped=lambda: gone.stopped_sessions(),
                                places=lambda: gone.places_of(ledger), caller_post=caller_post,
                                installed=_installed)
    for line in lines:
        print(line)
    return 0 if ok else 1


def _restart(ledger, args) -> int:
    """Move the seats an update left behind over to the installed Claude Code (model version design, part 3)."""
    import datetime as _dt
    from flotilla.fleet import gone, override
    from flotilla.fleet import restart as restarting
    if bool(args.name) == bool(args.fleet):
        raise MoveRefused("`flotilla restart` takes a seat's name, or --fleet for every seat on an older Claude Code")
    if args.asked and not args.name:
        raise MoveRefused("--asked goes with one seat's name: it says that this seat, asked by letter, answered that "
                          "nothing of its runs in the background")
    if args.no and (args.name or args.yes):
        raise MoveRefused("--no goes with --fleet, without --yes: it keeps the person's no to the installed version")
    try:
        me = calling_session(census())
    except CensusUnavailable as err:
        raise MoveRefused(f"whether a seat is free cannot be told: the census could not be asked ({err})") from err
    restarting.may(retire._post_name(ledger, me.name) if me is not None and me.name else None)
    acts = bool(args.name or args.yes)
    if acts and me is None and os.environ.get("CLAUDECODE"):
        raise MoveRefused("cannot tell which session runs this, and restarting it would cut its own turn; nothing was "
                          "restarted: run it from a terminal")
    installed = _installed()
    if not installed:
        raise MoveRefused("`claude --version` did not say which version is installed, so no seat can be told to be on "
                          "an older one")
    if args.no:
        try:
            print(restarting.declined(ledger, installed, now=_dt.datetime.now(_dt.timezone.utc)))
        except (override.Busy, OSError) as err:
            raise MoveRefused(f"the no could not be recorded ({err}); run it again") from err
        return 0
    places, seats = gone.places_of(ledger), census_for(ledger)

    def look():
        return restarting.look(ledger, seats(), installed=installed, places=places, me=me)

    def say(line: str) -> None:   # at once: a pass takes seconds per seat, and may be cut short
        print(line, flush=True)
    if not acts:
        print("\n".join(restarting.listing(
            look(), override.update_word(paths.state_dir(), ledger.repo_key, installed))))
        return 0
    if args.name:
        return 0 if restarting.one(ledger, args.name, look_again=look, census=census, say=say, asked=args.asked) \
            else 1
    return 0 if restarting.fleet(ledger, look_again=look, census=census, say=say) else 1


def _helper(ledger, args) -> int:
    from flotilla.fleet import helpers
    from flotilla.ledger.actor import resolve_actor
    me = resolve_actor(ledger.posts, as_name=args.as_name)
    if args.helper_action == "done":
        released, letter = helpers.done(ledger, me, summary=args.summary)
        print(f"released {released.branch}: {me.name} is done")
        print(letter)
        from flotilla.gc import due   # its tree goes once it is retired; the collector's pass is due (gc design 4 g)
        print(due.noted(ledger, f"helper {me.name} done"))
        return 0
    raised = helpers.raise_helper(ledger, me, args.branch, task=args.task, census=census_for(ledger),
                                  store=LocalLogStore(paths.state_dir() / "fleet"),
                                  caller=f"helper raise by {me.name}", anyway=args.anyway)
    note = f" ({raised.note})" if raised.note else ""
    print(f"raised {raised.seat.name} in {raised.seat.tree} on {raised.seat.branch}{note}")
    print(f"it will finish with `flotilla helper done`; merge {raised.seat.branch} into {args.branch} then, and "
          f"retire it: `flotilla retire \"{raised.seat.name}\"`")
    return 0


def run_fleet_command(args) -> int:
    try:
        ledger = open_ledger(Path(args.root))
        return {"spawn": _spawn, "fleet": _fleet, "retire": _retire, "revive": _revive, "restart": _restart,
                "helper": _helper}[args.command](ledger, args)
    except (MoveRefused, PostError, CensusUnavailable, launch.LaunchError, config.ConfigError,
            repo.NotARepository, StorageCorrupt) as err:
        print(f"refused: {err}")
        return 2
