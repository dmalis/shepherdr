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

The rows a scope sets itself: on Everywhere, a value set in the settings file; on a project, one set for that project.
It reads the same sources the rows show (`from`, else the project's own list), never a second judgement. **Set, not
different** (decided in review round 1): a project's value that equals Everywhere's today is still counted, because it
stays when Everywhere's changes, and its row says "Set here" with Reset. VS Code's Modified counts a set value the same
way; comparing values would hide the one row Reset applies to. Rows with no source to read (this device's own, such
as Theme) aren't counted.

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

## What the prototypes showed

Each direction was built on the real window and its real rows (commit "Settings prototype, three directions") and
shot at 390 px and 1280 px, light and dark: its Review page, a search for "merge", shop's Review, and Changed.

- **A works on both sizes with nothing new to learn.** The sidebar's results list is short and scannable ("Merge ·
  Merge and landing"), the page beside it stays still while you type, and on a phone it is iOS Settings exactly. Its
  one confusion: a Changed chip in the sidebar follows the project pages' scope even while General is open.
- **B's live rows are long.** Each row brings its two or three lines of small print, so "merge" fills two screens; a
  row that hides itself (Review's rows while review is off) leaves an empty title; and the rows are hidden by
  matching their labels on the page, which breaks quietly when a row changes. The bar takes three lines on a phone
  before any setting, and its Everywhere / project tabs show on General, where they mean nothing.
- **C brings the long sheet back.** "How work runs" is today's Tasks page and more, the complaint this layer answers.
  Its project picker on top of the sidebar is the best place for the scope on a desktop, but on a phone it sits on the
  first list only and is gone once a page is open. Its summary line ("8 settings differ from Everywhere here") is the
  clearest way to see what a project changed.

## The pick: A, with C's summary

**A**, for its search and its phone layout, which are the industry's own (macOS System Settings, iOS Settings), and for
pages short enough to read without scrolling. From C it takes the line that says what this scope changed, which
replaces A's Changed chip: the line sits under the scope, where its scope is plain, and its Show opens the list in the
sidebar. From B nothing ships; a live, editable result list waits until every row's help is one line (below).

### What it is now

- **The sidebar** (232 px): Settings, the search field, then the sections in groups with a gap between them: how work
  goes (Tasks, Review, Merge and landing, Agents and models), this device and you (General, Notifications), what
  Shepherdr runs on (Secrets, Machines, Usage, Channels), plugins (Plugins, then each plugin's own) and About.
- **Settings opens on Tasks**, whose first row is Approvals (#603), then the preset (17a), so the two switches that
  decide how much reaches the developer are the first thing they see.
- **Search:** typing turns the sidebar into the results; the first is lit, the arrow keys move, Enter opens. The page
  scrolls the row to the middle and rings it for two seconds (a fade only), and focus moves to the row itself, never a
  control in it: a Return still held from the search would press that control (review round 1 found a row's Reset). Esc
  empties the field, a second Esc closes Settings. Cmd/Ctrl K or F focuses it from anywhere in Settings.
- **The scope** sits at the top of Tasks, Review and Merge and landing: Applies to, Everywhere or a project. Under it,
  one line: "3 set here" or "Nothing set here: every value is Everywhere's", with Show, which lists those rows in the
  sidebar, each opening as a search result does. Without the sources' read (`rebuild.effective_settings` off),
  Everywhere's line says it can't tell, rather than guess.
- **Channels** is the channel plugin's own page (its two read-only rows, out of About), listed after Usage only while
  Insiders runs beside Stable. The window, the app's search and voice read one list of sections (`settingsSections`,
  settings-rows.tsx).
- **A row that doesn't show** at a scope is no result there, by the row's own rule (Changes to the vision file with
  the vision off; Keep the screen on without a wake lock). A row its switch hides is found by that switch (Review's
  rows by Reviewers, Base branch by Worktrees).
- **The pages** are today's rows, unchanged. Review and Merge and landing lose their one group title, which only
  repeated the page's.
- **The phone:** the list with the search over it; a result or a section pushes its page in, with Back.

### Cut from this pull request, named on #995

- **One line of help per row.** Most rows carry two to four sentences (Merge has five). Shortening them touches every
  row's own file and 17a's; it is its own pull request, and B's live results can follow it.
- **Advanced:** the declared settings that have no row yet (branch names, worktree folder, flags, archive after). They
  need rows, so they belong with layer 17's writer.
- **The app's own search** (Cmd/Ctrl K outside Settings) finding single settings, not only pages: the index would
  have to move into the first screen's budget.
- **A space's own Settings** (Space, Agents, Tasks, Secrets) keeps its four pages, without search.
