# Working on Shepherdr

This repo is a fork, dmalis/shepherdr: read [FORK.md](FORK.md) first, the fork's rules; it never loosens the ones
below. Claude Code has it loaded already: @FORK.md

How to run, build and lay out the code: [docs/develop.md](docs/develop.md).

## Nothing that risks a ban

Every task, whatever its size, checks before ready that its change can't get anyone's agent or provider account
banned (Claude Code and Anthropic, Codex and OpenAI, Cursor, Google, ElevenLabs, any agent Shepherdr runs). The bar
is strict: if the provider's own terms or docs don't explicitly allow it, or there's the slightest doubt, don't build
it, and say so in your summary.

- Never read plan usage, limits or credits, except through a provider's official, documented API with the person's
  own key (ElevenLabs). For Claude Code and Codex the app says where to look (`/usage`, `/status`).
- Never use an agent's stored sign-in, tokens or auth files, its private endpoints or Codex's App Server. Only run the
  official CLI with its documented commands and flags.
- Never drive an agent's own interface: no typing slash commands or keys that didn't come from the person, no
  stepping through its menus from screen reads, no auto-answering its trust, permission or sign-in prompts, no
  interrupting its turns on your own. Change model, effort, speed or permissions by restarting with documented flags.
- Never edit an agent's own config or settings files (`~/.claude`, `~/.claude.json`, `~/.codex`).
- No sharing, pooling or rotating accounts across people or machines, and no retrying on another agent after a
  quota refusal.
- Use herdr-core for terminals, sessions, starts, keys and screens; don't build a second way.
- A change that touches any of this updates the dated table in [docs/agents-and-terms.md](docs/agents-and-terms.md).

## Built to last

A task is done when the next change in its area is no harder than this one was, not only when it works.

- Before you write, find the code that already owns the concern and change it there. Say in your pull request which
  module that is and what its interface is now. FORK.md: "One module per shared concern".
- One word per thing. People's words are in templates/assistant.md ("The person's words") and docs/develop.md's
  Rules, the destination's in VISION.md's Words. Code, tests and specs use the same word as the screen where they
  can. A new thing gets its word in the spec before any code, and the pull request names it.
- Tests go through a module's interface and say what a person or a caller gets. The expected value never comes
  from the code under test. A test that breaks when the inside is rewritten and the behaviour is the same is in the
  wrong place.
- A lesson becomes a check. When a review, the person or a bug shows the same kind of mistake twice, add a rule to
  `test/test_repo.py` or a type that makes it impossible. Add a line to this file only when no check can hold it.
- A choice that is hard to undo and would surprise the next agent gets two lines where that agent will read them,
  the area's spec in `fork/specs/` or a comment at the code: what was chosen, what was turned down, and why.
- What you saw that should change but is outside your task goes on your hand-in as a follow-up, named by file. It
  never rides along in this change.

## Tests

- Never stop, restart, update or reconfigure the live herdr-core or Shepherdr on this machine (no `hc server
  stop|restart`, `hc update`, systemctl, pkill or kill on them, no install or update over the live binaries). A task's
  terminal has HC_SESSION=shepherdr, the live session, and an `export HC_SESSION=...` is gone by the next shell call:
  name the throwaway session on every command (`HC_SESSION=<throwaway> hc ...`) and use a throwaway HOME (SHEP-323;
  `shepherdr_task/guard.py` refuses the rest from a task's terminal). `SHEPHERDR_REAL_CORE=1` runs `test/test_guard.py`'s
  real throwaway-core repro. To see whether a throwaway core stopped, look at its socket: `hc server status` starts a
  stopped one.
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
  `test/test_repo.py`, shepherdr-task's in `test/test_shepherdr_task.py`. shepherdr-task's can use a real throwaway git repo
  (tempfile) for git logic and mock only hc and gh.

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
  `cd test && python3 -m unittest test_shepherdr_task.ClassName` (from the repo root the module import fails).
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
  `SHEPHERDR_TASK_STORE=<tmp>`, a scratch git repo with `add --here` and `start --space <any>`; answer the trust prompt with
  `hc keys <t> down enter`. Claude refuses a plain sleep, so give the brief a busy step.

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
- From SHEP-258: Codex's model list comes from its own catalog: npm i --prefix <scratch> @openai/codex@<ver> and run its codex debug models to see a newer CLI's models and service_tiers without touching the installed one.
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

- A send to a space by API on a throwaway service: POST /api/action `{type:"send", chat:"p:<space id>", text, cid}` through `web/demo/live.ts`; a new space's Claude Assistant waits on "trust this folder" (`hc keys <t> down enter`). (from SHEP-297)

- shepherdr-browser's headless Chrome reports prefers-reduced-motion: reduce by default: run `shepherdr-browser set media dark` before checking animations, `set media dark reduced-motion` for the reduced case. (from SHEP-304)

- To see a Claude Code at phone width on a throwaway session: keep `sleep 600 | script -q -c 'stty cols 45 rows 50; hc attach <t>' /dev/null` running in the background (hc takes the attached client's size). (from SHEP-306)

- A throwaway service serves `web/dist` from its own checkout (`live.ts` only proxies): for a before shot, swap in main's built `web/dist`; a `--init-script` that drops `{type:"chat"}` socket messages shows the label before a chat loads. (from SHEP-298)

- shepherdr-browser's tab may lack page focus (focus events don't fire, set viewport/screenshot lag or time out): for focus/keyboard repros drive your own headless Chrome over CDP (Emulation.setFocusEmulationEnabled, setTouchEmulationEnabled, setDeviceMetricsOverride to shrink the height). (from SHEP-308)

- A stale link ("a different core answers there") on throwaway cores: link a->b, then stop b, rm its core.json and start it again. (from SHEP-310)

- Android keyboard/edge colours can't be seen headless (they're the phone's window behind the page): check color-scheme, html background and the manifest colours over CDP instead; Emulation.setSafeAreaInsetsOverride emulates the gesture-bar inset. (from SHEP-311)

- Reproduce a lost send answer on a throwaway service: click Send, kill the `live.ts` proxy ~0.4 s later, restart the service, then reload the page (the outbox entry stays "sending"). (from SHEP-312)

- A public X/Twitter video (e.g. a product demo) downloads with yt-dlp in a scratch venv (`pip install yt-dlp`); ffmpeg tile/crop pulls frames to study an animation. (from SHEP-313)
