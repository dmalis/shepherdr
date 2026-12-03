# Layer 17b: Settings in sections, with search

Part of #995, #839 and #850. The developer's words (2026-12-03): Settings is "totally ux bad", one long sheet, and
they run about 15 projects, so they need to see and change how work goes per project without scrolling one page.
Later the same day: "Take time with settings ui. Really." This layer is not under the rebuild's speed rules: design
first, two or three directions as demo prototypes, one picked with its reasons, then polished.

Built on: Settings' window (`web/src/settings.tsx`), its rows as they are (no row rewritten, no second writer or
reader: every value is still read from `snap.config` and written through `tryAct`), the settings declaration
(`web/shared/settings-schema.json`, layer 3c) for labels and sources, and layer 17a's Preset row once it merges.
Patterns followed: macOS System Settings, iOS Settings, VS Code's Settings editor, Linear's and GitHub's settings.

## What is wrong today

- **Tasks is one long sheet.** Its five groups (Starting, Working, Review, Landing, Telling you) are one page of about
  25 rows, most of them with two or three lines of small print. Review and Merge, the two the developer changes most,
  sit far down it.
- **Nothing finds a setting.** Fifteen sections and about 60 rows, and no search: the developer has to know that Late
  after is under Notifications and Ban risk under Tasks.
- **The project is buried.** "Applies to" is the first row of Tasks only. Review and Merge, once out of Tasks, need it
  too, and the developer can't tell at a glance what a project changed from Everywhere.
- **"Everything" means two things.** The root space is Everything, and so is the settings level for every project.
  The sources already say "From Everywhere".

## What stays the same in every direction

These are decided; the directions below differ only in how the window shows them.

### The sections

| Section | What is in it | Scope |
|---|---|---|
| General | Theme, Text and zoom, Layout, Behaviour; Everything's icon | this device, then Everywhere |
| Notifications | Alerts on this device, Late after, the bell and devices | this device and Everywhere |
| **Tasks** | Preset (17a) first; Starting: Task agent, Worktrees, Base branch, Before the agent starts, When a task starts, When it finishes, Project vision; Working: Who decides, Proof, Build to last; Telling you: Daily note, Late after (a project's) | Everywhere or a project |
| **Review** | Reviewers, Reviewer agent, Review rounds, Must fix, When review isn't fully green | Everywhere or a project |
| **Merge and landing** | Merge, When main breaks, Ask me first for, Ban risk, Changes to the vision file | Everywhere or a project |
| Agents and models | Chats, Tasks and Reviews run on, Codex permission, Trust task folders | Everywhere |
| Secrets | As today | Everywhere, a machine or a space |
| Machines, Usage | As today | |
| Channels | Stable moves up after, End-to-end run first (out of About), only where Insiders runs beside Stable | Everywhere |
| Plugins, then each plugin's own (Triage, Shortcuts, Voice, Personal analytics) | As today | |
| About | As today | |

Tasks, Review and Merge and landing are today's Tasks page cut at its group titles: the same rows, in the same order,
each group its own page. The three share one scope (`ui.settings.repo`), so moving between them keeps the project.

**Words.** The level every project inherits from is **Everywhere** (the sources' word, and What applies here's); the
root space keeps its name, Everything. A project is a folder Shepherdr works in (VISION.md, Words).

### Search

- **One index of every row:** its label (the declaration's, where it has one), its section, its row id (the same id
  `Own` and the sources use) and a few extra words people search by ("rounds" finds Review rounds, "dark" finds
  Theme). Rows the declaration doesn't know (Theme, Zoom, a plugin's) are listed beside it. A test renders every
  section and fails when an indexed label isn't on its page, so the index never points at a row that moved.
- **Keys:** Cmd/Ctrl K and Cmd/Ctrl F inside Settings focus the search, as VS Code's and macOS's; Esc clears it, then
  closes. Arrow keys move through results, Enter opens one.
