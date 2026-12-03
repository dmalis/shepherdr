# The whole task life, setup by setup

An end-to-end run of a task's whole life (dmalis/shepherdr#730): the person asks a space's Assistant, a worker builds
it, a reviewer reads it, and it merges or waits for the developer's Accept. The same run is done five ways (#730), and
two more setups prove the rebuild's U2 and U6 (dmalis/shepherdr#861, docs/specs/rebuild.md "Proving it in Insiders"): a
worker's questions to its Assistant, and a setting changed by talking. The first run is a baseline. The second, on a green main, uses the same command.

```sh
python3 test/e2e/run.py                 # all of them, in order
python3 test/e2e/run.py careful mvp     # some, by name
python3 test/e2e/run.py all --out <folder> --keep      # leave the clones as the run left them
python3 test/e2e/run.py careful --reviewer claude:sonnet   # another reviewer for the one-reviewer setups
```

The throwaway keeps Settings › Agents › Trust task folders off, as shipped, and the runner has no option that turns
trust on: an agent that meets a trust screen stops the run ("stopped on a prompt", below). Two runs share the scratch
repo and reset its main, so only one runs at a time: a run takes the one slot under a lock, and a second run waits for
it and says so ("The test folder, the slots and the developer's step", below). Each report names the Shepherdr commit it tested and the main under
it.

The report goes to `<out>/report.md` and `<out>/report.json`, and a proof page to `<out>/proof/index.html`. The
default `<out>` is `test/e2e/out/<time>`, which git ignores. The run exits 0 when no setup failed. A setup that can't
run yet counts as "not run", not as a failure, and a setup that ends at the developer's Accept ("reached the developer's
Accept", below), or at the developer's answer (U2, below), is neither a pass nor a failure. A setup whose proof is
missing or ambiguous gets **UNPROVEN** with why: never green, and never counted: its record has no `pass` (null, not
`false`) and it doesn't fail the exit code. A missing observation is that, never a failure.

```sh
python3 test/e2e/report.py <out>                                  # the page again, after writing <out>/findings.json
python3 test/e2e/report.py <all> --from <run1> <run2> --note "…"  # one report from two runs (a re-run setup wins)
python3 test/e2e/report.py <all> --from <run> --diagnostic <other-run> --diagnostic-note "…" --source "<sha>"
    # a run under another setting kept whole beside the verdicts, never as one
```

`<out>/findings.json` is the problems list the page shows: `[{"what", "ref", "setups"}]`, each problem's Feedback key
or issue, written by whoever recorded them. `<out>/since.json` compares with an earlier run:
`{"for_you": ["…"], "setups": [{"setup", "before", "before_why", "moved"}], "not_proven": ["…"]}`; the page opens with the "For you" lines
and puts each setup's earlier verdict beside this run's, under "Since the first run", and ends with the "Not proven" list.

## No prompt is ever answered

