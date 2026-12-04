# The core rebuild: one plan, layer by layer

**What this is:** the one plan the core rebuild follows, from its base to its top. It says which layer comes when,
what each builds and deletes, what each must take in, how each is proven, which model builds it and with how many
review rounds. It is written so that a builder who reads only this file, its layer's issue and the design specs it
points to knows what to do. Part of #850. This file changes no code.

**It is the one order.** communication.md's "Build order", deep-modules.md's "Top recommendation and order" and
agentic.md's "The order" point here. They keep what each module is and why its steps come in their order inside
it; when each step is built, and in which layer, is here.

**It builds on these and never re-argues them:**

- **The developer's decisions,** the comments on #774 (the walkthrough's 12, the cutover, the finish line, the cheap
  end-to-end run, safe rebuilding, agents and providers, how the rebuild goes, the gaps). They win over any spec
  text. [Conflicts settled](#conflicts-settled) lists each place a spec said otherwise.
- **The design:** [communication.md](communication.md) (Delivery, Agent state, the protocol, how Shepherdr reacts),
  [deep-modules.md](deep-modules.md) (Needs, the Review ledger, the gates, Effective settings, the two ports),
  [agentic.md](agentic.md) (asks between projects, every setting by talking), [`protocol/`](../../protocol/README.md).
- **The promises:** [VISION.md](../../VISION.md).

**Contents**

- [1. The aim](#1-the-aim), then [the words](#the-words) and [the stack](#the-stack): who owns state, the web
  app, Bun and the service's libraries, the contract's tooling, dependencies, storage, and which way the core is
  rebuilt
- [2. The layers, in order](#2-the-layers-in-order): the whole product base to top with a verdict per area, the table, why this order, where each module's steps land,
  the runner (R), a full section for each foundation layer (1 to 12), and one short paragraph for each layer above it
- [3. Every open issue in "4 · Core rebuild", placed](#3-every-open-issue-placed)
- [4. The system: one layer's loop](#4-the-system-one-layers-loop), and [proving it in Insiders](#proving-it-in-insiders)
- [5. The foundation checkpoint](#5-the-foundation-checkpoint)
- [6. Agnostic and agentic, made concrete](#6-agnostic-and-agentic-made-concrete)
- [Conflicts settled](#conflicts-settled), [Not proven here](#not-proven-here)

## 1. The aim

The developer's direction (#850, 2026-12-01): Shepherdr is a standalone product, the developer's software factory.
They own it, the Assistant runs it like a CEO, workers build, reviewers check. Its core must be:

| Aim | In the developer's words | The layers that carry it |
|---|---|---|
| **Reliable** | Nothing lost, nothing stuck unseen, red dots "whenever I'm needed and not before" | The task store (5) and the outbox (7) lose nothing; Agent state (6) and the sweep (10) leave nothing stuck unseen; Needs (3a, 9, 10) makes the red dot exact; install health (4) and Stable keep daily work safe |
| **Agnostic** | Of coding agents and providers (Claude Code and Codex today; more CLIs, direct model calls, providers such as DeepSeek later), and of roles (researcher, advisor, judge later) | The contract (2) makes a role a file; harness adapters (6) make a harness one adapter; the two ports (3b) and the store's port (5) put every outside thing behind one seam. [Part 6](#6-agnostic-and-agentic-made-concrete) has the recipes |
| **Customizable** | Switches, plugins, scripts and project files make it the developer's own | The settings declaration (3c) makes a switch one row; the gates (8, 13, 15) read every decision from switches; Settings' write side (17) |
| **Agentic** | Settings changed by talking; an agent's proposal shown for Approve / Deny / Don't ask again; each undoable | Settings' write side and its travel (17); asks between projects (16); the typed acts every agent speaks (2, 9) |
| **Consistent** | One typed vocabulary between all agents, one module per concern, one way to do each thing | The contract (2); one owner of state (5b, [The stack](#the-stack)); one module per concern with its guard test in every layer; the old paths deleted per layer and the last ones in 18 |

**The method** (#850 and the developer's "how the rebuild goes", #774): the strangler fig. Today's behaviour is
pinned by tests and measured first (layer 1). Communication comes first, then each layer on the one below. Each
layer is designed, its design reviewed by Codex, built beside the old code, proven, switched over, and the old code
deleted. The code only gets smaller. Each merge is proven in Insiders on a test project while daily work runs on
Stable (#848). After the
foundation the developer uses it for some weeks and decides on the rest. No from-scratch rewrite is planned.

**The finish line** (#774, the developer's, both must hold): measured against layer 1's baseline, a change shows on
screen within 250 ms (p95), the end-to-end run loses or doubles no message, a red dot shows only when the developer
is needed, and a task costs fewer agent turns and tokens than today; and a week of the developer's daily use, where
"anything that feels wrong while the numbers pass becomes a new target, not a footnote".

## The words

The design specs' words hold (communication.md's and deep-modules.md's "The words", codebase-design's module,
interface, seam, adapter, depth). This plan adds:

- **Layer:** one step of the rebuild, one issue, built as one or more pull requests in order. Numbered by its place
  in this plan (layer 1 to 18). Its issue's title carries the same number.
- **Port:** a seam where something outside Shepherdr plugs in: a harness, a provider, storage, herdr-core, GitHub,
  the page. A port has two adapters at least (the real one and an in-memory one for tests), so it is a real seam.
- **Foundation:** layers 1 to 12, everything the promises of messages, needs and stalls rest on, and the page that
  shows them ([Part 5](#5-the-foundation-checkpoint)).
- **Stable, Insiders:** the two installs side by side on one machine (#848), built in two phases. **Phase 1**, the
  precondition: one product root for all of Shepherdr's paths, and an Insiders on the Linux dev machine that
  installs every merge and runs the notes app. **Phase 2**, designed after the storage layer (layer 5): moving
  Shepherdr's own project into Insiders, promote (Stable moves up) and rollback across channels. Until phase 2,
  Stable is today's install and runs all of the developer's projects, this one among them. The Mac stays on Stable.
- **Design note:** a layer's own detailed design, written and reviewed by Codex before its code
  ([Part 4](#4-the-system-one-layers-loop)).
- **Switch-over:** turning a layer's new path on in Insiders, after which its old path is deleted.
- **Cheap end-to-end run:** the end-to-end runner (`run.py` in the e2e folder) on a throwaway copy with the cheapest models that still exercise the flow,
  the scenarios the layer touches plus one smoke run, its token cost beside its verdict (#774, 2026-12-01). It runs
  only for a layer that changes what runs.
- **Ratchet:** the counts of code lines and duplicated lines, per tree, that may only go down from layer 1's count.
- **The owner:** the one long-running process on a machine that writes its state (the task store, the conversation
  store, Needs, settings) and serves it to the CLI and the service over a local API ([The stack](#the-stack)).

## The stack

The developer's direction (2026-12-01): always the industry standard and mature libraries. Each choice below says
what the industry does, what fits a tool one developer runs on a few machines, and what moving costs. The layers
below build to it. Four library researches (storage, the service and protocol, the task tool and the web app,
every other dependency; 2026-12-01) are folded in below; where this plan disagrees with one, it says why. Versions
named are the ones current on that day: a layer's design note checks them again.

The core is rebuilt in place through the foundation, and a fresh core is decided at the checkpoint (the developer,
2026-12-01): [Which way the core is rebuilt](#which-way-the-core-is-rebuilt) says what that holds and changes.

### Where state lives, and who owns it

**Today** two programs in two languages read and write the same files: the Python engine (`shepherdr_task`, about
57,000 lines: the scheduler and every `shepherdr-task` command) and the TypeScript service (about 70,000 lines with
the web app; `service/settings.ts`, `sync.ts`, `asks.ts`, `alert-ledger.ts` and others write state too). Each
command starts cold and rebuilds what it needs from the files: `shepherdr-task` starts in 0.2 s and `list` takes
0.9 s (measured 2026-12-01). The costs show in the specs: "task list busy" 94 times, writes that skip the lock
(#734), a second settings writer, and a "TypeScript twin" of every rule the page needs (`effective`, `deliver`,
Needs).

**What the industry does:** one long-running process owns the state, and every other program is its client over a
local API. The Docker CLI talks to `dockerd` over its REST API on a Unix socket
([Docker architecture](https://docs.docker.com/get-started/docker-overview/#docker-architecture)); in Kubernetes
only the API server touches etcd, and `kubectl` and every controller go through it
([Kubernetes components](https://kubernetes.io/docs/concepts/overview/components/)); the `tailscale` CLI drives
`tailscaled` through its LocalAPI on a socket ([Tailscale CLI](https://tailscale.com/docs/reference/tailscale-cli));
`systemctl` asks systemd over D-Bus. Git is the known exception, files and lock files with no daemon, and it works
because each command is short and one program in one language owns the format.

**Decided: one owner, in Python.** The scheduler, already long-running on every machine that runs tasks, grows into
**the owner**: the one process that writes the task store, the conversation store,
Needs and settings, and serves a local API (JSON over HTTP on a Unix socket in the state folder, as Docker and
Tailscale do; the standard library's `asyncio` server, so the zipapp stays dependency-free). The `shepherdr-task`
CLI becomes its thin client. The service becomes the web adapter: HTTP, the WebSocket, the page's files, sign-in
and push; it asks the owner for writes and subscribes to its change feed, and keeps only its own web state (its
token, push subscriptions, media).

- **Why Python, not TypeScript:** the decisions already live in Python (the gates, the review ledger, landing, the
  scheduler), the specs already make Python the one writer of the conversation store and settings, and Python
  runs on every machine with nothing to install (`install.sh` needs only `python3`). An owner in TypeScript would
  mean porting 57,000 lines: the rewrite the developer ruled out. The web app stays TypeScript, as every browser
  page must. One language owns state; one language draws it.
- **What it fits:** one owner per machine, small data (hundreds of tasks), a socket only that user can open. Reads
  come from memory, so `list` stops rebuilding from files; a thin client imports almost nothing, so a command
  starts in well under 0.2 s (layer 1 measures both; the owner's design note sets the targets).
- **Sandboxed agents:** Codex workers already run their `shepherdr-task` commands escalated, outside the sandbox
  (`launch.py`, `OWN`), so they reach the socket; reviewers run none. Nothing new is loosened.
- **Who keeps it running: herdr-core, as for the scheduler today,** on every machine, platform and channel: one
  supervisor everywhere. herdr-core keeps it as the `shepherdr-automations` terminal in the channel's own session
  (`hc run --keep`). `shepherdr-task scheduler --ensure` starts it, and from 5b it always does wherever Shepherdr is
  installed: today's "nothing at work here, no scheduler needed" exit goes, since the owner holds state whether or
  not work runs. `--keep` never re-runs a lost program (it leaves a shell), so **one rule:** every `shepherdr-task`
  call runs `--ensure` first (the client path), and so does a per-user timer each minute where a user manager
  exists (a systemd user timer, a launchd agent's `StartInterval`), set up by every install, a task-only machine's
  copied tools included. `--ensure` starts nothing while a rollback's fence is up
  ([Which way](#which-way-the-core-is-rebuilt)). How the owner starts with no user manager and no CLI traffic, and
  how starts and the fence are ordered, are 5b's must-adds, settled in its design note. herdr-core stays the one
  place the owner runs, and itself stays under the channel's own supervision, which channels.md owns. Turned
  down: running the owner under systemd or launchd, which would give it two supervisors on a serving machine.
- **When the owner is down:** herdr-core starts it again, and install health (layer 4) checks it. Reads fall back to
  the files, read-only (as reads take no lock today); a write is refused with words, never done around the owner.
  A down owner is visible, which two writers racing never were.
- **Cost of moving:** spread over the layers below, module by module, each behind its interface. The local API is
  the command table layer 3b makes; each layer's module moves its writes into the owner when it is rebuilt; the
  TypeScript twins are never built. The owner is a single point of failure, paid for with supervision and the
  read-only fallback.
- **Turned down:** keep both writers and harden the locks (git's model: fixes the races but keeps every rule twice,
  in two languages); a broker or database server (more to install and run than a few machines need); the owner in
  the Bun service, which the task tool's research recommends (keep Python now, then move shared operations to one
  Bun owner in slices). **Where this plan disagrees, and why:** tasks run on machines that have no Shepherdr
  service; only the serving machine runs Bun, while every task machine runs the zipapp, reached by `--on` through
  herdr-core. The owner must live where the work runs, so it is the scheduler there. The research's own steps (a
  versioned task API on the Python implementation first, one writer per record throughout, mixed-version and
  disconnected tests, `--on` kept) are this plan's 3b and 5b. Moving the owner to Bun later stays possible behind
  that API: that is way B, decided at the checkpoint by [its conditions](#5-the-foundation-checkpoint),
  which ask a Bun slice to prove exactly this remote use.
- **The CLI stays Python** (`argparse`, the zipapp, standard `json`), as the research recommends: the command surface
  is established, older remote copies' argument errors already mean something, and the zipapp has no dependencies.
  A Bun-compiled client is turned down until every task machine has a compatible owner and its size and cold start
  beat the 0.2 s baseline. `uv` is for contributors' and CI's environments only, never the fleet's install.

How it moves, step by step:

| Layer | The owner gains |
|---|---|
| 3b | The command table the local API will serve, and the two ports (herdr-core, GitHub) it takes as arguments |
| 3c | `effective` in Python only; the page reads it through `config --json`, never a TypeScript twin |
| 5 | **The owner and its local API** (5b, after the store): the task store's one writer runs in it; `list`, `show` and `status` answer from memory; the CLI's task commands call it, with the read-only fallback |
| 7 | The conversation store's one writer; the service reads through the owner, or read-only with `bun:sqlite` if [the bridge rule](#the-bridge-rule) says so |
| 9, 10 | `deliver`, `settle` and Needs' writes; the CLI's send commands call the owner |
| 12 | The service's sends call the owner's `deliver`; the page's revisioned patches come from its change feed |
| 17 | Settings' one writer, `setting` commands, the change record |
| 18 | The last direct state write outside the owner goes; a guard test in `test/test_repo.py` fails on any (no service file and no CLI command writes the stores) |

### The web app

- **Keep React and Vite.** Both are the industry's default for a single-page app (React 19, Vite 8 here); nothing
  is gained by moving.
- **Headless primitives for dialogs, menus and popovers: Base UI,** inside `web/src/overlay.tsx`, one menu or
  dialog at a time, when the page layer (12) is rebuilt. Today about 15 dialogs and menus are hand-built across 16
  files, each with its own focus, Escape and outside-click handling. A headless library gives the
  [WAI-ARIA patterns](https://www.w3.org/WAI/ARIA/apg/patterns/), focus management, dismissal, keyboard navigation
  and positioning with no styles of its own, so `web/src/ds.css` and docs/design.md's tokens stay, and the overlay's
  interface and phone sheets stay as they are. Base UI comes from former Radix, Material UI and Floating UI
  contributors, is the most installed of the group (1.9 in October 2026, about 29M weekly downloads), and shadcn/ui
  made it its default in July 2026 ([Base UI](https://base-ui.com/react/overview/about),
  [shadcn changelog](https://ui.shadcn.com/docs/changelog/2026-07-base-ui-default)). This follows the web research;
  an earlier draft of this plan picked React Aria Components, which stays the runner-up for accessible collections
  and internationalized controls should the page need them. Radix (WorkOS) has the longest history but slower
  maintenance. The first migration proves nested Escape, focus return and touch; layer 12's design note checks the
  bundle budget in docs/design.md.
- **Kept, each with its reason** (the web research): the page's own WebSocket store on `useSyncExternalStore`
  (it already owns snapshots, reconnect, last-known state and the outbox; Zustand or TanStack Query would carry the
  same delivery rules, and Query is for a discrete HTTP feature that needs caching); Marked with DOMPurify for
  Markdown (a unified/remark switch would redo task links, tables and the render cache); the History API for
  navigation while the app is one shell (React Router's declarative mode if independent pages grow); xterm.js with
  its Unicode 11 add-on (what VS Code uses); noVNC for the desktop. No sync engine (Electric, PowerSync): nobody
  edits replicated data offline.
- **Added where measured:** TanStack Virtual, piloted on a long task list against a measured render cost (chat
  stays paged: variable heights, prepending and jumps make it costly); Lucide for new general icons, through the
  existing `<I>` interface, product symbols kept in the registry.
- **shadcn/ui and Tailwind: not adopted.** shadcn copies pre-styled components into a project and styles them with
  Tailwind classes ([shadcn/ui](https://ui.shadcn.com/docs)); Shepherdr has its own design system, tokens and
  `test/test_design.py` counts, so adopting it would restyle every screen for no gain to the developer. Its
  pattern (own the component code, a headless library underneath) is the one followed.
- **Cost of moving:** per component in layer 12, each replaced through its interface with its tests; the page
  shrinks by the hand-built focus and dismiss code.

### Bun or Node for the service

- **The industry's standard server runtime is Node** (its LTS lines). Bun is younger, MIT-licensed, and since
  December 2025 owned by Anthropic, which builds Claude Code on it and keeps it open source
  ([Bun joins Anthropic](https://bun.com/blog/bun-joins-anthropic)).
- **Decided: keep Bun.** It runs TypeScript with no build step and brings the test runner, bundler and SQLite
  driver the repo uses; the installer already installs it. Moving would touch about 230 Bun-specific calls in 21
  service files (`Bun.spawn`, `Bun.serve`, `Bun.sleep`, `Bun.file`) and every `bun test` file, for no gain the
  developer would see.
- **Keeping the move cheap:** with one owner, the service shrinks to the web adapter, so less depends on the
  runtime. New code uses web-standard APIs (`Request`, `Response`, `WebSocket`, `fetch`) and spawns only through
  `service/spawn.ts`, so a move to Node, if Bun ever fails us, is one adapter and a test runner. The MCP bundle
  already builds for Node.
- **The service's libraries** (the service research): keep native `Bun.serve` and move ordinary routes into its
  route handlers as the web adapter shrinks, the gate first (Hono, the established Fetch router on Bun, if
  middleware composition ever earns its keep; Express and Elysia turned down for the binary relays and the gate).
  **Pino** for the service's structured logs (JSON to stdout, child context, redaction; what Fastify uses). Keep
  systemd and launchd as the service's supervisors, `service/spawn.ts` for children, parent-folder `fs.watch` with revision
  reconciliation (Chokidar only for recursive trees), and native timers (the durable schedules stay in Python).
  **Playwright Test** joins `bun test` as a small CI job (Chromium and WebKit) for reconnect, stale cursor and lost
  answer flows, on the `playwright-core` family the demo already uses.

### The contract's tooling

The service research, taken whole:
- **JSON Schema stays the contract's source** (draft-07, as layer 2 wrote it, with `$ref`, `if`/`then` and
  `date-time`). Code-first validators (Zod, Valibot, ArkType) are turned down: two languages read the contract, and
  their importers drop conditionals.
- **Validators read the schema:** **Ajv** on Bun and the page (a local schema registry; coercion, defaults and
  property removal off; standalone output where the browser validates), replacing the hand-written TypeScript
  checker behind its interface (`schemaErrors`). In Python, the official `jsonschema` is the reference in CI, and
  **`fastjsonschema`** compiled at build time is evaluated for the zipapp (pure Python; its exception classes shipped
  pinned inside), since `jsonschema`'s native dependency would break a dependency-free zipapp. The Python checker
  stays behind `schema_errors` until both engines match on the fixtures and the official draft-07 test suite,
  refusal order and length diagnostics included, and the zipapp's cold start is measured. TypeBox is the credible
  alternative to Ajv.
- **Generation:** keep `bin/protocol-gen` (closed sets, packaged data, the drift check). Full payload types, when a
  caller needs them: json-schema-to-typescript, and datamodel-code-generator for Python `TypedDict`s, each piloted
  on one record. The WebSocket's AsyncAPI 3.1 document is validated by the official AsyncAPI parser in CI; its
  generators are turned down (Modelina stops at 3.0, the Python template is archived).

### Dependencies

The dependency research found the stack sound: 17 direct packages, a shipped Python that is standard library only.
**Verdict: keep,** with these changes:
- **Now, as an ordinary fix, not a layer:** Bun 1.4.5 with its types, the installer aligned with CI (networking
  fixes after CI's pin), and DOMPurify 3.5.0 with Marked 18.4 (a security release), each with its own checks. The
  Assistant files them.
- **Layer 1, beside the ratchet:** Renovate for grouped weekly updates and immediate security ones; `bun audit` and
  OSV-Scanner on the lockfile in CI and on a schedule; Actions pinned to full commit SHAs; the unversioned Bun
  bootstrap replaced by a verified release; an SPDX inventory and notices.
- **Layer 4, operations:** remove the artifact screenshot retry that turns off Chrome's sandbox, and the PipeWire
  probes nothing calls; move `emojibase-data` to an explicit refresh command; raise the Python floor from 3.8 to
  3.11 after checking the fleet.
- **Kept on their vendors' tracks,** with compatibility tests at the harness adapters (layer 6): herdr-core, Claude
  Code and Codex, git, `gh`, OpenSSH, Tailscale, agent-browser and agent-desktop. TypeScript 7 is a migration of its
  own outside the rebuild (the repo's `baseUrl` and mixed JS/TS checks).

### Storage

- **The conversation store: SQLite,** as communication.md chose, through Python's standard `sqlite3`, written only by
  the owner. It is the industry's standard embedded database for local application state
  ([Appropriate uses for SQLite](https://www.sqlite.org/whentouse.html)); one writer is exactly its strength. The
  service reads it only as the bridge rule below allows: read-only, never writing.

#### The bridge rule

communication.md's rule stands, measured the same way each time: **the service reaches the store through Python;
if that path's p95 from commit to render is over 250 ms, the service reads the database directly, read-only with
`bun:sqlite`, and Python stays the one writer.** Bun never writes, under either way.
- **Layer 1** measures today's bridge, a fresh `shepherdr-task` process, and writes the verdict down.
- **Layer 5b** makes the bridge a call to the running owner instead of a fresh process; layer 1's flows show the
  difference.
- **Layers 7 and 12** measure the real flow again, on whichever bridge is then live, and apply the same rule. A
  direct reader is the second way communication.md describes (its schema-version check, its fallback to the
  bridge), not a second writer, so one owner still holds.

How the database is run (the storage research):
- **One transaction** holds the conversation, its Needs rows, envelopes, recipient marks and change pointers; the
  wake goes out after commit, and a missed wake is caught up from the cursor. communication.md's cap (7 days or
  100,000 rows) and snapshot reset for an expired cursor stay.
- **Rollback journal first,** with `synchronous=EXTRA`, short transactions and a bounded busy timeout. **WAL** only
  when readers measurably wait on the writer, and then only on an SQLite with the WAL-reset fix (3.51.3 or later, or
  a documented backport) in every runtime that opens the file, `bun:sqlite` on macOS included (it uses the system's),
  with `synchronous=FULL`.
- **Migrations:** ordered, reviewed SQL files shipped in the zipapp, applied by one Python migrator, each with its
  `PRAGMA user_version` in the same transaction; foreign keys on per connection; unique operation ids where they
  give idempotency; upgrade tests from old fixtures, an interrupted import among them; statements kept to the oldest
  supported SQLite. Drizzle and Kysely are turned down: they pay off when TypeScript owns the schema, and here it
  never writes.
- **Where it lives and how it is saved:** local disks only, never a network mount or a synced folder (SQLite's
  locking and a journal copied apart both break it). Backups by `Connection.backup()` or `VACUUM INTO`, the
  finished snapshot then copied; restore and the readers' reset are tested (layers 5b and 7).
- **Turned down as stores:** LMDB (the project would own indexes and queries), libSQL or Turso (replication would
  change who owns which machine's records; records cross machines over herdr-core), DuckDB (analytics, one writer
  process), a database server (PostgreSQL and the like: a service to install and run on every machine).

The other stores:
- **The task store: JSON files under one writer** (layer 5), human-readable and already migrated twice. The storage
  research agrees for the first cutover: atomic replacement already gives readers a whole list, and saves are
  confirmed with a revision. Layer 1 measures cold reads, one-task saves and the scheduler's contention on the
  largest list (8.7 MB today). If they still dominate after reading only the fields callers need, tasks and schedules
  move **together** into an SQLite database on each owning machine (a row per task or schedule, indexed for lists and
  due work, irregular details as JSON text, a schedule's cursor, run and new task in one commit), imported by stable
  ids with numbering kept, the old files kept as the import snapshot and an export for rollback. That is a
  checkpoint choice made on the numbers, not before.
- **Settings: a JSON file the person can read, its checksum and rotating backups, plus the JSON Lines change
  record** (agentic.md): the format editors, VS Code among them, use for settings, written only by the owner. No
  format move. The value, its revision, the undo record and the pending Delivery notice are one recoverable save:
  a crash can land between two file replacements, so layer 17 writes the journal's recovery rule down and tests it.
- **JSON as it stays:** each language's built-in codec (Bun's `JSON`, Python's `json`), records checked before
  commit; UTF-8, no non-finite numbers, duplicate keys refused, integers past JavaScript's safe range as strings; the
  temporary file on the same filesystem, with the file and its folder synced for a confirmed save; JSON Lines for
  exports and diagnostics, bounded lines, a partial last line recovered. orjson, msgspec and simdjson are turned
  down until a profile shows decoding is the cost: each adds native builds per machine.

### Which way the core is rebuilt

**Decided (the developer, 2026-12-01, #850): in place through the foundation, then decide.** Three ways were
compared, Codex independently and with sources, against the five ways rewrites fail (lost knowledge, no working
product meanwhile, the second-system trap, a big-bang switch-over, rewriting without a spec):
- **A, in place** (this plan): each layer pins the old behaviour, builds its module beside the old code behind its
  interface, switches over and deletes the old path (the strangler fig). The lowest exposure on all five; about 180
  to 330 agent hours for the whole product.
- **B, a fresh core:** one new Bun service that replaces both the Python task tool and today's service, the web app
  kept. About 300 to 560 agent hours.
- **C, a full rewrite** from an empty folder. About 500 to 900 agent hours. Considered only if a concrete product
  need makes the current web and plugin design uneconomic.

**Under either way, throughout:**
- **One writer per record.** No record ever has two writers, not even for a layer's switch-over: a switch moves
  the writer, it never adds one.
- **A rollback is proven after the new owner has accepted writes.** An install tag restores only code. So every
  layer that changes a store's layout ships, in the same pull request, **a down step** to the layout the previous
  tag reads, and the install step's rollback by install tag runs the down steps before it switches the tag (layer
  5, the first to change a layout, wires that call; a rollback across channels is phase 2's). A rollback with down
  steps:
  1. **Fences, then stops every writer, never trusting it to stop:** the `rollback` mark goes into the state folder
     first, so no `--ensure` (a client's or the timer's) starts the owner again, and it holds through recovery.
     Then the install step stops the channel's service and owner (the scheduler before 5b) and waits for their
     processes to exit. The CLI reads the mark under each store's lock and refuses any agent command still
     running with words. The first
     layout change (layer 5) is installed the same way, every writer of the previous tag stopped first, so no
     writer that never knew the mark is left running.
  2. **Stages:** each down step writes its converted store beside the live one, and the target tag's own reader
     opens the staged copy and counts its records; the counts and a checksum must match the live store's.
  3. **Journals each swap before it happens:** "swap <store>, staged checksum <c>" is written to a journal in the
     state folder and synced before the rename, and "swapped <store>" after it. Only after the last swap does the
     tag change and the mark lift.
  4. **After a crash,** the journal names the swap that was intended and the checksum at the store's path says
     whether it happened, so recovery never guesses. It finishes the rollback (or undoes it, if no store was
     swapped yet) before any writer starts, then opens every recovered store with the target tag's reader and
     checks its counts and checksum before the mark lifts.

  A layout with no down step can't be rolled back past, and the rollback says so before it fences anything. Each
  layer that moves a writer rehearses this on a populated throwaway copy, a crash between two stores' switches
  among the cases; the checkpoint rehearses it once on the exact tag Stable gets.

**What holds if the checkpoint picks B:** layers 1 to 12 are built and kept either way. Their flows, contract,
module interfaces and proofs are what B's first slice is checked against. B is decided at
[the checkpoint](#5-the-foundation-checkpoint), by the conditions written there; if it is chosen, the
checkpoint's design note says how layers 13 to 19 change: each is built in the Bun owner instead of Python, the CLI
becomes that owner's thin client, and layer 18 deletes the Python engine (marked **Which way:** there). Their
must-adds stay as their issues list them.

## 2. The layers, in order

### The whole product, base to top

The rebuild goes through the whole product, not only the communication core (the developer, 2026-12-01). Each
area gets a verdict: **rebuild**, and in which layer, or **keep**, because it already meets the standard, with the
proof. Keep is a decision, never a default: each keep names what shows it holds, and a keep whose proof fails turns
into a rebuild in the layer named. Areas above the foundation stay short here and get their own design note when
their turn comes ([Part 4](#4-the-system-one-layers-loop)).

| Area, base first | Verdict | Why, and the proof | Layers |
|---|---|---|---|
| **Runtime and dependencies** | Keep the runtimes: Python with the standard library only for the engine and installer, Bun for the service ([The stack](#bun-or-node-for-the-service)), React and Vite for the page, herdr-core for terminals and agents. Rebuild the dependency rules | Python runs on every machine with nothing to install; the zipapp ships as one file. herdr-core already reports status, events, prompts and machines (deep-modules.md, "What herdr-core already offers"); layer 6 records each harness's signals on it. The npm dependencies are few and pinned exactly. What is rebuilt: one written rule for adding a dependency (mature, maintained, its security record read, pinned) and the Python floor, both set from the library research | 1 (the rule, the ratchet), Stack |
| **Storage** | Rebuild | Three writers race on JSON files, archived rows stay live (#821), a rename hides tasks, settings have two writers ([The stack](#where-state-lives-and-who-owns-it)) | 5, 7, 17 |
| **Processes** | Rebuild | Two long-running programs in two languages write the same state; each CLI call starts cold (0.2 s, `list` 0.9 s). One owner, kept running by herdr-core as the scheduler is today | 5b, 4 |
| **Harness adapters** | Rebuild | Ten agent predicates in six files, screen reads where herdr-core reports status, reviewer timers | 6 |
| **The protocol and delivery** | Rebuild | Messages are untyped prose, "Delivered" is not evidence, the tick drives sends | 2, 7, 9, 10, 16 |
| **Modules:** Needs, tasks, reviews, landing, settings, schedules | Rebuild, one module each | deep-modules.md's twelve candidates: decisions copied across files, the same question answered in several places. Schedules: `automations.py`, `tick.py` and `schedule_gate.py` (about 2,600 lines) and the service's `schedule-tool.ts`; a schedule's run becomes a start through the Start gate, and the tick becomes the sweep | Needs 3a, 9, 10; tasks 3d, 5, 13; reviews 8, 13, 14; landing 8, 15; settings 3c, 17; schedules 10, 13 |
| **The service's interface** | Rebuild | `service/main.ts` is 1,542 lines with one request handler; its request and response shapes are written by hand on both sides. Routes in groups, typed from the contract's schemas, the page's types generated; the service becomes the owner's web adapter | 19 |
| **The web app's data handling** | Rebuild | Revisioned patches and resume, quiet lines, marks; the 250 ms target | 12 |
| **The web app's components** | Rebuild | About 15 hand-built dialogs and menus, each with its own focus and dismiss code; headless primitives under our own tokens ([The stack](#the-web-app)) | 12 |
| **The web app's screens** | Keep their design; the polish goes on as planned | docs/design.md is the standard (tokens, sizes, colour roles, motion, touch, budgets), held by `test/test_design.py`'s counts, which only go down; ui-polish.md's slices build its Target lines. A screen changes in the layer whose module it shows | ui-polish.md; 12 for what the rebuild changes |
| **Plugins** | Keep | Every feature is a plugin filling the kernel's places (`web/src/kernel.ts`, `web/plugins.json`, docs/plugins.md), each with its switch: the contribution-point pattern VS Code and Backstage use. What is added: a guard test that no feature reaches past the Registry | 18 (the guard) |
| **The installer and channels** | Keep the installer; channels are #848 | `bin/shepherdr` (Python, standard library) installs from a checkout, backs up what it replaces, rolls back by install tag, and is tested on throwaway roots (`test/test_install.py`), as self-updating tools such as rustup do. #848 adds Stable and Insiders; layer 4 its health check | precondition, 4 |
| **Operations: install health** | Rebuild | A single 5-second check after a restart rolled back healthy installs (3 in about 55) | 4 |
| **Operations: logs** | Rebuild | Each process writes its own log in its own shape, with no common size bound (only the stall history rotates). One log module per language: JSON Lines, the task and the cause on each line, a size bound with rotation; journald and launchd keep their own copies | 4 |
| **Operations: backups** | Rebuild | Settings keep five copies and the installer backs up what it replaces, but the task store and the conversations have none. The owner backs up its stores daily and keeps a few (SQLite's online backup for the conversation store); a restore is a tested command | 5b, 7 |

**The precondition, not a layer: Stable and Insiders, phase 1 (#848).** One product root for all of Shepherdr's
paths, and an Insiders on the Linux dev machine that installs every merge and runs the notes app. Until it is live,
no layer that changes behaviour merges. Layers 1, 2 and 3a measure, write rules in code or read only, and may merge
before it (#848's own words).
- **channels.md is referenced here, not repeated,** and this plan relies on its phase 1 only: Insiders installs
  each merge, and its install step rolls back by install tag, running each store's down step
  ([Which way](#which-way-the-core-is-rebuilt)).
- **Stable moves up only at the checkpoint** ([Part 5](#5-the-foundation-checkpoint)), by phase 2's promote, as
  channels.md says. The one exception is a fix the developer asks for: the fix alone, cherry-picked onto Stable's
  own install tag (never a `main` tag that carries rebuild layers), announced, and installed with today's install
  step at night, when no Stable task is working. Before that install, the fix is proven on a throwaway copy of
  Stable's install tag with the fix applied: an install into a scratch root, its tests and the health check. Only
  then is it installed.
- **Phase 2 comes later:** moving Shepherdr's own project into Insiders, promote and rollback across channels,
  designed after layer 5 and built beside layers 6 to 12. Until it lands, Shepherdr's own work, this rebuild among
  it, runs on Stable, and the checkpoint waits for it ([Part 5](#5-the-foundation-checkpoint)). Its design must
  carry:
  - before the first switch, a populated transfer of a project's chats, tasks, open questions, schedules and
    settings into the new channel, which resumes after a crash;
  - a promote that reads the checkpoint's evidence and a proven downgrade, never closed issues;
  - a check of the exact tag on the real pair, the Linux dev machine and the Mac, in isolated roots that leave
    both live installs alone.
- **Where each channel runs** (the developer, 2026-12-01): **Insiders runs only on the Linux dev machine,** and the
  Mac stays on Stable. Behaviour across machines and on macOS is proven on throwaway setups (two throwaway cores, a
  macOS runner in CI) as each layer goes. No proof on the real pair comes before phase 2.

**A second precondition, light: the six skills (#853).** The skills table in [Part 4](#4-the-system-one-layers-loop)
names six skills #853 adds to the repo. #853 merges before the first design note or CI change that needs one of them
(layer 1's CI checks and layer 2's design note are the first); until then those layers wait at their step 3.

**Then one mechanical change: one project, one layout (#859), done.** FORK.md's rules folded into AGENTS.md, and
`fork/` into `docs/specs/` (the specs, the patch records, `revert.md`), `tools/` (the scripts and their `sync/`
modules, which do not ship, so they are not in `bin/`) and `test/tools/` and `test/e2e/` (their tests). It ran after
this plan and #848's spec merge and before any foundation layer's next pull request (layers 1, 2 and 3a, in progress,
rebase onto it). It moved files and changed no behaviour, so it needed no switch or Insiders proof. Paths in this plan
are given by file name for that reason: the design specs (communication.md, deep-modules.md, agentic.md, channels.md)
and the layer design notes sit beside this plan, and "FORK.md" in older text means AGENTS.md's rules.

| # | Layer | Issue | Model, rounds | Needs first | Beside (no shared files) |
|---|---|---|---|---|---|
| 1 | Baseline, and the ratchet | #827 | Sonnet, 3 | — | 2, 3a |
| R | [The runner](#the-runner-r) and the notes app | #850 (a task of its own) | Sonnet, 3 | Its first part: nothing, before #848's switch-over. Its second: #848 phase 1, 1 | 2, 3, 4 |
| 2 | The contract | #828 | Opus, 5 | — | 1, 3a, R, 4 |
| 3 | Prepare the modules: 3a Needs read-only, 3b the split and the two ports, 3c Effective settings' read side, 3d the start intent | #829 | 3a Sonnet 3; 3b Sonnet 3; 3c Opus 3; 3d Sonnet 3 | 3a: —. 3b: 1's harness and ratchet. 3c, 3d: 3b | 3a with 1, 2. 3c with 3d |
| 4 | Install health, and the logs | #846 | Sonnet, 3 | #848 phase 1's install step, 1 | 2, 3, R |
| 5 | The task store, then the owner (5b) | #844 | Opus, 5 | 3b, 4 (for 5b) | 6, 8 |
| 6 | Agent state and the harness adapters | #830 | Opus, 5 | 3b | 5, 8 |
| 7 | Alerts, then the outbox | #831 | Opus, 5 | 2, 3a, 5 | 8 |
| 8 | The Review ledger, then the Merge gate's foundations | #832 | Opus, 5 | 3b, 3c; its holds only the developer clears: 5b | 5, 6, 7 |
| 9 | Safe delivery and settlement | #833 | Opus, 5 | 6, 7 | — |
| 10 | Authority, fan-out and wakeups | #834 | Opus, 5 | 9, 3a, 3c | — |
| 11 | Guards and prompts only the developer answers | #847 | Opus, 3 | 6, 10 (`may_settle`) | 12 |
| 12 | The page, then the service's sends | #837 | Opus, 5 | 10 | 11 |
| | **Checkpoint: the foundation is done** ([Part 5](#5-the-foundation-checkpoint)) | | | | |
| 13 | Task and review actions | #835 | Opus, 5 | 6, 8, 10 | 16, 17's writer |
| 14 | Checks run for the reviewer | #845 | Sonnet, 3 | 8, 13's review packet | 15, 16 |
| 15 | Continue the hand-in | #836 | Opus, 3 | 8, 10, 13's review path | 14, 16 |
| 16 | Other machines, then asks between projects | #838 | Opus, 5 | 9, 10 | 13, 14, 15, 17's writer |
| 17 | Settings' write side, then its travel | #839 | Opus, 5 | 3c, 10 (writer: 3c and Needs' levels only) | 13, 16 |
| 19 | The service's interface | to file | Sonnet, 3 | 5b, 12 | 13 to 17 |
| 18 | Retire the old paths, last of all | #840 | Sonnet, 3 | each removal's replacement, 19 among them | — |

**The runner gates every switch-over:** whatever the "Needs first" column says, no layer's step 10 (3b, 3c, 3d
and every layer after) runs before R has taken the baseline.

**Models:** Opus where the layer's design leaves real judgment (state that must survive a crash, real agents'
behaviour, authority, the page's feel); Sonnet where the design note leaves little (measuring, pure moves, a check
list, deletions behind guard tests). Both at high effort. A layer already in progress keeps the model and rounds it
started with. Reviews are Codex, the repo's Reviewer setting, at its Must fix level. 5 rounds for the big layers,
3 for the rest (#850); the Assistant sets them as the task's own value when it starts the layer, so the task shows
them as an override.

**One at a time, always** (deep-modules.md, "Where a slice can't stay in one module's files"), whatever the Beside
column says: Delivery's shared transaction, caller swaps in `service/main.ts` and the scheduler, the snapshot types
(`web/shared/types.ts`), the task card (`web/plugins/tasks/client.tsx`) and `web/demo/data.ts`. The Assistant
queues such pull requests with `--after`. Each layer adds its guard test to `test/test_repo.py` as a class of its
own, at the end of its last pull request.

### Why this order

communication.md's 14 rows were the starting point, each now a layer. What moved, and why:

- **Base up:** storage and the install come before what is stored and installed. Install health (4, new, #846)
  sits beside the first three, since Insiders installs every merge and a false rollback there holds every layer
  (3 in about 55 runs today). The task store (5, new, #844) comes before the outbox (7), which writes beside it
  (#844: "before step 5").
- **Communication first, then the layers on it** (the developer, #774): the outbox (7) moves ahead of the Review
  ledger in number. The ledger (8) still starts as soon as 3b and 3c land, beside 5 to 7: no files meet.
- **The caller check moves to the owner (5b):** every call reaches the owner there, so that is where the caller is
  worked out, and layers 7 to 9 have it from the start. Layer 10 keeps `may_settle` against live authority.
- **Guards and prompts (11, new, #847)** follow layer 10 ("next to step 8"): Agent state (6) observes a prompt,
  layer 11 decides who may answer it.
- **The page (12) moves before task and review actions:** it needs only layer 10, and it is how the developer sees
  the foundation's marks and cards (decisions 1 and 2). Without it the checkpoint could not be felt.
- **Checks run for the reviewer (14, new, #845)** follow layer 13, whose review packet carries their results.
  communication.md's task K ("the worker's checks") moves to it, so one layer owns it.
- **Numbers 1 to 3 stay as they were,** so the three layers in progress keep their names.
- **The whole product** ([base to top](#the-whole-product-base-to-top)) adds logs to layer 4, backups to 5b and 7,
  and layer 19, the service's interface, which is numbered last but lands before 18.

Old row to layer: row 1 → 1, 2 → 2, 3 → 3, 4 → 6, 5 → 7, 6 → 8, 7 → 9, 8 → 10, 9 → 13, 10 → 15, 11 → 12,
12 → 16, 13 → 17, 14 → 18. communication.md's task and slice tables still say "row": read it through this line.

### Where each module's steps land

| Module | Its steps | Layer |
|---|---|---|
| Needs | Step 1, the rule read-only; step 2's readers up to push and Glance | 3a |
| | Step 3's holds, as the gates return them | 8 (13 for the Start gate's) |
| | Step 2's last readers (tray, voice, Radar); step 3's waits, hand-ups, the Assistant's own question | 9 builds and shadows them; 10 switches them over |
| | Step 4, the two levels and Handled by Shepherdr | 10 |
| | Step 5, the guard test | 18 |
| Agent state, harness adapters | Tasks B and C, slice 2 | 6 |
| Review ledger | Slices 1 to 5 | 8 |
| Delivery | The alert label, task D (slices 3, 4) | 7 |
| | Tasks E, F (slices 5 to 7) | 9 |
| | Tasks G, H, I (slices 8, 9) | 10 |
| | Task M (slices 10, 11) | 12 |
| | Task N (slices 12, 14) | 16 |
| | Task O (slice 13) | 17 |
| | Task P (slice 15) | 18 |
| Merge gate | Slices 1 to 4, `merged(t)` | 8 |
| | Slices 5, 6: `carries`, an approval per pair | 15 |
| Start gate | Slice 1, the start intent | 3d |
| | Slices 2, 3, the holds; task J | 13 |
| Effective settings (agentic.md Part 2) | Slices 1 to 3 (steps 1, 2) | 3c |
| | Slices 4 to 6 (steps 3 to 6) | 17 |
| Two ports | Defined in the split | 3b |
| Task store | New (#844) | 5 |
| Project asks (agentic.md Part 1) | Steps 1 to 5 | 16 |
| The hand-in | Falls out of the ledger and the gate | 15 |

### Every layer has these

Each layer section below lists only what is its own. Every layer also:

- **Takes in** every "Must add" and "Covered along the way" item on its issue's comment "What this step must take
  in", by its letter or source there, and the #774 gaps and edge cases named in its section. The design note maps
  each to a test or says why not.
- **Proves:** tests through its interface, with expected values that don't come from the code; its numbers
  against layer 1's baseline (the flows named in its section), p50 and p95; the cheap end-to-end run when it changes
  what runs ([Part 4](#4-the-system-one-layers-loop)); the ratchet not up, and down by the old path's deletion;
  each promise's failure state its module touches (#595, #834's 8i); and its use cases in Insiders by their
  gates ([Proving it in Insiders](#proving-it-in-insiders)).
- **Is built with the repo's skills** ([Part 4](#4-the-system-one-layers-loop), "The skills each kind of work
  uses").
- **Lands behind its own switch, off,** when it changes what the developer sees or how agents are reached (safe
  rebuilding, #774). A plugin switch until 3c, then a row in the settings declaration. Its last pull request
  deletes the old path and the switch.
- **Keeps one writer per record:** a switch moves a record's writer, never adds a second. A layer that moves one
  proves the rollback after writes ([Which way](#which-way-the-core-is-rebuilt)): after the new writer has
  accepted writes, the old path (the switch off, or the previous install tag) reads them and loses none.
- **Keeps the closed issues' tests** communication.md lists under "Closed issues: what they fixed is kept" for its
  part, through its new interface.

### Layer 1: Baseline, and the ratchet (#827)

- **Builds:** a throwaway timing harness for: an answer, a prompt, a task start, a review, a check, a settings
  change, a reconnect; plus the bridge measurement (how the service reads the conversation store), and a thin
  client's start beside `shepherdr-task`'s and `list`'s today ([The stack](#where-state-lives-and-who-owns-it)). And the ratchet:
  a count of code lines and duplicated lines per tree (`mods/tasks`, `service`, `core`, `web`), checked in CI, that
  may only go down. And the supply chain's checks ([Dependencies](#dependencies)): Renovate, `bun audit` and
  OSV-Scanner on the lockfile, Actions pinned to commit SHAs, a verified Bun bootstrap, an SPDX inventory. Replaces
  nothing.
- **Interface:** `test/timing.py`'s flows, each giving p50, p95, idle reads, bytes and agent turns, run on a
  throwaway core (`test/harness.py`, `test/throwaway.py`); the ratchet's counts file and its test. Generated files
  (`protocol_gen.py`, `protocol-gen.ts`) are left out of the counts and held by their drift check instead.
- **The ratchet only goes down, per merged layer** (the developer, #850: code size and duplication may only go
  down):
  - Its two numbers are code lines and duplicated lines, summed over the trees, with each tree's own shown.
  - **Its baseline is pinned:** the counts on the commit that layer 1's ratchet merges on. Code merged before it,
    layer 2's first pull request (#852) among it, is in that baseline, not owed. Layer 2's later pull requests are
    held to it, and their offset is named: Ajv replaces the own TypeScript checker (`service/protocol/schema.ts`). The
    other two offsets first named here did not happen in layer 2: the build-time generated Python checker was turned
    down (the own one stayed, narrowed), and the raw closed-set strings `test/closed-sets-raw.json` lists were not
    replaced, since none reads a contract message yet. They are replaced by enums in the layers that rebuild their
    modules (5, 6, 7, 8, 9 and 12, in their "Must add", "from layer 2").
  - A layer ends, with its last pull request, at or below both numbers as they stood when it started. The counts
    file then takes the new numbers as the ceiling.
  - Between a layer's first and last pull requests its new path stands beside the old one, so CI shows how far
    above its starting numbers it is and holds the layer open until its last pull request brings them back.
    **How it is held** (test/ratchet.py, test/ratchet.json, docs/develop.md "The code-size ratchet"): the counts file
    holds the ceiling and, while a layer is in progress, an `open` entry (its name, its starting numbers, which are
    the ceiling, and a budget: the most it may stand above them, set when it opens and never raised). Without `open`
    the check is strict: either total above the ceiling fails. With it, CI prints how far above its starting numbers
    each tree is, and passes within the budget; only one layer is open at a time. The allowance is the layer's: while it is
    open, CI lets only a pull request whose branch starts `layer-<name>` or whose title starts "Layer <name>:" stand above its base's counts; any
    other may not add a line or a duplicate (a rule the task added to the Assistant's open-layer design, after review). A layer closes by removing
    the entry, which needs both numbers at or below the starting ones, and the ceiling then takes the new numbers.
    **Layers at once** (the developer's speed rules, #850, 3 December 2026): the one entry is then `rebuild`, whose own
    are every layer's pull requests (a branch starting `layer-`, or a title "Layer <number>:"), and CI lets only layer
    18's pull request close it. Its budget was raised once, from 6000 code and 250 duplicated lines to 10000 and 400,
    since the building layers used it up before the deleting ones (13 to 18) take old paths out: CI passes exactly that
    step (`REBUILD_RAISE`), and layer 18 removes the exception when it closes the entry.
    CI also fails a pull request whose file's ceiling or budget is above its base's, and the pull request that
    introduces the file unless its ceiling is the base's counts exactly. Nothing raises the ceiling.
  - **Its first counts** (2 December 2026, on main at fa8edf10c, no layer open): 99 305 code lines (`mods/tasks` 43 026,
    `service` 17 636, `core` 5 883, `web` 32 760) and 560 duplicated lines (318, 66, 32, 144). A duplicated line is in a
    window of 5 code lines (80 characters or more) that occurs twice in its tree; every copy counts.
  - Nothing raises the ceiling: no design note, no design round. A layer that can't delete as much as it adds
    (the contract's checkers in layer 2, the owner's API in 5b) finds its deletions in the code it replaces, or
    is built smaller.
  - Tests, fixtures, schemas and generated files are not counted.
- **Must add (#827):** a fresh-install "task completes" flow; "service answers after restart" as a flow; idle reads
  and bytes per machine per hour; a 200+ task, 1 MB list fixture (#820); the task store's cold read, one-task save
  and scheduler contention on the largest real list (the [Storage](#storage) choice waits on them); the "pause
  everything" flow with agent turns (#827's "limit over, resume" takes its before-number on layer 6's proof day,
  from a real limit: U7); a review round as a flow; a "snapshot is current" case in reconnect (#704);
  prompt size per round recorded.
- **Proof:** before numbers for every flow; the bridge's p95 commit to render, measured as #827 and communication.md
  ("How the Bun service reaches the store") name it: a fresh `shepherdr-task` process reads the changed rows from a
  scratch database of a real day's size, then wake, patch and render. Its verdict written down by that rule: within
  250 ms the bridge stays, over it the service reads the database directly, read-only with `bun:sqlite`, and Python
  stays the one writer. [The bridge rule](#the-bridge-rule) says how layers 5b, 7 and 12 apply it. The flows' and the bridge's numbers:
  communication.md's [The baseline (row 1)](communication.md#the-baseline-row-1). The ratchet's first counts. No cheap
  end-to-end run: nothing it adds is called.
- **Libraries:** Python's `time.perf_counter` and `statistics.quantiles`, Bun's own timer (chosen: stdlib, the
  harness drives real child processes). hyperfine, mitata, tinybench considered: microbenchmarks, not flows. For
  the ratchet, an own stdlib counter (non-blank, non-comment lines; duplicated windows of normalized lines hashed,
  as CPD does), about 100 lines, chosen because it runs the same in CI and on macOS with nothing to install; scc
  (its DRYness counts unique lines, not repeated blocks), jscpd and PMD CPD considered.

### The runner (R)

A task of its own under #850, Sonnet, 3 rounds, in two parts:
- **R's first part needs nothing and comes before #848's switch-over,** which needs the notes app to exist (its
  step 2): the end-to-end runner's prompt-safe change (below), the notes app's two repos
  ([Proving it in Insiders](#proving-it-in-insiders)) in the trusted test folder, and the developer's one trust
  step. Nothing runs the end-to-end setups automatically, #848's own proof included, before it merges.
- **R's second part** comes once phase 1 is live and layer 1 has merged, and before any layer switches anything
  over: the use-case runner that works the notes app through Shepherdr's own commands and API, its daily schedule,
  its cap and its watchdog (run outside the process under test); then the baseline assertions measured on the
  baseline tag, with layer 1's flows as their numbers.

- **No prompt is ever answered by an agent or the runner** (the developer, 2026-12-01):
  - **The test projects avoid prompts by configuration.** The notes app's folders and the end-to-end runner's test folders sit
    under one test folder that the agents' own configuration trusts. The developer sets that trust once, as R's one
    step for them. Shepherdr never trusts a folder for anyone (#285's road, layer 11).
  - **A prompt that appears anyway stops that run** (trust, permission, sign-in, a model's). The run's verdict is
    "stopped on a prompt", never a pass, and the prompt shows under Needs you as the developer's.
  - **The end-to-end runner loses its key press on Claude Code's trust prompt** (R's first part), and its
    README and its MVP judge say so: a run counts no answer to a prompt, by anyone, as part of a green task.
- **The developer's own acts in a run** (U6's accept, U7's Resume, a setup's Accept) go only through the way the
  developer's own tools reach Shepherdr: a request from a process outside every agent's terminal, by
  [5b's caller boundary](#layer-5-the-task-store-844). Never by the data folder's token alone, which is never the
  developer from 5b. The runner and its schedule run outside herdr-core for that reason.
- **No fake agent or binary in a setup:** the setup that proves a missing reviewer uses a real one that can't run,
  Codex left off that setup's PATH, never a stand-in program.
- **Proof:** the baseline is taken for every use case but U7 (its baseline is layer 6's); a run that meets a prompt
  stops, shows it under Needs you, and nothing answers it; the watchdog reports a schedule that stopped.
- **Libraries:** none: the runner drives Shepherdr as the developer's own tools do.

### Layer 2: The contract (#828)

- **Builds:** the eight acts, schemas, role profiles, transitions and fixtures of `protocol/`, read by Python and
  TypeScript; AsyncAPI describes the interface; the closed sets' enums generated into one module per language, with
  a `test_repo` rule against raw strings for them (communication.md, task A, slice 1). Replaces nothing yet.
- **Interface:** one check per language, `check(message) -> accepted | duplicate | invalid | refused(reason)` in the
  order of `protocol/README.md`, and a fixture player; the generated enums. Two adapters at one seam (the protocol
  folder), which is the agnostic base: a role is a file, a harness speaks typed text.
- **Must add (#828), what it built and what moved** (the design note,
  [layers/2-the-contract.md](layers/2-the-contract.md), "The must-adds, checked against what #852 merged", is the
  source, and the layers below are its):
  - **Built in layer 2:** field limits and whole words in the schema, as communication.md's G8 splits them: words
    the developer or the Assistant give a task (a brief, an answer, a finding) travel whole and are never refused
    for length, a test for each (#762); a bounded field (a question's one line, a choice's width, a title) is
    refused before anything is sent, naming its limit and the length it got, a test for each; a typed reason for a
    need (`need`), never a status line; a typed end for a task (`merged`, `closed`, `abandoned`) in place of `done`;
    the review result typed (the verdict as `outcome`, `round`, the cap as `rounds_max`, `final`, `risk`, `escalate`,
    `not_run`); a `hold` act with its task,
    until, its kind (#879) and a resume that names the hold it ends; an `amend` with a revision; ids, with the id
    kept on resend (#598); a replyable sender, recipient scope, no sender without a role; a `hand-in` that lists
    what was decided on the way (#594); options that say what they change (#571); `from` set by the caller check,
    never by the caller (#274, #750). Covered: `wants` and "no answer needed" belong to the kind (#702); "added by
    another task" news (#705). Gap 2 (#774): the schema's rule that `from` comes from the caller check.
  - **Moved to the layer whose module first uses it** (each added to that layer's Must add below, marked "from layer
    2"):
    - the check that refuses an end while a reviewer launch is live, and what the Merge gate does with each `risk`
      level and with none: layer 8 (the schema can't see a launch, so the command that accepts the end asks the
      Review ledger; until then today's check holds);
    - what a hold's kind shows on a card and what ends it (#879): layers 8 and 13;
    - a hold beyond its one task (a project, everything): layer 10;
    - the landing decision's parent: layer 15;
    - one shape for a many-part question, and its answer: layer 9;
    - the three delivery states a sender sees (delivered, not delivered, not yet confirmed) from the seven marks,
      with their assertions: layer 9;
    - ids that never collide across machines, and the space in the envelope (an address names a project or a task,
      not its space): layer 7, where `deliver` mints the id and stamps the space it resolved the recipient in;
      ids kept when a folder is added again: layer 5, rename-safe keys;
    - the raw compares in `test/closed-sets-raw.json` (1 319 in 229 files; it may only shrink): none reads a contract
      message yet, so none moved in layer 2. Each moves in the layer that rebuilds its module, to the generated enum
      where that module starts reading contract messages and to an enum of its own where it stays a local word: 5 (a
      task's state and outcome), 6 (an agent's state and its prompts), 8 (landing actions and verdicts), 7 and 9
      (message kinds, marks and conversation states), 12 (the page's words); the standalone Ajv code the page would
      validate with: layer 12.
  - **Where the note and the older list disagreed:** the older list also named "space and recipient scope" as one
    item. The note shows the recipient scope built (invalid.json, researcher.json) and only the space moved, so
    layer 7 takes the space alone.
- **Proof:** Python and Bun give the same answer on every fixture; a new role uses an existing act and can't grant
  itself the owner's authority; CI fails when the generated modules drift. No cheap end-to-end run.
- **Libraries:** done ([docs/specs/layers/2-the-contract.md](layers/2-the-contract.md), measured there): **Ajv**
  behind `schemaErrors`, replacing the own TypeScript checker; the official `jsonschema` as the Python reference in
  CI, pinned by hash; the official JSON Schema test suite's draft-07 cases played by both engines. fastjsonschema
  evaluated and turned down (it names the first error only, so G8's every-field-over-its-limit fails): the own
  Python checker stays, and refuses every form it would misread. `bin/protocol-gen` kept for the enums
  (json-schema-to-typescript, datamodel-code-generator and quicktype considered: each a dependency for about 100
  lines of output). The official AsyncAPI parser in CI only.

### Layer 3: Prepare the modules (#829)

Four pull requests, in this order inside the layer; 3a runs beside layers 1 and 2.

- **3a, Needs read-only (in progress):** Needs' rule and record over today's state, `needsOf(scope)` as an adapter,
  then its early readers: counts, the task card's visibility, push and Glance. The tray, voice and Radar move at
  settlement's cutover, layer 10 (built and shadowed in 9). Deletes each reader's own decision as it moves
  (`projectAttention`'s copies).
- **3b, the split and the two ports:** pure moves (deep-modules.md, "split first"): each command to its owning
  module's file with `commands.py` a table of names; the tick a list of passes; the snapshot's builder one call per
  module; each module's tests in a file of their own. The two ports, herdr-core (terminals, status, labels, events,
  documents, send, machines) and GitHub (pull request view, checks, merge, base), each with its real adapter and an
  in-memory one; rebuilt modules take them as arguments. Proof is that nothing changed: the same tests pass, moved,
  and the cheap end-to-end run (smoke) is green. Deletes the per-test fakes of `hc` and `gh` as each module's tests
  move to the in-memory adapters.
- **3c, Effective settings' read side:** `lib/settings-schema.json`, one row per key (values, default, words,
  scopes, who may change it, enforced or advice, its group); `effective(s, subject, key) -> (value, source,
  kept_from)` in Python only; `config --json` and the app's rows from it, the service reading through it, never a
  TypeScript twin (agentic.md, steps 1 and 2; [The stack](#where-state-lives-and-who-owns-it)). Deletes the mirror
  files and each row component's own values and words.
- **3d, the start intent:** `add --start` adds and starts in one write; a plain `add` records no intent and its row
  says "Not started" and who added it (decision 7). The Start gate's first entry.
- **Must add (#829):** a status line is never a need, counts differ from today's only by named fixes (#715, #702);
  a blocked command that leaves "Working" for 15 minutes shows as a need; each effective value names its source and
  the round cap comes from one place (#602, #588); settings that flip to defaults, tested on the read side (#711);
  `add --at` starts nothing, plain `add` and `start` cases; every alert matches a row the app shows, a cleared need
  is an event; passive notices say "carry on" first; brief review before start has a declared read (#618); never
  fall back to a non-agent command, a folder rename keeps the task store reachable; one answerer per question,
  Assistant first. Covered: "What applies here" hiding a setting. deep-modules.md's open item 1 (a plain `add`
  starts nothing) is 3d's test.
- **Proof:** today's behaviour and saved schedules pass; each effective value names its source on the page; the
  tray still pins every open card and typed ask. Numbers: task start (3d). Cheap end-to-end run for 3b and 3d.
- **Libraries:** none needed. c12, convict and pydantic-settings considered for 3c: loaders without a value's
  source, a journal or two languages reading one file.

### Layer 4: Install health, and the logs (#846)

- **Builds:** the install step's check after a restart waits for the service properly (retries with a deadline,
  not one 5-second try), and its note names the task, not only the commit. One ordered list of named checks, each
  with its words when it fails, the owner's among them from 5b. Deletes the single-try check. Then the logs: one
  small log module per language (JSON Lines, the task and the cause on each line, a size bound with rotation) that
  every process writes through; deletes each process's own log format. And the operations clean-up
  ([Dependencies](#dependencies)): the screenshot retry that turns off Chrome's sandbox goes, the unused PipeWire
  probes go, `emojibase-data` moves to a refresh command, and the Python floor rises to 3.11 once the fleet is
  checked.
- **Interface:** `health(install) -> ok | failed(check, words)`, used by the install step for both channels; the
  rollback by install tag stays channels.md's. Adapters: systemd (Linux) and launchd (macOS), which stay the
  service's supervisors, and herdr-core, which keeps the owner running.
- **Must add:** #846's items; the #774 gap 3 (false rollbacks, #619, #782); layer 1's "service answers after
  restart" flow as its proof.
- **Proof:** a slow restart passes; a real failure still rolls back; the restart flow against layer 1's number.
  Cheap end-to-end run: smoke, after an install on a throwaway root.
- **Libraries:** **Pino** for the service's log lines (JSON, child context, levels, redaction), and the standard
  library's `logging` with a JSON formatter in Python, both writing the one line format. pm2 and supervisord
  considered: a second supervisor beside the ones already there.

### Layer 5: The task store (#844)

- **Builds:** one owner of task records: one writer under the store's lock, archived tasks out of the live list,
  rename-safe keys so a renamed folder never hides tasks, a size bound. Deletes the writes that skip the lock (#734),
  the archived rows in the live file, and the direct `fcntl` and `os.replace` calls in about 19 files (one helper).
  Then **5b, the owner** ([The stack](#where-state-lives-and-who-owns-it)): the scheduler serves the local API on a
  Unix socket in the state folder, the store's writer runs only there, `list`, `show` and `status` answer from
  memory, and the CLI's task commands become its clients; the owner backs up the task store daily and keeps a
  few, with a tested restore command. Deletes each command's own load of the task list. As the first layer to
  change a store's layout, it also wires the down steps into the install step's rollback by tag, with the stop and the
  journal ([Which way](#which-way-the-core-is-rebuilt)).
- **Interface:** `tasks(scope)`, `change(task_id, fn) -> task` (read, change and save under the lock, refused
  rather than lost), `archive(task_id)`, `find(id)` across live and archive. A storage port with two adapters: the
  JSON files and an in-memory one. Reads take no lock and never need the lock file to be writable (AGENTS.md's
  read-only sandbox check). 5b's local API serves the same calls; with the owner down, reads fall back to the files
  read-only and a write is refused with words.
- **`caller()` arrives with the owner, in 5b** (gap 2, moved here from layer 10: every call reaches the owner, so
  the owner is where the caller is worked out; communication.md, "`from` is the caller"). The caller is never an
  argument. It comes from evidence the caller can't forge:
  - **A local process:** the socket is mode 0600 in the user's state folder. The owner reads the connecting
    process's id from the kernel (`SO_PEERCRED` on Linux, `LOCAL_PEERPID` on macOS) and asks herdr-core which
    terminal runs it. That terminal's agent names the caller: `worker:<task>`, `reviewer:<task>` or
    `assistant:<project>`. Then, by the approved slice 1 rule (#695's `caller.py`, below), the process's ancestry
    from the kernel: one outside herdr-core's family, the developer's own shell, is `developer`, so their
    person-only commands keep their authority; one in herdr-core's family but no agent's terminal, or whose
    ancestry can't be read, is `unplaced`: it may read, and may write only what no rule reserves.
  - **The web adapter, with no new step for the developer** (the developer turned down a passkey and any extra
    sign-in, #274; slice 1 of the open #695's `app-yes-gap.md` is the approved boundary, moved into the owner):
    - **The owner knows its web adapter** by the same kernel evidence: the connecting process is the pid in the
      service's own run file, and it isn't in herdr-core's process family (systemd or launchd started it). Any
      other process that claims to be the service is `unplaced`.
    - **The service says who is behind each request,** by slice 1's rule: a request through tailscaled (the
      developer's page on their devices) is `developer`; a loopback request is `developer` only when the service
      finds its process and that process is outside herdr-core's family; one from an agent's family, or whose
      process can't be found or read, is that agent or `unplaced`, never the developer. The data folder's token
      alone never makes a request the developer.
    - **Its line stays slice 1's:** it stops mistakes and copied tokens, not a same-user agent set on getting
      around it (a process that leaves the family on purpose, or a curl to the machine's own Tailscale link).
  - **Another machine:** a call over herdr-core's `--on` runs the CLI there, and that machine's owner works out
    the caller from its own local evidence. Nothing that arrives over a machine link is ever the developer.
  - **Privileged writes move only behind it:** no developer's act moves into the owner before this boundary's
    tests pass in 5b, and from then each accepts only `developer` (a settle reserved for them, releasing a hold only
    they may release, a landing yes, an authority key). Every other
    write keeps today's rule for its command (a worker changes only its own task), moved into the owner and
    tested. Layer 7's `from` and layer 8's holds read `caller()` from the start.
  - **What stays for layer 10:** `may_settle` against live authority, which needs the authority keys' boundary.
    Settlement's switch-over waits for it ([layer 9](#layer-9-safe-delivery-and-settlement-833)).
- **Must add:** #844's items; the #774 gap 1 (Feedback 631898790e, 7a7ef87883, a85f87e2ee; "task list busy" 94
  times; big lists hung status); #821 (redone narrowly: #826 was held for data-loss risks, and its review's failure
  cases become tests); #820's 8 MiB case kept; #599's leftovers that are the store's (a zero-byte copy never counts
  as a save); ids kept when a folder is added again, so a re-add never gives a task a new id (from layer 2); an
  enum for a task's state and outcome, replacing those words' raw compares in
  `test/closed-sets-raw.json` (from layer 2). For 5b's design note, one line each, its Codex rounds settle how:
  - the owner starts with no user manager and no CLI traffic;
  - starting the owner is admitted one at a time with the rollback's fence, and a start already admitted finishes
    before the writers stop, that interleaving tested;
  - the install step starts the owner before its health check.
- **Proof:** hundreds of done tasks end small and every reader still finds each; a failed save or move loses
  nothing; a 200-task, 8 MiB list reads fast; a rename keeps tasks visible; two writers can't interleave. For 5b:
  only the owner writes (a CLI write with the owner down is refused, never done around it); a caller of another Unix
  user is refused; a process in a worker's terminal is that worker whatever it passes; a request with the data
  folder's token is never the developer, a request through the page is, and a process posing as the service is
  `unplaced`; the same person-only command is accepted from the developer's own shell and refused from an agent's
  terminal; each task command's permission holds through the owner as it did through the CLI; **the owner killed
  comes back** with no client and no service: on an idle task-only throwaway machine, the owner killed and then
  herdr-core restarted (leaving a shell), the timer brings it back and a scheduled start runs, with no command
  typed, on a machine with a user manager and on a task-only one that got copied tools, and as its design note
  settles with no user manager; with the rollback's fence up, neither the timer nor a call starts it; the same on
  a serving one; on an empty task-only install with no owner running, the first `shepherdr-task add` starts it
  and its write succeeds; **the rollback after writes:** with the
  owner having accepted task changes on a populated throwaway copy, the rollback and its down step
  ([Which way](#which-way-the-core-is-rebuilt)) take it back to the previous install tag, that tag's code reads
  every change, and a crash mid-rollback is finished before any writer starts; a daily backup restores. Numbers: the big-list fixture, "task list busy" count,
  `list` and a thin client's start against layer 1's. Cheap end-to-end run.
- **Libraries:** the standard library's `fcntl.flock` with write-temp, `fsync` and rename, in one helper (filelock,
  portalocker considered: the same call as a dependency); JSON Lines for the archive (SQLite considered: no query
  needs it; communication.md keeps SQLite for the conversation store only). The storage research agrees: JSON for
  this cutover, with [Storage](#storage)'s rules for a confirmed save, and tasks with schedules move to SQLite
  together only if layer 1's numbers say so, at the checkpoint. 5b's local API: the standard library's `asyncio`
  HTTP over a Unix socket and `json` (aiohttp and FastAPI considered: the zipapp's first dependencies, for a handful
  of routes on one socket).
### Layer 6: Agent state and the harness adapters (#830)

- **Builds:** herdr-core's watch, snapshot and prompt observations, normalized into five states (starting, working,
  asking, resting, gone) with since when, cause and `progress`; one list of a task's agents; harness adapters for
  Claude Code and Codex, pi and opencode named and held until proven (tasks B and C, slice 2). Deletes the ten agent
  predicates in six files, the prompt screen reads where herdr-core reports status (`service/screens.ts`,
  `service/compat.ts`, `core/screens.js` keep only the agent that reports none), the reviewer timers
  (`reviewers.py`), and the turn-0 workaround once slice 2 proves herdr-core's fix.
- **Interface:** `agent_state(k)`, `watch(scope, on_change)`, the one subscription per machine. The harness adapter
  is a port: start, type in, taken (its evidence), prompts, wait limit, ended or could not work, a limit menu with
  its reset time. Adding a harness is one adapter ([Part 6](#6-agnostic-and-agentic-made-concrete)).
- **Must add (#830):** a start screen is an observed prompt owned by the developer, not silence (#285, #736); a
  limit menu with its reset time and one "continue"; a stall means no signal and no running child or log growth,
  the worker's stated wait shown; "ended" told from "could not work", a provider refusal ends a turn; only a
  finished turn's last message is the result; idle at turn 0 is not finished, wait by terminal id across a handoff
  (#444); log matching skips CLI-injected first items (#712); a question in a Codex-specific tool shows as a
  question; a dialog highlight told from typing; a blocked role says why (#605); a final message that is only a
  thinking block read from the session file; weekly limit data on Codex token counts read; an enum for an agent's state and its
  prompts, replacing those words' raw compares in `test/closed-sets-raw.json` (from layer 2). Covered: "Stopped" before
  start, rests read as done; a shell-held worker (#715). Gap 6's first half: a held permission prompt shows as an
  ask.
- **Proof:** on Claude Code, Codex, pi and opencode, each one's signals recorded; a missed event forced and
  recovered from the snapshot. Numbers: prompt to screen, exit to observer, "limit over, resume". Cheap end-to-end
  run.
- **Libraries:** herdr-core's own events and status, and a transition table as data with a short function per
  language. XState, robot and Python's transitions considered (a dependency for a table of five states). The Agent
  Client Protocol and Codex's app server considered as adapter targets: tracked, not built on, since Claude Code
  reaches ACP only through an adapter process of its own and either would add a layer.

### Layer 7: Alerts, then the outbox (#831)

- **Builds:** alerts as durable Needs rows; then the conversation store (SQLite): the scoped repository, its schema
  migrator and change log, the outbox and `deliver`, every message an envelope, proven by one real Delivery write
  through a reader (task D, slices 3 and 4); the conversation store joins the owner's daily backup (SQLite's online
  backup). Deletes the `shepherdr.alert` label and its four writers.
- **In this order, by two rules:**
  - **The reader ships before the writer** (expand, then contract): the first pull request reads and shows alert
    rows (two pending at once, one with no terminal) beside the old label, and is installed in Insiders before the
    new writer is switched on. That install is the rollback target, so a downgrade after writes still shows both
    alerts and their Clear works.
  - **Layer 7's live proof stops at the durable write and a reader.** Typing a message into an agent's terminal
    needs layer 6's adapter and layer 9's send gate, so slice 4's "reaches the agent after recovery" is proven in
    layer 9; until then, today's send path types.
- **Interface:** Delivery's `deliver(id, kind, to, body, re)` and `state(id)`; Needs' `raise` and `clear` for
  alerts. A storage port: the SQLite adapter, written only by the owner, and an in-memory one; the service reads
  through the owner, or read-only with `bun:sqlite`, as [the bridge rule](#the-bridge-rule) decides on this flow.
- **Must add (#831):** alerts from any local process, with no terminal; a held message reports delivered or failed
  to its sender; "told" written only after the commit, and a pending row never overwritten (#642, #644, #663); "no
  live Assistant reachable" a held, visible state; the alert's words in the durable row; one pending wake keeps a
  count of what overflowed, shown with its count and cause, and the overflow notice survives the byte cap (#634);
  ids that never collide across machines, minted by `deliver` on a message's first send, a retry passing the id
  back (from layer 2); the space in the envelope, stamped by `deliver` from the space it resolved the recipient in,
  as the caller check stamps `from` (from layer 2); an enum for message kinds, marks and conversation states,
  shared with layer 9, replacing their raw compares in `test/closed-sets-raw.json` (from layer 2).
  **No clock acts on it** (the developer's decision 4 on #774: only Ask me after acts on a clock): crossing its age
  limit changes only what is shown, never delivery or authority. #831's "expires or escalates" is read that way.
  Covered: no row dropped by age or terminal state; two alerts at once.
- **Proof:** two alerts at once both survive; a crash before the commit and one after it before the wake, replayed
  once; an id reused with other contents refused; an interrupted import runs again and changes nothing; an overflow
  past its age limit leaves every delivery and authority as it was and shows its count and cause; **the rollback
  after writes:** after the store has accepted messages and two pending alerts (one with no terminal), the switch
  turned off and then the rollback with its down step to the reader's install tag both lose none, and both alerts
  still show and clear (the store's down step tested from a populated copy); a backup made
  with `Connection.backup()` restores and readers reset. Numbers: the answer flow's commit time. Cheap end-to-end run.
- **Libraries:** the standard library's `sqlite3`, rollback journal first (WAL only if layer 1 or 12 measures
  reader waits), migrations by `PRAGMA user_version` and numbered steps. dbmate and sqlite-migrate considered (a
  tool for one database); no outbox library found worth one: the rows are a few statements. Ids follow the
  contract's id rule; where a random part is needed, UUIDv7 (`Bun.randomUUIDv7`; Python's `uuid.uuid7` from 3.14,
  else a short own function, since the zipapp runs on 3.8 and up).

### Layer 8: The Review ledger, then the Merge gate's foundations (#832)

- **Builds:** `review_ledger.py`, grown from `landing.result`: verdicts by slot and attempt, `could-not-run` as its
  own outcome; then the Merge gate: `decide`, `land` with the record written before the merge, `merged(t)`, one
  budgeted observer of pull requests and checks; Needs step 3's holds as the gates return them. Deletes (deep-modules.md,
  candidates 3, 5, 9): `review_rebase.rounds_left`, `artifact_rounds`, `rounds_this_run`, the older `cmd_reviewed`,
  the 12 inline copies of "does a round cover this commit", `service/model.ts`'s own result words, the TypeScript
  round defaults, the `shepherdr.review` label as a record, the six-step prelude at five call sites,
  `merge_wait.py`'s own checks call, `proof_hold.py` and `main_red_merges.py` as files, the eight "is it merged"
  predicates; `ghbudget.py`, `ghbatch.py` and `ghnews.py` fold into the observer.
- **Interface:** `ledger(s, t, head)`, `record(t, round)`; `decide(s, t, view, by) -> go | wait(hold) | fail`,
  `land(...)`, `merged(t)`. The GitHub port from 3b; the observer is its one reader.
- **Two parts, two starts:** the ledger and the gate's decisions start once 3b and 3c land, beside layer 5. The
  holds only the developer may clear (#750, #747, the vision hold) switch over only after 5b's `caller()`, and
  their proof (an agent's clear refused, the developer's accepted) runs then; until that, today's clearing holds.
- **The exact base, a must-add for 8's design note** (its Codex rounds settle how): the landing merges only at
  the exact approved base SHA, the head pinned with `--match-head-commit`; any other base, even one already in
  the head's history, runs the checks again first.
- **Must add (#832):** rounds by facts, not wording; `could-not-run` uses no round and never reads passed or must
  fix; the round cap on the ledger, changed only by a recorded act; a decision lapses only for the changed range,
  keyed by reviewed range; the review packet carries every amendment and refuses a cut; research tasks' rounds
  against a named artifact; zero checks never count as passed, wait only on required checks; a conflicting pull
  request goes back to the agent, a closed one closes the task, squash only where allowed; the landing intent names
  pull request and base, one already merged is accepted; holds cleared only by the developer (#750, #747); the vision
  hold on GitHub (#658, #655); no-git projects (#604); a slot's lens and each finding's answer on the record (#503,
  #502, #793, #504: the fields, not the features); an unreviewed hand-in says so (#673, with open PR #691's tests);
  the command that accepts a task's end refuses it while a reviewer launch is live, by asking the ledger, since the
  schema can't see a launch (from layer 2); what the gate does with each `risk` level of a review result and with
  none, an omitted one never read as `low` (from layer 2); what a card shows for each hold kind and what ends it
  (#879, with layer 13; from layer 2); an enum for landing actions and verdicts, replacing those words' raw
  compares in `test/closed-sets-raw.json` (from layer 2).
  Covered: ready checks a merge's own edits (#625, #771, #382). Gap 5: the same ledger cap on brief reviews.
  deep-modules.md's open items 2 (a refused reviewer holds whatever the switch) and 3 (the record before the merge).
- **Proof:** two slots keep two verdicts; a refused review holds; a task's end (`merged`, `closed` or `abandoned`), valid in every other way with nothing open under it, is refused
  only because the ledger holds a live reviewer launch, and accepted once the launch is gone (layer 2's must-add); no stale head or base lands. Numbers: check to
  screen, GitHub requests per hour, the review round flow. Cheap end-to-end run.
- **Libraries:** the `gh` CLI with conditional requests (ETags, kept per endpoint and token; a 304 costs nothing
  against the limit) and the existing GraphQL batch. Octokit with its throttling plugin considered (a large
  dependency for what the `gh` login gives); webhooks considered (no public endpoint on a developer's machine).

### Layer 9: Safe delivery and settlement (#833)

- **Builds:** the send gate and its evidence (task E, slices 5 and 6: Delivered only on evidence, the typed form,
  references over the inline limit, `--re` and `--op new`), switched over in this layer; deletes each send path's
  own marks. Then settlement (task F, slice 7: conversations' moves, `settle` and `wait-for` by id; the tray, voice
  and Radar on `needsOf`; Needs step 3's waits and hand-ups), **built and shadowed here, switched over in layer
  10.**
- **Settlement's cutover, pinned:**
  - **Live through layer 9, unchanged:** today's answer paths (`shepherdr-task answer`, the page's answer route),
    typed-asks.md's wait record as the store they write and read, and the tray's, voice's and Radar's own
    decisions.
  - **Shadowed in layer 9:** `settle`, `wait-for` and the wrappers compute beside them on the same inputs and log
    every difference; `needsOf` gives the tray, voice and Radar their answers beside their own.
  - **Moved together in layer 10,** once its authority race tests and a migration test of the open waits pass:
    every answer path to `settle`, the wait record's open waits into the conversation store (it becomes a view),
    and the three readers to `needsOf`. Their old paths are deleted in layer 10's last pull request.
- **Interface:** Delivery's `settle(id, how, words)` and `messagesOf(scope)`, beside layer 7's two; `shepherdr-task
  send <kind>`, with `ask`, `answer`, `ready`, `reviewed`, `wait-for` its thin wrappers. Sends go only through the
  harness adapter's type-in (layer 6).
- **Must add (#833):** `wait-for` returns the message that arrived while it waited; a message to an agent that can't
  take it is held, named, its sender told; Delivered only from evidence (#598, #657, with open PR #689's tests);
  `settle` by id works after the wait's deadline and returns the same result (#731); a second answer told "already
  settled by the card"; a typed reply settles the matching card by a tested rule (#572); a note to a held task is
  delivered but doesn't resume it; a plain-text question is not a question call; a send is whole or held, no key
  presses after sends; `messagesOf` says how many it left out (#634); a recommendation on prompt cards (#600); one
  shape for a many-part question, and for its answer (from layer 2); the three delivery states a sender sees
  (delivered, not delivered, not yet confirmed) read from the seven marks, with a test of each (from layer 2); an
  enum for message kinds, marks and conversation states, shared with layer 7, replacing their raw compares in
  `test/closed-sets-raw.json` (from layer 2).
  Covered: long-unseen questions and the Assistant's blocking question (#714, #756); history names only the hook's
  pick (#732). Gap 10: a worker resumed from a summary can list its open waits. Edge cases 1 (resend evidence never
  authorizes a duplicate chat) and 7 (a reworded retry makes no second operation). Decision 10's lost-message repro
  and deep-modules.md's open item 6 are tests here. #833 listed snooze (#674): it moves to Roadmap
  ([Conflicts settled](#conflicts-settled)); the record keeps only the reserved field.
- **Proof:** for the send gate, live: a prompt that opens before the send holds it; ambiguous or rotated evidence
  stays Not yet confirmed. For settlement, its interface and its shadow only, since nothing moves to it here: two
  answers at once through `settle`, one wins, a reconnect returns the same; slice 7's review-result and
  landing-pair cases on stub ledger ids and a stub `carries`; the shadows' differences each explained. A live
  answer's delivery is layer 10's proof, with the cutover. Layer 7's slice 4, behind this gate: a message the
  outbox held through a crash reaches its agent once after recovery, or stays Not yet confirmed with no resend
  where its outcome can't be read. Numbers: the send flow. Cheap end-to-end run.
- **Libraries:** none: herdr-core's `terminal.send --if idle` is the gate, and one own backoff helper per language
  (p-retry, tenacity considered: a dependency for ten lines).

### Layer 10: Authority, fan-out and wakeups (#834)

- **Builds:** on 5b's `caller()`, first **the authority keys' boundary**, before any settle reads them: Who decides and the landing switches get one writer,
  Settings' `change` for those keys only, which takes the conversation store's write lock, saves the settings file
  and writes the key's copy into the store in the same transaction (communication.md, "An authority switch and a
  settle share one boundary"). **Every writer of those keys goes through it before settlement is switched on:**
  the page's and the CLI's changes, and the settings sync (`service/sync.ts`), which today writes the whole file
  locally and on other machines outside any lock. The sync hands the authority keys to the boundary on the machine
  that receives them (a received change is applied through `change`, never by a whole-file write), and a whole-file
  write that would change an authority key is refused with a test that says so. **An older peer too:** a Stable
  or older Shepherdr on a linked machine still writes the whole file over the machine link (`machine.exec`, through
  `<file>.sync-tmp`, or `.host-tmp` before #539), past the receiving service. Before settlement is switched on, the
  receiving machine fences both temporary paths, as `service/settings-keeper.ts` fences `.host-tmp` today, so a raw
  write fails before it touches the file (a peer on this layer sends its whole sync, not only the authority keys,
  to the receiving machine's service, which applies it there, so it needs neither path), and the warnings line names the peer as too old to sync settings with;
  settlement stays off on a machine with such a peer linked until the fence is live there. **The settings file's
  revision comes here, not in layer 17,** at its smallest: a counter in the file, raised by every save, and the
  store's copy of the authority keys records the counter it was written with. Recovery after a crash compares the
  two and refuses settles until the copy matches the file. **Every whole-file writer** left until layer 17
  (`service/settings-keeper.ts` among them) takes the same lock and writes the authority keys as the file holds
  them under that lock, never from its own earlier copy. The other keys' writer stays for layer 17. Then `may_settle` against live authority, and **settlement's cutover, as layer 9 pins it:**
  every answer path to `settle`, the wait record's open waits migrated, the tray, voice and Radar to `needsOf`,
  all in one switch. Then live policy applied, covered questions settled, durable marks published; keyed reconciliation, the stall display and repair
  counts; the token rules' filter, coalescing and references with the budget replay (tasks G, H, I; slices 8 and
  9; Needs step 4, the two levels). Deletes the tick as the driver (it becomes the sweep), the per-feature repeats
  of news, and every clock that drops, sends or closes (decision 4: only Ask me after acts).
- **Interface:** Needs' `may_settle(need, caller)`, with 5b's `caller()`; each kind's delivery class (wake, next-turn, screen) applied by Delivery.
- **Must add (#834):** 8a every answer path checked against the wait's owner (#750, #274); 8b hold and release fan
  out to a scope once; 8c one open wait per cause; 8d setting news wakes only who it concerns; 8e usage-limit notices
  one fan-out record; 8f a superseded directive withdrawable and delivered once; 8g no fan-out across spaces or
  same-folder spaces; 8h a time window across midnight fires; 8i each promise's failure state checked after every
  module (#438, #595, #696); a hold beyond its one task (a project, everything), fanned out once as 8b has it
  (from layer 2); the raw-compare rule for `need`'s words, `yes` and `decision`, which layer 2 left out as everyday
  words, may be scoped to Needs' own files (from layer 2).
  Covered: 8j main-moved heads-ups held; 8k a wake only if idle (#741). Edge cases 3
  (settlement authority never outlives its switch) and 6 (quiet tests and builds keep their protection in the stall
  table).
- **Proof:** with the sweep off, one answer wakes every eligible recipient while an unavailable one stays Not yet
  confirmed with its cause; a dropped wake is recovered by the sweep and counted; silence changes only what is shown;
  a settle reads Who decides at that moment; Who decides revoked while a settle runs: the settle commits wholly
  before the save, or after it under the new value, or is refused, never after the save under the old value; the
  same holds when the revocation arrives by the settings sync from another machine (a synced revocation, run on two
  throwaway cores); a Stable peer's whole-file write against an Insiders receiver (two throwaway cores, one on each channel's tag) fails at the fence and leaves the
  file and the store's copy as they were; a crash between the save and its copy refuses settles until the revisions match; the settings keeper saving a stale whole file while Who decides changes keeps the new value; a guard test
  in `test/test_repo.py` fails on any authority-key write outside the boundary; settlement's cutover: every open
  wait of a populated copy migrated and answerable once, no answer path left writing the old record, the three
  readers' shadows clean before the switch, and then, live through the new path, a card and a typed ask stay
  pinned until answered and an answer reaches its asker with the Assistant down; the budget table holds on a
  recorded day. Numbers: the answer flow end to end, agent turns and
  tokens per task, idle reads, "pause everything". Cheap end-to-end run.
- **Libraries:** none: the rule table is data (`needs-rule.json`, `kinds.json`).

### Layer 11: Guards and prompts only the developer answers (#847)

- **Builds:** the Assistant's terminal guarded like a task's (#349); guards that match intent, not one exact line;
  every trust, permission or sign-in prompt shown as the developer's own question, which no agent can settle.
  Deletes the one-exact-line rules.
- **Interface:** `guard(command, caller) -> run | refuse(words) | hold(prompt need)`; a prompt need's `may_settle`
  is the developer only, answered in that agent's own terminal (promise 5). Adapters: the guard first on every
  agent's PATH (`docs/guard.md`), and each harness adapter's prompt reading (layer 6).
- **Must add:** #847's items; gap 6 (#349; Feedback 0afb26ba34, 5b5c826279, 04165f33bc; #717's force-with-lease
  push held overnight; a send-mail guard that stopped read-only checks; permission prompts in workers); #600's
  relay with a recommendation; #285's road (Shepherdr never pre-trusts a folder, skips the prompt or edits an
  agent's config; the runner's test folder is the developer's own configuration, [R](#the-runner-r)).
- **Proof:** no agent can answer such a prompt; the developer sees each within seconds; a held command shows as an
  ask with the developer's options; a prompt in a runner's or end-to-end run stops that run and shows under Needs
  you, and nothing answers it. Numbers: the prompt flow. Cheap end-to-end run.
- **Libraries:** the standard library's `shlex` to read a command's intent, with a rule table. bashlex considered (a
  dependency, and a full parse isn't needed to match intent).

### Layer 12: The page, then the service's sends (#837)

- **Builds:** quiet lines, pinned cards and marks over the WebSocket's revisioned patches and resume (task M, slice
  10); then the service's sends call the owner's `deliver` and `state` (slice 11; communication.md's TypeScript twin
  is not built). Dialogs, menus and popovers move to the headless primitives [The stack](#the-web-app) picks. Uses the UI skills
  and `docs/design.md` (AGENTS.md, "Industry standard first"). Deletes the service's old send paths and per-feature
  marks on the page.
- **Interface:** `subscribe(rev) -> patches | snapshot`, each patch naming its base revision; the page and the
  phone screen are its adapters.
- **Must add (#837):** 11a every hold reason survives to the page; 11b one sentence "why it waits and for whom" on
  the card; 11c card text from the typed reason; 11d a page that can't reach Shepherdr says so and shows nothing as
  running, no stuck "not delivered", no stale snapshot or suggested replies (#596, #704; Feedback dab79b0ab5 from
  #838's comment); 11e two tabs, a reload, a lost response, a stale cursor, a slow tab (#657); 11f patches show
  errors and never drop a section; 11g the 250 ms tests independent of file order; 11h "last confirmed save" (#599);
  11i no key presses rebuilt; the standalone Ajv code the page validates a message with, which layer 2 left out
  because nothing on the page validated one yet (from layer 2); an enum for the page's own words, replacing their raw compares in
  `test/closed-sets-raw.json` (from layer 2). Covered: 11j "Agent stopped" for a held worker (#715). #837's snooze UI (#674) moves
  to Roadmap. **The message marks** (the developer, on #837), read from Delivery's marks, never worked out on the
  page:
  - one check when the message is saved and sent;
  - two checks when the recipient's receipt arrives (the agent took it into its turn), and with several
    recipients, two only once all of them have;
  - a tap on the marks shows each recipient's own;
  - a message that couldn't be delivered gets a mark of its own, with its cause.

  Each is a test of what the page shows.
- **Proof:** 250 ms p95 commit to render, [the bridge rule](#the-bridge-rule) applied again; phone and desktop, two tabs, a lost
  response, a stale cursor, a slow tab; decisions 1 and 2 as the developer sees them (communication.md's old row 11
  proof, in full). Demo shots at 390 px and desktop, light and dark. Numbers: reconnect, bytes per tab. Cheap
  end-to-end run.
- **Libraries:** the own revisioned patch (`web/shared/patch.ts`), extended. fast-json-patch, rfc6902 and Immer's
  patches considered (none carries the revision and resume contract); partysocket and reconnecting-websocket
  considered (`web/src/live.ts` is 62 lines). **Base UI** behind `web/src/overlay.tsx` for dialogs, menus and
  popovers ([The web app](#the-web-app): React Aria the runner-up, shadcn/Tailwind not adopted); the page's own store
  on `useSyncExternalStore` kept (Zustand and TanStack Query considered); **Playwright Test** in CI for the two-tab,
  reconnect, stale-cursor and lost-response proofs; TanStack Virtual only if the long task list's measured render
  cost asks for it.
### Above the foundation: layers 13 to 19

Each layer here gets its full design when its turn comes: its own design note and its own Codex rounds (#850,
[Part 4](#4-the-system-one-layers-loop)), from its issue's "What this step must take in" comment, the paragraph
below and what the developer decides at [the checkpoint](#5-the-foundation-checkpoint). Nothing here is a design
yet, and nothing in the foundation waits on it.

- **Layer 13, task and review actions (#835).** Goal: hold, resume and amend as revisioned directives in the Start
  gate; review requests and results through the ledger, with the delta since the last round; the scheduler's passes
  moved to their owners. Must add: 9a to 9m, gap 5, #504; what a card shows for each hold kind, `landing` or
  `waiting-on`, and what ends it (#879, with layer 8; from layer 2). Depends on 6, 8 and 10.
- **Layer 14, checks run for the reviewer (#845).** Goal: Shepherdr runs the checks a reviewer asks for, from the
  repo's declared list, isolated from everything live by the operating system's own sandbox, and returns the
  results into the same round; a check that can't run or can't be isolated is `not-run` with why, never passed.
  Must add: #845's items, gap 4; the sandbox covers every child process the check starts (a browser included), on
  the round's fresh copy of its commit: on Linux bubblewrap, binding only the toolchains read-only and the copy
  and a scratch HOME read-write, with a private loopback, a private PID namespace and its own `/proc`; on macOS
  Seatbelt from `(deny default)`, reads only from an explicit list, writes only in scratch, no network or Unix
  sockets, process inspection and signals only to the check's own processes; nothing under the real HOME, no host
  socket, no secret. Each platform's runner switches on only after its own isolation test passes there. Proof: a
  permitted check's result reaches the same round; a refused request has no side effects; a check or its child
  reaching the real HOME, a secret, herdr-core's socket or the live service's port fails there, and so does one
  inspecting or signalling a harmless host process started for the test. Depends on 8 and
  13's review packet.
- **Layer 15, continue the hand-in (#836).** Goal: landing decisions typed and tied to the Merge gate's exact pair,
  so a hand-in is never asked twice. Must add: 10a to 10g, edge case 2; the landing decision's parent: layer 2
  proved that an open decision linked to its hand-in (`re`) is taken back before the hand-in closes, while
  communication.md puts the decision's id in `re`, which today's readers refuse as `unknown-conversation`, so this
  layer defines the parent and proves a late card can't be answered (from layer 2). Depends on 8, 10 and 13's review
  path.
- **Layer 16, other machines, then asks between projects (#838).** Goal: one row pushed or pulled between machines,
  with catch-up, then asks between projects on it (agentic.md Part 1). Must add: 12a to 12i, edge case 5. Depends
  on 9 and 10. Its limits are communication.md's.
- **Layer 17, settings' write side, then its travel (#839).** Goal: agentic.md Part 2 steps 3 to 6, layer 10's
  boundary extended to every key, and one coalesced notice per change. Must add: 13a to 13j, edge case 4,
  deep-modules.md's open items 4 and 5. Depends on 3c and 10.
- **Layer 19, the service's interface (issue to file).** Goal: the web contract (one JSON Schema per route, the
  WebSocket's events in the AsyncAPI file) and the service as the owner's web adapter, its routes in groups, the
  page's types generated. Depends on 5b and 12; its full use-case gate waits for 13 to 17. Numbered last, it lands
  before 18.
- **Layer 18, retire the old paths, last of all (#840).** Goal: what crosses layers goes (old stores and command
  names, the status ritual, the last state write outside the owner), each with its guard test; then #815, the page
  that explains Shepherdr's insides. Must add: 14a to 14g, gaps 7 and 8. Depends on each removal's replacement, 19
  among them. **Which way:** if the checkpoint picks a fresh core, this layer deletes the Python engine
  ([Which way](#which-way-the-core-is-rebuilt)). Its notes: [layers/18-retire-the-old-paths.md](layers/18-retire-the-old-paths.md).

Wherever a later layer touches other machines or macOS, it is proven on throwaway setups and once on the real pair
by phase 2's check before Stable moves up, since Insiders runs only on the Linux dev machine.

## 3. Every open issue placed

All 79 open issues in "4 · Core rebuild" on 2026-12-01, and #859, filed after. "Fixed" means a merged pull request already fixed it: it
closes on its "Live since" check (AGENTS.md), and the layer named keeps its test as a must-keep.

| Issue | What | Placed |
|---|---|---|
| #285 | Reviewers stop on a trust screen | Layer 6 (observed as a prompt) and 11 (only the developer answers) |
| #382 | Area tests missed another patch's break after rebase | Layer 8 (covered: ready's checks) |
| #444 | `hc wait` idle at turn 0 on a busy Codex reviewer | Layer 6 |
| #502 | Rounds with a focus each, Until clean | **Moved to 5 · Roadmap:** a new behaviour labelled later; layer 8 gives it the slot's lens field, so it needs no ledger change |
| #503 | A backup reviewer; an unreviewed task said plainly | **Moved to 5 · Roadmap** for the backup reviewer (never after a usage-limit refusal); "said plainly" is #673, layer 8 |
| #504 | Every finding answered and counted | Layer 13 (dispositions by id); the field in layer 8 |
| #588 | Every setting enforced or shown as advice | Layer 3c (the declaration's field), finished in 17 |
| #593 | An ask between Assistants followed to done | Layer 16 |
| #594 | Every hand-in lists what was decided | Layer 2 (the field), shown in 15 |
| #595 | Each promise shows its failure state | Every layer's proof (#834's 8i); closed by 18's last check |
| #596 | A page that can't reach Shepherdr says so | Fixed (#638); layer 12 keeps it (11d) |
| #598 | Delivered, not delivered, not yet confirmed | Mostly fixed (#626, #672, #769); layer 9 builds the rest |
| #599 | A save that couldn't be confirmed is flagged | Layer 5 (the store's save), shown in 12 (11h), settings in 17 (13c) |
| #600 | Prompts relayed with a recommendation | Layer 11 (and 9's prompt card) |
| #602 | Every switch shows its source | Mostly fixed (#637, #645, #777); layer 3c |
| #603 | Presets | Layer 17 (decision 4 added them to the lean list) |
| #604 | A project without git | Layer 8 |
| #605 | Which role is blocked and why | Layer 6, named on starts in 13 |
| #606 | Every automatic action shows its switch | Layer 13 (9i), sources in 17 |
| #618 | Brief review before start | Layer 13 (the hold), its read declared in 3c, its cap in 8 |
| #625 | ready checks a merge's own edits | Layer 8 |
| #634 | The overflow notice survives | Layer 7 (and 9's `messagesOf`) |
| #642, #644, #663 | Queue and closure notices dropped or told twice | Layer 7 |
| #655, #658 | The vision hold's wait shown; GitHub enforces it | Layer 8 (and 15's 10f) |
| #657 | A card's answer reaches the worker exactly once | Layer 9 (open PR #689: its tests are must-keeps) |
| #673 | An unreviewed hand-in says so | Layer 8 (open PR #691: its tests are must-keeps) |
| #674 | Snooze | **Moved to 5 · Roadmap:** the developer decided "Snooze later, not in the first build" (deep-modules.md); the Needs record keeps its reserved field |
| #696 | A space idle with fixable work, nobody told | Layer 10 (8i) |
| #698 | A reviewer's findings without scraping | Layer 13 (covered: 9m) |
| #702 | A wait held hours after "no reply" | Layer 9 (`settle` with no answer needed); its kind in 2 |
| #705 | A follow-up task the Assistant didn't know of | Layer 13 (9f); its news kind in 2 |
| #711 | Settings flip to defaults | Layer 17 (13a), the read side's test in 3c |
| #712 | Codex's injected log item hides reviewer logs | Fixed (`review_log.injected`); layer 6 keeps it |
| #714 | A task's question unseen for an hour | Layer 9 (covered) |
| #715 | "Agent stopped" for a worker held before it starts | Layer 6 (covered), shown in 12 (11j) |
| #717 | A force-with-lease push held by a guard overnight | Layer 11 |
| #727 | A task waiting on another machine's task | Layer 13 (9f, 9g), forwarding in 16 (12e) |
| #730 | The last mile | Layer 15 (its remaining slices), with 8 |
| #731 | A hand-up's answer retryable and the same | Fixed (#770); layer 9 keeps it |
| #732 | A Claude question's history names the hook's pick | Layer 9 (covered) |
| #736 | Codex keeps its own hook trust screen | Fixed (the bypass flag is never passed; `test_codex_hook_trust.py`); layer 6 keeps it |
| #741 | Review wake and reviewer starts, follow-ups | Layer 10 (8k, the wake) and 13 (9m, the starts) |
| #745 | A queued task's reason survives forwarding | Fixed (#764); layer 13 (9h) and 16 (12e) keep it |
| #747 | Triage's holds: person-only Clear, visible | Layer 8 |
| #750 | The developer's holds cleared only by them | Layer 5b (the caller check), holds in 8, landing in 15 |
| #754 | A plan-limit stop is never lost | Fixed (#757, #765, #779); layer 13 (9h) keeps it |
| #756 | Asking the developer never stops the Assistant | Fixed (#759, #776); layer 9 keeps it |
| #762 | Messages never cut silently | Fixed (#769); layer 2 (limits in the schema) keeps it |
| #771 | A local hand-in's Feedback row and its issue | Layer 15 (10e) |
| #793 | Focused reviewers, one lens each | **Moved to 5 · Roadmap:** labelled later; layer 8's lens field is what it needs |
| #815 | A page that explains Shepherdr's insides | Layer 18, its last item |
| #820 | Tasks vanish past 8 MiB | Fixed (#823); layers 1 (the fixture) and 5 keep it |
| #821 | Archived tasks stay in the live list | Layer 5 (PR #826 held; redone there) |
| #827, #828, #829, #846, #844, #830, #831, #832, #833, #834, #847, #837, #835, #845, #836, #838, #839, #840 | The layers | Layers 1 to 18, in that order |
| #848 | Stable and Insiders | The precondition |
| #859 | One project, one layout: fold the fork's own files into the repo | One mechanical change after this plan and #848's spec, before any foundation layer's next pull request ([the preconditions](#2-the-layers-in-order)) |
| #882 | Merge's default: your Assistant decides at ready | Fixed before layer 8 (#832) starts; its tests are must-keeps there, one line each in #832's comment: `test_landing.MergeAssistantDecides` (ready takes it and it waits for its checks; the decision opens once they finish, with their result; its answer lands it, through GitHub's merge call; a red check is its evidence, a passing rerun asks again, a red check after its Merge reopens it; only an answer to this decision merges it; the developer's holds still hold; a task Ready before the switch waits for their Accept), `TheSwitches.test_merges_old_words_still_parse`, and `test_settings_are_law.Overrides`' Merge tests (no card toward the developer, `add` too); and `test_landing.LandingDecisionStaysAnswerable` (the open decision stays answerable through the wait pass, Working or Ready, the same wait; a new commit or base withdraws it and asks again through the route that asked it (Merge's once its checks finish, When review isn't fully green's at once); a pull request retargeted on GitHub withdraws it, never asked again, and puts the task in Ready for the developer's Accept (#730: a release); any #730 hold's Accept is bound to the head and the branch its card shows (`landing_shown`) and lands only while GitHub shows both, compared in every case; Merge's request is never carried over a tests-or-docs commit; checks unreadable, running or unsettled at the merge wait as "Waiting for checks" and retry, only a red one goes to the worker) |
| #920 | Nothing waits for the developer that their Assistant can decide | Its Review, rounds and Proof cases: layer 10 (10b part 2, `test/test_assistant_decides.py`). Its reviewer-fallback and no-commits cases are fixed before layer 13 (#835) starts; their tests are must-keeps there, one line each in #835's comment: `test/test_review_fallback.py` (a reviewer's passing error starts once more, then the other CLI on that commit, said on the task and the hand-in; none left hands in Not reviewed with no go-ahead, and that record never speaks for a newer commit; a limit stays stopped and the developer's, its reset time shown on the task page, counted from the error's own log time, and passing that time starts nothing; a sign-in stays the developer's; no commits, no review, said so) |
| #921 | A send to a starting agent is held as a busy one is | Its narrow fix ("still starting" joins the held line) is made before layer 9 (#833) starts; its tests are must-keeps there: `service/starting-hold.test.ts` (held for its turn, never unknown; goes in once when the start settles and reads went; a second sent meanwhile goes behind it, in order, even while the first's try is on its way and the line moves meanwhile). The rest (once-only across a crash, Send again under one id, resuming without a page) is layer 9's |
| #898 | The chat's task lines: three follow-ups | Fixed before layer 12 (#837) starts; its tests are must-keeps there: `web/demo/fit-check.ts` (a task name with no break point wraps inside its line, status still seen, 320 and 390 px, Larger text), `web/plugins/chat/news.test.ts` (the logged merge queue warning is held back only while its task's line is among the cards drawn, so a line cut off by where a long chat starts leaves the warning), `web/plugins/tasks/chat-line.test.tsx` (a hand-in closed without merging keeps its record from the saved hand-in time; a quiet run, with its summary, has none) |
| #841 | Stop syncing with upstream | Done (#849 merged); closes on its Live check |
| #773 | Agentic Shepherdr | The parent of layers 16 and 17; open until both land |
| #774 | Trustworthy agent communication | The parent of the communication layers; holds the decisions; open until the finish line |
| #850 | The epic | Its Status is updated after each layer ([Part 4](#4-the-system-one-layers-loop)) |

**Obsolete:** none. Each fixed issue still has a must-keep test to carry, so none is dropped.

**From #774's gaps, with no issue of their own:** 1 → layer 5; 2 → layers 2, 8, 10; 3 → 4; 4 → 14; 5 → 8 and 13; 6
→ 6 and 11; 7 → 18; 8 → 18, and its fork-tooling half a follow-up outside the rebuild; 9 (a task's preview from
another device) → a follow-up outside the rebuild; 10 → 9. **Its seven edge cases** (2026-12-01, 16:13) are tests:
1 and 7 in layer 9, 2 in 15, 3 and 6 in 10, 4 in 17, 5 in 16. **deep-modules.md's six open items** are tests: 1 in
3d, 2 and 3 in 8, 4 and 5 in 17, 6 in 9. **The Feedback rows** deep-modules.md assigns to a module ("Open issues and
Feedback: the module each waits for") go with the layer that builds that module.

## 4. The system: one layer's loop

The Assistant runs it, as automatically as possible (#850). Only what is the developer's waits for them: prompts
only they may answer (trust, permission, sign-in), a change to the vision file, what VISION.md reserves for them, and
the go-ahead after the checkpoint ([Part 5](#5-the-foundation-checkpoint)). Once phase 2 is live, the Assistant
itself moves Shepherdr's own project into Insiders and moves Stable at the checkpoint, and announces each move
(#850).

**Keeping it moving** (#850):
- **Every 20 minutes** the Assistant checks the rebuild: answers waits, looks at every stalled or limit-stopped
  task, starts the next layer when this plan allows, and updates #850's Status. A stall gets its cause found and
  the task resumed or restarted. A plan-limit or provider stop is the developer's to lift (deep-modules.md, the
  Start gate): the check shows it with its reset time and never lifts it on the reset alone.
- **Every two hours** Codex audits the Assistant's own decisions since the last audit against the developer's
  recorded decisions (#774's comments, #850, this plan), as #850 asks. A decision found against them is undone, or
  brought to the developer when undoing it is theirs to decide.
- **A new Assistant session** restarts both before anything else, reading #850's Status and this file first, and
  runs the audit at once when one is overdue.
- **Plan usage has no cap.** The developer hears one line per finished layer, plus the daily note; otherwise only
  what is theirs.

**The skills each kind of work uses** (the developer, 2026-12-01). Every layer is built with them; its brief names
the ones that fit, and its design note says which it used:

| Work | Skills |
|---|---|
| Every layer's design note (step 3) | **codebase-design** for its modules, interfaces, ports and adapters; **domain-modeling** for one word per thing, writing new words and decisions where this repo keeps them: the person's words in `templates/assistant.md` ("The person's words") and docs/develop.md's Rules, the destination's in VISION.md's Words (on the developer's yes), a hard-to-undo choice in the area's spec beside this plan or a comment at the code (AGENTS.md, "Built to last") |
| Its code (step 5) | **tdd**: tests first, through the interface |
| A bug met on the way | **diagnosing-bugs**, its feedback loop first |
| A design question words can't settle | **prototype**, thrown away after |
| The protocol and the service's interface (layers 2, 5b's local API, 19) | **api-and-interface-design**, beside codebase-design |
| Every switch-over and old path's removal (steps 10 and 11), and every record migration | **deprecation-and-migration** |
| Logs, measures and the shadows' difference logs (layers 1 and 4, and any layer's numbers) | **observability-and-instrumentation** |
| CI, the install step and the notes app's daily runner (layers 1, R and 4, and any check added to CI) | **ci-cd-and-automation** |
| The web app's layers (12, 19, and any that touch the page) | AGENTS.md's UI skills: **frontend-design**, **better-ui**, **better-layout**, **better-typography**, **better-colors**, **better-accessibility**, the motion skills (**design-motion-principles**, **emil-design-eng**, **fixing-motion-performance** where it could jank), the phone ones (**mobile-responsiveness**, **mobile-ios-design**), and **web-design-guidelines** as the review pass before ready; **vercel-composition-patterns** for its components (the overlay on Base UI among them) |
| The web app's end-to-end tests (layer 12's browser cases, the use cases through the page) | **playwright-best-practices** |
| Templates and skills (layers 11, 18, and any that change what agents are told) | **writing-for-agents** |
| Every library's API (Bun, React, Base UI, Ajv, SQLite, Playwright, and any other) | **Context7**'s current docs, read before the API is used; the design note names the version read |

New skills join the repo by a pull request of their own (the last six by #853), and this table then names them.

For each layer:

1. **Start.** When every layer in a layer's "Needs first" has merged and switched over in Insiders, the Assistant
   starts its task: the brief points to this file's section and the layer's issue, sets the model and review rounds
   from the table (as the task's own values), and names what runs beside it.
2. **Read again.** The builder re-reads its files on main, the issue's comment "What this step must take in", the
   design specs' parts it names, and any pull request merged since this plan that touched its area.
3. **Design note.** The builder writes `layers/<n>-<name>.md` beside this plan, at most a few hundred lines: the
   interface (calls, promises, errors, order rules), its ports and adapters, the files it owns and deletes, its
   switch, each must-add mapped to a named test, the numbers it will measure, how records migrate, the library
   choice confirmed with versions, and what it leaves out. Where it differs from this plan, it says so and why.
4. **Design round.** `shepherdr-task reviewed <task> --design <the note>`: Codex reads the note against this plan,
   the issue and the design specs. It uses none of the layer's review rounds. The builder fixes each must-fix in the
   note and records the round; a second design round only if the first found a blocker. Then the note is committed
   with the code that follows it.
5. **Pin, then build.** Tests first (tdd), through the interface: the old behaviour the layer replaces is pinned by
   a test before it changes, then the new path is built beside the old, behind its switch (off) when the layer has
   one ([Every layer has these](#every-layer-has-these)), with the guard test for its module.
6. **Prove.** The layer's tests and its area's tests; its numbers against layer 1's baseline, written into the
   design note's "Measured" part; the ratchet; the cheap end-to-end run on a throwaway copy with the switch on, if
   the layer changes what runs (a layer whose new code nothing calls yet runs none; the layer that first wires it
   in runs it).
7. **Review rounds** as the table says, Codex, at the repo's Must fix level. **Every review converges the standard
   way** (the developer, 2026-12-01), design notes and specs included: a later round checks only the last round's
   findings and the diff since; anything else it finds is a follow-up, unless the diff caused it. When the must-fix
   count doesn't drop between two rounds, rounds stop, and the choice to split the work, simplify it, or land it
   with the rest as follow-ups goes through the project's Who decides switch: the Assistant when Who decides lets
   it, otherwise the developer, with a recommendation (#502 builds this into the product).
8. **An unreviewed last fix** (the rounds ran out): the Assistant has Codex read that fix alone before merge, as
   #850 asks, and merges on its pass. A blocker it finds is fixed and read again the same way.
9. **Merge** when the checks pass. **Installed in Insiders** by the install step, which every merge triggers.
10. **Prove it in Insiders, then switch over.** Two questions, asked apart:
    - **Did the layer change what runs** (a switch, a route, a process, a store, a prompt; anything but tests,
      measures and specs)? Then, switch or not, the cheap end-to-end run goes against the exact Insiders install,
      and the layer's use cases pass there by its gates ([Proving it in Insiders](#proving-it-in-insiders)). Only a
      layer that changed nothing that runs (layer 1's measures, a spec) skips this.
    - **Does it have a switch?** Then the Assistant turns it on in Insiders only after its shadow is clean (where it
      has one), runs the above with the switch on, and watches real use as the gates say.
    A failed gate turns the switch off (or the install back) and opens a fix in the same layer; nothing above it
    starts meanwhile.
11. **Delete the old path,** whenever the layer replaced one, switch or not (layer 19's old handler is one). The
    layer's last pull request removes the old path and the switch if there is one, adds the module's guard test,
    and brings the ratchet down. Same loop from step 6.
12. **Update #850.** The Assistant adds one line to the epic's Status: the date, the layer, its pull requests, the
    Insiders install tag, the cheap end-to-end verdict and token cost, its numbers against the baseline, the
    ratchet's counts before and after, and which layers can start now. It renames the layer's issue to "Core
    rebuild <n>: <name>" when the number differs, posts "Live since" per AGENTS.md, and leaves closing to the install
    step's rule.
13. **Tell the developer** in one line that the layer is done, with its link.
14. **Next.** Every layer whose "Needs first" is now met starts, those marked Beside together, keeping the "one at a
    time" files apart. **Except above the foundation:** once layer 12 is switched over and phase 2 is live, the Assistant runs the
    checkpoint ([Part 5](#5-the-foundation-checkpoint)), and no layer from 13 up starts until the developer
    has decided there.

### Proving it in Insiders

**The developer's direction (2026-12-01):** Shepherdr is proven by **real use of real models on a simple real
project**, driven through Shepherdr's use cases. There are **no fake agents**. Deterministic fakes (an in-memory
adapter, a fake clock, a recorded log fragment) appear only inside unit tests of a module's own logic. They are
never the proof that Shepherdr works. Cheap real models are fine for this workload.

This section takes Codex's proving research (2026-12-01): one promotion gate, kept per install tag and switch state,
and required before Stable moves. It overrides the research where the research would prove Shepherdr with scripted
agents or model-free runs.

#### The test plan: the use cases

Each use case runs end to end in Insiders on the notes app (below), with real Claude Code and Codex on cheap models.

| # | Use case | Passes when |
|---|---|---|
| U1 | **A task added and started** | The task starts once, on the right machine. Its agent works, and its status reaches the page. |
| U2 | **Questions to the Assistant** | A worker asks the Assistant two questions: one the Assistant answers itself, and one it hands up to the developer. While the Assistant owns a question, it has no red dot and no Needs you row (a question to the Assistant is Level 1: communication.md, "The red dot"). When one becomes the developer's, its Needs you row and one red dot appear in the same write; the developer's answer clears both in the same write. The answered card in the conversation stays pinned until the asker has the answer, then folds. Each question is answered once and reaches its asker. |
| U3 | **A review with findings and fixes** | The reviewer finds the planted defect. The worker fixes it, and the next round clears it. A check the reviewer asks for returns into its own round. |
| U4 | **Landing and merge** | The exact head and base are approved and checked, then merged once. A stale approval is refused. |
| U5 | **A cross-project ask** | Project A asks project B. It makes one task in B, even on a retry, and the answer reaches A. |
| U6 | **Settings changed by talking** | The Assistant proposes the change, and the developer accepts it. The new value shows with its source. Each agent it concerns is told once, and Undo works. |
| U7 | **A plan-limit stop and resume** | A real limit, reached on purpose: an account kept for this on its provider's smallest plan, spent down by notes-app tasks until it stops. The stop shows as such and nothing acts around it. The limit's reset alone lifts nothing: the stop stays until the developer's Resume, then work resumes. Never passed by a staged limit. |
| U8 | **A restart mid-work** | While an agent works, Insiders' service and then its owner restart. Nothing is lost or doubled, and the work goes on. |

**Each use case has two assertions.** The baseline assertion is what today's Shepherdr already does; it is graded
from the day the runner exists, and no layer may break it. The full assertion is the table's "Passes when"; it is
graded from the layer that builds it, and held by every layer after.

| # | Baseline assertion (from the runner's first day) | The full assertion, first required at |
|---|---|---|
| U1 | The task starts, its agent works, its status reaches the page | Layer 13: it starts once, even on a repeated start; on the right machine on two throwaway cores from layer 16 |
| U2 | Each question is answered once and reaches its asker | Layer 10 (the two levels and `may_settle`): the red dot and the card, as U2 says; on the page from layer 12 |
| U3 | The reviewer finds the planted defect, the worker fixes it, the next round clears it | Layer 8 (verdicts by slot); the check returning into its own round from layer 14 |
| U4 | The pull request merges once, at the head that was checked | Layer 8: the exact head and base, the record before the merge, a stale approval refused |
| U5 | The ask reaches the other project's Assistant by today's path and its answer comes back | Layer 16: one task in B, even on a retry |
| U6 | Asked by the developer, the Assistant changes the setting and the new value shows | Layer 3c shows its source; layer 17: the proposal, told once, Undo |
| U7 | None from the runner: a limit can't be reached cheaply every day. Layer 6's proof day reaches one first on the baseline tag (the stop shows, the reset alone lifts nothing, work resumes after the developer's Resume; this run is also layer 1's "limit over, resume" before-number), then on the candidate | Layer 6: the limit menu with its reset time and one continue; layer 11: nothing acts around it |
| U8 | The service restarts mid-work and nothing is lost or doubled | Layer 5b: the owner restarts too |

**The simple project: a small notes app** (the developer's choice, 2026-12-01): a web page and an API, with its own
tests, that grows task by task.
- **Where it lives:** its own private GitHub repo on the developer's account, never this one, worked only in
  Insiders, which runs only on the Linux dev machine.
- **It is a real project:** it keeps its history. The daily tasks work its real repo, and only they move its main.
- **Who creates it:** the runner's first part ([R](#the-runner-r)), before #848's switch-over, which needs it;
  R's second part runs it once phase 1 is live and layer 1 has merged.
- **Its second project,** for the cross-project ask (U5): R adds it with the first, as the lightest way the use
  case stays real (the API as a project of its own, say).
- **Its models:** workers and its Assistant on the lightest model that completes the use cases (R's design note
  names it, and a layer moves it up only when a use case fails for want of a stronger model); its reviewer on
  Codex at low effort.
- **No prompt in its runs:** its folders are trusted up front in the agents' own configuration, and a prompt that
  appears stops the run and goes to the developer ([The runner](#the-runner-r)).
- **Its pace:** at most 3 tasks a day, each picked to cover the use cases the layer in progress needs (a feature with
  a question to the Assistant and a review, say). More only on a layer's proof day (its step 10, the checkpoint, a
  Stable move), and then only the use cases that day needs.
- **Each use case has its brief and its grade:** code is graded by a test that starts red and tests that must stay
  green; Shepherdr's part is graded from the service's API, the receipts, and GitHub's actual pull request and
  check state.
- **Paired runs, on proof days only:** the baseline tag and the candidate each work the same brief in a
  short-lived private copy of the notes app, made from the same pinned commit with the same test inputs, settings
  and CLI and model versions. A copy's merges stay in that copy, which is deleted after.
- **A failure becomes a named case** with its own assertion, and is filed as Feedback (`shepherdr-task feedback`,
  kind bug).

#### What runs, and when (all automatic)

| When | What runs | Model calls |
|---|---|---|
| Every layer pull request | The interface tests, fault tests on throwaway real cores, and the repo's guards, with both switch positions where there is a switch; about five minutes. Fakes appear only in a module's own unit tests | Only where a fault test needs a live agent: cheap models |
| Every Insiders install | Install health; the day's notes-app tasks then run on that exact build | None beyond the day's tasks |
| Daily | Up to 3 notes-app tasks, covering the use cases the layer in progress needs. Between them the soak: Insiders left running with idle periods and reconnects, with process, socket and memory use watched. The schedule and its watchdog run outside the process under test, so a broken scheduler shows as a failure | The day's tasks only |
| A layer's proof day | The use cases the layer names that the week's tasks have not passed on its exact tag | Those tasks only |
| Every 15 minutes while a layer has a shadow | Shadow mode (below) | None |
| From phase 2 | **Dogfooding:** Shepherdr's own work, this rebuild among it, runs on Insiders. Before phase 2 it runs on Stable, and Insiders' daily use is the notes app | None extra |
| Before Stable moves (phase 2's promote, at the checkpoint and each move after it) | The end-to-end runner's six setups on the exact tag, every use case the changed layers name, and the rollback with its down steps after writes for every writer that moved; then phase 2's check on the real pair. A setup reported as skipped is not a pass | Those use cases only |

**Fault tests** use real processes, never a mock of one, and each fault hits the process that owns that boundary
on a throwaway core:
- the owner (the scheduler before 5b), which commits, is killed before a commit, and after a commit and before
  the wake;
- the service, the web adapter, is killed mid-request, with the owner left running;
- herdr-core is killed after a send and before its receipt;
- the scratch store's disk is filled;
- the link between two throwaway cores is dropped.

**The verdict:** one durable record for every committed action, even after a retry, and then, by what can be
known:
- **Where the outcome can be recovered** (a receipt, the session log, the store): exactly one effect, never lost,
  never applied twice.
- **Where it can't** (a lost receipt with an unreadable transcript, communication.md's retry rule): a durable Not
  yet confirmed, shown with its cause, and no automatic resend.
- An action never committed has no effect, and its caller is told so.

**Shadow mode**, GitHub's Scientist pattern ([Scientist](https://github.com/github/scientist)):
- **How it runs.** A layer's new code reads a real install's state read-only and computes its decisions beside the
  active path's, on the same inputs and clock. It logs every difference and never acts. It runs outside that
  install's processes, with the read-only fallback for the stores, no network, and no credentials that can act. It
  writes only its own difference log, never a store, so one writer per record holds.
- **Its source, named per shadow:**
  - **Stable's state,** where the records the decision reads exist there: 3a's Needs, 3c's effective values, layer
    6's five states, layer 8's verdicts and "would land", layer 11's guard verdicts.
  - **Insiders' active path beside its candidate,** where the records exist only in Insiders: layer 9's send gate
    and layer 10's `settle`, `may_settle`, wakes and readers read layer 7's conversation store, which Stable
    doesn't have. The candidate's code runs beside Insiders' installed path on the notes app's traffic.
  - A layer's design note names the source for any shadow not listed here.
- **The first shadow is 3a's.** It uses today's tooling: the existing Needs comparator (`web/shared/needs-compare.ts`)
  run over Stable's state, with its differences in a local file. Layer 4's logs take that file over later. The old
  Needs decisions are deleted only after the comparison is clean.

#### The gates

**Every layer fails at once on:**
- a lost or double-applied action;
- an unauthorized send or settle;
- a stale merge;
- a silent stall;
- a rollback after writes that loses a write;
- an unexplained shadow difference;
- a failed use case.

**Incomplete evidence holds and never passes:**
- a shadow's exception;
- a use case not run, or still pending;
- a provider outage;
- the daily cap reached.

**Shadows** run two working days, with each decision type covered.

**Numbers:**
- Hard limits: 250 ms p95 from commit to local render. A peer's receipt (layer 16), as communication.md's row 12
  says: 1 s p95 from commit to receipt where the receiver is pushed or woken; where it only pulls on its timer,
  its first row is found and a lost final receipt resent within that 15 s timer, never left to the 5-minute sweep.
- Budget limits: the recorded day's turn and prompt budgets.
- Everything else measured holds the layer if it regresses by more than 20% in two matched windows of at least 100
  events: p50 and p95, idle reads, GitHub requests, sweep repairs, the developer's interventions, tokens.

**On a failed gate in Insiders:**
1. The install step turns the layer's switch off at once.
2. If health still fails, it rolls back to the last healthy tag, but only where the rollback after writes is proven.
3. Otherwise progress pauses and the fix goes forward.

**Stable** moves only by phase 2's promote, after 48 healthy hours on the exact Insiders tag (the channels spec,
#848). A new merge starts the 48 hours again, so the checkpoint may hold a quiet merge window.

#### Each layer's use cases and gates

A layer passes its use cases in Insiders, by the gates above, before it switches over (step 10), and no layer
switches anything over before the runner (R) has taken the baseline. A use case listed before its full assertion's
layer is graded by its baseline assertion; from that layer on, by the full one. The use cases are listed in the
order of the table above. Each layer adds its own gates:

| Layer | Must pass in Insiders | Its other proof | Fails also on |
|---|---|---|---|
| R | The baseline assertions of U1 to U6 and U8 on the baseline tag, over a few days: the measure every later layer is held to | The notes app's two repos, the runner, the daily schedule and the watchdog; layer 1's flows as its numbers | A use case with no baseline numbers (U7 excepted, below) |
| 1 | None in Insiders | The timing flows | — |
| 2 | U1, U2 | Each language reads the same fixtures | A fixture that the two languages answer differently |
| 3 | U1, U2, U6 | Shadows: 3a (Needs), 3c (each effective value and its source) | A Needs count, owner or visibility that differs from today's without a named fix |
| 4 | U4, U8 (the service's restart) | Install health | A slow restart that rolls back; a real failure that doesn't |
| 5 | U1, U5, U8 | Faults: a kill mid-save, a full disk; the rollback after writes | A task lost or hidden; a write by anything but the owner |
| 6 | U1, U2, U7, U8 | Real CLIs on each adapter or version change; recorded log fragments in unit tests only; shadow of the five states | A wrong state shown; a missed event not recovered from the snapshot |
| 7 | U2, U8 | Faults around the commit and the wake; the rollback after writes | An alert lost or doubled |
| 8 | U3, U4 | Shadows of the verdicts and "would land" | Two slots' verdicts merged; a refused review not held; a stale head landing |
| 9 | U2, U3, U8 | Faults around the send and the receipt; shadow of the send gate | A send into an open prompt; ambiguous evidence shown as confirmed; one answer applied twice |
| 10 | U2, U5, U6 | The authority race and the synced revocation; shadows of `may_settle` and the wakes | A settle under revoked authority; a missed wake not recovered; the recorded day over budget |
| 11 | U1, U7 | Shadow of the guards' verdicts | An allowed command blocked; a developer-only prompt answered by an agent |
| 12 | U2, U3, U6 on phone and desktop, two tabs | Browser cases: a lost response, a stale cursor, a slow tab | 250 ms p95 missed; a stuck "not delivered"; a stale snapshot shown as live |
| 13 to 19 | At least the use cases whose full assertion the layer builds (the table above), and all eight for 18 and 19; each design note names the rest | Set in each layer's design note | Any gate above |

#### What it costs

- **The daily cost** (the developer: "don't go overboard"): at most 3 notes-app tasks. That is three worker
  sessions on the lightest model, three to six reviews on Codex at low effort, and a few turns of its Assistant:
  about 30 to 60 agent-minutes a day, and by a first estimate 2 to 4 million tokens, most of them cached reads.
  The first week's measured figure replaces the estimate and becomes the day's cap; the schedule stops at the cap
  and says so. A proof day adds only the use cases it still needs (at most the eight, at the checkpoint and layers
  18 and 19). Turns and tokens are recorded where the CLI shows them. Shadows, fault tests and dogfooding add none.
- **Agent hours to build:**
  - about 4 to 7 for the notes app's two repos, the runner, the baseline, the schedule and the watchdog (R);
  - about 5 to 8 more for the fault and promotion tooling, each piece built before the layer that first needs it:
    restart, full disk and rollback before 5; real CLI cases before 6; send and receipt faults before 9; the
    recorded day before 10; browser cases before 12; two-core cases before 16; route fixtures before 19;
  - about one per shadow comparison.
- **Machines:** Insiders' own machine time for the notes app, and read-only CPU and disk reads on the install
  each shadow reads.

## 5. The foundation checkpoint

**The foundation is layers 1 to 12:** the measure, the contract, the prepared modules, install health, the task
store, Agent state, the outbox, the Review ledger and the Merge gate's foundations, safe delivery, authority and
wakeups, the guards, and the page. Together they carry promises 1, 2, 3, 5 and 6 and the red dot, and the page is
where the developer feels them. The Review ledger is in it because it holds the most repeated failures (rounds,
reviewers that could not run) and runs beside the communication layers at no cost in time.

**The checkpoint waits for phase 2** ([the precondition](#2-the-layers-in-order)): Stable moves up only by its
promote, so the evidence below is gathered once layers 1 to 12 and phase 2 are both in. Phase 2 is designed after
layer 5 and built beside layers 6 to 12, so it need not hold the foundation.

**What Stable gets then:** the Insiders install tag with layers 1 to 12 merged, switched over and their old paths
deleted, after:
- **each foundation layer complete in the candidate, by commit ancestry:** the last pull request of each layer
  (its old path deleted, so no switch is left) is an ancestor of the candidate tag's commit. The layers' issues are
  #827, #828, #829, #846, #844, #830, #831, #832, #833, #834, #847 and #837. Whether those issues are closed is the
  developer's and is never read (#850: the Assistant moves Stable at the checkpoint);
- **every required assertion run again on the candidate itself,** with the final paths active: each use case's
  full assertion as far as layer 12 builds it, each foundation layer's gates, and its fault tests. A layer's proof
  on its own, earlier tag counts as history, not as this evidence;
- the rollback with its down steps rehearsed once on the exact tag, after writes, with every record kept;
- phase 2's check of the exact tag on the real pair, the Linux dev machine and the Mac, in isolated roots: the
  cross-machine use cases and the macOS checks, since Insiders ran only on the Linux dev machine;
- the full six-setup end-to-end run, green, with no prompt shown in any setup and none answered
  ([R](#the-runner-r); the foundation may be the rebuild's end, so its full run is here);
- the finish line's numbers measured against the baseline: 250 ms p95 to screen, no message lost or doubled, a red
  dot only when needed, fewer agent turns and tokens per task;
- 48 healthy hours on the exact Insiders tag, every use case passed by its gates, and every foundation
  layer's shadow clean ([Proving it in Insiders](#proving-it-in-insiders)).

The Assistant makes the move when all of these hold, and announces it to the developer with the numbers (#850: "Stable's
move at the checkpoint [is] done by the Assistant and announced"). A rollback after the move puts Stable back on its
last tag, the same way.

**What the developer decides after some weeks on it:**
- Whether it feels right. Anything that feels wrong while the numbers pass becomes a new target, a layer or a fix
  in the foundation, before anything above it.
- Which of layers 13 to 18 to build, in which order, or to move to "5 · Roadmap". The default is the order above.
- Whether Stable, after the checkpoint, follows Insiders on its own after a set time with no rollback (#848's
  switch), or moves only on their yes.
- What #824 (splitting big tasks) and #825 (model and effort by kind of work) found, and whether the table's model
  and rounds change for the layers left.
- **Whether to switch to a fresh core (way B)** for the layers left, by the conditions below.

**B's switch conditions** (the developer, 2026-12-01, #850). The rebuild stays in place (A) unless both hold:
1. **The foundation shows the Python owner repeatedly blocks the targets:** the finish line's numbers above, or a
   layer's own targets, missed more than once because of the owner itself (its language, its process or its
   store), not a fixable bug in one layer. The Assistant brings the measured cases from #850's Status lines.
2. **A Bun slice proves the same real flow:** one flow the Python owner carries (a task's changes through the
   owner, say), built as a Bun owner on a throwaway core, passing the same tests and layer 1's flows, including
   retries, a restart, use from another machine by `--on`, and a rollback after it has accepted writes. The slice
   keeps one writer per record: it is never switched on beside the Python owner for the same records.

The Assistant builds that slice only once condition 1 holds, as a task of its own with Opus and 5 review rounds,
and brings both results to the developer, who decides.

**Condition 1 can hold before the checkpoint.** A foundation layer whose hard gate is missed a second time because
of the owner itself is held, and so is Stable. The Assistant brings the measured cases to the developer then, not
at the checkpoint, and with their yes builds the Bun slice while the layer waits. The developer's decision on B
comes before that layer goes on; if it is A, the layer's fix goes forward in Python. If B is chosen, the slice's
design note, reviewed by Codex as step 4 is, first gives the held layer its way forward: which of its parts the Bun
owner builds, in which task, and that the layer's gates run again on that build before anything above it goes on.
Then it says how the layers after it and 13 to 19 change ([Which way](#which-way-the-core-is-rebuilt)) before any
of them starts. A full rewrite (C) is considered only if a concrete product need makes the current web and plugin design
uneconomic.

Until the developer decides, no layer above the foundation starts.

## 6. Agnostic and agentic, made concrete

None of these is added in the rebuild itself (the developer, #774: "none is added in the rebuild itself. DeepSeek
comes later, through another harness or direct calls, chosen per project"). Each is what the rebuilt core makes a
small change.

**A new harness (another coding-agent CLI)**, after layer 6:
1. One adapter file at the harness port: how to start it, type in under its paste limit, find a message taken
   (its session log, or only evidence 1 and 3), its prompts, its wait limit, how it ends or could not work.
2. On a throwaway core with the real CLI, fill its prompts table and prove its evidence. Until then Delivery holds
   its messages and types nothing ([G9](communication.md#g9-the-developers-protections-hold-at-every-send)).
3. A value in the settings declaration's Agents and models rows; the guard first on its PATH (`docs/guard.md`).
4. Its row in `docs/agents-and-terms.md` with the provider's rules, before anyone runs it.
5. The shared adapter tests, one table run against every adapter, pass for it.

**A new provider**, after layers 6 and 17:
- **Through a harness that supports it** (a CLI that takes another endpoint or model): a provider is settings, not
  code. A row in the declaration names it, its model list and the secret it uses by name (`shepherdr-secret`), and
  the harness adapter passes it through the CLI's documented flags or environment. Chosen per project through
  Agents and models, its source shown.
- **Direct model calls** (no CLI): a harness adapter of its own whose "terminal" is a small runner under
  herdr-core: it reads the typed messages it is sent, calls the model, and answers through `shepherdr-task send`.
  Its taken evidence is the call's own answer. It fits roles that write no code (researcher, advisor, judge). The
  runner uses the provider's own SDK or one OpenAI-compatible endpoint; a multi-provider library is chosen then,
  and the security record counts (LiteLLM's 2026 package compromise is why it is not the default).

**A new role**, after layer 2:
1. One profile in `protocol/roles/` (or a plugin's folder): its position (staff), scope, whether it writes (`none`
   unless it is the task's one writer), the kinds it sends, receives and subscribes to.
2. One fixture that plays it: what it may do and what it is refused, the developer's yes among the refused
   (`fixtures/researcher.json` and `advisor.json` are the pattern).
3. Its instructions as a template, and a row in Agents and models for its harness and model.
4. No kind, schema or core change. It speaks with `shepherdr-task send <kind>`.

**How an agent customizes Shepherdr through the protocol**, after layer 17 (agentic.md, Part 2):
- **Read:** `setting get|list|history` shows every effective value with its source and history.
- **Change by talking:** the developer says it; the Assistant runs `setting set` citing that message, and `change`
  applies it only when the message names that setting and value plainly. Anything less plain becomes a proposal.
- **Propose:** an agent's own change is a `proposal` message: one exact change at the revision it read. Needs raises
  it as the developer's card with three answers: **Approve** (applies it once), **Deny**, **Don't ask again** (no
  agent proposes that setting in that place again; shown beside the setting with Undo).
- **Undo:** every change, answer and standing answer is a line in the change record, undone from the card or from
  the setting's own row, or with `setting undo`. An undo is a new change, told like any other.
- **Who is told:** each running agent the change applies to gets one coalesced message on its next turn, with a
  mark per agent; what a start fixed (agent, model, effort) says it changes at the next start.

## Conflicts settled

Where specs or issues disagreed, the developer's decisions won. Each settled here:

1. **When the old path goes.** Safe rebuilding (#774, the Assistant's call on the developer's "you decide") kept
   the old path until row 14; the developer's later "how the rebuild goes" says each layer is switched over and the
   old code deleted. Settled: each layer lands behind its switch, is switched over in Insiders, and its last pull
   request deletes the old path. Layer 18 removes only what crosses layers.
2. **Install cadence.** #846 proposed installs once a day during the rebuild, awaiting a yes; #848, the developer's
   own ask, has Insiders install every merge and Stable move only to what Insiders proved. #848 wins; the once-a-day
   proposal is dropped.
3. **The full end-to-end run.** deep-modules.md repeated #730's six setups after each module; the developer decided
   the cheap run after each layer that changes what runs, and the full run at the end. The full run is at the
   checkpoint (the foundation may be the end) and at layer 18.
4. **Snooze.** #833 and #837 list snooze (#674) as must-adds; the developer decided "Snooze later, not in the first
   build". #674 moves to "5 · Roadmap"; the Needs record keeps its reserved field.
5. **The order.** #774's order of 12:14 (Needs; Agent state and the ledger; Delivery; gates; settings) predates the
   developer's "communication first" (20:31) and communication.md's rows. The later words and the rows win, re-ordered
   here only by base-up and dependencies ([Why this order](#why-this-order)).
6. **Behaviour before Stable and Insiders.** communication.md's rows started at once; #848 says no layer that
   changes behaviour merges before it is live. Both hold: 1, 2 and 3a may merge before it, nothing else.
7. **The worker's checks.** communication.md's task K included them; #845 makes them a step of their own. Layer 14
   owns them; layer 13 builds K without them.
8. **Numbers in issue titles.** "Core rebuild N" followed communication.md's rows. The layer numbers here win; the
   Assistant renames each issue as its layer starts.
9. **Review rounds.** #850 asks 3, or 5 for big layers; the repo's Review rounds setting is 3. The table's number is
   set as each layer task's own value, and shows as such.
10. **Fixes from before the freeze.** Open PRs #689 (#657), #691 (#673) and #826 (#821) predate the core freeze
    (AGENTS.md: a module being rebuilt is changed only by its rebuild task). Their tests are must-keeps of layers 9, 8
    and 5. Whether #689 and #691 merge first or close in favour of their layer is the Assistant's call before that
    layer starts; #826 was held for data-loss risks, and layer 5 redoes it.
11. **TypeScript twins.** communication.md and agentic.md give `effective`, `deliver` and `state` a TypeScript twin.
    The developer's direction for the industry standard ([The stack](#where-state-lives-and-who-owns-it)) makes one
    owner in Python: the service asks it, and no twin is built. The bridge rule stays as communication.md wrote it
    ([The bridge rule](#the-bridge-rule)).
12. **Who moves Stable at the checkpoint.** #848 moves Stable on the developer's yes or by a timed switch; #850, the
    developer's later direction, has the Assistant make the checkpoint's move and announce it. #850 wins for the
    checkpoint; after it, the developer picks #848's switch or their yes ([Part 5](#5-the-foundation-checkpoint)).
13. **The rebuild's reach.** The epic and communication.md's rows covered the communication core; the developer
    widened it to the whole product, bottom up. [The whole product](#the-whole-product-base-to-top) gives every
    area a verdict, and the rows and #844 to #847 sit inside it.
14. **The schema checkers.** Layer 2's branch built an own draft-07 checker per language to keep the zipapp
    dependency-free; the service research recommends checkers that read the schema. Both hold: Ajv replaces the
    TypeScript checker behind its interface, and the Python one stays until a build-time generated checker matches
    it ([The contract's tooling](#the-contracts-tooling)).
15. **Where the owner lives.** The task tool's research proposes moving shared task operations to one Bun owner;
    this plan keeps the owner in Python through the foundation, and the developer decided the same (#850: in place
    through the foundation, way B by its conditions at the checkpoint).
16. **The headless primitives.** An earlier draft of this plan picked React Aria Components; the web research
    picks Base UI. Base UI wins ([The web app](#the-web-app)).
17. **How Shepherdr is proven.** The proving research proposed scripted agents, a model-free soak and a staged plan
    limit; the developer decided real use of real (cheap) models on a simple real project, through the use cases,
    with fakes only in a module's own unit tests. The developer's direction wins
    ([Proving it in Insiders](#proving-it-in-insiders)).
18. **What moves Stable at the checkpoint.** The channels draft waits for all checkpoint issues to close; this plan
    leaves closing issues to the developer and has the Assistant move Stable (#850). Promotion reads completion by
    commit ancestry and the assertions run again on the candidate instead
    ([Part 5](#5-the-foundation-checkpoint)); phase 2's promote takes that evidence.
19. **The caller check.** #834 opens layer 10 with it; it moves to 5b, where every call first reaches the owner,
    so layers 7 to 9 write `from` and holds with it from the start.
20. **A clock on an overflow.** #831 says a pending wake's overflow "expires or escalates"; #774's decision 4 lets
    only Ask me after act on a clock. Decision 4 wins: the overflow stays visible with its count and cause, and its
    age changes only what is shown (layer 7).
21. **Stable and Insiders in two phases.** #848's spec put the move of Shepherdr's own project, promote and
    rollback across channels before any layer; the Assistant cut it to phases (2026-12-01). This plan relies on
    phase 1 only, and the checkpoint and Stable's move wait for phase 2, designed after layer 5
    ([the precondition](#2-the-layers-in-order)).
22. **The page's identity.** An earlier draft of this plan asked for a passkey or a code from a signed-in page; the
    developer had turned down both (#274). 5b takes the approved boundary instead, slice 1 of #695's app-yes-gap.md: the
    process family and the Tailscale path, with no new step.

## Not proven here

- This is a plan. Nothing in it was built or run. The layers in progress (1, 2, 3a, and #848) were read on their
  branches only to keep their choices (an own schema checker and generator, stdlib in Python).
- The four library researches' numbers (versions, downloads, release dates) were taken as they gave them, not
  checked again here; their estimates are agent hours without review or rollout.
- The model choices are judgments of how much each design note leaves open; #825's benchmark may change them.
- Library versions and maintenance were read from project pages on 2026-12-01, some from search results only; each
  design note confirms its own.
- Whether the foundation as drawn is what the developer wants to judge after some weeks is the developer's to say
  at the checkpoint.
