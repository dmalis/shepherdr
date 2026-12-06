# A plan limit's stop carries on by itself

dmalis/shepherdr#1148. The person's standing rule: "make sure all tasks continue on their own". Owner: the module that
holds a provider's stop, `provider_stop.py` (deep-modules.md, "Start gate": the provider's stop is its first entry), with
its one start in `start_gate.py` and its one release in `launch_gate.py`. This adds no second path to either.

## What went wrong (6 Dec)

Claude's weekly limit hit 18 tasks. Thirteen agents sat in Claude Code's limit menu. Five were recorded as stopped by the
plan limit (their log ended on the error line) and refused `resume` and `switch` from any agent terminal; eight were
labelled "Question for you" (their screen showed the menu, nobody read it as a stop), and an Assistant's `switch`
restarted them. The person's chat yes could not reach `resume`. Nothing noticed that the limit came back.

## One recognition, one record, one label

- **Recognition** is `provider_stop.limit_of(cut, menu)`: a log's error line (`provider_cut`, as before) or Claude Code's
  usage-limit menu on the screen of an agent (`agent_menu.menu_of`, id `usage-limit`) both give
  `("limit", "Out of allowance until <reset>")`. `tick.stopped_now` is the one caller; the menu is read for an agent
  whose status is blocked, and for a resting one at most every two minutes per terminal (`provider_stop.looked`, a small
  file in the task store, so it holds across the tick processes the service starts every 15 s). Only read: no key is
  pressed, nothing is typed.
- **Record:** `stopped_by: "limit"`, `stopped_why`, `stopped_at` on the task, as the log's cut already made it.
- **Label:** `stopped_why` is the row's words: "Out of allowance until 4pm (Europe/Ljubljana)". A task at the menu is
  Stopped, never "Question for you": `task_status` already ranks a stop above a question.
- A menu that goes away (the person answered it) makes the agent work again: the stop clears as any stop does.

## The switch (named here first)

`tasks.limit_carry_on`, label **After a plan limit: carry on by itself**, Settings › Tasks › Working, Everywhere and per
repo, a bool, on by default. On: carry on by itself. Off: wait for me, as before. Chosen: a bool (the `recover_stopped`
shape) over a two-value choice, so it needs no new kind of row; turned down: a per-agent value, since every plan limit is
the same stop.

## Carrying on

`start_gate.carry_on_pass`, a pass of the tick right after `recover_pass`. For each Working task stopped by a limit, with
the switch on for its repo:

1. **Due by the clock, and only by it:** its reset time (`provider_stop.reset_at` of its stop's own words, read once and
   kept on `t["limit"]`) plus a minute has passed. A stop whose words name no time waits for the person. A reset it
   already carried on at is spent: the same words again wait for the person or a later reset.
2. **Carry on:** bound to that exact stop (its `stopped_at`). The task is read again before each old agent ends, before its
   replacement starts and at its launch itself: still stopped by a plan limit, that same stop, the switch still on, no
   agent of it at work again (it went on by itself), no newer stop of another kind in its log (a sign-out, say:
   `launch_gate.carry_hold`). Any miss: nothing more is done and the newer state stays as it is. A switch whose settings
   file can't be read is no yes. The old agent's terminal (the menu it sits in, or its shell) is ended as `switch` ends it,
   and `start_again` starts the task on its own session in its recorded worktree, or on a fresh agent with a handoff, with
   a note to carry on. The start passes the launch gate as `by="carry on"`: a release that is Shepherdr's own, allowed only
   by the switch, recorded on the task (`launch_by`), never as the person's. A schedule's own stop for that run is
   lifted with it (`provider_stop.lift`, the one tail `back()` already used).
3. **Said on the row and the task:** `t["carried_on"]` lists each ({at, how: "reset", why, reset}), `show` prints it, and
   its progress line says "Carried on after its plan limit". A start that fails leaves the stop as it was (a stop only the
   menu showed isn't lost) and says why on the task (`t["limit"]["failed"]`).
4. **Never:** choosing "usage credits" or any key of the menu; starting a task whose switch is off; starting any turn to test
   whether an allowance is back; a stop that isn't a plan's limit (sign-out, refusal, rate limit), the person's own Stop,
   or an infrastructure stop (that is `recover_stopped`).

## The person's chat yes reaches resume and switch

`resume` and `switch` take `--chat-yes <message id>`, as `accept` and `override` do, checked by `chat_yes.check` (the
caller is the task's Assistant or the person; the id is the person's own message in its Assistant's chat since the task
stopped). `launch_gate.release_by` returns the release, carrying their words, kept on `launch_by.chat`. Without a yes, an
agent's call is refused as before.

`resume` of a Stopped task whose agent is still there (stopped by the person, by a limit, or at its menu) no longer
says "use switch": it ends that agent and starts the task again, as `switch` does. A task that is not stopped and has a
working agent still says to use `switch`.

## Tests

`test/test_limit_carry_on.py` (recognition, the pass, the gate, the chat yes, `resume`), `service/limit-carry-on.test.ts`
(the setting). Expected words are written in the tests.

## Not in it

- A probe that finds out whether the allowance is back before its reset time. Built, then turned down: a turn started
  from the tick is an account risk (deep-modules.md, "Nothing that risks a ban"), and one turn proves nothing about the
  stopped task's own allowance. Reading plan usage was turned down for the same reason. The reset time the stop itself
  states is the only clock.
- Codex's rate-limit menu ("Approaching rate limits"): it is not a stop.