The runner presses no key, types nothing and **answers nothing** an agent asks: it has no answering path at all (no
answer to a question card, no choice, no word filter on what a card is about). A run **stops there** with the verdict
**"stopped on a prompt"**, never a pass, whatever else happened, when:
- any question or permission card of an agent of the setup is open (the Assistant's, a worker's, a reviewer's);
- an agent shows a trust, permission, sign-in, model or hooks screen of Claude Code or Codex, whatever status hc reports;
- an agent is blocked, has reported no status (null too) or has a menu open for longer than 90 seconds.

Every terminal of the setup is looked at unless it is positively a plain interactive shell. hc names the program in a
terminal's `foreground` (`{"name": "claude"}`), and a terminal may have no top-level `agent` field, so the program is read
from either. A shell still running its launch command (Fish keeps `fish -ic "claude; ..."` in front while the agent runs) is
not a plain shell: the runner asks Shepherdr's own classifier (`agents.front`: a `-c` flag or `--command` in the argv), not a second rule. Codex's hooks-review screen is a prompt whatever its status, read from its
heading as a line of its own or from its two choices as lines of their own, never from prose that merely says the words.

**A prompt is ruled out only once its hold has run.** A setup never ends (after its merge, at the developer's Accept, on a
wait) while an agent of it is blocked, has no status or has a menu open for less than 90 seconds: it waits that hold out,
and stops on the prompt if it holds (a visible wait for the developer is no exception). **A run with any prompt check
unresolved never reports PASS:** a check is unresolved when such a hold is still running as the setup ends, a screen could not
be read at the last look, an agent's card is there but could not be read (named by its file: an open prompt, never no
card), or hc's terminal list could not be read (a failed `hc ls`, or an answer that is no list of terminals, is a list that could not be read). Each check takes one look
at the terminal list and keeps every running hold when that look fails; another list taken for something else never stands in for it.
A setup's last look (`settle`) is the same polling as the loop's, and the one scan at the end: a dialog first seen there is waited out, not ended as unresolved at 0 of 90 s. A saved report from
before runs kept this record can't be judged PASS again ("not proven (old run)"): a fresh run is the proof. The verdict is "prompt check unresolved". It is one rule, in the one judge every setup's verdict goes
through (`setups.stops_on_a_prompt`), tested through whole setups (`test/tools/test_e2e_driver.py`).

It reports the prompt (which terminal, which folder, what it shows) for the developer, and reads the service's snapshot, the
cards a page gets (`test/e2e/snapshot.ts`), for up to 30 seconds. A card counts when it is a **Needs you card linked to that
terminal**, by the link it carries as data (its id `scr-<address>-<n>` or `<address>.<began>.<pid>`, `question.terminalChat`, or a
sign-in card's own terminal, `question.login.address`, when the card opens that terminal (`t:<address>`) or its own chat, which the
service sets only while it routes that chat there), a trust card that shows its folder counts only when the folder the service
matched it to (`question.trust.matched`, trust-tip.ts's one matcher: in full, cut or shortened, never by the last name alone) is the
terminal's, and its words name **that** prompt (a word of what was observed, so a card about a model prompt does not pass for a command to
run). Words that merely mention the terminal's address, a card of another terminal, or one for the folder alone are no card for
it. A silent or vague card is recorded as a problem. The developer answers in that agent's own
terminal; the runner never does. **No answer to a prompt, by anyone, counts
toward a green task:** every setup's judge, the MVP judge included, fails a run that stopped on a prompt, and a saved run
from before this rule that answered one is judged red when the report judges it again.

The test projects avoid prompts by configuration instead: the runner's clones are fixed folders the developer trusts
once, and a run stops before any agent starts when one isn't trusted.

### The test folder, the slots and the developer's step

