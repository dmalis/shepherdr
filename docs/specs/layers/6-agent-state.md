# Layer 6: agent state, then the harness adapters

Core rebuild, layer 6. Part of #830 and #850. Plan: [rebuild.md](../rebuild.md), "Layer 6"; the design:
[communication.md](../communication.md), "Events: what an agent or a machine is doing", "Each harness adapter declares
its signals", "G7" and "G9"; [deep-modules.md](../deep-modules.md), candidate 2. Built with the repo's skills:
**codebase-design** (one deep module, its seam), **tdd** (the table of records against words first, through the
interface; the old predicates' answers pinned before they call it), **domain-modeling** (the five words are the
contract's own, `AgentState`).

## Three pull requests (6, 6b, 6c)

| Part | The plan's task | What it builds |
|---|---|---|
| **6** (this one) | B's state classifier, slice 2's table | Agent state: one word per agent from herdr-core's record, in both languages; one list of a task's agents; the predicates become one-word compares |
| **6b** | B's rest, C's prompts, and slice 2's real-agent half | The one subscription's word per terminal (B's per-machine subscription and its observations: the Hub's, below); the harness port's prompts and limit menu; the prompts table filled from real Claude Code and Codex on a throwaway core; deletions only where that table proves herdr-core reports the prompt ("Part 6b, as built", below) |
| **6c** | C's rest | The harness port's start, type in, taken, wait limit, ended or could not work; the stall rule, a turn's result, Codex's log endings, and the rest of the must-adds "Part 6b, as built" leaves to it |

Why the cut there: everything in part 6 is decided from herdr-core's record alone and is proven by tables; everything
in 6b needs a real agent's signals recorded first (rebuild.md's proof: "on Claude Code, Codex, pi and opencode, each
one's signals recorded"). Deleting a screen read before that table exists would lose a prompt herdr-core can't see.

## The interface

**Python** (`shepherdr_task/agent_word.py`), the engine's. A file of its own beside `agent_state.py` (a task's state,
not an agent's): that one still compares a task's state raw until layer 5's enum, and a file that reads the generated
enums may compare none raw (`test_repo.ClosedSets`).

- `agent_state(k, screen=None) -> Word`: the one word for one agent. `k` is herdr-core's terminal record (`hc get`,
  `hc ls`, a snapshot's or an event's, `None` for no terminal). `screen`, optional, is its screen's text, read only
  for a prompt its program doesn't report (the start screen, its own menu): it can add `asking`, never take it away.
