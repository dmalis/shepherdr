# Layer 17a: presets, with Prototype as Shepherdr's default

Core rebuild, layer 17, started early. Part of #603, #839 and #850. The developer's decision and the design: #603's
latest comment (2026-12-03). Built on 3c's read side (`effective_settings.py`, `web/shared/settings-schema.json`) and
10b's authority boundary. No separate design round: the developer chose speed (2026-12-03).

## The words

- **Preset:** a named set of task settings, `tasks.preset`: `prototype` (Prototype) or `live_product` (Live product),
  at Everywhere or per repo. Its values fill every task setting it names that the same scope doesn't set itself.
- **Shepherdr's default preset:** Prototype, for an install whose settings file says it reads presets (below).
- **The presets mark:** `everywhere.presets: 1`. A settings file without it was saved before presets: no default
  preset applies to it (each setting keeps Shepherdr's old default), so nothing changes for a live install until its
  owner picks a preset. The service writes the mark on a new file and in the migration.

## The rule (one place: `effective_settings.preset_layers`)

The declaration holds the presets (`presets` in `settings-schema.json`: label, about, and each preset's values). For a
subject the layers are, least specific first:

1. the declaration's default;
2. **Everywhere's preset:** Everywhere's `tasks.preset`, else Prototype when the file has the mark or holds nothing
   (a first run);
3. Everywhere's own values;
4. the older machine layer (`legacy`);
5. **the repo's preset:** its own `tasks.preset`, when it sets one;
6. the repo's own values.

The most specific value wins, so a repo's preset beats Everywhere's own values, and at one scope its own value beats
its preset (the Assistant decided, 2026-12-03). Each value's source names the layer that won: `prototype` or
`live_product` ("Prototype preset", "Live product preset") for a preset's. A value the declaration can't read counts as
unset there, as before.

`settings.settings_for` (every task reader, the authority copy's resolution) and `effective()` (config, the page's
read) both take their layers from `preset_layers`. The page's older TypeScript merge (`next.ts` `levelOf`, deleted by
3c's second pull request) puts the same two layers in from the same data (`web/shared/presets.ts`), and both play
`web/shared/presets.cases.json` so they can't drift. Turned down: a whole-file expansion (writes the preset's values
into the file: then a preset can't be told apart from a value set by hand, and Undo can't give the old state back).

## Applying a preset, and Undo

Settings › Tasks shows **Preset** at the top, with its source. Choosing one shows a preview: each row it changes at
this scope, from what to what, and each own value at this scope it replaces (they are cleared so the preset's apply).
Apply is one write (`config`, key `preset`): the scope's `tasks.preset`, and its own values for the preset's keys
cleared. Undo writes the scope back as it was (the preset and each cleared value). Values set at a more specific scope
(a repo's own) stay and keep winning; the preview says how many repos keep their own.

## The migration

At the service's start, a settings file of its own (not one pushed from another machine) without the mark gets, at
Everywhere, every preset key it doesn't set written with Shepherdr's old default, then the mark, in one write through
the one writer. A file the service makes from nothing gets the mark. Readers never wait for it: until the write, the
file has no mark, so no default preset applies.

## What the presets hold

From #603's design (the Assistant's round-2 notes, "Exact settings"). Agent and model picks are left out: a default that
names a CLI a new developer may not have would stop their first task; the picks keep their installed-CLI defaults.

| Key | Prototype | Live product | Enforced |
|---|---|---|---|
| `tasks.review_rounds` | 0 (Off) | 2 | yes |
| `tasks.must_fix` | major | major | yes |
| `tasks.review_not_green` | decides | decides | yes |
| `tasks.proof` | off | on | yes |
| `tasks.merge` | checks | checks | yes |
| `tasks.main_breaks` | hold | hold | yes |
| `tasks.decides` | assistant | assistant | yes |
| `tasks.ban_risk` | decides | decides | yes |
| `tasks.vision_changes` | merge | accept | yes |
| `tasks.understand_first` | off | on | advice (new) |
| `tasks.review_final_check` | off | on | advice (new) |
| `tasks.autopilot` | on | off | advice (new) |
| `tasks.deploy` | preview_only | after_checks | advice (new) |

The four new keys are declared with `enforced: false` (VISION promise 8): nothing reads them yet, so they show as
advice, never as switches, and the Assistant is told them as advice. `tasks.ask_first_for` stays out: clearing the
developer's own reservations on Apply would lose their words.

## The Assistant

templates/assistant.md: it may suggest Live product once, with its reason (first real users, payments, a production
store, a launch); the developer applies it. It never applies a preset or moves a project down.

## Tests

- `test/test_presets.py`: the cases file through `preset_layers`, `effective()` and `settings_for`; the mark; the
  migration's values.
- `service/presets.test.ts`: the same cases through `levelOf`'s layers; the apply and Undo writes; the migration.
- `web/src/preset-row.test.tsx`: the preview's lines.
