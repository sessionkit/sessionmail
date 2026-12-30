---
name: pager
description: >-
  Alerting for coding agents: `pager listen` waits for mail or an alert as
  one process with no children; `pager status` prints the gauges. Use when
  an agent must be reachable while idle, or wants to know its alerts
  without polling. The plugin's pager monitor listens for every
  interactive seat, on by default; `pager mute` / `pager unmute` silence
  and resume it. The plugin ships three pager hooks (Stop, PostToolBatch,
  UserPromptSubmit); they
  act only when ~/.sessionkit/mail/settings/mail.json holds "hooks": true; a
  missing file is written off. Each mail hook also has its own switch, on
  unless the file sets it false.
---

# pager

`pager --help` is the reference. The verbs a seat uses:

- `listen` - one process, no children. Wait until mail arrives in your
  box, print the page, and exit. Run it again to keep listening.
  `pager stop` stops it. Your box is this session's (with no session,
  $MAIL), created when your session starts. To hear a project or store box
  too, subscribe to it: message subscription add BOX. A return is
  **returned**, never "dead"; arming again is **reset**.
- `mute` / `unmute` - silence this session's listener, and resume it.
- `status` - the gauges (clock, context, runner tick) as lines; never
  mailed, never stored.

Several agents in one seat? See the sessionkit skill's card, "Several agents in one seat".

The runner's tick is a dead man switch: a tick older than its interval is
an alert, so silent deafness cannot happen.

## The pager monitor: on by default

The plugin's `monitors/monitors.json` runs `pager listen --monitor` under
every interactive seat, from launch, for the whole session. Each page is a
notification. **A seat its monitor hears for arms nothing.**

- `pager listen` there exits 0 at once: "the pager monitor (pid N) hears
  for this session; you don't need pager listen. Do not re-run it."
- **To silence it, `pager mute`**: it keeps running and pages nothing, and
  mail still rides along on tool calls. `pager unmute` resumes. Unmute
  when not muted does nothing ("not muted: already listening", exit 0).
- **Never `pager off` or `pager stop` on a monitored seat.** They refuse:
  one line naming `pager mute` and `pager stop --kill`, nothing written,
  exit 4. On a hand `pager listen` they stop it, as before.
- **`pager stop --kill` is the only real end, and it is for good.** Claude
  Code does not restart a monitor. Then listen by hand, or restart the
  seat.
- **No monitor running?** `pager unmute` and `pager status` say so: it can
  only start when the seat launches. Two ways out: run `pager listen` in
  the background (the hand arm), or restart the seat.
- **Headless seats (`claude -p`) run no monitor.** Nor does a seat where
  Claude Code's monitor gate is off, or the switch is. A headless seat is
  one of two kinds:
  - **A one-shot `claude -p` arms nothing**, and the hooks never ask it to:
    Stop exits 0 in silence, and the ride-along gives no not-listening
    line and no DEAF (its mail still rides). A listener would keep it
    running, so it would never exit.
  - **A long-lived headless seat opts in, then arms by hand, as before**:
    `SESSIONMAIL_PAGER_REQUIRED=1` in its launch environment, or
    `"pager_required": true` in its seat or session layer (for a `-p` seat
    the host layer is not counted), then `pager listen` in the background.

  The hooks read `-p`/`--print` off claude's command line; when `ps`
  cannot say, a seat is not a one-shot. On a one-shot, `pager status`
  says so on its `required:` line.
- **The switch, off only.** `"monitor": false` in
  `~/.sessionkit/mail/settings/mail.json` (the host), `SESSIONMAIL_MONITOR=off` in
  claude's launch environment (one seat; it never turns it back on), or
  `SESSIONMAIL_PAGER=off`. `pager status` shows the `monitor:` line and
  what decided it.
- **`pager_required`** (a boolean at the host, seat or session layer, the
  host not counted for a `claude -p` seat;
  `SESSIONMAIL_PAGER_REQUIRED=1`/`0` wins both ways). On a required seat
  that nothing hears for, past a ~10 s grace, the Stop and PostToolBatch
  hooks say `pager: DEAF` with the reason and the two ways out, even with
  the hooks off. A muted seat is not nagged, except after `pager stop
  --kill`: the monitor is gone, so a required seat stays DEAF even through
  `pager mute` or `pager off`, until a hand `pager listen` or a restart.

## Linger: a reply needs no name, and stepping back

When the user names this seat, or the seat speaks, its linger opens: for
`"linger"` seconds (30 unless set; 0 to 3600, in the host, seat or session
layer; 0 is off), a voice line with no name wakes the seat too, so the
user can answer without the name. Other voice lines ride along.
`pager linger` prints the linger now (open until when, and what opened it;
closed; out; shut) and writes nothing. `pager status` has the same
`linger:` line, and `pager why ID` ends with the linger's reason.

- **Step back: `pager linger close [REASON]`.** Right out: `pager linger out`.
  After `linger close`, lines with no name ride along and wake nothing;
  after `linger out`, they are kept and not shown. Neither writes a rule.
- **Cue one** to `pager linger close`: the user is talking to someone else.
- **Cue two:** lines not for it woke it several times running in its linger.
- **Back:** the user says the seat's name, and the linger opens again. The
  seat's own next line opens it too.