- `Word(state, since, cause, asks, progress)`: `state` an `AgentState` (starting, working, asking, resting, gone);
  `since` when herdr-core saw it change (`status_ms`, or `finished_ms` for gone), ms; `cause` why, in words, where
  it is known (herdr-core's `reason` for gone, "launching", "a plain shell"); `asks` what an asking agent waits on: a
  `Kind.QUESTION` or a `PromptKind` (trust, permission, sign-in, menu); `progress` the last sign of progress herdr-core
  gives (its status's own change while working), else `None`.
- `MID_TURN = {WORKING, ASKING}`: "its turn isn't over", the set the old predicates meant by "working or blocked";
  `NOT_YET` adds `STARTING` (news waits).
- `rests_clean(k)`: resting after a turn it ended itself, without an error: the only rest in which a reviewer's
  terminal may be ended (an error rest, or a program that reports nothing, is not).
- `agents.task_agents(key)` stays the one list of a task's agents (workers and helpers, reviewers among them, each in
  full); every check that must see reviewers reads it.

**TypeScript** (`service/agent-state.ts`), the service's twin: `agentState(k) -> Word` with the same rules and the
same table (no screen: the service reads a screen through its cards until 6b), and `midTurn(k)`.

**Part 6b**, the one subscription's word per terminal:

- `Hub` is the one subscription per machine (`events.subscribe`: a snapshot, every change, a heartbeat every 15 s,
  `missed` with a fresh snapshot). It now keeps `hub.word(address)`, recomputed from the record on every event and
  on every snapshot, and `hub.known()`: false once no heartbeat or event came for `HEARTBEAT_LOST_MS` (45 s, three
  heartbeats). While not known, `hub.word()` says so (`cause: "not known since <time>"`), never the last word as if
  it were live (promise 1).
- A listener (`hub.on`) hears `{type: "agent", terminal, data: Word}` whenever a terminal's word changes: the
  `on_change` of the plan's `watch(scope, on_change)`.

**One table, both languages.** The rules are the same short function in each language over one table, and one file
of cases (`test/agent-state-cases.json`: a record, an optional screen, the word) that both languages' tests read, so
the two can't drift:

| herdr-core says | Word |
|---|---|
| no terminal, `state: finished`, or a plain shell in front (its agent exited) | gone, with herdr-core's reason or "its agent exited: a plain shell" |
| `status.state: blocked`, `kind` permission, question or auth | asking: permission, question, sign-in |
| its screen shows a start screen or its own menu (only when a screen is given) | asking: trust or sign-in, menu |
| `status.state: working`, its message only background work ("1 shell still running") | resting |
| `status.state: working` | working |
| no status yet at turn 0, or idle or done at turn 0 with a first message not yet taken | starting, "launching" |
| no status, and a record that doesn't give its turn | resting, "it reports no status" |
| `status.state: error`, even at turn 0 with its first message not taken | resting, its error the cause |
| `status.state: idle`, `done` or `error` | resting |

A shell that runs its agent's command (fish keeps the agent its child, #780) is the agent, not a shell. Another
program in front (an editor) is not gone: its agent is still there.

## What it deletes, and what each old predicate becomes

Each keeps its name where other code calls it (upstream's names, deep-modules.md), its body one compare on the word:

| Predicate | Was | Now |
|---|---|---|
| `agents.mid_turn_agents` | status working or blocked, its agent still in front | `agent_state(k).state in MID_TURN` |
| `tick.at_work`, `holds_open`, `merge_held` | own sets of `status_word` | `MID_TURN`, `WORKING` |
| `tick.at_rest_reviewer` | idle or done, or error with its refusal recorded | `rests_clean`, or error with its refusal recorded |
| `ghnews.resting` | not working nor blocked | `not in MID_TURN` |
| `github.mid_turn` | the same, reviewers idle or done | `MID_TURN`, `rests_clean` |
| `news.busy`, `codex_busy` | working | `WORKING` |
| `news.waits_for_news` | working, blocked, or no status at turn 0 | `in MID_TURN` or `STARTING` |
| `review_records.at_rest` | live, idle or done | `rests_clean` |
| `service/actions.ts`'s held sends, `service/compat.ts`'s busy, `service/chats.ts`'s queue | working or blocked | `midTurn(k)` |

`rename.at_work` is a task's state, not an agent's: it stays. `agents.task_status` (the task list's status) and the
other raw reads stay as they are, each pinned by file in `test_repo.OneAgentWord`, which fails on a new one; 6b moves
them behind the word. `core/send.js`'s `atRest` stays the background-work
rule both tables use.

## Must-add and must-keep, each to a test

Part 6's (`test/test_agent_state.py`, `service/agent-state.test.ts`, both over `test/agent-state-cases.json`, and the
guard `test_repo.OneAgentWord`):

| From #830 | Test |
|---|---|
| A start screen is an observed prompt owned by the developer, not silence (#285, #736) | cases "Claude Code's trust screen, no status yet" and "Codex's sign-in screen": asking, trust and sign-in |
| Idle at turn 0 is not finished (#444) | case "idle at turn 0, its first message not taken": starting |
| "Stopped" before start, rests read as done (feedback ef59c9f004, a62a65ac49, a87aeed3be) | cases "no status yet, its agent in front": starting, never gone; "done" and "idle": both resting |
| A shell-held worker (#715) | case "fish running its agent's command": not gone |
| Gap 6's first half: a held permission prompt shows as an ask | case "blocked, kind permission": asking, permission |
| An enum for an agent's state and its prompts | the module compares through `AgentState`, `PromptKind`, `Kind`; `test/closed-sets-raw.json` loses the predicates' raw compares |
| One list of a task's agents | `test_task_merge_gate.DoneWorktreesGo`: a reviewer that outlived its worker, on its start screen with no status, keeps its folder (`github.mid_turn`); kept passing |
| The predicates keep their answers | `test_agent_state.Predicates`: each old predicate's answers on the table's records, written down before it called the module |

Part 6b's (each named here so 6b's design maps it; none is built in part 6): a lost event stream is itself a state
(no heartbeat for 45 s: every word "not known since"), and a missed event recovered from the snapshot, a listener told
of each word that changed (the Hub's word); a limit menu with its reset time and
one "continue" (U7, never a menu choice made for the developer); a stall means no signal and no running child or log
growth, the worker's stated wait shown; "ended" told from "could not work", a provider refusal ends a turn (and the
Codex log's five endings without a result); only a finished turn's last message is the result; wait by terminal id
across a handoff; log matching skips CLI-injected first items (#712); a question in a Codex-specific tool shows as a
question; a dialog highlight told from typing; a blocked role says why (#605); a final message that is only a
thinking block read from the session file; weekly limit data on Codex token counts read; the resume command through
OSC 7577 weighed against `carry_over.py`; #925's Auto mode screen tests kept through the port (they pass unchanged
in part 6: no screen read moves).

## Part 6b, as built

### The prompts table, recorded

Recorded on 2026-12-03 on a throwaway herdr-core (0.1.23, its own session, `env -i`): each agent started by `hc run`
with a one-line first message, its record (`hc get`) and screen read on every change, and `hc wait` asked at once.
Nothing was answered: a trust screen that appeared was read, then the terminal ended. The records are cases in
`test/agent-state-cases.json` (marked "recorded").

| Agent | What it showed | herdr-core reported | Its word now | Its screen read |
|---|---|---|---|---|
| Claude Code 2.1.335 | its trust screen (a folder it doesn't trust) | `blocked`, kind `permission`, msg `trust this folder`, at turn 0, within half a second | asking, trust (was: permission) | not needed on herdr-core 0.1.23: kept until every machine runs it (follow-up) |
| Claude Code 2.1.335 | its own dialog after a turn (a notice with choices) | `blocked`, no kind, msg `dialog open` | asking, menu (was: no kind) | kept: it names which dialog (the usage-limit menu, below) |
| Claude Code 2.1.335 | a first turn | working at turn 0, then done at turn 1; `hc wait` returned at the turn's end (2 s) | working, then resting | none |
| Codex 0.172 | its trust screen | nothing: no status, turn 0 | asking, trust, from its screen | kept: herdr-core can't see it |
| Codex 0.172 | a first turn | no status, then working at turn 0, then done; **`hc wait` returned after 1 s on `idle` at turn 0** | starting, working, resting | none |

So: **the turn-0 workaround stays** (`helper_wait.py`'s startup idle: herdr-core 0.1.23 still ends a wait on Codex's
idle at turn 0), and so do the reviewer timers that count on it. **Not recorded** (no way to reach the state without
answering or spending a limit): the sign-in screens, Codex's hooks review, a mid-turn permission prompt, either
agent's limit menu, and pi and opencode (not installed here). Their screen reads stay as they are.

### The harness port, its prompts

`shepherdr_task/harness.py`: one entry per coding agent (`HARNESSES`): its name, the version its signals were recorded
on (`proven`, None while held), its **reports** (herdr-core's blocked status, kind and msg, to what it asks: the
table above) and whether it has start screens its program doesn't report. `harness.asks(h, status)` and
`harness.shown(h, screen, reported)` are what `agent_state()` asks; `agent_state()` no longer reads a start screen or
a menu itself. Claude Code and Codex are proven; **pi and opencode are named and held**: herdr-core's own status alone
speaks for them, and no screen of theirs is read for a start screen. Adding a harness is one entry. The service's twin
keeps the same reports (`service/agent-state.ts`, `REPORTED`); both read the cases.

The port's other parts (start, type in, taken and its evidence, wait limit, ended or could not work) are 6c's.

### The limit menu

Claude Code's usage-limit menu ("You've hit your session limit · resets 4pm" over "Stop and wait for limit to reset",
"Wait here, then continue automatically at …", "Upgrade your plan"; footer "Enter to confirm · Esc to cancel") joins
the one table of an agent's own menus (`agent_menu.py`, `core/screens.js`, `test/agent-menu-screens.json`), with when
its limit resets read off its heading. Its words are Claude Code 2.1.335's own program text, **not yet seen live**. So
it is what every own menu is: the person's to answer in its terminal (U7: Shepherdr chooses nothing in it); nothing is
typed or pressed into it (the guard and the service's send refuse it); its card under Needs you says "Claude Code
stopped at its usage limit, which resets 4pm …"; the word is asking, menu, its cause "its usage-limit menu, resets …".
Work going on by itself after the reset or an account switch, and #830's one "continue", are 6c's.

### The Hub's word

`service/hub.ts`, the one subscription: `word(address) -> HubWord` (the word, and `known`), `known()`, `sweep()`
every 15 s; listeners hear `{type: "agent", terminal, data: HubWord}` once per change of a terminal's word (its state,
what it asks, its cause, or whether it is known), from an event or a missed event's snapshot (a terminal gone from it
is told as gone). No heartbeat or event for 45 s: every word is told once as `known: false`, "not known since
<time>", and told again when the stream speaks. `newsOf` leaves the word out, so the task list and the jobs don't
rebuild twice. Nothing reads the word yet: the page's Working and stall lines move onto it in layer 12, the sends in
layer 9.

### The guard, widened

`test_repo.OneAgentWord` now also counts a record's own dict reads of the status word
(`(k.get("status") or {}).get("state")`, `k.get("status", {}).get("state")`), through the repository scan: four were
found (`ask_wait.py`, `output.py`, `rename.py`, `start_gate.py`) and pinned.

### Must-adds left to 6c, by name

The stall rule (no signal and no running child or log growth, the worker's stated wait shown); "ended" told from
"could not work", a provider refusal ending a turn, Codex's log endings without a result (an error with no message, a
log that stops mid-turn, an interrupted turn, `request_user_input`, a failed sub-agent start); only a finished turn's
last message is the result; a final message that is only a thinking block read from the session file; weekly limit
data on Codex token counts; wait by terminal id across a handoff; a question in a Codex-specific tool; a dialog
highlight told from typing; a blocked role says why (#605); the resume command through OSC 7577 weighed against
`carry_over.py`; work going on by itself after a limit resets; a provider hold never strands a saved start (3d's
must-keep: unchanged here, `launch_gate`'s tests pass); the four raw reads above moved behind the word; **#925's Claude
Code Auto mode opt-in screen** (its detector never merged: on main and here, with no status at turn 0, neither menu
reader sees it and a send can reach it; #925 moved it to this layer, to be read from the agent's events: Claude Code's
dialogs are reported as "dialog open", above, but the opt-in itself wasn't recorded).

Review round 1's other findings, left to 6c under the speed rule (#850): the Hub's recovery tells a word as known
before a recovery snapshot is applied (a subscriber can hear working, then resting); the Hub's word has no screen, so
Codex's trust screen is asking in Python and starting in the Hub (the TypeScript cases skip screens); a usage-limit
heading wrapped in a narrow pane loses its reset time; the guard misses single-quoted `.get('status')` reads.

## Part 6c, as built

### Claude Code's Auto mode screen (#925)

Claude Code's Auto mode opt-in ("Make auto mode your default permission mode?" over "Yes, set auto mode as my default
permission mode" and "No, keep <its mode>", unnumbered, no key line until a key is pressed) joins the one table of an
agent's own menus (`agent_menu.py`, `core/screens.js`, `test/agent-menu-screens.json`). It is what every own menu is:
under Needs you, its card names the prompt, the agent and the folder its terminal runs in; `hc send` and `hc keys`
into it are refused by the guard, and the service's send refuses it; a worker held on it at turn 0 is Needs you at
once ("Waits on Claude Code's Auto mode screen"). #925's must-keeps (#830's comment) are its tests, carried from its
unmerged branch.

The table now reads a narrow screen whole: a menu's heading is read with the lines it wrapped onto (so Claude Code's
usage-limit heading keeps its reset time at 40 and 24 columns), and a menu may name its **own** words, matched on that
heading made whole. The Auto mode screen's heading is its first choice ("Yes, set auto mode as my default …"), the
line nearest its last choice, so:

- a short pane whose title and body scrolled off is still it (#925's second blocker);
- a reply that quotes the screen's own words above an ordinary draft ("Yes, set the color…" over "No, keep the
  size") is not: the draft's own first line is the heading read, and it isn't the screen's (#925's first blocker).

Both are fixtures, wide and at 20 columns, and the guard's test runs every draft fixture through `hc send` and `hc
keys`.

### The Hub's word, fixed

- **A recovery snapshot first:** a stream back from silence applies what it brought (a missed event's snapshot, the
  subscription's first, or the event that ended the silence) before any word is told, so no subscriber hears a lost
  stream's stale word as known.
- **Screen-only prompts:** `agentState(k, screen)` in TypeScript takes a screen as the engine's does (the twin of
  `harness.shown()`, and of `agents.startup_reason()` for start screens), and the Hub reads its terminal's open screen
  card (`service/watch.ts` sets `hub.screenOf` and calls `hub.retell()` when a card opens or closes). Codex's trust
  screen is asking, trust, in both languages; the TypeScript table now runs the cases with screens too.

### The guard, widened again

`test_repo.OneAgentWord` counts single-quoted dict reads (`k.get('status', {}).get('state')`) too. None were found.

### A turn's end, and the stall rule

- **`turn_end.turn_end(rows) -> End(how, result, cause)`** (`shepherdr_task/turn_end.py`), over both CLIs' session
  logs, its table `test/turn-end-cases.json`: **ended** (a finished turn's last message is its result, never its
  progress prose, read across the rows Claude Code logs one message in, so a final message whose hook text is only a
  thinking block is read whole from the session file); **could not work** (an error with or without a message, a
  provider refusal, a model not supported, an ending with no words, or every command it ran failed while it still
  answered: its words kept); **interrupted** (Codex's `turn_aborted`); **asks** (a question in Codex's own tool,
  `request_user_input`, not answered yet); **not ended** (still running, or a log that stopped mid-turn). A user item
  the CLI adds itself begins no turn (#712).
- **`agent_word.stall(word, now, limit_ms, child, log_ms, waits) -> Stall(since, cause) | None`:** only an agent
  working or starting stalls; a running child, its log growing or herdr-core's progress is a signal; its stated wait
  is shown instead of a stall until its time runs out, and then the stall says so; a stall says since when and "cause
  unknown: …" with what was seen (promise 1).

**Nothing reads these yet,** as the Hub's word in 6b: the stall lines and the task page move onto them in layer 12,
the sends and the reviewer's record in layer 9, each behind its own switch. Until then `review_log.first_answer`,
`provider.provider_cut`, `automations`' stalled event and the reviewer timers keep their answers. Their TypeScript
twins come with their first service reader (layer 12).

### Must-adds: built, and left

| #830's must-add | Now |
|---|---|
| The Auto mode opt-in screen (#925) | built, both readers, with #925's must-keep tests |
| A limit menu with its reset time | built (6b), its wrapped heading kept (6c) |
| A stall: no signal, no running child, no log growth, the stated wait shown | `agent_word.stall()`, its tests; read in layer 12 |
| "Ended" told from "could not work", a provider refusal ends a turn | `turn_end()`, its table |
| Codex's endings without a result: an error with no message, a log that stops mid-turn, an interrupted turn, `request_user_input` | `turn_end()`, its table |
| Only a finished turn's last message is the result | `turn_end()`, its table |
| A final message that is only a thinking block, read from the session file | `turn_end()`, its table |
| Log matching skips CLI-injected first items (#712) | `turn_end()`: an injected item begins no turn |
| A question in a Codex-specific tool | `turn_end()`: asks |
| Codex's failed sub-agent start while its parent finishes | **left:** no log of one recorded; the parent's turn reads as it ended |
| One "continue" for the limit menu; work going on by itself after a reset or an account switch | **left** to layer 11 (nothing acts around the menu), U7's proof day |
| Weekly limit data on Codex token counts | **left:** a reader with no consumer yet (layer 12's limits line) |
| Wait by terminal id across a handoff (#444) | **left:** `helper_wait`'s turn-0 workaround stays (6b's table) |
| A dialog highlight told from typing | **left** to layer 9 (sends) |
| A blocked role says why (#605) | **left** to layer 13 (starts), as rebuild.md places it |
| The resume command through OSC 7577 against `carry_over.py` | **left:** needs a throwaway-core restart run; follow-up |
| The four raw status reads moved behind the word | **left:** pinned in `OneAgentWord`, moved by their layers |
| The TypeScript twins of `turn_end()` and `stall()` | **left** to their first service reader (layer 12) |
| The harness port's start, type in, taken (its evidence) and wait limit | **left:** their owners today (`launch.py`, the send paths, `helper_wait`) stay until layers 9 and 13 move them |

### Review round 1's fixes, and its findings left

Two blockers, fixed: a new Assistant's first message refused while its own menu is open (`firstWhenIdle`) is kept and
goes once after the menu is answered, never dropped; and a read that decides a send (`helper_wait.menu_shown`, the
guard's `_on-menu`, `Hub.onMenu`) takes 40 lines of history above the screen (`agent_menu.HISTORY`,
`MENU_HISTORY`), so a pane 8 or 5 rows tall whose Auto mode heading scrolled off still refuses the send. The screen
watch's Needs you card still reads only the visible rows: a short pane can miss the card (not the refusal).

Left as follow-ups (none loses saved work or a message, or merges unapproved code): the Hub's word should take the
screen watch's own CLI and trust reading (an unlabelled Codex terminal's trust card reads as starting there); a
recovery snapshot can tell a cached screen card's ask as known until the card refreshes; `stall()` lets an expired
stated wait outrank fresh progress; `turn_end()` can take a Codex commentary message as a failed turn's result, reads
an async question as answered once the tool acknowledges it, and starts a turn at a user item that mixes injected
context with typed words.

## The Feedback page's open problems (2026-12-03)

The triage (`docs/specs/feedback-triage-2026-12-03.md`, problems 42 to 44) left this layer eleven rows. Each fix below
is a test through its module's interface, in the order the developer feels them:

| Rows | What the developer saw | Now | Test |
|---|---|---|---|
| d171be5298 | A worker whose own permissions blocked a command ended its turn "Needed from you: allow … or run it yourself" (no question mark) while its status line said it waited on its own work: Working for 15 minutes | Last words that name a need of the person's (`agents.NEEDS_PERSON`: "needed from you", "please allow", "run it yourself", "blocked by its permissions") ask as a question does (`needs_the_person()`), so its status line no longer holds it in Working; its card's words are its last ones, never a line that says it waits on its own work | `test_task_agent_state.OwnBackgroundWork.test_its_last_words_need_the_person_whatever_its_status_line_says` |
| 6782222e63, 09c962e817 | A Codex reviewer on its trust screen: the task was under Needs you at once, but its words were its worker's status line ("Committed, starting review") for minutes, and its Assistant read the reviewer as running | `startup_asked()` names a reviewer's start screen as its own ("Its reviewer asks to trust this folder"), and `output.view()` keeps a start screen's words over any agent's own line; `task.waits` carries them to the page (`core/tasks.js` place()) | `test_task_delivery…test_a_reviewers_trust_screen_is_named_as_its_own_from_the_first_sighting` |
| 8f54e1fcf7 | `task_status()` was called with the workers alone in two places (the scheduler's progress clock, automations' task facts), so a reviewer held on its start screen counted nowhere there | both pass the task's helpers (`agents.running_helpers()`); `test_repo.TaskStatusSeesItsReviewer` fails on any call of `task_status()` without them | the guard |
| a3272533e0 | Four `wait-for` rounds on a reviewer past its first turn said only "still working" | its timeout says since when it works and its screen's last step ("is still working since 14:02 (turn 2), its last step “Ran pytest …”"; `reviewer_start.activity()`), in its line, note and JSON (`activity`) | `WaitSaysWhatItsFirstTurnDoes.test_a_later_turn_says_since_when_and_its_last_step` |
| e648c03419, ef59c9f004 | A real agent's first message lost behind its trust screen; a wait for `idle` that never ended on a worker resting as `done` | docs/develop.md, "A real agent on a throwaway core" | docs |
| 85f0886a35 (part) | 6c's review: a pane so short its menu's heading scrolled off had its send refused, but no Needs you card | `ScreenWatch` reads a short pane (under 12 rows) again with `MENU_HISTORY` lines of history when its visible rows show no known menu | `core/agent-menu.test.js` "a pane so short its first choice scrolled off …" |
| 85f0886a35 (part) | 6c's review: an expired stated wait outranked fresh progress in `stall()` | a sign of work after the wait ran out, within the limit, is no stall | `test_turn_end.Stall.test_fresh_progress_after_its_stated_wait_ran_out_is_no_stall` |
| 8f99698187, e11a3663f9 | 6's and 6b's follow-ups: the guard's direct and single-quoted reads, #925's Auto mode screen, the switch decision, the Hub's recovery snapshot and screen-only prompts, the narrow-pane reset time | already built in 6b and 6c ("Part 6b, as built", "Part 6c, as built") | theirs |

**Left, named on #830** (none loses a message or saved work, or merges unapproved code): a Claude Code reviewer whose
sandbox can't start on Ubuntu's restricted bubblewrap (e3cd812d49, #605) needs a real probe of Claude's sandbox before
the Reviewer line or Settings › Agents may claim it, as `sandbox.check()` probes Codex's; and 6c's findings on code
nothing reads yet: the Hub's word without the screen watch's own CLI and trust reading, a cached screen card's ask told
as known after a recovery, and `turn_end()`'s Codex commentary as a failed turn's result, an async question read as
answered once its tool acknowledges it, and a user item that mixes injected context with typed words.

No switch: each change makes a word more cautious (Needs you sooner, a named prompt, more said on a wait); none
types anything new into an agent beyond the news a Needs you already brings its Assistant.

## A reviewer before its first turn ends

`wait-for` said only "turn 0, still working" about a Codex reviewer that had been running commands for minutes, so
its worker read the screen by hand each time. Before a reviewer's first turn ends, `reviewer_start.first_turn(k,
screen) -> {state, words}` now answers from the agent word, and `wait-for` (its line, note and `first_turn` in its
JSON) and `reviewed`'s "hasn't finished its first answer yet" say it:

| Its word | Said | The worker |
|---|---|---|
| working | working since <time> (first turn) | waits again |
| asking trust or sign-in, or its screen a start screen | on its start screen since <time>: <the ask> | tells the person |
| no turn and no work, started under 90 s ago | starting since <time> | waits again |
| the same, older, with no status ever | on its start screen since <time>: its screen's question or last line | reads it |
| the same, older, with a status (idle, an error) | stopped before its first turn since <time>: <cause> | reads it |

A prompt in its turn (a permission, its own menu) keeps wait-for's "blocked" words. Exit codes are unchanged, and
nothing is typed or pressed. No switch: it changes what a worker reads, not what anything does to an agent.

## The switch

None in part 6: it changes no answer a person sees. 6b changes three things: a Claude Code trust screen reported by
herdr-core is asked as trust (it was "permission"); its "dialog open" is asked as a menu (it had no kind); and its
usage-limit menu is one of its own menus, so a send into it is refused and its card names it. Each holds more, never
less (a word can only become asking), and every screen read is kept. **Review round 1 held** that the card and the
refused send change what the developer sees and how agents are reached, so rebuild.md's rule asks for a switch, off;
it landed without one, and the switch (or the decision that none is needed) is 6c's first item.

**Decided in 6c (the Assistant, 2026-12-03): no switch.** The own-menu additions (Claude Code's usage-limit menu, its
Auto mode screen) only make a word more cautious: they add asking, and their off path is #925's bug (a send typing
Enter into a prompt only the developer answers, promise 5). The ask kinds (trust for "permission", menu for "dialog
open") change no answer anyone sees. 6c's new rules (`turn_end()`, `stall()`) are read by nothing until layers 9 and
12, which bring their own switches.

## Numbers

The cheap end-to-end run isn't changed by part 6 (nothing it runs changes). The ratchet: part 6 adds the word in two
languages (about 80 code lines) and deletes only the predicates' own compares. 6b adds the harness port, the menu and
the Hub's word (about 90), within the rebuild's open entry: the table proved no deletion yet (the turn-0 workaround
and the reviewer timers stay); layer 18 retires the old paths.
