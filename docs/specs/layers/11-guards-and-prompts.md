# Layer 11: guards and prompts only the developer answers

Core rebuild, layer 11. Part of #847 and #850. Plan: [rebuild.md](../rebuild.md), "Layer 11"; the guard as it is:
[docs/guard.md](../../guard.md); the prompts' word: [layer 6](6-agent-state.md) (`agent_word`, `PromptKind`); who may
settle: [layer 10](10-authority-fan-out-and-wakeups.md) (`may_settle`, the Needs rule's row 1). Built with the repo's
skills: **codebase-design** (one decision, one rule table, the PATH stand-in its adapter), **tdd** (today's refusals
pinned as cases before the new path decides them). No separate design round: the developer chose speed (2026-12-03).

## The parts

| Part | What | State |
|---|---|---|
| **11, the decision** (this one) | `guard_intent.guard(command, caller) -> run | refuse(words) | hold(need)` with its rule table read by `shlex`; the PATH stand-in asks it behind the switch `guard-intent`, off; every prompt only the developer answers (trust, permission, sign-in, an agent's own menu) is held on any terminal, not only a reviewer's keys or an own menu; the Assistant guarded like a task (#349): its yes word no longer lets a command through | merged (#958) |
| 11b, the held command's ask | A hold raises a durable need (row 1, the developer's: `may_settle` from layer 10) with the developer's options (run it yourself, or leave it), #600's relay with a recommendation, a prompt in a runner's or end-to-end run stops that run under Needs you; the numbers (the prompt flow) | building (below) |
| 11c, before the switch goes on | The e2e stop reads a held command's card where it arrives; Settings' effective state on a channel; Copy command with its session and folder; #600's recommendation on every prompt, the held command pinned; the sh rules the table covers, named for deletion | building (below) |
| 11d, the execution boundary and the test gate | Incident 2026-12-04 (task 868's test ran a real `rm -rf` on the host): a sandbox runner that fails closed (`boundary.py`: bwrap, sandbox-exec, else exit 70) with its canary proof; the test gate (`test/gate.py`, `@gate.gated`) and the stand's recording fakes and helper allowlist; task agents, reviewers and accept commands started through the runner where a machine requires it (`/etc/shepherdr/boundary.json` or `machine.boundary`, off by default); [docs/boundary.md](../../boundary.md) | building |
| 11e, recovery after the incident | Incident 2026-12-04: `shepherdr-task reconcile` plan/show/apply/own/leave/tell/done (`recovery.py`): every claim of the spec checked (the carve validated against the backup, merged pull requests, recovered branches on the remote, installs against their records), applied once under the list's lock with a copy first; the recovery hold, in the list (automations paused, queue emptied: the old code honours it) and as a file this code's starts refuse under; the Assistants told once; Jobs on only by the person, with every stopped task decided and the boundary holding; [docs/recovery.md](../../recovery.md) | building |
| 11, contract | The stand-in's own sh rules deleted (the one-exact-line rules, listed in 11c), the switch gone | once Insiders proved the switch on |

## The interface

`shepherdr_task/guard_intent.py`:

- `guard(command, caller, env=None, look=None) -> Verdict`. `command` is an argv (what a PATH stand-in gets) or one
  shell line (read with `shlex`). `caller` is a `Position` (the contract's: developer, assistant, staff); `look(t)`
  gives terminal `t`'s herdr-core record and screen, for the prompt rule (None: nothing can be read, the rule passes).
- `Verdict(kind, words, need)`: `kind` one of `RUN`, `REFUSE`, `HOLD`; `words` what the agent is told; `need` for a
  hold, what the developer must answer: `{source: "prompt", asks: <PromptKind>, terminal}` for a prompt on screen,
  `{source: "prompt", asks: "permission", command}` for a command only the developer may run.
- `caller_of(env)`: the caller from the current check (the guard's own marks, set at launch): a task's terminal
  (`SHEPHERDR_GUARD_SESSION`: its worker, reviewer or helper) is staff, an Assistant's (`SHEPHERDR_GUARD_LIVE`) is
  the Assistant, a terminal with neither and no agent above it (`caller.agent_caller`) the developer. 5b's
  `caller()` replaces this one function when it lands; nothing else here asks who calls.

**Intent, not one line.** A command is unwrapped before any rule reads it: `env` (its assignments and options),
`sudo`, `nohup`, `nice`, `timeout`, `setsid`, `stdbuf`, `command`, `exec`, `xargs`, and `sh|bash|zsh|dash -c
<line>`, whose line is read with `shlex` and split at `;`, `&&`, `||`, `|` and `&` into commands, each judged. An
assignment before a command (`HC_SESSION=x hc …`) is that command's environment. Options are read in any order, as
`--opt value` or `--opt=value`. A word inside a quoted argument is never a command (the send-mail lesson: `grep
"server stop" docs/guard.md` runs).

**The rule table** (`RULES`): one row per intent, each a program set, a matcher over the unwrapped argv, and its
verdict's words. The rows are today's refusals (docs/guard.md, "What it refuses"), each pinned as a case first, plus:
- **A prompt only the developer answers, on any terminal:** `hc send|keys <t>` while `t`'s word (layer 6's
  `agent_state` over its record and screen) is asking with a `PromptKind`: held, its need the prompt itself, which
  already shows under Needs you as row 1. Today only an own menu (`_on-menu`) and a reviewer's or helper's `keys`
  are refused.
- **The Assistant like a task (#349):** with the switch on, `SHEPHERDR_GUARD_ASKED=1` no longer lets a command through
  for any agent: a command only the developer may run is held, and the words say they run it from their own terminal.
  An agent's own word that the developer asked is not evidence (5b's line: the caller is never an argument).

**The adapter.** The stand-in (`guard.py`'s `SCRIPT`) asks `shepherdr-task _guard <program> <args…>` only when the
switch is on (the guard folder holds the file `intent`, written by `guard_dir()` from the switch) and only for a call
whose words could match a row (`RISKY`, generated from the table into the script, so the stand-in costs nothing for
`hc ls`, `hc read` or a `cp` elsewhere: one Python start is about 0.26 s). Exit 77 refuses or holds, with the words
on stderr. Any other answer (a run, an older shepherdr-task, a crash) goes on to today's sh rules, which still run
in full, the menu read among them: a run may only mean the decision couldn't read the terminal (review round 1).
Off, nothing changes. The switch reaches an agent's guard folder at the next agent start on that machine.

**What part 1 left to the sh rules** (review round 1's follow-ups): 11b takes them (below), except reading the
Herdr app's `default` session's terminals, which waits for the contract part.

## 11b: the held command's ask

Still behind `guard-intent`, off. Built on layer 7's durable Needs rows (`need_rows.py`), layer 10's `may_settle` and
5b's `caller()`; no new store and no second Needs path.

- **A held command raises a durable need.** `cmd_guard` (the stand-in's adapter) raises one row through
  `need_rows.raise_need` when a verdict holds a *command* (`need.command`): source `prompt`, so the Needs rule puts it
  in row 1 and `may_settle` gives it to the developer alone. Its id is `prompt:<terminal>:<the command's hash>`: the
  same command held again counts once more on the same row, never a second one. A hold for a send into a prompt on
  screen raises nothing: that prompt is already its own row-1 need. The row is raised whatever `alert-rows` says (its
  reader is always on). It keeps whose it is (5b's `caller()`): a task's agent its task, an Assistant its space, so
  its card stays after that terminal ends or restarts, and it stands until cleared. A row that can't be saved never
  changes the verdict, and the agent is told so ("Shepherdr couldn't put it under Needs you (why): tell the developer
  yourself"); a saved one says it waits under Needs you.
- **#600's relay, in the row's words:** which agent asks (the row names its terminal; the service names it by its
  task's title or its space's Assistant, as every alert), why (what the command would do, and that only the developer
  may do it), and a recommendation: "Run it only if you asked for exactly this".
- **The developer's options, on its card under Needs you:** *Copy command*, to run it yourself from your own terminal,
  and *Leave it*, which clears the row (`shepherdr-task alert --clear <id>`, the service's `need-clear` action). A
  prompt row is cleared only by the developer: from an agent's terminal the clear is refused with `may_settle`'s words
  (`refusal_words`), whoever asks, and an agent's clear sent to another machine or a job (`--on`, `--detach`) is
  refused before it goes, read from its id (`needs.clear_refusal`), since there no terminal can be read. The reader passes the row's source through (`rowAlert`'s `prompt`), and
  `needs.ts` reads such an alert as source `prompt`, not a hand-up; one with no task shows under its space.
- **A kill by number and a copy over the live install are in the table**, so with the switch on the Assistant's yes
  word no longer lets them through: `kill <pid>` of herdr-core, the scheduler or the live service (by `ps`, as the sh
  rule), and `cp|mv|install|ln` onto the live commands or the live install's code (`live()`, as the sh rule). Their
  prefilter words: kill on every call, a copy only when a word names `shepherdr`, `herdr`, `hc` or `.local`, or the
  call runs under `~/.local`.
- **The prompt check binds to the send's real destination:** `look(t, session)`. shepherdr-task sets its own
  `HC_SESSION` at import (base.py), so `_guard` restores the caller's (`CALLER_SESSION`) before deciding, and
  `live_look` reads a terminal only on Shepherdr's own session, the one its `hc` reaches: a send into the Herdr app's
  `default` is no longer judged by another session's terminal of the same name. Reading `default` too waits for the
  contract part.
- **The switch's effective state:** each start writes `guard-intent.json` beside the leftover pass's state (on or off,
  when, and why the `intent` marker couldn't be written); `machine.py` sends it with the machine's health, and
  Settings › Plugins says under the switch which machines have taken it, which haven't yet, and where it failed.
- **The caller:** `caller_of` keeps the guard's launch marks first and asks 5b's `caller()` for the rest
  (`assistant:<project>` is the Assistant, the developer is the developer, everything else staff).
- **A prompt in a runner's or end-to-end run** already stops it under Needs you (test/e2e, R's first part; its
  judge `setups.stops_on_a_prompt`). 11b adds the held command: an open `prompt` row raised from one of the run's own
  terminals is a prompt like any other, and stops the run.
- **The numbers:** the prompt flow (`test/timing.py flows prompt --runs 10`) on this branch, against layer 1's
  baseline (communication.md, "The baseline (row 1)"), p50 / p95 in ms: seen 162 / 172 (was 162 / 170), on the socket
  155 / 157 (was 156 / 157), agent turns 0.4 a run (was 1.0); load 3.5 to 4.8 on 32 cores. Nothing regressed past
  the 20% gate. The developer sees a prompt about 0.16 s after it shows. The guard's own hold adds no flow of its
  own here: it is a row like an agent's alert, read by the same path.

## 11c: what the switch needs before it goes on

Still behind `guard-intent`, off (a held command's row is raised only with it on). #977's follow-ups that the
switch-on and its proof need; no new store, no second Needs path.

- **The e2e stop reads the card where it arrives.** A held command reaches the page in `snapshot.alerts` (`push.ts`
  `agentAlerts`, `prompt: true`, its row's id `prompt:<terminal>:<hash>`), never in `snapshot.needs`. `observe.py`'s
  `card_on_screen_wait` reads both (`held_is_for` links the alert to the stopped terminal by its id, a machine's
  `<machine>/` before it as its address has), and `run.py`'s stop counts a snapshot with only alerts as read.
- **Settings' effective state on a channel.** `machine.py` runs as one file over herdr-core's exec (it can't import
  `layout.py`) and read the state root without `SHEPHERDR_ROOT`: it now reads a channel's root first, as
  `layout.roots()` does, so Insiders' `guard-intent.json` (written under its root by `guard.intent_state`) is the one
  Settings shows. A channel's core passes `SHEPHERDR_ROOT` to its exec (`channel_core.py`).
- **Copy command runs it where it was held.** The row keeps the caller's session (`HC_SESSION`; none: hc's
  `default`) and its folder (the `_guard` process's cwd, the agent's), and the command whole up to
  `HELD_COMMAND_MAX` (16,000 characters; past it, kept cut with `cut: true`). The service passes all four through,
  no longer cutting at 2,000. What is copied is one function, `web/shared/held-command.ts` `heldCopy`:
  `cd '<folder>' && env HC_SESSION='<session>' sh -c '<command>'`, quoted for any POSIX shell and fish, so a compound
  command keeps its session in every part and never runs in the session the developer's own terminal names. A cut
  command, or a row with no session kept (11b's), offers no copy, and the card says why. The command shows whole,
  folded to five lines with Show all (`PromptBody`), with no copy button of its own (a bare copy would lose its
  session). Turned down: a bare `HC_SESSION=… <command>` prefix (it reaches only a compound command's first part), and
  copying the shown command (it differs from what runs). The row's id hashes the command with its session and folder
  (review round 1): the same command held elsewhere is another question, never an overwrite of the first; a retry in
  the same place counts once more.
- **#600: a prompt on screen carries a recommendation, never an answer.** `web/shared/prompt-advice.ts`
  `promptAdvice(q)`: one line for a trust prompt (its own folder: trust it if you started this work; another folder:
  say no unless you know it; none read: only if you know it), a permission (allow it once only if you expected it), a
  sign-in (the account this agent should use, in its own terminal). Words only: no choice, button or key is added, and
  nothing is pre-trusted, skipped or written to an agent's config. The trust, permission and sign-in cards show it as
  a quiet line. A held command's recommendation is its row's own words (`ask_developer`).
- **A held command is a pinned question, not a timeline row.** `open-questions.ts` gains the kind `command`, read from
  Needs' own actions (an `alert` action whose alert is a prompt): in its task's tray and its space's, an Assistant's in
  its space's alone, standing until Leave it. Each held command is its own action (`attentionOf`, review round 1):
  not only its task's newest alert, and still its space's once its task is done. The tray opens it as `web/plugins/chat/held-command.tsx` (why and the
  recommendation, the command, where it runs, Leave it and Copy command); the chat's timeline no longer draws it
  (`tasks/client.tsx`'s `AlertCard` is back to an agent's own alert). Patterns: GitHub's and Linear's inline cards
  with Copy, the tray as #592 (Linear's Inbox, Cursor's pinned questions).

**The one-exact-line rules the table covers, to delete at switch-over** (the contract part; none deleted yet). Each
sh function in `guard.py`'s `SCRIPT`, against the table row in `guard_intent.py` that decides the same intent:

| sh rule (`guard.py` SCRIPT) | Covered by (`guard_intent.RULES`) | At switch-over |
|---|---|---|
| `refuse()`'s `SHEPHERDR_GUARD_ASKED=1` pass for an Assistant | `_verdict`: the yes word holds for the developer (#349) | delete |
| `hc_check`: `hc server stop|restart` on a live session | `_hc` (`server`) | delete |
| `hc_check`: `hc update` | `_hc` (`update`) | delete |
| `hc_check`: `hc serve|hold` on a live session | `_hc` (`HC_SECOND_CORE`) | delete |
| `hc_check`: `hc send|keys` into an agent's own menu (`on_menu`, `talk_to`) | `_hc` → `_typed_into` (layer 6's word: menu, trust, permission, sign-in) | delete once the decision reads the Herdr app's `default` session too; until then it still runs after a run |
| `hc_check`: `hc keys` into a reviewer's or helper's screen, by its role label | `_typed_into` only while a prompt is on that screen | **kept**: the table doesn't refuse keys into a reviewer's working screen; decide at switch-over (a row of its own, or drop it as covered by the prompt rule) |
| `hc_check`: `hc run … --label shepherdr.role=reviewer|helper` wrapping | none: not a refusal, the adapter's own wrapping | **kept** (the stand-in's job) |
| `systemctl_check` | `RULES`' `systemctl` row (`SYSTEMCTL_VERBS`, `SYSTEMCTL_UNITS`) | delete |
| `launchctl_check` | `RULES`' `launchctl` row | delete |
| `kill_check` (`pkill`, `killall`) | `RULES`' `pkill`/`killall` row (`KILL_NAMES`) | delete |
| `pid_check` (`kill <pid>` by `ps`) | `_kill` (11b) | delete |
| `shepherdr_check` (install, update, uninstall, migrate; web, secrets) | `_shepherdr` | delete |
| `copy_check` and `live()` (`cp`, `mv`, `install`, `ln` onto the live commands or install) | `_copy(me)` (11b) | delete |
| `shepherdr-guard` mode (a reviewer's or helper's start) | none: the adapter's launch | **kept** |
| `bin/shepherdr`'s own copy of the installer refusal | `_shepherdr` | fold in (its own path, outside the stand-in) |

## 11f: Assistant may install and restart Shepherdr

The developer's standing decision (2026-12-05): "you should be able to install, undo and restart shep as we continue,
needing me for this is a blocker for throughput". VISION.md promise 9: a standing yes becomes a switch.

- **The switch:** *Assistant may install and restart Shepherdr* in agents' words; on screen *Shepherdr may install and
  restart itself* (the app calls the Assistant Shepherdr, as settings-are-law.md's rounds row). The setting
  `agents.may_install` (settings-schema.json, group Agents), a space's own (scope `space`), a bool, off by default.
  Settings › Agents on a space's page shows it, and the developer sets it there; no agent sets it (switches are law,
  switch_offer.py: the Assistant never changes a switch itself).
- **What it lets through, on this machine, for that space's Assistant only** (caller `assistant:<space>`, not marked
  as a task's terminal): the install, `shepherdr install|update` on the live home (an `install --source` only from the
  source the live install recorded, `installed.json`'s `source`: never a worktree's); the undo, which is the same
  command run after the install folder moved back to the previous install's tag (the install's own rollback path,
  tools/sync's `rollback`; the installer keeps no second undo command); and `systemctl [--user] stop|start|restart|
  try-restart|reload-or-restart shepherdr[.service]`, and on macOS `launchctl kickstart|stop|bootout` of
  `dev.shepherdr.service`. Nothing else: `uninstall`, `migrate`, `web`, `secrets`, a kill by number or name, a copy
  over the live install, every `hc server|update|serve|hold` (herdr-core is the developer's either way), and every unit,
  label or session of Shepherdr Insiders (`shepherdr-insiders*`) stay as they were.
- **Where it is decided:** the one decision, `guard_intent.guard(…, may_install=)`: a hit that is one of the kinds above,
  for the Assistant, with the switch on, runs; its verdict is `RUN` with `need = {"source": "switch", "ran": [kinds],
  "command"}`. `cmd_guard` reads the switch for its caller's space (`effective(read(), Space(id), "agents.may_install")`),
  records the run and exits 78. The stand-in asks the decision for an Assistant's risky call even with `guard-intent`
  off (then only the switch is asked, `_guard --switch-only`, which never refuses: today's sh rules decide the rest),
  and on 78 runs the real command with `SHEPHERDR_GUARD_LET=1`, which the installer's own check (`guard_refuses`)
  takes as it takes the Assistant's yes word. Off, or for any other caller: exactly today's verdicts.
- **Shown, never hidden:** each run is one line kept in `guard-let.json` beside `guard-intent.json` (the last 20: when,
  the command, the space, the kinds, the folder), and the switch's row in Settings shows the space's last run under it
  ("Last run: `systemctl --user restart shepherdr.service`, 5 Dec 14:02"). The Assistant is told on stderr that it ran
  on the switch and was recorded. The row is `web/src/may-install-row.tsx` on Settings › Agents and models of a space
  (as Trust task folders); `service/may-install.ts` gives the snapshot's `config.mayInstall` (the spaces that turned it
  on, each space's last run from the serving machine's record) and writes the switch through `setConfig`, never from a
  card. A space on another machine shows its switch, but its runs are recorded on that machine and not shown here yet.
- **Tests:** test_guard_intent.py's MayInstall and MayInstallRecord (the decision and `_guard`'s record), test_guard.py's
  MayInstallStandIn (the stand-in on recording fakes only) and the installer's own check, service/may-install.test.ts
  and web/src/may-install-row.test.tsx.
- **Turned down:** taking the Assistant's yes word again (#349 stays: a word is not the developer's), and a schedule
  per install (the "Install each merge" path still exists for its own runs; this is for the Assistant's own turn).

## Decided

- **11c's copy pins the session and folder in one line** (`cd … && env HC_SESSION=… sh -c '…'`), and offers nothing
  for a cut command or a row with no session; the card shows the bare command and says where it runs.
- **11c's recommendations are words in the card,** read from what the card already knows; the tray still pins only a
  held command, not the trust, permission and sign-in cards themselves (#600's pinning of those is left to layer 12's
  page work).
- **Part 1 doesn't raise a new need for a held command:** its need is returned and told to the agent; the durable
  row and the developer's options need `may_settle` and `caller()` (11b). A prompt on screen is already a row-1 need.
- **#717 and the send-mail guard** were the developer's own Claude Code hooks, not Shepherdr's: Shepherdr never edits
  an agent's config (#285's road). What Shepherdr owns: `ready` pushes a task's branch itself (with lease), and the
  intent rules never stop a read-only command over a word (cases below).
- **Never pre-trust, skip or edit:** no rule here answers, skips or pre-empts a trust, permission or sign-in prompt;
  the guard only stops agents from answering one.
- **The installer takes out a hook command, never the developer's group** (#847 follow-up): `set_hooks` removes
  Shepherdr's commands (the retired Claude question hook and 3.1's on every run, ours too on uninstall) from inside
  each matcher group; the group goes only when no command is left in it. Turned down: dropping a whole group that
  holds one of ours, which took the developer's own command and matcher with it.

## Must-add and must-keep, each to a test

| From | Test |
|---|---|
| Today's refusals and passes, pinned before the new path decides them | `test_guard_intent.Pinned`: every case of docs/guard.md's table through `guard()`, the same verdict as the sh rules |
| Intent, not one exact line | `test_guard_intent.Intent`: wrapped (`sh -c`, `env`, `sudo`, `timeout`, `xargs`), reordered and `=` forms refused; read-only commands that name the words pass |
| A prompt only the developer answers, on any terminal | `test_guard_intent.Prompts`: trust, permission, sign-in, menu held for a send or keys from any agent; a working or resting terminal passes; nothing readable passes |
| The Assistant's terminal guarded like a task's (#349) | `test_guard_intent.Assistant`: the yes word holds with the switch on, passes off (today) |
| The adapter: off changes nothing, on asks the decision, a broken answer falls back to the sh rules | `test_guard.IntentSwitch` |
| One decision | `test_repo.OneGuardDecision`: only `guard_intent.py` holds the rule table; the stand-in's prefilter words come from it |
| 11b: a held command is the developer's durable need, raised once per command, never changing the verdict | `test_guard_intent.HeldAsk`; end to end through the real `_guard`: `test_guard.IntentSwitch.test_on_a_copy_over_the_live_install_is_held_as_the_developers_ask` |
| 11b: only the developer clears it (`may_settle`), here or sent elsewhere | `test_need_rows.Writers.test_a_held_commands_need_is_cleared_only_by_the_developer`, `…test_an_agents_clear_of_a_held_command_is_refused_before_it_goes_elsewhere` |
| 11b: its card stays after its terminal is gone; a row that couldn't be saved is said to the agent | `service/alert-rows.test.ts` ("… after its terminal is gone"), `test_guard_intent.HeldAsk` |
| 11b: it shows under Needs you as a row-1 prompt, in its task or its Assistant's space, standing until cleared | `service/alert-rows.test.ts` ("a held command's row …") |
| 11b: kill by number and a copy over the live install in the table | `test_guard_intent.KillAndCopy` |
| 11b: the prompt check reads the send's real destination | `test_guard_intent.Destination` |
| 11b: the switch's effective state per machine, a failed marker said | `test_guard.IntentState`, `service/next.test.ts` (guard-intent's row) |
| 11b: caller() after the marks | `test_guard_intent.CallerOf` |
| 11b: a second decision is caught | `test_repo.OneGuardDecision.test_no_second_decision_writes_a_refusal_or_raises_a_held_command` |
| 11b: a held command in an end-to-end run stops it | `test/tools/test_e2e.HeldCommand` |
| #844's must-keep: the developer's own Herdr terminal is theirs | 5b's (`caller()`); the guard is never on the developer's PATH, and `caller_of` reads no herdr-core label |
| 11c: the e2e stop reads a held command's card in `snapshot.alerts` | `test/tools/test_e2e.HeldCommand.test_the_held_commands_card_is_read_where_it_arrives`, `…test_a_stop_on_a_held_command_finds_its_card_with_no_needs_at_all` |
| 11c: a channel's guard state read under its own root | `test_guard.IntentState.test_a_channels_state_is_read_from_its_own_root` |
| 11c: the row keeps session, folder and a bounded command; the page gets them whole | `test_guard_intent.HeldAsk.test_the_row_keeps_the_session_and_folder_it_was_run_in`, `…test_a_command_too_long_to_keep_says_it_was_cut`, `service/alert-rows.test.ts` ("… whole, with its session, folder …") |
| 11c: Copy command pins the session and folder; a cut command or a lost session offers none | `web/shared/held-command.test.ts`, `web/plugins/chat/held-command.test.tsx` |
| 11c: #600's recommendation on trust, permission and sign-in, never an answer | `web/shared/prompt-advice.test.ts` |
| 11c: a held command is a pinned question in its task's and space's trays | `web/shared/open-questions.test.ts` ("a held command is a pinned question …") |
| 11c review round 1: every held command stays pinned (two on a task, under a newer alert, its task done) | `web/shared/open-questions.test.ts` ("every held command stays pinned …") |
| The installer keeps the developer's own hooks: only Shepherdr's command leaves a shared group, in Claude's and Codex's files | `test_install.AskHookTimeout.test_a_retired_hook_in_the_developers_own_group_takes_out_only_its_command`, `…test_an_uninstall_takes_only_shepherdrs_commands_out_of_a_shared_group`, `…test_a_31_hook_in_the_developers_own_group_takes_out_only_its_command` |
| 11c review round 1: the same command held in another session or folder is another question | `test_guard_intent.HeldAsk.test_the_same_command_held_in_another_session_or_folder_is_another_question` |

## The Feedback page's rows before the checkpoint (2026-12-03)

- **A prompt on an agent's screen is the person's** (Feedback 296b6a2db0, promise 5): a `needs-you` news line ends
  with `news.PERSONS_OWN` ("only the person answers it, in its agent's own terminal: never answer it, press its keys or
  offer to"), which the person's own row leaves off (`core/chat-view.js` `newsWords`); templates/assistant.md says the
  same where it reads that news.
- **A refusal waits for its fix** (Feedback be3eb38d8f): templates/assistant.md: a refused command is said with why and
  what fixes it, and the task waits; never an offer to do its work outside Shepherdr. `test_repo.AssistantLeavesThePersonsOwn`
  keeps both lines.
- Still open for 11b, before guard-intent goes on (Feedback d0cdf7ea6f): the follow-ups its PR lists.
