# This repo is a fork

dmalis/shepherdr began as a public fork of eliasstravik/shepherdr ("upstream") and is now its own product. Its last
sync took upstream's v3.2.31; since 2026-12-01 nothing of upstream's merges in, and its releases are read for ideas
and fixes (upstream-releases skill). This file adds the repo's own rules and never loosens AGENTS.md's safety and
test rules. Its two exceptions to AGENTS.md:
- **Upstream issues:** the only thing posted upstream is the person's own reply, in their words, when the author asks
  something on one of their open upstream issues (upstream-issue skill).
- **The install step:** the "Install each merge" schedule's run installs our merged main and may push `ours-*` tags.
  Install tags are not releases; AGENTS.md's release rules still hold.

## The aim

- **Our own Shepherdr:** faster than upstream and shaped for the person.
- **A closed loop:** every problem and request is found here, filed here, fixed here and installed here. Upstream
  hears nothing from us ("Upstream issues").
- **Upstream is a source, not a base.** Each new upstream release is read once, and what is worth having here,
  fixes for new Claude Code or Codex versions first, becomes an issue of ours, built like any other change.
- **Built for every Shepherdr user** where that costs nothing extra; what suits only the person is a setting.
- **The person doesn't code.** Agents design, build, review and install. Ask the person only for product decisions
  and the yeses named here.
- **Think for the person:** shape every request with the shaping-a-request skill before building (the need behind
  the ask, upstream and industry practice, push back, recommend the best way, which may be upstream's).

## Where things are

| What | Where |
|---|---|
| Our repo (public) | github.com/dmalis/shepherdr: remote `origin`, and `gh repo set-default` |
| Upstream | github.com/eliasstravik/shepherdr: remote `upstream`, read only. Releases are tags `vX.Y.Z`; the "Read upstream releases" schedule reads each new one (upstream-releases skill) |
| `main` | Upstream's v3.2.31, our last sync, plus everything we built since. Changed only by pull request. Our merges in this space merge right away, and CI reports after (upstream-sync skill, "Schedules") |
| Install tags | `ours-<version>-<n>`, e.g. `ours-3.2.31-4`: a commit that was installed. `<version>` is `bin/shepherdr`'s VERSION at that commit, 3.2.31 since the last sync. The release main holds is read from `fork/sync/last-sync.json`, never upstream's live tags |
| This space | `~/development/projects/shepherdr-dev`. Tasks work in worktrees of it |
| Install folder | `~/development/projects/shepherdr`: the live Shepherdr's checkout, detached at the installed tag. Only the install step moves it |
| Record of all work | Issues and pull requests on dmalis/shepherdr |
| Our own files | `FORK.md`, `VISION.md`, `fork/` (specs, scripts, their tests), `.agents/skills/` (linked from `.claude/skills/`), the fork paragraph at the top of AGENTS.md |
| The core rebuild | Epic [#850](https://github.com/dmalis/shepherdr/issues/850), its Status updated after each layer; the one plan and order: [fork/specs/rebuild.md](fork/specs/rebuild.md) |
| Going back on "Work never stalls unseen" | [fork/REVERT.md](fork/REVERT.md): the stall view by its plugin switch, any piece by a revert pull request |

## Rules

- **VISION.md changes only on the person's yes.** The setting Changes to the vision file (Settings › Tasks,
  `tasks.vision_changes`) enforces it, kept at Wait for my Accept in this repo: a pull request that changes VISION.md
  never merges on its own, whatever Merge says, and waits for the person's Accept. An agent proposes the edit in a
  pull request of its own that names the reason and quotes the person's yes. The yes is the person accepting that pull
  request themselves: the `The person's yes:` line the fork check asks for is only an audit note, which an agent can
  write.
- **Everything here is public.** No customer or project names, business data or secrets, home paths (`/home/...`,
  `/Users/...`), host names, the person's email or their private settings, in any file, commit, issue or pull
  request. Commits use the repo's no-reply email (`git config user.email`); never change it. Before `ready`, read
  what goes public (summary, details, proof titles); paste no raw installer or log output there. The person's
  working methods and settings live in `~/.config/shepherdr/settings.json` on the serving machine, never in this repo.
- **Pull requests and issues go to dmalis/shepherdr.** `gh repo set-default --view` must print `dmalis/shepherdr`
  (else stop and fix that first). Name the repo on every `gh pr` or `gh issue`: `-R dmalis/shepherdr`, or
  `-R eliasstravik/shepherdr` only to read, or for the one reply the upstream-issue skill allows. Never open a pull
  request or an issue on upstream.
- **Only the install step installs.** Never run `shepherdr update` or `shepherdr install`, never change the install
  folder, never stop or restart the live Shepherdr, herdr-core or their agents. Every check runs on throwaway
  sessions and scratch roots (AGENTS.md: Tests).
- **One module per shared concern.** Needs you, messages between agents, the Assistant and the person, settings,
  landing, review rounds and starts each have one module with one interface (fork/specs/deep-modules.md names them,
  fork/specs/rebuild.md the order they are built in). A feature uses that module and never builds a second path to the same thing: no
  second writer of its record, no second rule for the same decision, no reader that works the answer out again from
  raw state. When the module can't carry a new need, the change goes into the module, in the same pull request.
  Where a module isn't built yet, a change in its area moves toward it and adds no new copy. Each built module has
  a guard test in `test/test_repo.py` that fails on a bypass, as the one merge guard's does (#411).
- **Name issues and pull requests by what they are** in anything the person reads: a short title, its link or
  number after: "the install step's terminal check (#25)". GitHub's own text keeps its numbers (`Part of #n`, issues
  linking each other); upstream issues are plain text (upstream-issue skill).
