# Working on Shepherdr

dmalis/shepherdr began as a public fork of eliasstravik/shepherdr ("upstream") and is now its own product. Its last
sync took upstream's v3.2.31; since 2026-12-01 nothing of upstream's merges in, and its releases are read for ideas
and fixes (upstream-releases skill). This is the one instructions file: the rules below apply together, with two
exceptions to the release and other-projects rules (Releases, below):
- **Upstream issues:** the only thing posted upstream is the person's own reply, in their words, when the author asks
  something on one of their open upstream issues (upstream-issue skill).
- **The install step:** the "Install each merge" schedule's run installs our merged main and may push `ours-*` tags.
  Install tags are not releases; the release rules still hold.

How to run, build and lay out the code: [docs/develop.md](docs/develop.md).

## The aim

- **Our own Shepherdr:** faster than upstream and shaped for the person.
- **A closed loop:** every problem and request is found here, filed here, fixed here and installed here. Upstream
  hears nothing from us ("Upstream issues").
- **Upstream is a source, not a base.** Each new upstream release is read once, and what is worth having here,
  fixes for new Claude Code or Codex versions first, becomes an issue of ours, built like any other change: a pull
  request from upstream's commit (`git cherry-pick -x`) or in our shape (fork-patch skill, step 4).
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
| Install tags | `ours-<version>-<n>`, e.g. `ours-3.2.31-4`: a commit that was installed. `<version>` is `bin/shepherdr`'s VERSION at that commit, 3.2.31 since the last sync. The release main holds is read from `tools/sync/last-sync.json`, never upstream's live tags |
| This space | `~/development/projects/shepherdr-dev`. Tasks work in worktrees of it |
| Install folder | `~/development/projects/shepherdr`: the live Shepherdr's checkout, detached at the installed tag. Only the install step moves it |
| Record of all work | Issues and pull requests on dmalis/shepherdr |
| Our own files | `AGENTS.md`, `VISION.md`, `tools/` (the install step's scripts and their `sync/` modules: not shipped), `docs/specs/` (specs, patch records), `test/tools/` and `test/e2e/` (their tests), `.agents/skills/` (linked from `.claude/skills/`) |
| The core rebuild | Epic [#850](https://github.com/dmalis/shepherdr/issues/850), its Status updated after each layer; the one plan and order: [docs/specs/rebuild.md](docs/specs/rebuild.md) |
| Going back on "Work never stalls unseen" | [docs/specs/revert.md](docs/specs/revert.md): the stall view by its plugin switch, any piece by a revert pull request |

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
  sessions and scratch roots (Tests, below).
- **One module per shared concern.** Needs you, messages between agents, the Assistant and the person, settings,
  landing, review rounds and starts each have one module with one interface (docs/specs/deep-modules.md names them,
  docs/specs/rebuild.md the order they are built in). A feature uses that module and never builds a second path to the same thing: no
  second writer of its record, no second rule for the same decision, no reader that works the answer out again from
  raw state. When the module can't carry a new need, the change goes into the module, in the same pull request.
  Where a module isn't built yet, a change in its area moves toward it and adds no new copy. Each built module has
  a guard test in `test/test_repo.py` that fails on a bypass, as the one merge guard's does (#411).
- **Name issues and pull requests by what they are** in anything the person reads: a short title, its link or
  number after: "the install step's terminal check (#25)". GitHub's own text keeps its numbers (`Part of #n`, issues
  linking each other); upstream issues are plain text (upstream-issue skill).
- **The person's standing decisions stay permanent** ("make sure all such decisions stay permanent, either through
  a bug fix or per-repo settings"): a standing yes or rule they give in chat becomes a setting, or an issue with
  its fix, the same day; never only an Assistant's session or private notes (#773's comment lists the first ones).

## Every piece of work is recorded on GitHub

- Each change the person asks for starts as an issue on dmalis/shepherdr (fork-patch skill, step 1).
- Each pull request names its issue with `Part of #n`, never `Closes`, and nothing closes at merge. After a healthy
  install, an issue whose fix it brought gets a "Live since" comment. The install closes only an issue whose linked
  Triage fix is live (a device check waits for the person); the person closes the rest.
- Labels (one kind, one area, Triage's score, at most one flow label;
  [docs/specs/issue-loop.md](docs/specs/issue-loop.md), "Labels") and the record: fork-patch skill, "The record on GitHub".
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
- **A module being rebuilt** (docs/specs/deep-modules.md) is changed only by its rebuild task: an ask in its area joins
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

