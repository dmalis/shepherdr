# Layer 17a: presets and Approvals, with Prototype's values as Shepherdr's defaults

Core rebuild, layer 17, started early. Part of #603, #839 and #850. The developer's decisions: #603's latest comments
(2026-12-03): one top switch, Approvals; presets; and "each new project is mvp class", so Shepherdr's own defaults
become Prototype's. Built on 3c's read side (`effective_settings.py`, `web/shared/settings-schema.json`) and 10b's
authority boundary. No separate design round: the developer chose speed.

## The words

- **Approvals:** `tasks.decides`, once Who decides, renamed: Auto (`assistant`, the default) or Ask me (`person`), at
  Everywhere or per repo. Auto: no card for anything the Assistant can settle; Ask me: today's cards. Never automatic:
  trust, permission, sign-in prompts, new secrets, a repo's AGENTS.md reservations. #920's "Assistant may change a
  task's Review, rounds and Proof" is this switch (10b's `may_set` already asks it), never a second key.
- **Preset:** a named set of task settings, `tasks.preset`: `prototype` (Prototype) or `live_product` (Live product),
  at Everywhere or per repo. Its values fill every task setting it names that the same scope doesn't set itself.
- **Shepherdr's defaults:** the declaration's defaults, which are Prototype's values. A value nobody set reads as the
  default (source "Shepherdr's default"), not as a preset.

## The rule (one place: `effective_settings.with_presets`)

The declaration holds the presets (`presets` in `settings-schema.json`: label, about, and each preset's values). For a
subject the layers are, least specific first:

1. the declaration's default (Prototype's values);
2. **Everywhere's preset,** when Everywhere sets `tasks.preset`;
3. Everywhere's own values;
4. the older machine layer (`legacy`);
5. **the repo's preset,** when the repo sets one;
6. the repo's own values.

The most specific value wins, so a repo's preset beats Everywhere's own values, and at one scope its own value beats
its preset (the Assistant decided).