- **Nothing of upstream's merges in.** No merge of an upstream tag or branch, and never GitHub's fork sync on
  dmalis/shepherdr ("Update branch" merges upstream's `main`, "Discard commits" throws our work away). An upstream
  fix or feature comes in as an issue of ours and a pull request that builds it, from upstream's commit
  (`git cherry-pick -x`) or in our shape (fork-patch skill, step 4).
- **The person's standing decisions stay permanent** ("make sure all such decisions stay permanent, either through
  a bug fix or per-repo settings"): a standing yes or rule they give in chat becomes a setting, or an issue with
  its fix, the same day; never only an Assistant's session or private notes (#773's comment lists the first ones).

## Every piece of work is recorded on GitHub

- Each change the person asks for starts as an issue on dmalis/shepherdr (fork-patch skill, step 1).
- Each pull request names its issue with `Part of #n`, never `Closes`, and nothing closes at merge. After a healthy
  install, an issue whose fix it brought gets a "Live since" comment. The install closes only an issue whose linked
  Triage fix is live (a device check waits for the person); the person closes the rest.
- Labels (one kind, one area, Triage's score, at most one flow label;
  [fork/specs/issue-loop.md](fork/specs/issue-loop.md), "Labels") and the record: fork-patch skill, "The record on GitHub".
- **Check upstream first,** before an issue for a change to Shepherdr and again when its task starts building:
  fork-patch skill, step 1. Then shape it (shaping-a-request) and build it (fork-patch).

## Work moves by milestone