**Every post becomes work here, once** (`tools/found`). A handoff message ("Posted on the person's yes, to fix
here: <issue link>. First run tools/found task …"): open the shaping-a-request skill, section "Filing and the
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
    docs/specs/ui-polish.md's slices. A deliberate change to the shared design updates it in the same pull request,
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
  settings.md, plugins.md, upgrading.md and agents-and-terms.md; Tests below, for testing without the live install.

## Built to last

A task is done when the next change in its area is no harder than this one was, not only when it works.

- Before you write, find the code that already owns the concern and change it there. Say in your pull request which
  module that is and what its interface is now. Rules: "One module per shared concern".
- One word per thing. People's words are in templates/assistant.md ("The person's words") and docs/develop.md's
  Rules, the destination's in VISION.md's Words. Code, tests and specs use the same word as the screen where they
  can. A new thing gets its word in the spec before any code, and the pull request names it.
- Tests go through a module's interface and say what a person or a caller gets. The expected value never comes
  from the code under test. A test that breaks when the inside is rewritten and the behaviour is the same is in the
  wrong place.
- A lesson becomes a check. When a review, the person or a bug shows the same kind of mistake twice, add a rule to
  `test/test_repo.py` or a type that makes it impossible. Add a line to this file only when no check can hold it.
- A choice that is hard to undo and would surprise the next agent gets two lines where that agent will read them,
  the area's spec in `docs/specs/` or a comment at the code: what was chosen, what was turned down, and why.
- What you saw that should change but is outside your task goes on your hand-in as a follow-up, named by file. It
  never rides along in this change.

## Tests

- Never stop, restart, update or reconfigure the live herdr-core or Shepherdr on this machine (no `hc server
  stop|restart`, `hc update`, systemctl, pkill or kill on them, no install or update over the live binaries). A task's
  terminal has HC_SESSION=shepherdr, the live session, and an `export HC_SESSION=...` is gone by the next shell call:
  name the throwaway session on every command (`HC_SESSION=<throwaway> hc ...`) and use a throwaway HOME (SHEP-323;
  `shepherdr_task/guard.py` refuses the rest from a task's terminal). `SHEPHERDR_REAL_CORE=1` runs `test/test_guard.py`'s
  real throwaway-core repro. To see whether a throwaway core stopped, look at its socket: `hc server status` starts a
  stopped one. Shepherdr Insiders (docs/specs/channels.md) is live too: never stop, restart or reinstall its session
  `shepherdr-insiders`, its unit `shepherdr-insiders.service` or anything in `~/.local/share/shepherdr-insiders`.
- shepherdr-task's real commands (add, start, status, ready, accept) in a test, on fakes or a real throwaway core: the test
  harness, `test/harness.py`'s `Throwaway` ([docs/develop.md](docs/develop.md), "The test harness"). It patches
  nothing (`SHEPHERDR_TASK_THROWAWAY=1` lets hc through only with a runtime folder of its own) and keeps worktrees in its own folder.
  Its `short_dir()` is for Unix sockets, `as_person()` for code that tells an agent's terminal apart.
- A task runs only the tests for what it touched before ready (the test files for its area, plus `bunx tsc` or a
  build if its change could break one), never the whole suite: the full suite belongs to main (GitHub's run after
  each merge) and the release. Quick ones are fine here (seconds): `bin/sync-shared --check`, one `test/test_*.py`,
  the `node --check` loop in [docs/develop.md](docs/develop.md). The installer tests use throwaway roots only.
- Shell checks: plain `bash -n` is the real one. Dash (`sh -n` here) misses bash-only parse errors that macOS's bash 3.2
  hits, so run `bash -n` on every script.
- Installer tests run from `test/`: `cd test && python3 -m unittest test_install`. To run an older installer copy for a
  before-check, export `SHEPHERDR_HANDED_OVER=1` (else it hands over to the source's `bin/shepherdr`), and use a full
  `git archive` of the tree, since `shepherdr_task` lives beside `bin/`.
- shepherdr-browser's library check: `test/test_shepherdr_browser_libs.py` fakes ldd and agent-browser; a real missing-library
  Chrome needs gcc, linking a library built with `-Wl,-soname` and then deleted.
- shepherdr-browser's AppArmor case: test with `SHEPHERDR_BROWSER_USERNS_SYSCTL` and `SHEPHERDR_BROWSER_APPARMOR_D` stand-ins; a real
  refusal: `sudo sysctl user.max_user_namespaces=0`, then restore the old value.
- Read-only sandbox check: `chmod 555` a scratch dir, run shepherdr-task with `SHEPHERDR_TASK_STORE=<dir>`; a read must not
  need the lock file to be writable.
- Never run the service or shepherdr-task with a changed `HOME`, and never install into the real home for a try: use
  `./install.sh --root <scratch>`. A scheduler on another home can overwrite every machine's spaces.
- The one Herdr mod (`herdr/open-shepherdr`) is only parsed here (`node --input-type=module --check`): `herdr-app
  check` needs the Herdr app's runtime.
- Layout checks: the app keeps `shepherdr.ui`, `shepherdr.at` and `shepherdr.drafts` in localStorage across page
  loads, so a page can start with leftovers; set localStorage then reload, or use a new port. Never `pkill -f` a
  server by its path: it matches your own shell.
- GitHub runs the whole check on every pull request to main and after each merge: the Check workflow
  (`.github/workflows/check.yml`). Merging waits for it. A failure's log is `gh run view <run> --log-failed`.
- Still write tests with your change: the installer's in `test/test_install.py`, the repo's rules in
  `test/test_repo.py`, shepherdr-task's in `test/test_task_<module>.py`, one file per module (`task_kit.py` holds what they share). shepherdr-task's can use a real throwaway git repo
  (tempfile) for git logic and mock only hc and gh.
- Destructive commands (rm, rmdir, mv, find -delete, git clean, dd and the like) are tested only through
  `test_guard.Stand`'s recording fakes, never the real program, and a test line never names `/`, a folder above its own, the real home or a link to
  them (use `self.canary_root` and `self.canary_home`). A test that must run a real one is `@gate.gated` and runs only through
  `python3 test/gate.py <module>`, which refuses (exit 70) where there is no sandbox. Never run
  `test/regress_868.py` any other way: it is the test that deleted fleet-box's home ([docs/boundary.md](docs/boundary.md)).

## Trying a change

- A fresh worktree: `bun install && bun web/build-plugins.ts` before `bunx tsc` or a build (else missing types and
  `web/generated`).
- A branch's web app on the machine that serves it: build it (`bun run build`), then send `bin/shepherdr`'s
  `pack(<worktree>)` to `INSTALL_THERE` over `hc exec --on <machine> --stdin` (what `cmd_web_install_on` does from
  the installed copy). Browser pages can't use the local service on 127.0.0.1.
- `shepherdr-browser screenshot` takes an absolute path (a relative one lands in the repo). Headless agent-browser has no
  hover: restart its session with
  `--args "--blink-settings=primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4"`.
- Claude Code may log an agent's message only as a thinking block: replay a real log through `core/chat-log.js`
  before blaming the reader.
- A branch's web app with live data, the installed one untouched: `vite preview` of its build behind
  `tailscale serve --set-path`, proxying `/api` (changeOrigin, origin header) to the serving machine's `/shepherdr`
  (`shepherdr web status` says which). Put the Mac mini back on the release the same way from
  `~/.local/share/shepherdr`.
- The demo: `bun run build`, then `bun web/demo/serve.ts [port]` serves `web/dist` with a fictional day instead of
  the service, on 127.0.0.1 (7799 unless named). `?case=empty` and `?case=down` show "nothing yet" and a machine
  that can't be reached. Open an artifact with `?artifact=<id>`, a task with `?task=<id>`. Run it in the background,
  or it dies with the shell call. Its data is `web/demo/data.ts`: add a row there to screenshot a new state.
  `POST /demo/change` changes a row while a page is open (a shot's `change` step; serve.ts's head says how).
- Proof screenshots of the demo: never a script by hand; list named click paths and run `bun web/demo/shots.ts
  <list.json> --out <scratch>` (phone and desktop, light and dark each; `web/demo/shots.example.json`, docs/develop.md).
- A throwaway real service, with the real HOME: run `python3 test/throwaway.py service [--page <port2>]` in the
  background (a page on 127.0.0.1:<port2> after `bun run build`). It prints its port, token, data folder and the `hc`
  line for its core (its own runtime folder); SIGTERM or Ctrl-C ends its core, service and everything they started, and removes its folders and the core's
  `~/.local/state/herdr-core/<session>`. In a test: `with harness.Service() as s:` (docs/develop.md, "The test harness").
- A scratch repo for such a run needs a unique folder name: its task worktrees go under the real
  `~/.local/share/shepherdr/worktrees/<name>`. Remove that folder after.
- Two throwaway cores on one VM: `shepherdr-task --on <it>` installs its bundle into the real `~/.local/bin/shepherdr-task` unless
  `$SHEPHERDR_TASK_STORE/.remote/<machine>` already says `source`; write that first.
- A cross-machine send without ssh: two throwaway cores (`HC_SESSION=a`/`b`, clean `env -i`) and
  `hc machine add --via 'sh -c' --name vmb --session b` on a; the wrap only shows with a real agent (e.g.
  `claude --model haiku`) as the target.
- Web dictation on the dev VM: agent-browser's fake-mic flags don't apply; override
  `navigator.mediaDevices.getUserMedia` with an oscillator `MediaStreamDestination` via eval.
- Headless clipboard checks: agent-browser's `clipboard read` is blocked; focus a textarea and `press Control+v` to
  read what was copied. Phone long-press: CDP `Emulation.setTouchEmulationEnabled` + `Input.dispatchTouchEvent`.
- Another machine in shepherdr-task tests: run shepherdr-task as a subprocess with `SHEPHERDR_TASK_STORE=<tmp>` and a fake hc first on
  PATH (see AutomationFromAnotherMachine).
- Python tests: each `test/test_*.py` imports `home_guard` first (a throwaway HOME for the run; touching the real home
  fails the test). Run them with `discover -s test` or from `test/`; one class from `test/` with
  `cd test && python3 -m unittest test_task_<module>.ClassName` (from the repo root the module import fails).
- shepherdr-task tests that need a real task list on disk plus a faked `begin()`: reuse Scheduled's setUp/run_cmd/tick_at as class
  attributes (see DoubleStart) instead of subclassing, which reruns Scheduled's tests.
- Before-checks against main: `git archive origin/main | tar -x -C <scratch>`, copy the branch's new tests in, run there
  (installer: `SHEPHERDR_HANDED_OVER=1`; a git worktree of main fails, it's checked out in ~/dev/shepherdr). Patch new names
  with `mock.patch.object(..., create=True)` so the same test runs on both.
- Tests that run accept or merge with the real `finish()` must stub `github.live_agents` and `live_helpers` (hc is
  refused under test).
- Bun.spawn ignores a PATH changed inside a test: point the service at fakes with `SHEPHERDR_HC` /
  `SHEPHERDR_HERDR_ARTIFACT`.
- `bun test` from service/ alone skips bunfig's preload (2 false failures): run `bun test service core web` from the repo root.
- No ImageMagick or PIL on the dev VM: crop a picture with `bun web/demo/shots.ts --crop <picture>
  <x,y,width,height> --out <file.png>` (its own pixels). Stop a background server with
  `kill $(lsof -t -i:<port> -sTCP:LISTEN)`, never `pkill -f` on its path (it matches the calling shell).
- The app has no hover tooltips (`test/test_repo.py` checks); headless screenshots never show native `title=` ones.
- Before/after web screenshots: `git worktree add <scratch> <the other commit>`, build there too, and run one demo per
  build on different ports.
- Real Codex in a throwaway hc session: `env -i HOME PATH TERM HC_SESSION=x CODEX_HOME=<scratch with auth.json symlinked> hc run --bg ...`;
  shepherdr-task refuses hc when HC_SESSION is neither unset, `default` nor its own session: give it
  `SHEPHERDR_SESSION=x` too, or feed it saved `hc ls`/`hc get` JSON.
- Crash recovery for real: a throwaway core, `HC_SESSION=<name> hc ...` with `HC_TERMINAL_SOCKET` and Claude's
  `CLAUDE_*` env unset (`CLAUDE_CODE_CHILD_SESSION` turns off transcripts).
- Service code against a throwaway core: the service and shepherdr-task use the herdr-core session named by
  `SHEPHERDR_SESSION` (default `shepherdr`; `service/session.ts`, `shepherdr_task/base.py`), so set it to the throwaway
  name. Start that core from `env -i` or its agents inherit `CLAUDE_CODE_CHILD_SESSION` (no transcripts).
- A real `shepherdr-task switch` test without touching people's tasks: `SHEPHERDR_SESSION=<name>`,
  `SHEPHERDR_TASK_STORE=<tmp>`, a scratch git repo with `add --here` and `start --space <any>`, made under the test
  folder the agent's own configuration trusts beforehand (docs/specs/rebuild.md, "The runner (R)"); a trust prompt
  that appears anyway stops the test, and no agent answers it. Claude refuses a plain sleep, so give the brief a busy step.

## Other machines

- `shepherdr-task --on <machine>` copies its bundle there, and a hub (the Mac mini) copies it on: running a branch's
  shepherdr-task against other machines spreads that branch fleet-wide until the next update. Prefer local tests.
- shepherdr-task's scheduler re-execs itself within 15 s when its code changes. Its live code is either the zipapp
  `mods/tasks/bin/shepherdr-task` or the `shepherdr_task/` folder beside it (`zipfile.is_zipfile` says which).
- Reach map tests: `test/test_reach.py` puts logging fake ssh/tailscale/hc on PATH and runs the real probe; reuse it for
  anything that might contact other hosts.

## Plugins

- Every feature is a plugin: `web/plugins.json` lists them, each a `client.tsx` under `web/plugins/<name>/`, filling
  the places in `web/src/kernel.ts` (`Registry`). How to add one, and the switches: [docs/plugins.md](docs/plugins.md).
  `lib/addons.json` is only a marker 3.1's `shepherdr update` looks for.
- `bin/sync-shared` now only writes layout.py's paths into the one-file helpers (shepherdr-secret, shepherdr-artifact): edit
  `layout.py`, never a block.
- Plugin ids (`plugins_off` in the settings file), the settings file's keys, the Herdr mod's name `open-shepherdr`
  and its key are what people's state hangs on: change them with care and say so in your done summary.

## README

- `README.md` is the project's landing page, and its design is the human's. Never change its design, layout, structure,
  hero or length, in a release or any other task, without the human's explicit yes.
- Only fix facts that became false, in place, in the same voice. Detailed docs go in `docs/`, not the README.
- "The previous README" means the one on main just before (`git log main -- README.md`), never a tag's.

## Releases

- Never cut a new release (version bump, tag, GitHub release, publish) without asking the human first and getting a
  yes.
- Version bumps are patch only (2.0.0 → 2.0.1) unless the human explicitly asks for a minor or major one.
- A release starts only when main is green on GitHub, and runs the full suite itself (every check in
  [docs/develop.md](docs/develop.md)) before it ships.
- Never open an issue or a pull request in another project's repo (Herdr's core, Claude Code, anything): when
  something belongs elsewhere, tell the reporter where to report it.
- From SHEP-238: headless Chrome with flags shepherdr-browser ignores (e.g. --autoplay-policy=no-user-gesture-required, fake mic): run ~/.agent-browser/browsers/chrome-*/chrome --headless=new --use-mock-keychain --password-store=basic --user-data-dir=<scratch> --screenshot/--dump-dom directly.
- From SHEP-240: a second visible browser page on the dev VM: run ~/.agent-browser/browsers/chrome-*/chrome --headless=new --use-mock-keychain --password-store=basic --remote-debugging-port=<p> <url> in the background and screenshot over CDP (Page.captureScreenshot); shepherdr-browser's --headers don't reach WebSockets.
- From SHEP-258: Codex's model list comes from its own catalog: `npm i --prefix <scratch> @openai/codex@<ver>` and run its `codex debug models` to see a newer CLI's models and service_tiers without touching the installed one.
- From SHEP-259: Python's zipimport reopens a zipapp by path on every import: test a swap by starting the zipapp, replacing its file, then importing (test/test_zipapp_swap.py).
- From SHEP-263, changed by SHEP-292: a real service on a throwaway core keeps the real HOME and names its session with SHEPHERDR_SESSION (see Trying a change); without it the service attaches to Shepherdr's REAL session.

- Run `bun install` in a fresh worktree before `bun test core/`: core tests that import marked fail without it. (from SHEP-268)

- The dev VM's sh is busybox (/exe.dev/bin/sh): its lsof applet ignores a fake lsof on PATH, so test macOS lsof paths under bash. (from SHEP-267)

- Review card screenshots with real evidence: run shepherdr_task.proof.evidence on a scratch repo (mock artifacts_of) and dump the JSON to see what the card gets. (from SHEP-273)


- Fake a dropped herdr-core link: hc machine add --via <script> --session b on a throwaway core, make the script fail while a flag file exists, kill the core's `herdr-core connect` child; hc machine login only retries with a terminal (give it a pty). (from SHEP-276)

- shepherdr-task --detach/_job (actions as local jobs): test with TMPDIR=<scratch> and SHEPHERDR_TASK_ACTION_WAIT to keep job files and waits throwaway (see DetachedActions). (from SHEP-277)

- Real Codex versions for repros: `npm i --prefix <scratch> @openai/codex@<ver>`, then hc run it with env PATH=<scratch>/node_modules/.bin:<node dir>:$PATH (hc run children get a bare PATH and do not inherit the caller's). (from SHEP-278)

- shepherdr-task's typing() reads a worker's session log from its hc shepherdr.resume label (log key): fake it with a temp JSONL and patch news.screen_raw (see ReadyAndPrFlow). (from SHEP-283)

- The dev VM has a real hc in /usr/local/bin: a test whose fake hc cannot exec (no shebang) falls through to it if that folder is on PATH (Python's subprocess tries later PATH entries on ENOEXEC). (from SHEP-286)

- Codex sandbox repros without an agent: `codex sandbox -c sandbox_mode='"workspace-write"' [-c sandbox_workspace_write.writable_roots=[...]] -- <cmd>` runs a command in the same bwrap+seccomp a worker gets (unix socket connect is refused there). (from SHEP-285)

- Never pkill -f a pattern that appears in your own command line (e.g. a unittest name): it kills your shell; use TaskStop or kill by pid. (from SHEP-288)

- A real carry-over try: `env -i` with `SHEPHERDR_FROM_SESSION=<old> SHEPHERDR_SESSION=<new>` throwaway sessions and a fake `claude` script first on PATH as the agent; `hc server stop` both and rm their `~/.local/state/herdr-core/<name>` after. (from SHEP-295)

- Service children: spawn only via `service/spawn.ts` (Bun.spawn without env drops runtime process.env changes); `test/test_repo.py` enforces it. (from SHEP-294)

- The demo's `?case=more` adds a third warning: close the warnings line on `?case=normal`, then open `?case=more` to see it come back. (from SHEP-301)

- Touch `:active` in headless Chrome: CDP touch/tap gestures don't set `:active`; use mouse.down with `--blink-settings=primaryPointerType=4` to see pointer:coarse press styles. (from SHEP-303)

- A throwaway service's API from curl: `Authorization: Bearer $(cat <SHEPHERDR_DATA>/token)` plus `x-shepherdr: 1`; GET /api/state shows the spaces list. Publish proof artifacts from the worktree (cwd), not from a scratch folder, or they land in the scratch folder's store. (from SHEP-296)

- A send to a space by API on a throwaway service: POST /api/action `{type:"send", chat:"p:<space id>", text, cid}` through `web/demo/live.ts`; a new space's Claude Assistant must find its folder trusted beforehand in the agent's own configuration (a folder
  under the trusted test folder, docs/specs/rebuild.md, "The runner (R)"); a trust prompt that appears stops the test,
  and no agent answers it. (from SHEP-297)

- shepherdr-browser's headless Chrome reports prefers-reduced-motion: reduce by default: run `shepherdr-browser set media dark` before checking animations, `set media dark reduced-motion` for the reduced case. (from SHEP-304)

- To see a Claude Code at phone width on a throwaway session: keep `sleep 600 | script -q -c 'stty cols 45 rows 50; hc attach <t>' /dev/null` running in the background (hc takes the attached client's size). (from SHEP-306)

- A throwaway service serves `web/dist` from its own checkout (`live.ts` only proxies): for a before shot, swap in main's built `web/dist`; a `--init-script` that drops `{type:"chat"}` socket messages shows the label before a chat loads. (from SHEP-298)

- shepherdr-browser's tab may lack page focus (focus events don't fire, set viewport/screenshot lag or time out): for focus/keyboard repros drive your own headless Chrome over CDP (Emulation.setFocusEmulationEnabled, setTouchEmulationEnabled, setDeviceMetricsOverride to shrink the height). (from SHEP-308)

- A stale link ("a different core answers there") on throwaway cores: link a->b, then stop b, rm its core.json and start it again. (from SHEP-310)

- Android keyboard/edge colours can't be seen headless (they're the phone's window behind the page): check color-scheme, html background and the manifest colours over CDP instead; Emulation.setSafeAreaInsetsOverride emulates the gesture-bar inset. (from SHEP-311)

- Reproduce a lost send answer on a throwaway service: click Send, kill the `live.ts` proxy ~0.4 s later, restart the service, then reload the page (the outbox entry stays "sending"). (from SHEP-312)

- A public X/Twitter video (e.g. a product demo) downloads with yt-dlp in a scratch venv (`pip install yt-dlp`); ffmpeg tile/crop pulls frames to study an animation. (from SHEP-313)
