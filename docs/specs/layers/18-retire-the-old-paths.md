# Layer 18: retire the old paths (#840)

The layer's plan is in [rebuild.md](../rebuild.md), "Layer 18". This file keeps its notes as its parts land.

## Room under the rebuild's budget (part 1)

The rebuild's ratchet (`test/ratchet.py`, its budget in `test/ratchet.json`) was over its code budget on main, with
more finished pull requests waiting on room. This part wins room back by deleting, never by raising the budget, and
changes no behaviour a person or a caller sees.

**What went:**
- Code only tests reached: core words and helpers (`core/*.js`, `core/person.js` whole), web helpers (the unlisted
  health plugin's `find-state.ts`, `actionOfUrl`, `summaryOf`, `ownAsk`), `service/agents.ts` `defaultLines`, each
  with its tests. Every name was looked up across the whole repo (bin/, hooks/, templates/, tools/, the plugins),
  since core is also read through `import * as X` and `X as any`, which knip misses.
- Copies folded into one: the task actions' `{ ok, error }` answer (`service/actions.ts` `done`), and a program run
  to its end (`service/spawn.ts` `capture(cmd, input?)`, in place of nine copies of spawn, read both streams, await
  the exit).
- The Radar prototype (fork #406), on the Assistant's yes: demo-only, never on for a user. With it went the kernel's
  `follows` switch on middle pages and the Triage card's `then` line, which only it used. #406 names the last commit
  that has it, for milestone 5.

**Kept on purpose:**
- 3.2.27's rename migration (`shepherdr_task/rename.py`): 3.1's one-step switch still runs it, and machines still
  run agents started under the old names (its stand-ins). Turned down: refusing updates from 3.2.0 to 3.2.26 and
  deleting its finished steps, since the switch from 3.1 needs them all.
- The 3.1 switch (`carry_over.py`, `layout.py`'s old paths): how any 3.1 user comes over.
- `web/shared/needs-compare.ts`: layer 10's shadow comparator, read until its switch settles.
- `machine.py` and `machine_system.py` each keep their own `_run`: both are sent to a machine as one script's text.
- The outbox's test readers (`seen_of`, `operations_of`): the tests read the record through them.

**Where the ratchet stood:** this part left the rebuild's open entry at +8,512 code lines over its starting
ceiling (budget 10,000; main was at +10,173) and duplicated lines at -250. The developer has since removed the cap
(#1051: "Shepherdr can contain any amount of code"): the layer's later parts owe no line counts, and delete old paths
for one way to do each thing.

**Left for a later part** (named on #840): the rename stand-ins once no agent runs under an old name; the 3.1 switch
once 3.1 is no longer supported; the web test seams (`resetSaid`, `keepSent` and the like) once their tests start
clean on their own; the duplicated one-liners between `serve-from.ts` and `secrets-move.ts`.
