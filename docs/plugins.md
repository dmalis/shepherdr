# Plugins

Every feature of the app is a plugin. A plugin fills named places in the shell, so one can be added without touching
the rest. [`web/plugins.json`](../web/plugins.json) is the list, in order.

| Plugin | Switch | What it is | Off means |
|---|---|---|---|
| chat | always on | A chat's messages, cards and message box; the space's menu has a Folder row while the header hides the folder (a phone, or the keyboard up; fork #105) | |
| tasks | always on | The Tasks pane, a task's thread, the review card | |
| artifacts | always on | The Artifacts pane, a page's tile in a chat, Mark up | |
| search | always on | The command palette: finds anything and runs any command (⌘K, Ctrl+K) | |
| shortcuts | always on | The shortcuts sheet (?), Settings › Shortcuts and the app's own commands ([shortcuts.md](shortcuts.md)) | |
| zoom | always on | Zoom in, out and reset on ⌘= ⌘− ⌘0, and the palette row for Settings › General's Zoom and Chat text size | |
| alerts | always on | Push alerts, one choice per device | |
| inbox | always on | The bell in the list's top row: every alert of the last 7 days, read on one device and so on all; and Settings › Notifications' check of this device and the list of the others | |
| analytics | always on | Settings › Personal analytics, kept only on your machines ([analytics.md](analytics.md)); its own switch turns recording off | |
| channel | always on | Which Shepherdr this is (fork #848, docs/specs/channels.md): a channel other than Stable names itself in a neutral chip in the chat's and task's header ("Insiders"), its tab and installed app ("Shepherdr Insiders") and Settings › About ("Channel"); a space whose project runs on the other channel has "This project runs on Stable" in its message box's place. Stable shows nothing new | |
| installed | always on | The installed app: the icon's shortcuts (Everything, Needs you, New task) and links opened in it reach the open window, the headers in a desktop window's title bar, a phone's safe areas on every screen (fork #34) | |
| whatsnew | always on | What's new under Settings › About: what changed in each version, read at build time, and the toast after an update saying what it brought (fork #70) | |
| typing | always on | While a phone's keyboard is up the chat gets the room: the bottom tabs and their home-bar band step aside, the header keeps one line, a note on top waits; the message box is one row (+, the text, send; the model line back when the keyboard closes) and suggested replies step aside once you type; all back as the keyboard closes (fork #86, #105) | |
| reading | always on | Reading back through a chat on a phone gives it the room: the bottom tabs slide away and the message box folds to one row while you scroll toward older messages, all back on a scroll toward the newest, a tap, or focus in the box; never with a draft, a chip, dictation or a card waiting at the end (fork #144) | |
| terminal | yes | Your own terminal in a space or a task, and "View as terminal" | No Terminal menu items |
| screens | yes | An agent's browser and desktop: watch, Take over, Hand back | No Screen menu item, live picture or card |
| voice | yes | Voice over the whole app, dictation in the message box, and Settings › Voice (the ElevenLabs key) | No voice or mic button, no Voice page |
| schedules | yes | Tasks › Scheduled | No Scheduled tab |
| reactions | yes | Emoji reactions on messages | No emoji row in a message's menu |
| mcp-apps | yes | MCP Apps: the view of an MCP tool an agent called, drawn in the chat ([mcp-apps.md](mcp-apps.md)) | Calls show as plain steps |
| recaps | yes | Recap in a chat's menu and the palette: a short recap, asked only when you pick it | No Recap row (an agent's own recaps still show) |
| feedback | yes | The Feedback page: problems in Shepherdr itself that your agents and you noted, under Found, Filed, Not now and Said no, each with its fix and what a check on GitHub found (Follow this one follows a match, nothing posted); the list's Feedback row counts what waits under Found, and the box at the top keeps what you write; a failed action's error has Report, which opens the box with that action's name (fork #94) | The Feedback row opens the old Feedback box; an error has no Report |
| triage | yes | Triage (fork #235): files what agents found as issues in the repos you switch it on for, and scores them (docs/settings.md, Triage). Its page is Settings › Triage; what it holds for your yes is a card under Needs you | Settings › Triage and its cards are gone, and nothing is filed, scored or started, Run now included |
| vision | yes | Project vision (fork #581): a project's vision file (`tasks.vision`, VISION.md by default, a path inside the project; docs/settings.md, Tasks) reaches every task's worker and its reviewer, read once from the task's own checkout as it starts (over 16 KB, only its path); a Claude Code Assistant gets it in its instructions each time Shepherdr starts it, whatever its length up to 16 KB (`--append-system-prompt-file` with a fresh copy in shepherdr-task's store, fork #620: its note then only says when the file changed since its session started, or, for a resumed conversation that may reuse an earlier copy, the command to read the current one); any other Assistant (Codex, or a Claude Code without that flag) gets it in its session note when it fits beside Shepherdr's own words (Claude Code keeps 10,000 characters of a hook's context), else its path and the command to read it at once; Settings says which on that project's row, or each agent's way when the space's agent pick isn't known there (another machine's project, or no space on it). A task's hand-in answers its "Before ready" questions, and says its reviewer checked them only for the answers a round saw: the vision part of the planned pull request description a round Herdr starts was given, or `reviewed --report --vision` for a round its worker records (fork #623). Its row is on Settings › Tasks, with the file's state for each repo (another machine's read through herdr-core's own exec, read only: never `shepherdr-task --on`, never an install); a task that used one has a quiet line "Vision: VISION.md (as it was when the task started)" with Read. Its setting Changes to the vision file (fork #616, `tasks.vision_changes`) holds a merge on its own of a pull request that changes the file until the person's Accept, unless set to Like any other change | No brief, review or Assistant note carries a vision, ready asks no answers, the task line is gone, nothing is held for a change to the file, and Settings › Tasks' row says "Project vision is off" |
| stalls | yes | The quiet stall view (fork #488): an install the sync recorded as held, at the top of Tasks › Now with what holds it and for how long (a tap opens its run), and a Working task that went quiet or is far past its time says so in its row and header, "With Shepherdr · …". Only what Shepherdr already recorded (shepherdr-task's news keeps its stalls in `.stall-view/stalls.json` in the task store), never counted in Needs you, never pushed, never red. The same pass keeps a stall history (fork #536: `.stall-view/open.json` and `history.json`, 30 days), which `shepherdr-task stalls --since 7d` reads. And an agent waiting on its own menu (fork #495) gets a line "On its own menu" that opens its task, read off its red Needs you item (that item stays with the plugin off) | Its reads stop and its lines are gone at once; shepherdr-task stops keeping `.stall-view/stalls.json` and the stall history on that machine |
| files | yes, off until switched on | Files: the shown space's folder as a tree, on its machine ([below](#files)) | No Files button, pane or bar item |
| alert-rows | yes, off until switched on | Alerts kept as records (core rebuild layer 7, [docs/specs/layers/7-alerts-then-the-outbox.md](specs/layers/7-alerts-then-the-outbox.md)): every `shepherdr-task alert`, the memory guard's, the restart notice and Triage's keep their alert as a record in the machine's task store (`.need-rows.json`), each its own, instead of one label on a terminal; `alert --clear <id>` clears one. The page reads the records beside the labels whatever the switch says | Alerts are labels on terminals, as before; records kept while it was on still show and clear |
| guard-intent | yes, off until switched on | The guard reads what a command means (core rebuild layer 11, [docs/specs/layers/11-guards-and-prompts.md](specs/layers/11-guards-and-prompts.md)): each agent's guard asks one decision (`shepherdr_task/guard_intent.py`) for a call that could stop, update or reconfigure the live Shepherdr, or type into another agent's screen. It judges the command's intent rather than one spelling. It holds a send or keys into any terminal on Shepherdr's own session (not yet the Herdr app's `default`, whose terminal the decision may not read as the send's) that shows a trust, permission or sign-in prompt, or its agent's own menu. It holds an Assistant's `SHEPHERDR_GUARD_ASKED=1` for the developer, instead of running it, when the command would stop, restart, update or reconfigure the live Shepherdr, a kill by number and a copy over the live install included; the held command shows under Needs you with Copy command and Leave it (layer 11b). Read by an agent's guard folder at the next agent start on that machine; Settings › Plugins names a machine that hasn't taken it yet or couldn't | The guard's own rules decide alone, as before |
| outbox | yes, off until switched on | Messages kept as records (core rebuild layer 7, part 2, [docs/specs/layers/7-alerts-then-the-outbox.md](specs/layers/7-alerts-then-the-outbox.md)): a worker's `shepherdr-task ask` is recorded as a question in the machine's message store (`.conversations.db`), with its Assistant's delivery mark (typed in; held while its Assistant starts; held with "no live Assistant reachable"), written there instead of `.asks-told.json`. `wait-for` reads the marks whatever the switch says | Questions are told as before; marks kept while it was on still show |
| conversations | yes, off until switched on | Conversations and marks (core rebuild layer 12, [docs/specs/layers/12-the-page.md](specs/layers/12-the-page.md)): the page's socket sends revisioned patches, so a page back after a drop gets only what changed since the revision it had; the service reads each machine's message store (`shepherdr-task messages`, read only) and the page draws each conversation between agents as one quiet line with its delivery marks (a clock until it goes out, with why and for whom; one check once sent; two once every recipient has it; its own mark with the cause when it couldn't be delivered; a tap for each recipient's own), and your answered question pinned until its asker has it. Your own chat messages get marks once they are sent through the store (slice 11) | A page loads everything again after a drop, as before; no marks, lines or pinned answers |
| settlement | yes, off until switched on | Settlement (core rebuild layer 10, [docs/specs/layers/10-authority-fan-out-and-wakeups.md](specs/layers/10-authority-fan-out-and-wakeups.md)): the authority keys saved through one boundary with their copy in the message store; every answer settled by whoever Needs' rule (`may_settle`) lets settle it at that moment; and Needs you's tray, the glance feed, the phone's alerts and voice list only what Needs gives the developer (`web/shared/needs.ts` `attentionNow`) | Settings save, answers go and Needs you lists as before |
| diff | yes, off until switched on | Diff viewer: the Changes pane beside Tasks and Artifacts. What a task changed against its base, or what isn't committed in a space's folder, file by file; read only. A Ready card's files open there | No Changes button, pane or menu row |
| task-archive | yes, on by default | Task archive (core rebuild layer 5, [docs/specs/layers/5-the-task-store.md](specs/layers/5-the-task-store.md), "the archive"): a Done task you archived leaves its task list for a file beside it a day after, so a list that grows stays small; every reader still finds and changes it. A list past its 4 MB bound shrinks on its next save. The install step's rollback puts every one back in its list before an older version runs | Archived tasks stay in their list, as before |

The core rebuild's layer switch `task-owner` (layer 5b) is declared there too, marked `hidden`: Settings › Plugins doesn't list it and its switch-on step turns it on (`everywhere.plugins_on`). `task-archive` (layer 5, "the archive") is a plugin like the rest: listed in Settings › Plugins, on by default. Every switch read from `plugins_on` is declared in `PLUGINS` (`test/test_repo.py` `LayerSwitches`), so the snapshot's `off` names it while it is off, and a toggle of another plugin keeps it in `plugins_on`.

Settings › Plugins has the switches. They are kept as `everywhere.plugins_off` in `~/.config/shepherdr/settings.json`
(`service/next.ts` `PLUGINS`). A plugin marked `offByDefault` there stays off until switched on, kept as
`everywhere.plugins_on`. An open page starts again when a switch flips.

## Files

- Off until you switch it on in Settings › Plugins. Then Files sits beside Artifacts and Tasks (the folder button in a
  chat's header, Files in a phone's bottom bar, G F).
- It shows the shown space's folder on the machine the space lives on, as a tree. Tap a file to read it (text, and
  pictures). Drop files from your computer on a folder to put them there; drag a file or folder onto another folder to
  move it (on a computer). A right click, or a long press on a phone, has Download: a file as it is, a folder as a zip.
- Only inside the space's folder: a path never leaves it, and a link that leads out of it is shown greyed and never
  followed. `.git` is left out of the tree and of a zip. Dropped folders aren't uploaded: zip them first.
- Sizes: text shows its first 400 KB. On the machine that serves Shepherdr, an upload is at most 100 MB. On another
  machine, a file or zip is at most 8 MB either way (what herdr-core carries in one call).
- Each step runs a small Python program on the space's machine through herdr-core (`service/files.ts`); nothing is
  public, the same private link as the rest of the app.

## Diff viewer

- Off until you switch it on in Settings › Plugins. Then Changes sits beside Artifacts and Tasks (the branch button in a
  chat's header, Changes in a phone's bottom bar), and a task's menu has Changes.
- Pick a task (what it changed against its base, committed or not) or a space's folder (what isn't committed). Tap a
  file for its lines. A Ready card's changed files open here too. Read only: nothing is staged, committed or edited.
- git runs on the task's or space's machine through herdr-core (`service/worktree.ts`, `GET /api/worktree`).

## Screens

- Each space has one browser with one profile, so its agents share the sign-ins. Each chat and each task has its own
  page in it: `shepherdr-browser <agent-browser command>`.
- Each agent has a desktop too: `shepherdr-desktop <agent-desktop command>`. On Linux it is the agent's own virtual
  display (Xvnc, or Xvfb with x11vnc). A Mac has one real screen, shared by its agents one at a time.
- You watch a screen live and Take over; the agent's commands are refused until you Hand back. An agent asks for a
  step only a person can do with `shepherdr-browser hands "<what>"`.
- For now, live views and actions work only for agents on the machine that serves Shepherdr.
- The streams listen on the machine itself only (127.0.0.1) and reach the page through the Shepherdr service.

## The places

`Registry` in [`web/src/kernel.ts`](../web/src/kernel.ts) names every place a plugin can fill. The shell
(`web/src/App.tsx`) only lays them out.

| Place | What goes there |
|---|---|
| `views` | The parts of a thread: `messages`, `box`, `taskHead`, `taskTop`, `scheduled`, `tile`, `search`; and `about`, under Settings › About's version rows; and `feedbackRow`, the list's Feedback row |
| `header`, `taskHeader` | Buttons in a chat's or a task's header (Artifacts, then Tasks last where its pane's Close lands; Terminal and Screen are menu rows) |
| `panes` | What the right-hand pane can show |
| `tasksTop` | Quiet lines at the top of Tasks › Now, over its groups, by `order` (stalls: a held install, an agent on its own menu) |
| `bar` | The phone's bottom bar |
| `spaceMenu`, `taskMenu`, `messageMenu` | Rows of a space's, a task's and a message's menu |
| `messageParts`, `messageEdge` | Drawn under a message, and the reaction chips on its bubble's lower edge |
| `messageQuick` | First in the quick bar a tap or a mouse over a message shows (add a reaction) |
| `chatCards`, `chatTail`, `chatBody` | Cards put in a chat from a task's status, what follows the messages, what takes the chat's place |
| `aboveBox`, `boxButtons`, `drawer` | Above the message box, inside its bar, and under the column |
| `boxInstead` | In the message box's place, when it matches (channel: another channel's project) |
| `aboutRows` | Rows of Settings › About after its version rows (channel: Channel) |
| `sideHead`, `middle`, `overlays`, `topBars` | The list's top row, the whole middle column, whole-screen layers, thin lines at the top |
| `settings` | Sections of the settings window, for everything, a space, or both |
| `commands` | What the palette lists and the shortcuts run: each with its default keys ([shortcuts.md](shortcuts.md)) |
| `keys` | Raw key handlers that run before the commands' shortcuts |
| `afterUpdate` | The line after the page updated itself (none: the plain "Updated to …") |
| `failAct` | A button on a failed action's error notice, by the action (feedback: Report, which opens the Feedback box with the action's name); none: the notice alone |

## Add one

1. Make `web/plugins/<name>/client.tsx`. Its default export is `definePlugin({ name, setup(reg) { ... } })`. In
   `setup`, push into the places it fills. Give each entry an `order`.
2. Add `<name>` to `web/plugins.json`.
3. Run `bun web/build-plugins.ts`. It writes `web/generated/client-plugins.ts`, which the app imports.
4. For a switch, add it to `PLUGINS` in `service/next.ts` without `always`. In the plugin, `has('<name>')` from the
   kernel says whether another plugin is on.

A plugin reads the server's data with `useSnap()` and `useChat(key)`, what is on screen with `useUI()`, and acts
with `act()` or `tryAct()`. What the person sees for a status comes from `web/shared/view.ts`, by plain rules.