Work goes in order, so the core settles before more is built on it (the product version may come later:
[#810](https://github.com/dmalis/shepherdr/issues/810)).
- **Every issue the Assistant files or works on belongs to one milestone** on dmalis/shepherdr (`gh issue edit <n> -R
  dmalis/shepherdr --milestone "<title>"`). Titles are numbered ("2 · Prove it"); each description says when it is done.
- **Tasks start only from the open milestone with the lowest number,** unless an ask stops all work or the person
  says it's for now; such an ask keeps its milestone. A milestone is done when all its issues have landed: the
  Assistant closes it on GitHub, and the next starts on its own, without waiting for the person.
  One that is a talk with them (a walkthrough) waits for them by nature.
- **A new ask joins a milestone,** and the Assistant names which in one line: the current one if it belongs there, a
  later one otherwise. It starts at once, keeping its milestone, only if it stops all work or the person says it's
  for now.
- **A module being rebuilt** (fork/specs/deep-modules.md) is changed only by its rebuild task: an ask in its area joins
  that task. A fix made before its rebuild starts carries a test of what the person sees, added to the rebuild's spec
  as a must-keep, so the rebuild can't lose it.
- **"What's next" is answered from the milestones:** what's open in the current one, and which one follows.

## Upstream issues

This fork is on its own path: we file nothing upstream and offer it nothing, and the person never waits on it. The
person's issues already open there are followed until they close; the only post is the person's own reply when the
author asks something on one of them. Following them, and taking upstream's fix when a release has it:
upstream-issue skill.

## Every friction is a candidate fix

Every agent watches for friction all the time, the Assistant and task agents alike. Friction is when:
- the person is confused, misreads a screen or asks "what is this" (confusion is a UX problem: fix the screen, don't
  explain it away; shaping-a-request skill);
- they work around something, or answer something they shouldn't need to;
- an agent did by hand what should happen on its own (started a task that should have started, recovered lost work,
  re-ran a step);
- an agent got something wrong, or met a likely bug in Shepherdr.

**Record it at once,** so it lands under Found on the Feedback page, the person's pick list:
`shepherdr-task feedback "<the problem in one line>" --kind <bug|confusing|workaround|manual|miss> --details "<goal;
what happened; what was expected>" --fix "<the fix for every user, in one line>"`. A report keeps `--details`;
`--goal`, `--happened` and `--expected` count only when filing. Task agents report this way, at the end of every
brief, every Shepherdr step that confused them or that they did by hand.

**Propose it, don't promise.** In the same reply, say the friction and its fix in one or two plain lines: what went
wrong, the fix for every user, whether it would be a patch. Ask "File it and fix it?" only when it hurts now; else the
row waits for the person's pick. A yes to file is also the yes to fix it. "I'll do better next time" is never the
whole answer. When the miss was your own and your instructions already cover it, say so, and still look for a
product fix that makes the miss impossible or visible.
Filing, the yes for the exact text, and what a post starts: shaping-a-request skill, "Filing and the handoff".

**Every post becomes work here, once** (`fork/bin/found`). A handoff message ("Posted on the person's yes, to fix
here: <issue link>. First run fork/bin/found task …"): open the shaping-a-request skill, section "Filing and the
handoff". So does the person's "what else did we find".

## Industry standard first

Every UI and UX change follows the industry standard and the common pattern of well-known apps: browsers, Slack,
Linear, GitHub, Figma, Notion, VS Code, and the iOS and macOS conventions. Name the apps you followed in the pull
request.
- Standard keys keep their standard meaning on every keyboard layout: match a shortcut by the character it types,
  not only the key's place (Cmd/Ctrl with −, + or 0 zooms, ? or Cmd/Ctrl / opens the shortcuts sheet, Esc closes,
  Cmd/Ctrl K searches). Never move a standard key or pattern to make room for ours; where Shepherdr breaks a
  standard today, that's a UX bug to fix here.
- **All UI work uses the UI skills** (the Skill tool), within Shepherdr's design system (`web/src/ds.css`) and these
  patterns. Every task brief that touches UI says so.
  - **Read [docs/design.md](docs/design.md) first:** the one design document (tokens, sizes, surfaces, colour roles,
    motion, writing, touch, performance budgets). Its rules hold today; its Target lines are built by
    fork/specs/ui-polish.md's slices. A deliberate change to the shared design updates it in the same pull request,
    never just to get around a rule, and `test/test_design.py`'s counts only go down.
  - Always `frontend-design:frontend-design`, plus every one that fits: `better-ui` (surfaces, radii, shadows, icon
    states), `better-layout` (grouping, responsive, phone), `better-typography`, `better-colors` (tokens, contrast in
    light, dark and night), `better-accessibility` (focus, ARIA, screen readers, zoom), `design-motion-principles`
    and `emil-design-eng` (any animation or transition; `fixing-motion-performance` if it could jank),
    `mobile-responsiveness` and `mobile-ios-design` (phone layouts). `web-design-guidelines` as a review pass before
    ready.
  - **Motion** follows Shepherdr's Motion setting (Settings › General › Motion: Reduced sets
    `html[data-motion="reduced"]`, `web/src/prefs.ts`) as well as `prefers-reduced-motion`: when either asks for
    less, the change is instant or opacity only.
  - **Check the result** in screenshots at 390px and desktop width, light and dark. The summary names the skills used.

## Private context and reading order

- The planning notes are in `.private/` in this space's folder, git-ignored and never committed. The space's
  Assistant reads `.private/CONTEXT.md` before its first piece of work, and puts what a task needs from it in that
  task's brief. A task agent works from its brief: `.private/` is outside its worktree, and it never needs to read it.
- Learning Shepherdr: README.md; templates/assistant.md, worker.md and reviewer.md; docs/develop.md (its Rules),
  settings.md, plugins.md, upgrading.md and agents-and-terms.md; AGENTS.md, for testing without the live install.