- **"Stand by"** with its name, or another seat's name, shuts the linger.
- **Say once, by the quietest way the seat has, that the linger is closing,**
  **before you run `pager linger close`:** the user's answer to that line
  still lands, and a line said after the close would reopen the linger.
  Quietest: a line of text if the seat has one; a short say if voice is all.

Hand-made linger rules can go, by `pager rule remove RULE`: the
`ears-rule:SEAT@*=reply` and `from:*-chat@* medium:voice subject:*NAME*`
lines. A seat's own rules beat the built-in linger lines, so a kept one
decides first. A subagent may read `pager linger`; only the seat steps back.

## What the line above heard words says

A turn heard by a microphone or on a call has a header, `[heard ...]`, and may
have one line of facts under it. They say what is known, no more:

- **No line, `[heard TIME NAME ...]`:** this machine's ears signed the mail.
  NAME is whose voice they took it for; `?` is nobody they know.
- **`[UNVERIFIED: speaker not checked]`:** the ears did not sign it, so no
  program vouches for who spoke. A guest on a call and any other caller come
  this way.
- **`[ON A CALL: your owner's paired phone; voice not checked]`:** the call
  came through this agent's own phone line, and the key at the other end is
  the one the owner paired with it (`sessionphone link`). That is the phone.
  The voice can be anybody's near it: no voice was matched.

The words were turned into text by a program, so a name or a number can be
wrong. What an agent does on a call is its owner's to say, in their CLAUDE.md
or the agent's own page; for example: "When I'm on a call, wait for my typed
yes before you read out my messages, write to anybody else, or delete my
files."

## The hooks

The hooks are the pager's own verbs (`pager hook stop`, `pager hook batch`),
registered by `hooks/hooks.json`; UserPromptSubmit runs the same
`pager hook batch` as PostToolBatch. They speak only when
`~/.sessionkit/mail/settings/mail.json` holds `"hooks": true`, the one
setting (`pager settings hooks on|off` sets it: asked by a person to turn
them on, run that, never a JSON edit; it is the person's act, not yours to
choose). A fresh install has no file: the first ride-along writes it OFF
(`{"version": 1, "hooks": false}`) and says so, once; a faulty file is off
and says so once. `SESSIONMAIL_PAGER=off` wins over the file. The commands
ignore it, and so does mail-guard, which has its own switch. Off is silent,
mail included: mail rests in its box for `message list` or `pager listen`.
The one exception is the DEAF line on a `pager_required` seat, above.
On, their lines live in `hook_lines.toml`: *pager is not listening*, with
the arm instruction (Stop, exit 2); *pager is listening* (on a monitored
seat it says the monitor hears for you and `pager mute` silences it); or
*pager is muted* after `pager mute`, or after a `pager stop` of a hand
listener. The ride-along gives it after the mail,
once, then only on change. Every seat with no listener is nagged unless
it is muted or a one-shot `claude -p`.
`pager stop` is `pager off`.

One switch per hook, in the same file: `ride_along`, `stop_nag`,
`mail_guard` and `birth`. Each is on when missing; only the boolean
`false` turns its hook off, and a value that is not a boolean is ignored
(the ride-along says so once). `"hooks"` still gates the ride-along, the Stop nag and the
birth's box line: each speaks only when both are on. `mail_guard` and the
birth itself need only their own key; `"mail_guard": false` turns off the
guard's subject and body checks, and its subagent rules stay on.
`pager settings hooks KEY on|off` sets one, and `pager settings hooks KEY`
says whether that hook acts, and why. Like `"hooks"`, these are the
person's switches, not yours to choose.

Wake carry: every wake carries. A rule line `wake` or
`wake!` (its synonym: `carry` or `carry!`) pages and lets the wake TURN
give the mail. The page still says only "look"; it also leaves a carry
stamp. The notice turn's UserPromptSubmit unlinks it and runs the
ride-along, so the mail arrives with no tool call, once. Built in:
`carry! from:$operator`, `carry call:$me`, `carry call:everyone`,
`carry priority:urgent from:$urgent`, and `wake to:$me`, which carries
too. `carry *` is `wake *`; a draft never carries. Host switches, in the
locked rules file: `set carry off` (every wake is a plain wake) and
`set carry-prompt on` (a typed prompt carries too; default off). Inside a
subagent, never. A mail that could not be judged wakes, never carries.

Rule globs: `*` and `?` only, and case never counts. `[` is literal, so
write `subject:*alice*`, never `subject:*[Aa]lice*`: that looks for the
text `[Aa]lice` and misses `Alice, can you...`. The pager keeps such a
line and names it as a warning (banner, ride-along, `pager rule list`,
`pager rule add`). Only a case pair gets a rewrite (`*alice*`); a range
such as `[0-9]` gets none, since `?` is broader than a set. `pager rule
--help` has the grammar.

Standing down a hand-armed seat after a bounded `pager listen --timeout N`
returned 124: run `pager off`. Nothing is listening then, so it exits 3
("nothing listening") - expected: the off stamp is written all the same,
so the Stop hook stays silent and the ride-along says *pager is muted*,
once. A 124 alone writes no stamp; the `pager off` is the stand-down. A
seat its monitor hears for never gets a 124, and never runs `pager off`.

References (flat, 40 lines / 400 tokens each): `references/`.
Specs: the OpenSpec spec `pager`, kept in the project's OpenSpec store, outside this tree.