- **Opening a result** opens its section, scrolls its row to the middle and marks it for a moment (a fade under
  Motion › Reduced), as macOS System Settings does.
- **Nothing found** says so and offers to clear the search.

### Scope and sources

- **Scope at the top** of the three project sections: Everywhere, or one project (the searchable picker that is
  Applies to today).
- **Each row says where its value comes from**, as today: Default, From Everywhere, Set here with Reset, This
  machine's older setting, and once 17a lands, the preset.

### Changed only

A filter that keeps only the rows whose value differs from where it would otherwise come from: on Everywhere, a value
set in the settings file; on a project, one set for that project. It reads the same sources the rows show (`from`,
else the project's own list), never a second judgement. Rows with no source to read (this device's own, such as
Theme) aren't filtered: they say so.

### The phone

iOS Settings: the sections are a list; each opens as a page pushed in, with Back. Search sits at the top of the list.

## Three directions

Each is a demo prototype on the same day (`?case=settings`), picked from the window's prototype bar.

### A · Sidebar search (macOS System Settings)

```
┌───────────────────────┬────────────────────────────────────────────┐
│ ⌕ Search        ⌘K    │ Review                                  ✕  │
│                       │ For  [ ▤ shop  ~/dev/shop          ▾ ]     │
│ ⚙ General             │                                            │
│ 🔔 Notifications       │ ┌────────────────────────────────────────┐ │
│                       │ │ Reviewers                      One  ▾  │ │
│ ☰ Tasks               │ │ Set here · Reset                       │ │
│ ◎ Review          ●   │ │ Review rounds                    2  ▾  │ │
│ ⑂ Merge and landing   │ │ From Everywhere                        │ │
│ ▣ Agents and models   │ └────────────────────────────────────────┘ │
│ …                     │                                            │
└───────────────────────┴────────────────────────────────────────────┘
```

Search lives at the top of the sidebar; typing turns the sidebar into the list of matching settings, each with its
section under it, and the pane shows the picked one, marked. Scope is a "For" picker under the page's title in the
three project sections. Changed only is a switch under the scope that hides the rest of that page, and a quiet dot in
the sidebar marks a section with something changed. Phone: the iOS root list with the search field over it.

### B · One bar on top (VS Code's Settings editor)

```
┌────────────────────────────────────────────────────────────────────┐
│ Settings   ⌕ Search every setting           ⌘K  [Changed]       ✕  │
│            Everywhere │ shop ▾                                     │
├───────────────────────┬────────────────────────────────────────────┤
│ General               │ Review                                     │
│ …                     │ rows, live                                 │
```

A bar across the window holds the search, a Changed filter beside it and the scope as two tabs (Everywhere, a
project), as VS Code's User and Workspace tabs. Typing shows every matching row from every section on one page, live
and editable, under its section's title; the sidebar counts the matches per section. Changed works the same way
across all sections. Phone: the bar sticks under the title.

### C · Project first (an overview)

```
┌───────────────────────┬────────────────────────────────────────────┐
│ ⌕ Search        ⌘K    │ shop                                       │
│ ┌───────────────────┐ │ ~/dev/shop · mac-mini · 3 changed here     │
│ │ ▤ shop          ▾ │ │                                            │
│ └───────────────────┘ │ Tasks      Who decides: Your Assistant   › │
│ Overview              │ Review     One reviewer · 2 rounds       › │
│ Tasks · Review · …    │ Merge      On its own when checks pass   › │
│ ─────                 │ Agents     Opus 5.5 · High               › │
│ General …             │                                            │
└───────────────────────┴────────────────────────────────────────────┘
```

The scope is the sidebar's first control, as Slack's workspace and Linear's team switchers. Each scope opens on an
overview: every project section as one row of its few key values, changed ones marked, each opening its page. Phone:
the root list carries the scope on top and each section's key value on the right, as iOS shows Wi-Fi's network.

## The pick

(After the screenshots.)