**Approval gates** (`presets.gates`: Merge, Changes to the vision file, Ban risk) are the exception: an explicit value
at any scope wins over any preset, so a preset never loosens a gate someone set (review round 1: a repo's Prototype
had overridden Everywhere's explicit Wait for my Accept; the Assistant decided). The most specific preset's gates go
below every explicit layer instead of at its scope's place. Apply never clears a gate set at its scope. Each value's source names the layer that won: `prototype` or `live_product`
("Prototype preset", "Live product preset") for a preset's. A preset the declaration can't read counts as unset.

`settings.settings_for` (every task reader), `setting_sources`, `by_layer` (a brief's "set by the Live product
preset"), the authority copy (`authority._scoped` carries each level's `tasks.preset`) and `effective()` all take
their layers from `with_presets`. The page's older merge (`next.ts` `levelOf`, deleted by 3c's second pull request)
puts the same layer in from the same declaration (`web/shared/settings-schema.ts` `presetLayer`), and both play
`web/shared/presets.cases.json` so they can't drift.

Turned down: a whole-file expansion (writes a preset's values into the file: a preset can't then be told apart from a
value set by hand, and Undo can't give the old state back); a "default preset" layer under every file (a value nobody
set would say "Prototype preset" though nobody chose it); a migration writing the old defaults into existing files as
explicit values (the developer: "don't write the old defaults into installs").

## The new defaults, and what keeps its old value

Shepherdr's defaults are Prototype's: Review off, Proof off, Merge on its own when checks pass, Approvals Auto, Ban
risk My Assistant decides, Changes to the vision file like any other change, no Understand first. A value someone set
is kept; a value that came only from the old default takes the new one. Nothing is written into a settings file. The
pull request's title is What's new's one line about it.

What already ran under the old default keeps it, as it did before: a task whose brief was kept before Approvals
(`who_decides.OLD`, Ask me) and a brief kept before Ban risk existed (`landing.BAN_OLD`, Ask me).

A repo that relies on the old default for a rule of its own sets it explicitly (this repo's Changes to the vision
file is an explicit Wait for my Accept). A settings file that can't be read never lets a task merge on Shepherdr's
default: Merge waits for the developer until it can be read (`settings.settings_unreadable`).

## Applying a preset, and Undo

Settings › Tasks shows **Approvals** at the very top, then **Preset**, each with its source, first in the Tasks
section of #995's layout, and Settings' search finds them ("who decides" finds Approvals). Choosing the other preset shows a preview: each enforced row it changes at this scope, from what
to what, each own value here that gives way, and its advice. Apply is one write (`config`, key `preset`,
`{id, apply: true}`): the scope's `tasks.preset`, and its own values for the preset's keys cleared. The answer carries
`undo` (the preset it applied, and each cleared value as they were), and the notice's Undo writes it back (`{undo}`,
only the preset's keys), only while the scope is still as Apply left it: a change made since is never overwritten. A
repo whose older spaces keep different task settings refuses Apply (it couldn't be undone as one). Values a more
specific scope sets (a repo's own) stay and keep winning. A task already started keeps the settings its brief was
written with, as for any settings change: a stricter preset applies to tasks added after it.

## What the presets hold

From #603's design. Agent and model picks are left out: a default that names a CLI a new developer may not have would
stop their first task. `tasks.decides` is not a preset's: Approvals is its own switch. `tasks.ask_first_for` stays out:
clearing the developer's own reservations on Apply would lose their words.

| Key | Prototype | Live product | Enforced |
|---|---|---|---|
| `tasks.review_rounds` | 0 (Off) | 2 | yes |
| `tasks.must_fix` | major | major | yes |
| `tasks.review_not_green` | decides | decides | yes |
| `tasks.proof` | off | on | yes |
| `tasks.merge` | checks | checks | yes |
| `tasks.main_breaks` | hold | hold | yes |
| `tasks.ban_risk` | decides | decides | yes |
| `tasks.vision_changes` | merge | accept | yes |
| `tasks.understand_first` | off | on | advice (new) |
| `tasks.review_final_check` | off | on | advice (new) |
| `tasks.autopilot` | on | off | advice (new) |
| `tasks.deploy` | preview_only | after_checks | advice (new) |

The four new keys are declared with `enforced: false` (VISION promise 8): nothing reads them yet, so they show as
advice, never as switches, and the Assistant is told them as advice. A preset's Deploy never overrides a repo's own
deploy rule (some Prototype repos deploy at once after merge on purpose, their AGENTS.md says so).

## The Assistant

Its settings note has an Approvals line and a Preset line (`assistant_settings.preset_row`): the preset, its advice,
and that it may suggest Live product once, with its reason (first real users, payments, a production store, a
launch); the developer applies it. It never applies a preset or moves a project down.

## Tests

- `test/test_presets.py`: the cases file through `effective()`, `settings_for` and `setting_sources`; a brief's
  source; Approvals; the Assistant's note; the authority copy.
- `service/presets.test.ts`: the same cases through `levelOf`'s layers; Apply and Undo; Approvals.

## Approvals with the settlement switch off

Approvals is the one rule on both paths. With 10b's `settlement` switch on, `authority.may_set` reads it; with it off,
`overrides.auto_settles` runs the same `may_set` on `caller()`: under Auto, the task's own Assistant's change of Review,
Review rounds or Final check, before ready, with no move and no review hold, applies with no card and is listed as its
own. Merge, Approvals and When review isn't fully green stay cards, as do a worker's or another project's edit, rounds
past their allowance, and any change when who calls can't be told.

## The gates hold on every path (layer 17 follow-up, #603)

A Codex audit of 17a found three ways around a gate; each is closed where its rule lives.

- **The vision gate.** `vision_hold.mode` reads the settings first (explicit at any scope, else a preset's gate). A
  task's own `vision_changes` only asks more: its `accept` holds, its `merge` never loosens the settings' `accept`. So
  `vision_changes` stays out of the override guard: a task's own value can no longer weaken anything. Turned down:
  guarding it as a card the person confirms, since a change to the vision file waits for their own Accept whatever
  the task's settings say (AGENTS.md, Rules); to loosen it, they change the repo's setting. The review round found
  the same way round through the path: `vision_hold.watched` now watches the file the project's settings name
  whenever the task sets its own `vision` (off, or another path, now or kept at its start), and for a task with no
  snapshot kept (started with the plugin off, or before it) too, judged on its pull request's own diff. Turned down:
  nothing watched for those, which let them merge a vision change past the Accept.
- **Proof with the switch off.** `overrides.GUARDED` now holds Proof on both paths (`GUARDED_ON` is the same tuple), so
  add and edit route it through `auto_settles`, the same `authority.may_set` the switch on uses: the task's own
  Assistant under Auto sets it as its own, a worker's change is a card, Ask me makes it a card. A schedule's Proof
  with the switch off is the person's alone, as its other guarded values are.
- **The preview.** The page's level carries `gatesSet`, the gates any level at or below sets by hand (`levelOf`,
  `withGates` adds none); the Preset row's preview leaves those out, as Apply keeps them.

Tests: `test_presets.TheGates`, `test_assistant_decides` (both callers, switch on and off), `service/presets.test.ts`
(the preview against Apply's result).