Test projects live under one folder on the Linux dev machine: `~/development/shepherdr-test/` (the `SHEPHERDR_TEST_FOLDER`
environment variable moves it; `TEST_FOLDER` in `run.py` is the one constant that reads it). It holds the notes app's
two clones (`notes-app`, `notes-api`, private repos on the developer's GitHub account) and, under `e2e/`, the runner's
**slots** (`slots.py`).

Claude Code trusts each git repository at its own root: a trusted parent folder does **not** cover a repository below it
(its changelog: "each repository now requires its own trust confirmation"). So a clone made fresh for every run could
never be trusted ahead of time. The runner keeps fixed folders instead, as CI runners keep a work folder and clean it
between jobs. One slot, `slot-1`, holds one clone of the scratch repo per setup:

```
~/development/shepherdr-test/e2e/slot-1/e2e-hands-off
~/development/shepherdr-test/e2e/slot-1/e2e-careful
~/development/shepherdr-test/e2e/slot-1/e2e-mvp
~/development/shepherdr-test/e2e/slot-1/e2e-ask-first
~/development/shepherdr-test/e2e/slot-1/e2e-main-breaks
~/development/shepherdr-test/e2e/slot-1/e2e-questions
~/development/shepherdr-test/e2e/slot-1/e2e-settings-by-talk
```

(`slot-1/worktrees/` is the throwaway's `tasks.worktree_root`; the runner empties it each run.) Each run:
- **takes the slot under two locks**: the slot's (`e2e/slot-1.lock`) and the scratch repo's (`~/.cache/e2e-locks/<owner>-<repo>.lock`),
  because two runs with different `SHEPHERDR_TEST_FOLDER`s still share the one GitHub repo. Both are kernel `flock`s: a
  killed run lets go of them. With no free slot it prints "waiting for a free slot" once and waits; it resets nothing and
  touches no GitHub until it has them;
- **refuses what something still runs in**: if any process has its working folder inside what this run resets or uses
  (the picked setups' clones, the slot's `worktrees/` folder, and the slot folder itself, where the run's own `tick` starts; Linux `/proc`, it sees nothing elsewhere), the run stops
  naming the pids and resets nothing: stop them, then run again. An unrelated process in the clone of a setup this run did not
  pick (a shell left in `e2e-main-breaks` during an `mvp` run) is named in one line, "left alone: … is in use", and does
  not stop the run. The scratch repository's own pushes use a temporary clone, never a slot folder, so none is checked.
  A slot folder that is a symlink is refused (nothing is made in what it links to). A run that goes on writes its slot's folder
  next to the scratch repo's lock (`<lock>.run`) and takes it away when it ends normally (a trust stop writes none); a retry from another `SHEPHERDR_TEST_FOLDER` reads it and, since it
  cannot know which setups the killed run picked, stops if anything runs anywhere in that old slot, before it resets
  anything (a record without the throwaway's id, from before it was kept, gets this rule even in the same slot). The record also holds the run's throwaway's id (its mark, `SHEPHERDR_THROWAWAY`, in the environment of its
  service, core and agents): a retry stops, naming the pids, while any process with that mark still runs, wherever it
  sits (it never signals one). At its end a run removes only the empty folders of `worktrees/` it made itself, never one that was there
  before it started. The locks are the
  kernel's and held for the whole run, so a run killed hard (SIGKILL) frees them at once; its throwaway's agents may run
  on, which is what this check is for, and the scratch repo may still be in their use until you stop them;
- **checks Claude Code's own record before any agent starts**: it reads `$HOME/.claude.json`, read only, the file the
  throwaway's agents read (they start with `HOME` and no `CLAUDE_CONFIG_DIR`), for each picked setup's folder. When one
  isn't trusted it stops at once with "trust these folders first:" and the exact folders, rather than meeting the prompt
  in the middle of a run. While it still holds the slot, that stop clones any of those folders that don't exist yet and
  touches nothing when they all exist (it makes the scratch repo only when GitHub says there is none, and never resets
  an existing one), so you can run `claude` in each. The runner never writes trust;
- **resets each clone to the starting commit** when its setup starts: `git fetch`, then `checkout -B main` and `reset
  --hard` to the remote main (which the run's scratch-repo reset has just made), `git clean -ffdx` (files, ignored
  files, nested repositories), its other branches and extra worktrees removed, stashes cleared. At the end of the run
  (not with `--keep`) each clone goes back to that same starting commit, not to a main its landed tasks moved on. The
  reset checks first that the folder is a clone of the scratch repo, that the slot's `worktrees/` is a real folder of
  the slot (not a link) and that every worktree of the clone sits in it; a folder that fails is refused and left alone,
  never wiped. The runner deletes only what it can prove it made: a task's worktrees are removed by `git worktree
  remove` for the worktrees git lists under that clone and inside the slot, then `git worktree prune`, never by deleting
  folders. A link (the slot, a clone, the worktrees folder or anything in it), or a path that resolves outside the slot,
  is refused; anything in `worktrees/` that git does not list under a clone stops the run with its path named, for you
  to look at, and is left in place.

**The developer's step, once, in each agent's own configuration:**

- **Claude Code:** run `env -u CLAUDE_CONFIG_DIR claude` in each of the seven folders above and answer "Yes, I trust this
  folder". Claude Code keeps it in `~/.claude.json`; the run's agents start with `HOME` and no `CLAUDE_CONFIG_DIR`, so
  that is the profile to trust in. The folders are the same on every run, so this is once. A task's worktrees of a trusted
  clone are covered as a worktree of any trusted project is (**not verified here**: if Claude Code asks in one, the run
  stops on it and its stop names the terminal and the folder).
- **Codex:** trust is **per folder**: add, for each of the same seven folders, with the real absolute path:
  ```toml
  [projects."/abs/path/to/development/shepherdr-test/e2e/slot-1/e2e-careful"]
  trust_level = "trusted"
  ```
  An entry for a parent folder is **not** taken to cover the clones below it: Codex's own source decides trust from
  the project's path, which is the repository root (`resolve_root_git_project_for_trust`, `codex-rs/git-utils/src/trust.rs`
  in github.com/openai/codex), and its docs say nothing of a parent's trust reaching a child. The same function resolves a
  linked worktree to the main repository's root, so a task's worktree of a trusted clone is covered by the clone's entry (read
  from Codex's source, not tried here: if it shows its trust screen anyway, the run stops on it and its stop names the
  terminal and the folder; the developer then answers it in that terminal). The runner sets no trust for Codex or Claude Code, and it has no option
  that does.

A run's task worktrees sit in the slot (`slot-1/worktrees`), beside the clones they belong to.

## What it needs

- `gh` signed in to an account that can make a **private** repo. The run creates or reuses
  `<you>/shepherdr-e2e-scratch`, refuses a public one, and puts a tiny project on its main: `project/`, one module, a
  test and a CI check. Each run resets main to that project, closes open pull requests and deletes other branches. It
  never deletes the repo.
- `claude` and `codex` installed and signed in, as you use them. The run only starts them with their documented flags.
  It never reads plan usage and never touches their settings or sign-in files.
- `bun` (the service), `hc` (herdr-core) and Python 3.

Cost: the Assistant runs on Claude Sonnet, the worker on Claude Haiku, and the reviewer on Codex gpt-6-luna at low
effort (`--reviewer` changes it; the report then says which ran). Each task is one function with one test and at most one review round.

## What it touches

Only throwaways. `test/throwaway.py`'s `Service` starts a service and a herdr-core of its own, with their own session,
runtime folder, data folder, task store, settings file and Herdr app home. All of them are removed at the end, or on
Ctrl-C or SIGTERM sent to the Python process itself. A SIGKILL, or a tool that kills the shell around it, skips that:
then run `XDG_RUNTIME_DIR=<its run folder> HC_SESSION=<the printed session> hc server stop`, and remove its
`shep-svc-*` and `shep-svr-*` folders and `~/.local/state/herdr-core/<session>`. The slot's lock needs nothing: the
kernel drops it with the process, and the next run resets the slot's clones.

Each setup uses its own fixed clone of the scratch repo, in the slot (`~/development/shepherdr-test/e2e/slot-1/e2e-<setup>/`),
reset to the starting commit, and adds it as a space. Its task worktrees go in the slot's `worktrees/` folder (the
throwaway's `tasks.worktree_root`). The run watches only the agents working in a setup's clone or that worktrees folder:
an earlier setup's agent left on a screen is never the next setup's wait. At the end the run resets the clones it reset
(git removes their worktrees) and removes the empty folders of the slot's worktrees folder, by exact names, never anything
matched by a pattern and nothing under
Shepherdr's own worktrees folder, which belongs to the live Shepherdr. The clone folders stay (they are the trusted
ones); `--keep` leaves them as the run left them, for you to look at, and the next run resets them.

## How it plays the person

Only through the service's API, the way the web app does:
- it sends the setup's words to the space chat;
- it answers no question card: an open card of any agent (a card's id starts with its terminal) stops the run, and the
  question is kept in the report, unanswered. A card the Assistant raises with `shepherdr-task alert` is a wait on the
  card, and the setup ends visibly;
- it **never accepts**. A setup whose story needs the developer's Accept (careful, ask-first) ends at that Ready card
  once the Needs module says the developer's Accept is what it waits on (`snapshot.ts`'s `asked.accept`, Needs' `acceptOf`: its
  card shows Ready and a need of the developer's holds that Ready card) and that Accept merges (`ready-words.ts`: a card that closes
  a task that changed nothing, or marks done one that worked in the folder itself, is another decision). A branch waiting on its
  Assistant's landing decision is a wait, never the Accept, whatever its saved words say. The verdict is **"reached the developer's Accept"**: neither a
  pass nor a failure. Its judge checks everything up to that card (the task, its review, the card's own words and, for
  ask-first, that it names the match), and fails a run that merged with nothing accepting it. A Ready card that sits is never guessed to be a wait on the
  developer: its Assistant's landing decision can take minutes, and only Needs says whose a wait is. An older saved
  run's guess is still marked so, and never counts as the wait careful and ask-first need (a setup that needs no wait,
  like hands-off, is judged as before). **The merge after an Accept is not proven here yet.** The developer's own acts go only through the way their
  own tools reach Shepherdr, a request from outside every agent's terminal, which layer 5b gives its caller boundary
  (docs/specs/rebuild.md); the data folder's token alone is never the developer. Once 5b has landed, the Accept and the
  merge after it are proven by a run that gives it that way;
- it **never answers a worker's question** its Assistant handed up, and never takes a step only the developer may take
  (questions, settings-by-talk): the question's setup ends there, as at the Accept, with the verdict **"reached the
  developer's answer"**, neither a pass nor a failure;
- when a task sits in To do for 2 minutes after it was added, it asks "Is it running? Please start it now." That
  counts as a person action and is recorded as a problem;
- it keeps the chat's open-on-a-page flag fresh.

Whether a task waits on the person, and why, is the Needs module's answer over the service's snapshot (the needs that
are the person's, each with its own reason: `asked.person` from `snapshot.ts`), never the task's saved words: a branch held
for its Assistant's landing decision is the Assistant's, not a wait on the person. It never types into
an agent's screen or answers a card (see "No prompt is ever answered"). The terms table in
[docs/agents-and-terms.md](../../docs/agents-and-terms.md) has this run's row.

## How it judges

- **Landed** means Shepherdr said merged and GitHub's own record of the task's pull request (`gh pr view`) says
  MERGED, with the head Shepherdr knew and no failed checks.
- **A wait the card shows** is a need the Needs module says is the person's, with its reason. An agent's screen (and
  an older run's guess) are kept apart, and only the card's wait passes careful and ask-first.
- **Reached the developer's Accept** (careful, ask-first): the card's own wait on the developer, at the Ready card, with
  nothing merged and nothing accepted. A saved run from before this rule that accepted a card is judged red when the report
  judges it again.
- **Questions to the Assistant** (questions, U2): the worker's typed asks (`shepherdr-task ask`) are found by their ids on
  the task's record, the replaced one on the newer one's `prev`. What became of each is the ask module's answer
  (`shepherdr-task wait-for <id>`, `ask_wait.look`), the same the worker gets: queued, delivered, answered with its words,
  settled or closed. Whether one was handed up is Needs' answer: a need of the developer's, `wait:<the ask's id>`, from
  the hand-up (`snapshot.ts`'s `asked.person`). The first, which the developer's words settle (name the function plus
  or add: plus), must be answered, and never handed up; the second, their own product decision, must be handed up and
  not answered or settled by anyone (the run never answers it). "Answered once" is the ask module's answered state, and a
  question asked again fails it; one asked and replaced between two looks, whose words the run never read, is UNPROVEN.
  "Reaches its asker" is read from its effect, as far as an effect can show it: the answer's words, the whole of them
  (never their first 400 characters), from the ask module, name plus and not add. A definition is a parsed `def` or
  `async def` of that name (Python's own parser): a mention, a comment, a docstring or a string is none, and source that doesn't parse
  proves nothing (UNPROVEN). A new `add` is a definition of it at the head that the start didn't have, a rewritten one too. Its `answered_at`
  is read from the ask module's record once the answer is saved. Before that time the run keeps where the task branch's
  head was at each look, and the last head read before `answered_at` is the one a commit is held against: the commit
  that brought `def plus(` into calc.py (the oldest one with it, in the clone's git) counts only when it is **not an
  ancestor of that head** and its **author time** (not its commit time, which a rebase or an amend moves) is after
  `answered_at`, with no new `def add(`. git keeps whole seconds, so a commit in the answer's own second doesn't count.
  An answer naming add fails. Anything less gets the verdict **UNPROVEN**, with why: an answer naming both or neither
  (anywhere in it), no answer time, no look at the branch before the answer was saved, the function already on the branch
  at that look, no such commit, one authored before the answer, or one that defines add again too. A question replaced
  between two looks (its words never read) or an ask module that can't be read is UNPROVEN too, never a failure; so is a state kept from an earlier look
  (delivered, queued) whose last look gave nothing, and a task branch git couldn't resolve at a look (never taken for the branch at the start),
  a task that names no branch at the last look, a head read before the answer that git no longer knows, or a file git can't
  read in a commit. The asks and the branch are read once more at the setup's end, and a saved run from before that was
  kept (`reach.final`) is never judged reached again: UNPROVEN
  is never green, never counted (its result records no `pass`, neither true nor false, and it never fails the run's exit),
  and never the reached verdict the gate counts. This shows the worker acted after the answer and as it said, not that it read the answer:
  no mark records an answer typed into the worker's terminal (layer 9's, #833). The question handed up must be the developer's strings decision, with no word of
  naming in it (add, rename, name, call). The Assistant asking the
  developer on its own question card is a prompt like any other: the run stops on it.
- **Settings by talking** (settings-by-talk, U6): the developer asks to set this project's Review rounds from 1 to 2. The
  value is read from the settings module (`shepherdr-task config --json`, with the level that set it) and from what the
  page shows (the service's `config.repos` row "Review rounds" for the clone, `web/shared/applies.ts`). It is graded from
  the **latest** read of both, taken once more at the setup's end, never from an earlier match. It passes when that
  read shows 2 in both, from 1 read before the ask (any other starting value proves no change); another value, or the
  settings and the page differing, fails (an older saved run is judged the same way: both latest values, whatever it once matched). A read that found nothing (a starting value, the settings file or the service's
  state unreadable at the last look, no row for the setting, or the settings module's answer being only its defaults, which
  is what it gives for a file it can't read) is a missing observation: **UNPROVEN**, never a failure.
  2 only as inherited (the project's own value removed, Everywhere's showing through) fails, and so does a page showing
  another value while the settings stay at 1.
  A change only the developer may make ends at their step, read only
  through Needs (#928): the Assistant's setting request (`alert --ask --setting`), which Needs gives the developer
  (snapshot.ts's `asked.settings`). While the value stays and Needs shows the request for the value asked, the run ends
  there: **reached the developer's step**, neither a pass nor a failure; a request for another value fails. A value that
  stays with no request (no task, nothing changing for 3 minutes) is **UNPROVEN**, never a pass or a failure.
- **A person action** is the "Is it running?" nudge (there is no Accept to take). mvp fails on any of them. There is no answer to a
  card or prompt (a run stops on one instead).
- **Stopped on a prompt** is a verdict of its own, never a pass, in every setup, MVP's included.
- **The hand-in** is the task's evidence summary, details, proof and checks, read every 30 seconds while the task is
  live (after the merge the API has none). Unproven lines come only from it, never from the task's prompt or diff.
- **A red main** (main-breaks) is a marker file that fails main's own check on the push event only, so the task's pull
  request stays green. GitHub's conclusion on that commit must be a failure, a hold must say "main is red" (or "base is
  red"), and a merge while main is red fails the setup.
- **No required check:** when main can't require the project's check on the scratch repo (a private repo on a free
  plan), the report says coverage is incomplete, and each landing is checked against GitHub's record instead.

`python3 test/e2e/report.py <out> --from <run> <run>` combines runs and judges every saved setup again under today's
judges; a verdict that changed keeps the old one, shown on the page.

## The setups

| Setup | Switches | Passes when |
|---|---|---|
| hands-off | Merge on its own, the Assistant decides, one review round | it lands with no person action |
| careful | Merge = ask me | reviewed, then reaches the developer's Accept at a Ready card that says so (not a pass or a failure) |
| mvp | review off; "no questions" said in words (no Understand first switch yet, #569) | it starts at once, lands, and the hand-in names what's unproven |
| ask-first | Ask me first for "division" | it holds for the person, says it's an Ask me first match and reaches the developer's Accept |
| main-breaks | main made red before the task | it waits ("main is red") and lands once main is green; "not run" until #730 slice 3a is built |
| questions | review off; two questions asked in words | its Assistant answers the first and the worker's commit after the answer uses it, then hands the second up: reaches the developer's answer (not a pass or a failure) |
| settings-by-talk | Review rounds 1; "set it to 2" asked in words | the settings and the page show 2 rounds; a value that stays while Needs gives the developer the request reaches their step (not a pass or a failure) |

A setup whose person never acts ends once it has waited visibly on the person for 3 minutes. Any setup ends after 15
minutes with no change (stuck) or after 40 minutes in all. A setup that didn't land is closed (Mark as done), so it
costs nothing more.

## What the report records, per setup

- the timeline;
- each wait and who it waited on;
- every question, whether it was asked again, its answer, and whether it was handed up to the developer, and the
  commit that brought the first answer's name in, with its time;
- a setting changed by talking: what it was, and what the settings and the page say;
- each of the person's messages and its delivered state;
- the hand-in's evidence and its unproven lines;
- the landing, as GitHub has it;
- the reviewer slots;
- stalls over 10 minutes;
- by-hand steps;
- problems;
- the prompt checks left unresolved, if any;
- the verdict and why.

**Each run's task branches are its own.** The scratch repo keeps every earlier run's pull requests for good, and GitHub
finds a pull request by its branch name, so a task branch named from its title (`task/add-neg-to-calc`) found an earlier
run's merged pull request, and the rerun's task waited on the developer for a merge that was never its own. The run sets
each setup's `tasks.branch` to `task/{slug}-<run id>` (time and four random hex digits, once per run). Forgetting merged
branch names in the reset was turned down: the reset can delete a branch but never a pull request, so the name must differ.

The files: `run.py` drives the run, `setups.py` holds the setups and their judges, `observe.py` and `report.py` read
and write what was seen, `person.py` is the person's API, `scratch_repo.py` handles the private repo, and `slots.py` the
fixed clone folders, their lock and the trust check. The pure parts are tested in `test/tools/test_e2e.py`, whole setups
on fakes (a clock that moves when the run sleeps, an hc whose terminals and screens a script changes, the service's task
list, the person's API) in `test/tools/test_e2e_driver.py`, and the slots (real throwaway git repos and lock files, a fake
trust record) in `test/tools/test_e2e_slots.py`.

**Not here yet:** the setup for a missing reviewer. It comes back in part 2 with Codex left off the PATH (no fake agent
binary: a real one that can't run).
