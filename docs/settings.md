# Settings

Settings is one window (dmalis/shepherdr#995, [docs/specs/layers/17b-settings-in-sections.md](specs/layers/17b-settings-in-sections.md)),
laid out as macOS System Settings: the sections in a sidebar, in groups, with a search over them; the page beside it.
Open it from the foot of the list; it opens on Tasks. On a phone it is a list of sections with the search over it,
each pushed in with Back, as iOS Settings.

- **The groups:** how work goes (Tasks, Review, Merge and landing, Agents and models); this device and you (General,
  Notifications); what Shepherdr runs on (Secrets, Machines, Usage, and Channels where Insiders runs beside Stable);
  Plugins and each plugin's own page; About.
- **Search** (⌘K or ⌘F inside Settings) finds a row by its name or the words people use for it ("dark" finds Theme,
  "approvals" Who decides). The results replace the sidebar, each with its section under it; opening one opens its
  page, brings the row to the middle, rings it for a moment and moves focus to the row (never a control in it, so a Return still held presses nothing; Tab goes on into the row). A row its switch hides
  (Review's while review is off) is shown by that switch. The index is `web/src/settings-index.ts`; a plugin's page
  names its rows (`rows` on its settings section), and a test fails when an indexed row isn't on its page.
- **The scope:** Tasks, Review and Merge and landing share Applies to at their top, Everywhere or one project, kept as
  you move between them. Under it one line says how many settings that scope sets ("8 settings are set for this
  project"), with Show, which lists them in the sidebar. It reads the same sources the rows' small print shows; with
  the sources' read off (`rebuild.effective_settings`), Everywhere's line says it can't tell yet.

## The sections

| Section | What is in it |
|---|---|
| General | Theme (a picture of each), Text and zoom (a sample of the chat; Zoom, the whole app, 67%–200%, ⌘= ⌘− ⌘0; Chat text size: Small, Default, Large, Larger, the messages only), Layout (Chat width, Sides), Behaviour (Motion, Keep the screen on). Kept in that browser. Then the Everything space's icon |
| Notifications | "Alerts on this device": Needs you (the default: a question, a permission, a review to approve), Needs you and done (a done task too) or Off. A new message in a chat and a machine's or a schedule's warning never buzz: the bell keeps them. Late after (`tasks.ask_after`; Ask me after before #883): how long Shepherdr (the space's Assistant) has to settle a task's wait (a question in its chat, failing checks, a conflict) before it shows as late: Right away, 2, 5 (the default), 10, 15 or 30 minutes, counted from when the wait first showed. Late, it stays Shepherdr's: amber on its task ("Waiting for Shepherdr since 14:02", with its cause) and in the stall view, never under Needs you and never an alert. Before #883 it became yours then, red with one alert. A wait is yours only when Shepherdr hands it up (only you can decide it), or at once while the space's Shepherdr isn't running, its row saying "Shepherdr isn't running". A repo can set its own on its Tasks page. Then the bell, this device's check (permission, subscription, a test alert) and the devices that get alerts |
| Agents and models | What Chats, Tasks and Reviews run on. Each row opens the picker with Agent, Model, Effort, Speed and Permissions. Then Codex permission and [Trust task folders](#trust-task-folders) |
| Tasks, Review, Merge and landing | One page per part of a task's life (dmalis/shepherdr#995): Tasks opens with Approvals and Preset, then Starting, Working and Telling you; Review holds the Review group, Merge and landing the Landing group. At the top, for Everything and each repo (#603, layer 17a, docs/specs/layers/17a-presets.md): **Approvals** (`tasks.decides`, once Who decides: "Auto", Shepherdr's default since 2026-12-03, or "Ask me"; see Who decides below) and **Preset** (`tasks.preset`: "Prototype" or "Live product"). A preset fills each task setting its scope doesn't set itself, just below that scope's own values: a repo's preset beats Everywhere's own values, and within one scope an explicit value wins. The approval gates (Merge, Changes to the vision file, Ban risk) are the exception: an explicit value at any scope wins over any preset, so a preset never loosens a gate you set. Each row filled by a preset says "Prototype preset" or "Live product preset". Picking the other preset shows what it changes first; Apply sets it and clears that scope's own values for the preset's keys (never a gate set there), and the notice after has Undo, which puts them back unless something changed since. A settings file that can't be read never lets a task merge on its own. Prototype: Review off, Proof off, Merge on its own when checks pass, When main breaks Hold merges, Ban risk My Assistant decides, Changes to the vision file like any other change. Live product: 2 review rounds, Proof on, Changes to the vision file wait for your Accept, the rest as Prototype. Each also carries advice Shepherdr doesn't enforce yet (Understand first, a final review check, Autopilot, Deploy): told to the Assistant, never a switch, and a repo's own rule (its AGENTS.md's deploy rule too) wins. Shepherdr's own defaults are Prototype's ("each new project is mvp class"): a value someone set is kept, nothing is written into the file, and the Assistant may suggest Live product for a project once, with its reason; it never applies a preset or moves a project down. Grouped by the task's life (dmalis/shepherdr#730, slice 4), the same for Everything and on a repo's page, each switch saying where its value comes from (Everywhere, the repo, a preset, or a task's own): **Starting**: Task agent (model, effort), Worktrees (`tasks.worktrees`), Base branch (`tasks.base`, a repo's page only, while worktrees are on), Before the agent starts (`tasks.setup`), When a task starts and When it finishes (`tasks.start_notes`, `tasks.finish_notes`), Project vision; **Working**: Proof, Build to last (`tasks.build_to_last`, dmalis/shepherdr#794, on by default, advice: Shepherdr doesn't check it was followed. On, the worker's brief carries a line asking it to build for the next change too, in the code that already owns a thing and in the project's own words; each review round's prompt Herdr writes asks the reviewer to read the change as whoever changes the area next, its findings minor follow-ups unless the project's files say more; the Assistant's settings note says, condensed, how to split an ask into tasks and to keep a ready task's follow-ups about the code's shape, and names `shepherdr-task build-to-last --folder <repo>`, which prints the full text by that repo's setting; where those words would keep the project's vision out of the note (Claude Code keeps a hook's text whole only up to 10,000 characters), the note's line only names the command. Off, none of these words is sent. A repo can set its own); **Review**: Reviewers (One, Two side by side or Off: `tasks.review_rounds` and `reviewer.agents`, as before), the reviewer agent, Review rounds, Must fix, When review isn't fully green; **Landing**: Merge (dmalis/shepherdr#882, the names say who acts: "On its own when checks pass", Shepherdr's default since 2026-12-03 (#603), writes `tasks.merge` "checks"; "Your Assistant decides" writes "decides"; "Ask the developer first", once "Ask me", writes "ask"; an older "auto" (Right away) is kept and still merges as it did, its row saying so. Everything's row says where its value comes from: "Shepherdr's default", or "Set here" with Reset. Your Assistant decides: ready takes every task, and once its checks have finished it becomes one decision request to its Assistant with their result, its review result and proof (its row says "Waiting for checks" till then: every check settled and read, so checks Shepherdr can't read, or one still running, never count as finished; a task with no pull request, its repo without a GitHub remote, is asked at its hand-in. The task is Working while its Assistant decides, a ready meanwhile is refused so the answer is taken (and a Ready task's open request for its commit and base is still answered), and its worker says ready again on the answer), the same request as When review isn't fully green's (`--land merge|follow-up|fix|hold`), and it never merges by itself before that answer; merge or follow-up merges it once its checks, read again at the merge, are all green and readable (unreadable, running or not green waits; a decision on none coming merges with none), hold puts it On hold for you, fix asks its worker for one targeted fix and a new decision once its new checks finish (through a review round while rounds are left, else without one); a green task is offered all four, review rounds left or not. A red check is the request's evidence: only one targeted fix (while it has none) or hold with why is offered, and a rerun on the same commit that changes the result asks again. Only an answer to this request merges it: an answer to When review isn't fully green's or Ban risk's request under another Merge never does. A check that turns red after its Merge never just holds for you: the decision goes back to the same Assistant, the failing check named. When review isn't fully green's and Ban risk's decisions under this value wait for the checks too, in the same request. The card says what it decided and its checks when it answered. A task already Ready when Merge is switched to it waits for your Accept, its row saying so, and nothing merges it before (its next ready, after it went back to work, is asked as above). What is yours still waits for your Accept whatever it answers: Ask me first for's items, ban risk, the vision file, missing proof, a hand-in without review. A task with nothing to merge closes by itself, and a task started before this update waits for your Accept, as the default said then), When main breaks (`tasks.main_breaks`, below), Ask me first for, Ban risk (`tasks.ban_risk`, below), Changes to the vision file; **Telling you**: Daily note (`tasks.daily_note`, on by default: once a day, the first scheduler pass after 08:00, one message in each repo's Assistant chat of what landed the day before, built only from the tasks' landing records, follow-ups and holds: what merged and how, what was deferred with its follow-up, and what went on hold; a merge that waited on a red main says how long (Shepherdr's red-main hold and When main breaks', a stretch counted once), and a revert will have its line once something records it; nothing to tap, and nothing on a day with nothing to say; `<task store>/.daily-note.json` keeps the last day sent per repo, so it never goes twice), and on a repo's page its own Late after. Final check, Shepherdr may add and Merge's Right away no longer show as switches. Once after this update, and when a new repo is first set up, each repo's Assistant gets one switch-offer notice and shows you that repo's switches on one question card: confirm them, change them here, or decline; it never changes a switch itself (`<task store>/.switch-offer.json` keeps each repo offered). The service copies the settings file once, as it was before this update, to `settings.json.before-grouping`; no key is renamed or rewritten. Review by a second agent, and while it is on Review rounds (1, 2 or 3) and Must fix ("Blockers", "Major and up", "Everything"). When review isn't fully green (`tasks.review_not_green`, dmalis/shepherdr#730: "Shepherdr decides", the default; "Ask me"; or "Merge anyway"): what a handed-in task does when its rounds are used and its last commit still has a must-fix, or no reviewer verdict speaks for it. Shepherdr decides sends one decision request to the task's Assistant, bound to that commit and its pull request's base: Merge, Merge and file a follow-up (the follow-up is saved first, filed through Feedback's Found rows, started through Triage; the landing record says "#n" or "started" only once that is confirmed, "filing pending" until then), or One targeted fix (once per task: its next commit gets a new decision, with no review round, and Put it on hold in place of another fix). An Assistant that can't decide puts the task On hold: it leaves Ready and Needs you, its row says "On hold: <why>" and the next step, and it keeps its branch and pull request; your Accept still merges it, or you close it. A new push, or a new base, asks again. Ask me is the card as before, with Review again and Merge anyway. Merge anyway waives only the review result. Ask me first for (`tasks.ask_first_for`, a list of up to 12 short phrases, none by default; ban risk is on it while Ban risk is Ask me or My Assistant decides, and off it while Ban risk is Off): each reviewer says which of them the change touches ("Ask me first: …"); a match, a verdict with no such line, or no verdict at all while the list has a phrase waits for your Accept, whatever Merge and When review isn't fully green say. So do, always: a provider refusing a reviewer, the vision file, missing proof and Merge = Ask the developer first, and ban risk unless Ban risk says otherwise; an agent's Accept is refused on each of them. Ban risk (`tasks.ban_risk`, dmalis/shepherdr#730: "Ask me", "My Assistant decides", the default since 2026-12-03 (#603), or "Off" (`"off"`, #801); for Everything or a repo, never a task's `--set`, so no agent can loosen it for itself; a task keeps the value its brief was written with): what a reviewer's ban-risk flag (its "Ask me first: ban risk" line, the reviewer's ban check unchanged) does. Ask me waits for your Accept, as before. Off asks for no ban-risk check at all: the brief says "Ban risk: off" and asks none, no reviewer is asked about it (with no phrase of yours either, the reviewer is asked for no Ask me first line, and none missing holds anything), a ban-risk line a reviewer gives anyway holds nothing and goes to no one, and the hand-in and daily note say nothing of it; your own Ask me first for phrases still hold. My Assistant decides sends it to the task's Assistant as a landing decision, the same request as When review isn't fully green's (`--land merge|follow-up|fix|hold`), with the reviewer's ban-risk line first, also while review rounds are left (then without a targeted fix: a fix goes through a round); its hold puts the task On hold for you at once, and its decision covers only the flag it was shown (a later round that flags it again asks again). A flag that names another Ask me first item too, or one of yours in its words, still waits for you, and so does a task whose brief was written before this switch. The hand-in, the landing record and the Daily note say "ban risk flagged: <line>; landed on the Assistant's decision". Triage's ban-risk issue hold, an agent's Accept from its terminal (still refused) and Changes to the vision file are unchanged. Each merge writes a landing record first, on the task and as its own part of the pull request's description: the review state, what was deferred and who merged. A task started before these switches keeps its old path until it finishes: Final check (`tasks.final_check`) and Shepherdr may add (`tasks.assistant_rounds`) are read for it only (a settings change keeps both keys, so its allowance never changes under it); new tasks ignore them. A task's own Review, Review rounds, When review isn't fully green, Ask me first for, Merge and Who decides change only by you (your shell, or Shepherdr's app): an agent's change is kept as a request on the task's card until you say yes (dmalis/shepherdr#617). One exception (dmalis/shepherdr#882): an agent may move a task's Merge, before it says ready, to a value that asks as much of you or more (On its own when checks pass, then Your Assistant decides, then Ask the developer first), and it applies at once, its Settings line naming who set it. For a task started before, you, or Shepherdr, may move a must-fix to a follow-up issue instead of adding a round: `shepherdr-task answer <task> --wait <its id> --follow-up '<issue>'`, and ready then takes the task's commit as it is, its card and pull request naming the issue (a fix no reviewer read waits for your Accept); Merge ("On its own when checks pass", "Your Assistant decides" or "Ask the developer first"; before #882 "Ask me"; before #730 "When all checks pass", "When I mark it as done" and "On its own", once "Right away"), When main breaks (`tasks.main_breaks`, dmalis/shepherdr#730: "Hold merges", the default, or "Off": read at each merge into a pull request's base on GitHub. While the base's newest commit has a failed required or reported check, checks still running, or, on a base where CI runs, no checks reported yet, no task merges into it without your own Accept, and a task Shepherdr put in GitHub's merge queue is taken out at the scheduler's next look (GitHub's queue merges on its own checks, so it can land one before then); its row and card say "Waits: main is red since <time> (<check>)" with a link to the failing run, and it merges by itself once the base is green. A previous commit's green never counts, and no wait turns "no answer" into a merge: only GitHub skipping the newest commit's checks on purpose lets the commit before decide, and only for the checks it skipped, exactly as that one says (red holds, running waits, none holds), at most 20 commits back: `[skip ci]` in its message skips GitHub Actions' runs, and a workflow whose push `paths-ignore`, read at that commit, covers every file it changes skips that workflow (a docs-only merge). Every other check the commit before has (another workflow, an outside CI) must report on the skipped commit too. What the skipped commit reports itself decides that check: failed or running holds, and its green clears an older red of the same check. A check GitHub reports skipped passes, one it cancelled holds as red ("check cancelled"), and a check passes only when every check of that name does (a commit status, another app, another workflow's job of the same name). A check a rule takes from one GitHub App counts only from that app. CI runs on a base that requires checks, has one on any of its last 50 commits, was seen with one, or has a workflow at its newest commit that runs on pushes to it (read from the repo here: a trigger written in a shape it doesn't read, or a glob with GitHub's `?` or `+`, counts too). A base GitHub can't be asked about holds too. A withdrawal GitHub refused shows on the row until GitHub takes it out, or the base is green again. Only your own Accept of the very commit being merged lets a task through while the base is held (GitHub's admin bypass): your Merge waits like any merge, and so does an agent's or reviewer's Accept, and every task Shepherdr adds, the fix for main too; the merged task's card says "Merged while main was red, on your Accept". Not covered: GitHub's queue landing a task before it is taken out (a GitHub rule closes it: a required check on the merge group), more than 20 skipped commits in a row, an outside CI that honours `[skip ci]` (it holds until the next commit), and a run of over 50 commits without checks on a machine that never saw the base with CI, with no workflow there for pushes to it. Nothing is reverted), Proof, Approvals, once Who decides (`tasks.decides`: "Auto" (`assistant`), the default since 2026-12-03 (#603), or "Ask me" (`person`): with Auto tasks ask their Assistant every decision with `shepherdr-task ask`, it settles what it can with no card, and an edit it makes to a task's Review, rounds or Proof applies, is listed on the Start card and the hand-in, and can be undone; it brings you only what it can't settle. Never automatic: an agent's trust, permission, sign-in or model prompt, new secrets, a repo's AGENTS.md reservations, a provider's refusal, releases and anything upstream. Ask me is today's cards. A value you set is kept; a task started before keeps Ask me. A task gets it when its brief is written and keeps it until its next brief or handoff, `--set decides=assistant` on one task too), Project vision (`tasks.vision`, fork #581, the vision plugin: the path of a project's vision file, `VISION.md` by default, for Everything or a repo, always inside the project's folder, a link out of it refused too; a repo's own switch leaves it off there (`false`), `--set vision=<path|off>` on one task. A repo's row says what its file is now: used, with its size, when it changed and Read; none, and work goes on as usual; can't be read; too big, over 16 KB, so agents get only its path; outside the project; or off. A part of a git repo and a plain folder work the same), and under it Changes to the vision file (`tasks.vision_changes`, fork #616: "Wait for my Accept", or "Like any other change", the default since 2026-12-03 (#603), and a repo keeps its own; `--set vision_changes=accept|merge` on one task. With Wait for my Accept a pull request that adds, changes, renames or removes the task's vision file never merges on its own, whatever Merge says: its card says "Waits for your Accept: it changes the project's vision file", judged on the very commit being merged, and Accept merges it. A commit Herdr can't read the change of holds too, and says so ("Herdr couldn't read whether it changes …"); while GitHub doesn't say the pull request's base, the merge tries again later, and a base commit not here yet is fetched on the scheduler's next pass (with the task list free), the merge parking as unread if it is still missing after 10 minutes. A held card shows the pair its Accept is for: the pull request's head commit and the base commit GitHub compares it with. Accept merges only that pair: right before the merge Herdr reads both again from GitHub, and if either differs, nothing merges, the Accept isn't used up, and the card shows the new pair, judged again. Whether it changes the file is read only from the pull request's own diff against its base, its path in any letter case; a vision file that is a link, or sits inside a linked folder, at its base or its head holds with that reason, and a commit or base that isn't on this machine holds as unread. Only the person accepts a pull request that changes the vision file, held or not, in any Merge mode: an Accept from an agent's terminal is refused, and every Accept (the card, the E key, voice, the phone's alert) sends the pair its card shows; without it, or for another pair, nothing is accepted. A retry of Merge "ask me first"'s Accept at another pair merges only once that pair's diff is checked. A task that started with no vision path resolved (the plugin off then) follows Merge. Merge "When I mark it as done" is as before, and a merge in the folder with no pull request follows Merge. With the vision off, even after a task started, nothing more is held, and the row is hidden; a task already waiting for your Accept keeps waiting, as one does after Like any other change); a repo's page also has its own Late after (Notifications) |
| Secrets | Add or replace a secret. Agents use it by name and never see it |
| Machines | A card per machine: OK, needs attention or can't reach. Health: processor (load on its cores), memory and disk, each with its amounts and its start limit marked. System: OS, uptime, restart needed (Debian and Ubuntu only), the Shepherdr and herdr-core it runs (older than the machine serving the app says so), agents and tasks there. On a phone each card folds to one line. Add a machine. Open desktop, where a machine has one ([Machine facts](#machine-facts)) |
| Usage | Your ElevenLabs plan, read with your own key, and where to see Claude Code's and Codex's (`/usage`, `/status`) |
| Plugins | A switch for Terminal, Screens, Voice, Schedules and Reactions ([Plugins](plugins.md)) |
| Personal analytics | How you use Shepherdr, kept only on your machines: on or off, your numbers, see, export or delete it ([analytics.md](analytics.md)) |

## Machine facts

Each machine's facts are read on that machine, through herdr-core, with plain reads an ordinary user may make: no sudo,
no network, nothing of any agent's own. Health every 45 seconds while a page is open (`machine.py`); the System facts
with the plan limits, every 10 minutes and once a machine answers again (`machine_system.py`).

| Fact | Linux | macOS |
|---|---|---|
| OS | `/etc/os-release` | `sw_vers` |
| Up | `/proc/uptime` | `sysctl -n kern.boottime` |
| Restart needed | `/var/run/reboot-required` (Debian, Ubuntu). "Not needed" only where something that writes it is installed (update-notifier-common, reboot-notifier or unattended-upgrades); elsewhere not shown | Not shown: there is no documented way short of `softwareupdate --list`, which is slow and asks Apple's servers |
| herdr-core | `hc --version` | `hc --version` |
| Shepherdr | its install record (`~/.local/share/shepherdr/installed.json`, or 3.1's); none there: not shown | the same |

Disks are in decimal GB and TB, as Finder shows them, with used, free and size as `df -H` gives them (blocks a Linux disk
keeps for the system count in its size only); memory in GB of 2^30 bytes, as About This Mac does. A linked machine
herdr-core can't reach says when it last answered (known from its first read after the service starts). Needs
attention: a disk or memory over 90%, a restart waiting, or a Shepherdr or herdr-core older than the machine serving the
app. The warnings line says each of them too.

## Permissions

Permissions in the picker lists the agent's own modes. Claude Code: Default, Auto, Accept edits, Plan, Bypass. Codex:
Read only, Auto, Approve for me, Full access.

Claude Code's Bypass, Full access in Settings › Agents (dmalis/shepherdr#847), starts it with `--dangerously-skip-permissions` and without
Shepherdr's permission hook: while any PermissionRequest hook is set, Claude Code ignores
`CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS=1`, its own documented off switch for the prompt it still shows in
bypass mode before a removal it can't rule out ([permission modes](https://code.claude.com/docs/en/permission-modes)).
Set that variable where Shepherdr starts its agents (Shepherdr's launch keeps it) and such commands run unasked:
Claude Code's own removal check is then off too. Shepherdr's guard on PATH stands in for hc, kill, cp, mv, install and
ln, never a delete command, so nothing of Shepherdr's stops a risky delete; a machine-level guard against one (a hook of
your own, such as a PreToolUse hook that refuses deletes outside the work tree) is yours to add. Its questions still come as cards and under Needs you, through a
PreToolUse hook on its question tool only. Every other mode keeps the permission hook, so its prompts come as cards.
Each Claude agent Shepherdr starts carries its own hook in its launch settings; the person's `~/.claude/settings.json`
holds none of Shepherdr's question hooks any more, and an update takes out the one an earlier install wrote.

Codex's Approve for me starts it with `--approve-for-me`. It works in the folder as Auto does, but when it needs more
(the network, a file outside the folder), Codex's own automatic review answers instead of you: a safe step runs, a
risky one is refused and the agent tells you why and asks. No permission card waits on you first. It is the nearest to
Claude Code's Auto, and a switch between the two CLIs carries it that way. It needs a Codex that has `--approve-for-me`
(0.163 has it). For one task: `shepherdr-task add|edit|start <task> --permission approve`.

## Trust task folders

Settings › Agents › Trust task folders (`agents.codex_trust_tasks`, off by default): Codex treats a task's own folder
as trusted, for that task's run only, so a Codex worker or reviewer doesn't stop on Codex's "Trust this folder?" screen.
Set it for Everything, or on a space's own Agents page ("Set here", Reset follows Everything again). A task follows
the space that started it: that space's own value, else Everything's, never another space's on the same folder.

When it is on, every Codex Herdr starts in a task's worktree (the worker, a resume, restart or switch, and the
reviewer, final check or design review Herdr starts) gets
`-c projects={"<the worktree's real path>"={trust_level="trusted"}}`, Codex's
[config key](https://learn.chatgpt.com/docs/config-file/config-reference) set for that run only. Only that worktree:
never its parent, the repo's main folder or the worktree root. An Assistant's folder and a `--here` task (working in the
folder itself) are never trusted this way, and a Codex on Full access keeps its own trust (the task's folder and the
repo's main folder). Nothing is written to `~/.codex`, and no screen is answered for you: with it off, the screen is
yours, as before. Only a worktree Herdr made for the task is trusted: one taken over with `--branch`, or a task
started before this switch existed, keeps the screen. Codex's own "Hooks need review" screen stays yours either way.

## Task settings follow the repo

The settings that shape a task (Tasks and Reviews run on, Review, Merge, Proof, base branch, branch names, worktrees,
notes, extra flags) are the repo's (or plain folder's) the task works in, on its machine, whichever space started it.
A task gets Everywhere's, then its repo's, then its own (`shepherdr-task add --set`). `shepherdr-task show` and
`shepherdr-task config` say where each value comes from.

Settings › Tasks, Review and Merge and landing have "Applies to" at the top: Everywhere, or a repo picked from a
searchable list (the repos and folders that have tasks or a space, by machine). On a repo, each row says "Same as
Everywhere", or "Set here" with Reset.

### What applies here

A repo's Tasks page, and a task's menu on its page, open **What applies here** (dmalis/shepherdr#602): a read-only
list of the values that shape its tasks (review, rounds, Must fix, When review isn't fully green, Ask me first for, Ban risk, reviewer, Merge, Proof, Project vision,
Who decides, Late after, the task agent, checkout and base branch). Its values are the editor's: both read the same
layers, the older machine setting too (dmalis/shepherdr#640). Each row says:

- **Where it comes from:** Everywhere, This project, This task, Default (Herdr's own, nothing set), This machine (an
  older machine setting shepherdr-task still reads) or Not recorded (the task kept the value, and its record doesn't say
  which level gave it). A value set by hand keeps its source here even when it equals the default (a task's brief
  and `shepherdr-task show` still call it Herdr's default); an empty value (null)
  follows the level above; Off and 0 are values. An older setting's start command shows as its CLI, model and effort
  only.
- **When it reaches a task:** when it is added (checkout, a base branch set here), from its brief when it starts
  (review, rounds, When review isn't fully green, Ask me first for, Ban risk, reviewer, Who decides, Project vision), at each review round (Must fix, rounds set by hand), when it
  says ready (Merge), from its brief and again at ready (Proof), when a wait opens (Late after), at its agent's next
  start (the task agent), or when its worktree is made (a base no one set: the folder's branch then). A folder its
  task list says has no git shows In the folder itself, with no base.
- **On a task:** what shepherdr-task will actually use. A value kept from its brief, its start, its queue entry, its wait or
  its ready shows as kept, with "This project now: …" when the project gives new tasks something else, so a task's own
  seven rounds sit beside the project's two (a cap its brief's words set says so). Merge and Project vision name
  today's source too when it differs from the kept one, or the kept one isn't recorded ("When all checks pass, from
  Everywhere"). Project vision shows the file path a task's brief kept as it started and who set it then (None kept:
  it started before the setting, or with the vision off), and a project's shows its path or Off (the project's own
  false, or the plugin switched off). A task started before dmalis/shepherdr#730 keeps its Final check row, Off where it can't
  run (not in its own worktree, or reviewer records off), with the choice beside it. The reviewer its brief kept runs
  every round; its own later pick shows as waiting for its next brief. A restart starts its agent's last command
  again, so "Next start: …" shows only when its pick was edited after that start. Merge shows the value it said ready
  with, else its chosen one, with what holds it now: waiting for proof, On hold, what is yours to accept, GitHub's checks, its approval
  or queue, a failed merge, why a Ready task waits for you or went back to work, or that the cause isn't recorded.
  Late after shows the
  open wait's own time and when it is late (never once answered or when its agent asked nothing), and whose it is
  as Needs you counts it: yours when Shepherdr handed it to you, or at once with no Shepherdr running in its space;
  late is never yours (#883). A Ready task waiting for you shows the merge it said ready with: When I mark it as done when its
  card says so (from the level the card names), On its own when Proof held it, else Waits for you, not recorded.
  Today's Merge shows beside a kept one when its value or source differs, after a Reset too. A restart's speed
  counts: a Fast launch whose own speed went back to Standard shows Next start: … · Standard.
  Its own model, effort, speed or permission sets an older start command aside, as shepherdr-task does; its own
  reviewer model keeps the project's reviewer CLI.
  A task's checkout, and a base set for it, say when they were set isn't recorded (added, edited or started since);
  a base moved since says so. An older settings file's task settings on a space follow shepherdr-task: the task's own space
  on that exact folder, else the first space there in the file's order, for the project's rows and its editor alike;
  a project's first change or Reset moves that space's settings into the project, or, when the spaces there keep
  different task settings, goes into each of them, so it changes that one setting and nothing else.

Its "Built in" part lists what Shepherdr does with no setting: a wait Shepherdr hasn't settled is late after 5 minutes
unless Late after says otherwise, and yours only when handed up or with no Shepherdr running; a GitHub check is slow at twice its usual time or 10 minutes past it, whichever is later, or after 30
minutes with no usual time; review with no count is 3 rounds and Must fix is major and up; a merge that would happen
on its own waits for missing proof and for ban risk (unless Ban risk is My Assistant decides, or Off); each merge writes its landing record first; a task in its own worktree that changed nothing and left no
new files closes by itself unless its merge waits for you; a web send the page can't confirm stays as Not yet
confirmed with Remove, is never sent again by itself, and stays after a reload until you remove it or its chat is gone
(dmalis/shepherdr#598). Values are changed where they live (the rows above, a task's own Edit); the list only reads
them.

## A space's own settings

A space's menu › Settings opens the window for that space: Agents (its own Assistant, "Chats", and Trust task folders), Tasks and Secrets.
Its Tasks page lists the repos its tasks work in, each opening that repo's settings. A space on a repo has
Repo settings in its menu too.

A secret added there is for that space only.

Space alerts (its Space page, and Mute alerts or Unmute alerts in its menu): On, the default, or Muted. Muted keeps its
chat's alerts in the bell and its row from turning bold; its tasks still alert. It is kept as `"alerts": "muted"` in
`spaces[<space id>]`, and Reset (or Unmute alerts) puts it back to Everything's.

How agents should work is not a setting: they read the repo's or folder's `AGENTS.md` (or `CLAUDE.md`) and their own
global file, as they do anywhere. The Instructions setting older versions had is gone; the update kept what you wrote
there in `~/.config/shepherdr/old-instructions.md`, to move into an `AGENTS.md` yourself.

The picker in a message box changes that one chat or task. What new chats and tasks start with is set in Agents.

## Service tiers

Open **Speed** next to **Effort** in a chat or task, when starting a task, in a schedule's Edit form, or in the
chat, task and reviewer defaults in Settings. Task and reviewer defaults can also be set per repo. The Android
install uses the same web picker. To pick a tier while asking a chat to add a task, name it in your request.
In the CLI, use `--speed standard|fast|ultrafast` on task add, edit or start, `--reviewer-speed` for its review,
or `--set speed=fast` when adding or editing a schedule.

Standard is always available. Faster tiers can cost more.

- **Codex** reports tiers per model for the CLI and account on that machine. In the catalog checked on
  November 27, 2026, GPT-6.2 Sol offered Fast and Ultra-fast. GPT-6.2 Astra, GPT-6.1 Terra and Sol,
  GPT-6 Astra, Sol and Luna, and GPT-5.6 Sol, Terra and Luna offered Fast. OpenAI also lists GPT-6.2 Astra,
  GPT-6 Astra and GPT-6.1 Sol for Ultra-fast through its API. The picker uses the tiers Codex reports.
  `priority` is the older name for Fast. `ultrafast` is its own tier. Use the picker in a running chat
  to switch in place, or use Codex's `/fast` and `/ultrafast` commands.
  [Fast mode](https://developers.openai.com/api/docs/guides/fast-mode), [Ultrafast mode](https://developers.openai.com/api/docs/guides/ultrafast-mode)
- **Claude Code** reports Fast for supported models through its SDK model list. Anthropic lists
  Fable 5.2 and Opus 5.5, plus Opus 5 and Opus 4.8 in preview. Opus 4.8 Fast is due to end
  November 30, 2026. Sonnet and Haiku use Standard. Fast depends on the account and provider.
  The picker uses Claude Code's `/fast` in a running chat.
  [Claude Code fast mode](https://code.claude.com/docs/en/fast-mode)
- **Other agents** launched through Herdr use their own settings. Shepherdr's model and service-tier
  picker integrates Claude Code and Codex. OpenCode's provider variants and Pi's extensions can set
  their own model options. [OpenCode models](https://opencode.ai/docs/models), [Pi documentation](https://pi.dev/)

## Compact at

When a long conversation reaches this size, its agent sums it up and keeps going on less (auto-compact). Open
**Compact at** in a chat or task's picker, when starting a task, or in the Chats, Tasks and Reviews defaults in
Settings › Agents. Task and reviewer defaults can also be set per repo. In the CLI, use `--compact 300k` on task add,
edit or start, `--set reviewer.compact=300k` for its review, or `--set compact=300k` on a schedule (`""`: Settings'
again).

**Default** leaves it to the agent. The list offers sizes below the agent's own point for the model's window, and marks
one Recommended: 300k on a 1M-token window (Claude Code's current models), where the agent's own point is near the end;
Default on Codex, which compacts at 90% of the window. A change applies the next time the agent starts: the picker in a
running chat restarts it on the same conversation.

- **Claude Code** starts with [`--autocompact <tokens>`](https://code.claude.com/docs/en/cli-reference) (Claude Code
  2.1.221 and later; it caps the size at the model's window). Its `CLAUDE_CODE_AUTO_COMPACT_WINDOW` environment
  setting, where someone set one, wins over the flag.
- **Codex** starts with `-c model_auto_compact_token_limit=<tokens>`, its
  [config key](https://learn.chatgpt.com/codex/config-file/config-reference) set for that run only; Codex caps it at
  90% of the model's window.
- **Other agents** keep their own settings.

Shepherdr never writes an agent's own settings files and never types `/compact` into it. In the settings file it is
`compact` in a role's pick (`coordinator`, `worker`, `reviewer`), a whole number of tokens; none means the agent's own.

## Moving Stable up

With Shepherdr Insiders installed beside Stable (docs/specs/channels.md), Stable moves up only to an exact Insiders
install tag, by a run the developer says yes to (`tools/pipeline allow-stable`, from a terminal of their own). Two
switches say what that run waits for first, Everywhere only, and Settings › Channels shows both with their source:

- **Stable moves up after** (`channels.promote_hours`, default 48): the hours Insiders ran that tag's commit healthily.
  A newer Insiders install starts the count again.
- **End-to-end run first** (`channels.promote_e2e`, default on): the end-to-end runner's whole run on that commit,
  every setup passed.

- **Approve Stable from a card** (`channels.promote_card`, default on): the held run's one Approve on a card under Needs
  you, from the phone or desktop. Off, Stable moves up only by the terminal command. The card is answered only by you:
  an agent can't (docs/specs/channels.md, "The yes from a card").

Ask your Assistant to lower or turn them off; the settings file holds them as `"everywhere": {"channels":
{"promote_hours": 24, "promote_e2e": false, "promote_card": true}}`. A settings file that can't be read holds the move: it never passes on
the defaults.

## A schedule's check, and one run at a time

Every run of a schedule starts an agent. Three options on `shepherdr-task auto add` or `auto edit` start fewer:

- **`--check "<command>"`** (`""` takes it away): when the schedule is due, Shepherdr runs the command first, in the
  folder its runs work in, for at most 120 seconds, as systemd's `ExecCondition=` does. Exit 0: there is work, and the
  run starts with the command's output in its brief. Exit 1 to 125: nothing to do, so no task and no agent start;
  the run shows as "checked, nothing to do". Anything else (126 to 255, so a check that can't read exits 255; a signal; the time limit) is a failed check,
  and it is said, never silent: the first one starts the run anyway with the failure in its brief, and the ones
  after it in a row start nothing and show as the schedule's error until a check works. What those set it off for
  waits and is checked again, after a minute, then twice as long each time, up to 30 minutes ("1 waiting to check
  again at 14:05" in `auto show`), so a merge is never lost to an outage. Its row in Tasks › Scheduled says when the
  latest check ended and how ("Last check today 3:05 · Nothing to do", "Run started", "Found work, waiting to
  start", "Check failed"; "No check recorded" before the first), and `auto show` says it as "Last check"; a Run now
  leaves it as it was. The command gets
  `SHEPHERDR_TASK_SCHEDULE` (its key), `SHEPHERDR_TASK_WHY` (what set it off, a line each) and `SHEPHERDR_TASK_LAST_RUN` (when its
  last run that started a task began, in ms). It is your own command: keep it cheap, and never make it read an
  agent's own state, usage, sign-in or settings. Run now skips it.
- **`--fold`** (`--no-fold` takes it away): one run at a time, as GitHub Actions' `concurrency:`. The first event
  starts a run at once; what sets the schedule off while that run is open (queued or working, waiting on you too) is
  kept, and one run starts when it ends, naming every reason.
- **`--gap <minutes>`** (`--gap 0` takes it away): at most one run in that many minutes, as a throttle does. The
  first event after a quiet spell starts a run at once; what sets the schedule off sooner after a run started waits,
  and one run starts when the gap has passed, naming every reason. A check that found nothing started no run, so it
  starts no gap.

`auto show` says "checks first", "one run at a time" and "at most one run every 15 min", and how many reasons wait.
Taking any away (`--check ""`, `--no-fold`, `--gap 0`) keeps what waits: the next round starts it as it would without. A reason that comes while a check runs
is checked again after it, unless that check started the run. A one-off takes neither.

## Triage

Triage (fork #235, [docs/specs/issue-loop.md](../docs/specs/issue-loop.md)) files what agents found as issues in a
repo and scores them. It is off for every repo until you switch one on, and only you switch it, in the app's
Settings › Triage: pick the repo under Applies to (this machine's repos for now), then its level. Each row says "Same as
Everything", or "Set here" with Reset. From a terminal outside Shepherdr (for example over ssh),
`shepherdr-task triage set <key> <value> --folder <checkout>` does the same; it is refused in any terminal Shepherdr runs,
its own Terminal page included. In the settings file they are `repos[<folder>].triage`, and all but the level also take
an Everywhere default (`everywhere.triage`):

| Key | Values | What it does |
|---|---|---|
| `level` | `off` (default), `score`, `fix` | Score only: filed findings and new issues are scored; nothing starts a fix. Score and fix: also starts fixes, one at a time (below) |
| `fix_from` | 3 to 5 (4) | The lowest score Score and fix marks `ready` on its own (own findings only) |
| `fixes_per_day` | 1 to 10 (3) | How many fixes a day Score and fix may start, counted when each is added |
| `ask_merge` | `on`, `off` (on) | Whether Score and fix's fixes ask you before they merge (`--set merge=ask`; always on for an issue someone else wrote); turn it off for a repo once you trust its fixes |
| `rules` | one paragraph | The repo's own "score 5" words (default: what its AGENTS.md says is at risk) |
| `private_words` | a list | Words a post never carries, beside the ones Triage finds itself (emails, host names, other spaces and repos) |

Switching a repo on fences the old posting off for it (`tools/found`, `feedback --file` and another machine's Post
it say "Triage files this repo's findings"), reconciles posts already in flight, and adds its schedule, "Triage",
checked hourly, in the space on that checkout (the deepest one around it, so Everything's home folder never makes it
ask which). Its Pause is Triage's pause, on Settings › Triage as on the Schedules page; Off pauses it too. Findings go
to `agents.feedback_repo` only (never upstream's). What Triage won't post by itself (words from another machine or
space, or a privacy check that wasn't sure) waits for you as a card under Needs you, with the exact words: Yes posts
them, No keeps them private until they change. An outside issue marked `ready` asks the same way before a fix starts
(with Score and fix). Your answer counts only for the words you saw: changed words ask again.

At Score and fix, each run ends by starting at most one fix, an ordinary task in the repo with its own task settings:
- **What starts one:** your `ready` on an issue (GitHub's events must show you added it, not anyone else); on an issue
  someone else wrote, also your yes in the app for its exact text (a changed text asks again, a no takes `ready` off).
  Triage marks `ready` itself only on its own findings scored at `fix_from` or above, never on a decision, a ban risk,
  one whose `ready` you took off, or one a merged pull request already names (`Part of #n`): the digest lists those
  under "Done? Close it".
- **A ban risk** holds only that issue: no fix starts for it, your `ready` included (one already open for it comes out
  of GitHub's merge queue and Shepherdr never merges it, though GitHub could until it confirms the withdrawal), and you
  get an alert naming it and the scorer's note, retried
  hourly until it goes out (many at once come a few per alert; `shepherdr-task triage status` lists every hold, its whole
  note, and a pull request GitHub hasn't confirmed out of its queue yet). The rest of the run goes on; Triage doesn't pause. The same issue scored again with the same
  title and body doesn't alert again; a changed text does. The alert is best effort: `triage status`, Settings ›
  Triage's data (`triage view`) and Monday's digest list every hold. No way to lift a hold exists yet, so it is
  permanent for now; editing Triage's record to remove one isn't safe (a scoring run at the same time can lose a
  newer hold). A way only the person can use comes later.
- **When:** only while main's required checks aren't red, no other fix of the repo is open, today's `fixes_per_day`
  aren't used, and no task here was stopped by a usage limit. The same checks hold again when it starts (a queued
  start included); `ready` becomes `fixing`. A second fix for the same issue needs a `ready` newer than the last one.
- **Needs worktrees:** each fix works in its own worktree and merges only by its pull request; with worktrees off for
  the repo, nothing starts.
- **Never retried:** a fix that stops (even a Ready one), goes idle for a day, closes unmerged, fails a check after its
  hand-in, fails to start, or whose merge fails or conflicts gets the issue labelled `blocked` and waits for you,
  asking before it merges. A usage limit also pauses Triage.
- **Pause** holds its merges (they wait under Ready and merge on Resume), every merge call (a requeue included) and our
  install of them. A fix that asks first merges only on your Accept, in the app, at the commit you accepted; no task
  setting changes that.

## Where they are kept

`~/.config/shepherdr/settings.json` on the serving machine: `everywhere`, `repos[<folder>]` for a repo's task settings
(another machine's as `repos["<machine>:<folder>"]`), and `spaces[<space id>]` for what is a space's own. The update to
this version moved each space's task settings to its repo, or, for a space whose tasks all work elsewhere (root, on
`/`), to each repo they work in; what went elsewhere is said once and listed in `settings-moved.md` beside the file.
Every write keeps the file before it as `settings.json.1` (newest) to `.5` beside it, on every machine, and none
wipes it: one that would drop more than one entry at once (two repos, a whole section of several rows, every setting)
beyond the one its change is in, or write over a file that can't be read, is refused unless you asked for a reset.
Each write leaves the file's checksum beside it (`settings.json.sum`): the settings sync carries the removals of a
copy that matches it, however many, and never takes a wiped or missing copy something else wrote, or a first round's
missing keys, for your removals (`service/settings-safe.ts`; a test or throwaway service is refused the real file).
To get an earlier file back, copy a `.N` over it.
An older Shepherdr on a linked machine (one whose node record lacks `settingsGuard`) can't wipe it either
(`service/settings-keeper.ts`): its write goes first to `settings.json.host-tmp`, where a folder (the fence) makes it
fail; and when a change without a matching checksum drops an entry the last copy held, the service puts that entry back
from the last copy, keeps the dropped-entry copy as `.1`, and says so on the warnings line. That line also names each
linked machine to update. Until it is updated, settings flow to that machine but its changes stay there. A newer
machine doesn't sync with a host that old. The sync names both machines once per round, before it reads, and a machine
either side can't name goes as `@<id>` (`repos["@<id>:<folder>"]`), never dropped.
`shepherdr-task` reads it each time, and turns Review, Merge and Proof into lines of each task's brief. When the app is
served from another machine, its service keeps the file in step with that machine (`service/sync.ts`).

Secrets live in one vault, `~/.local/share/shepherdr/secrets/vault.json`, on the machine that keeps them.

## macOS service accounts

On macOS 27, a background service account can keep the web app from letting you in. If the refusal says another
person has processes on this Mac, you can list trusted service accounts in `everywhere.web.ignore_accounts` in
`~/.config/shepherdr/settings.json` on the Mac that serves the app. Add this inside the existing `everywhere` object,
keeping your other settings:

```json
"web": {
  "ignore_accounts": ["mfe"]
}
```

Use each account's exact short name. The list is empty by default. Remove a name or set the list to `[]` to undo
the exception. The next request picks up the change. Check the list again if you move the web app to another Mac.

This weakens the web app's check when macOS hides who opened a connection. A listed account could pretend to be
you and get into Shepherdr from that Mac. List only service accounts you trust with that access.

## Settings from 3.1 with no row

These have no row in the window. They still apply from the settings file. To change one, ask in a chat and its agent
edits the file, or edit it yourself.

| In the file | What it does |
|---|---|
| `agents.reactions` | Agents react to some of your messages with an emoji |
| `agents.suggestions` | Suggested replies: an agent ends a message with one to three replies you can send with a tap, only when they save you a step (it asks something, offers options or there is a clear next action; never after a message that only reports, never a bare "Ok" or "Thanks"), or one per option (up to five) when it asks a question with options; each at most 30 characters, what a phone's bubble holds (one far longer isn't shown) |
| `agents.feedback`, `agents.feedback_repo`, `agents.feedback_note` | Agents offer once to file a problem with Shepherdr, where, and one line shown with every post before Post it (empty: none) |
| `tasks.archive_after` | Archive after (days): days after done before a Done task is archived (3 unless set; 0 or "off": never). Everywhere or per repo; not on the web app's Settings page yet, so ask your Assistant to change it |
| `tasks.worktrees` | Off: tasks work in the folder itself |
| `tasks.worktree_root` | The folder new task worktrees go in |
| `tasks.base` | A repo's base branch |
| `tasks.branch` | The pattern for new task branches (`{slug}`, the title; empty: `task/{slug}`, `-2` when taken; `{n}` and `{key}` still work) |
| `tasks.claude_flags`, `tasks.codex_flags` | Extra flags for a task's agent |
| `tasks.setup` | A shell command run in each new worktree before its agent starts |
| `tasks.start_notes`, `tasks.finish_notes` | Steps a task's agent does first and last |
| `tasks.accept_command` | A shell command run in the repo once a task is Done |
| `tasks.review_records` | Off: a worktree task's agent starts its reviewer and records each round itself, as before. On (the default): Herdr starts the reviewer on the task's commit and records the reviewer's own findings and verdict from its log; ready refuses a commit whose verdict is must fix. Read when a brief is written, so a running task keeps its own |
| `tasks.issue_required` | On: ready refuses a pull request that names no issue, before anything is pushed, and the brief says so; the agent names it with `ready --issue <n>`. Herdr then merges it only while its description on GitHub names an issue. Off (the default): nothing is refused. Either way a task's issues (its brief's `Issues: #n` line, `ready --issue`, a Triage fix's issue) go into its pull request's description as `Part of #n` lines: ready reads them back from GitHub and fails when they aren't there (the agent runs it again), and Herdr's own merges wait while one is missing |
| `tasks.land_up_to_date` | Land only up to date (Settings › Merge and landing, Everywhere or a project, after When main breaks; default on; an Assistant's setting card may ask for it, dmalis/shepherdr#1154): a task lands only while its branch has its base's newest commit, read from the branch on GitHub, so its checks ran on exactly what lands. One task per repo is brought up to date at a time: at its turn Shepherdr rebases it itself, no agent, and its checks run again, then it lands; only a real conflict goes to its worker; the rest wait, their place on their row ("Waits its turn to land: 2nd in line, after …"). Off: a task lands on its own checks, as before, unless GitHub's own "Require branches to be up to date" rule asks for it (then Shepherdr brings it up to date the same way). Either way the repo's pre-ready checks count only on that newest commit ([layer 8](specs/layers/8-the-review-ledger.md)) |
| `tasks.recover_stopped` | Recover stopped tasks (Tasks › Working; default on; dmalis/shepherdr#1118): a task stopped by an infrastructure error (a name lookup, the network, herdr-core's link, a service restart, a sandbox that wouldn't start; read from its stop's words) starts again on its own session in its recorded worktree once the health check passes where its agent runs (its provider's name looks up, herdr-core answers, and the execution boundary's proof holds where the boundary is required). At most 3 tries per run of stops, 1, 5 and 15 minutes apart; each is listed on the task (`shepherdr-task show`). Never: the person's Stop, a plan, usage or rate limit, a sign-in or trust prompt, a provider's refusal, or a crash whose words name no infrastructure cause. Off: every stop waits for the person |
| `tasks.starts_without`, `agents.chats_start_without` | Task agents start without (Tasks › Starting; Everything or a repo) and Chats start without (Agents; Everything or a space; dmalis/shepherdr#1147): what a Claude Code agent starts without, one entry per line, so its first turn is smaller. `name-only:<skill>` lists a skill by name without its description (still callable); `skill:<skill>` hides it; `mcp:<server>` leaves an MCP server out; `plugin:<name>@<marketplace>` leaves a plugin out (Claude Code's `skillOverrides` doesn't reach a plugin's own skills, so leave the plugin out). Passed in the agent's own `--settings` at each start (`deniedMcpServers`, `skillOverrides`, `enabledPlugins`); nothing is written to your Claude Code files, and what your own Claude Code settings say about a skill beats Shepherdr's default list (not a list you set here). The defaults only list skills no role loads by name. Reviewers (Claude: no skills or MCP tools already) and Codex start as before. A resume takes back what an earlier start added and adds what Settings says now |
| `tasks.command_output` | Command output in context (Tasks › Working; default 12,000 characters; 8,000, 12,000, 30,000 or Claude Code's own): Claude Code's `bashOutputMaxChars` for a task's agent; longer output goes to a file it reads in pieces |
| `tasks.review_continue` | Later review rounds (Settings › Tasks › Review; Everywhere and per repo; default on; dmalis/shepherdr#1149): on, review round 2 and later resume the session of the reviewer that gave the round before (Codex `resume <id>`, Claude Code `--resume=<id>`) and hand it only the change since, its own last findings and its worker's answer; off, every round starts a fresh reviewer. Round 1, the Final check and a design round are always fresh; a session that can't be resumed starts fresh and the round's record says why. Read at each round. docs/specs/review-continue.md |
| `tasks.limit_carry_on` | After a plan limit: carry on by itself (Tasks › Working; default on; dmalis/shepherdr#1148; [spec](specs/limit-carry-on.md)): a task its agent's plan limit stopped (the error line in its log, or Claude Code's usage-limit menu on its screen: one recognition, one row "Out of allowance until <reset>") starts again on its own session in its recorded worktree, with a note to carry on, once the reset time its own stop states has passed (plus a minute; a stop that names no time waits for the person; a reset it already carried on at is spent). Shepherdr never starts a turn to test an allowance, never reads usage or sign-in files and never presses the menu's keys. The task is read again before its old agent ends, before its replacement starts and at its launch: a newer stop (signed out, say) or an agent that went on by itself is left as it is. A settings file that can't be read is no yes. Its agent in the menu is ended as `switch` ends one. Each is listed on the task (`shepherdr-task show`) and its row says it carried on by itself. Never your usage credits. Off: it waits for the person's Resume, or the Assistant's `resume --chat-yes <their message id>` |
| `automations.enabled` | Off: schedules don't run |
| `machine.start_memory`, `machine.start_load`, `machine.start_disk` | A machine's limits before new tasks start there |
| `machine.low_priority`, `machine.worker_memory` | How task agents run on a machine |
| `machine.boundary`, `machine.boundary_runner`, `machine.boundary_user`, `machine.boundary_rw` | `"required"`: every task agent, reviewer and accept command runs inside the execution boundary, or doesn't start ([boundary.md](boundary.md)). A root-owned `/etc/shepherdr/boundary.json` wins over these |
| `machine.home` | A machine's own Assistant, in its home folder: on for the serving machine, off for others unless set |

Ignored from 3.2 on, wherever a file still has them: `autopilot`, `tasks.max_running` (Tasks at once), the add-ons'
`off` list and Notify.
