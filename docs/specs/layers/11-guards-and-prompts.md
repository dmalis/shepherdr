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
| 11, contract | The stand-in's own sh rules deleted (the one-exact-line rules), the switch gone | once Insiders proved the switch on |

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

## Decided

- **Part 1 doesn't raise a new need for a held command:** its need is returned and told to the agent; the durable
  row and the developer's options need `may_settle` and `caller()` (11b). A prompt on screen is already a row-1 need.
- **#717 and the send-mail guard** were the developer's own Claude Code hooks, not Shepherdr's: Shepherdr never edits
  an agent's config (#285's road). What Shepherdr owns: `ready` pushes a task's branch itself (with lease), and the
  intent rules never stop a read-only command over a word (cases below).
- **Never pre-trust, skip or edit:** no rule here answers, skips or pre-empts a trust, permission or sign-in prompt;
  the guard only stops agents from answering one.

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
