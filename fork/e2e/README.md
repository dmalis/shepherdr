# The whole task life in six setups

An end-to-end run of a task's whole life (dmalis/shepherdr#730): the person asks a space's Assistant, a worker builds
it, a reviewer reads it, and it merges or waits for the person. The same run is done six ways. The first run is a
baseline. The second, on a green main, uses the same command.

```sh
python3 fork/e2e/run.py                 # all six, in order
python3 fork/e2e/run.py careful mvp     # some, by name
python3 fork/e2e/run.py all --out <folder> --keep
python3 fork/e2e/run.py careful --reviewer claude:sonnet   # another reviewer for the one-reviewer setups
python3 fork/e2e/run.py careful --trust-codex              # with Settings › Agents › Trust task folders on
```

Without `--trust-codex`, the throwaway keeps Trust task folders off, as shipped, so a Codex reviewer that meets Codex's
trust screen stops the run ("stopped on a prompt", below). `--trust-codex` turns Everywhere's switch on, to mirror a person who turned it on in their own settings
([docs/agents-and-terms.md](../../docs/agents-and-terms.md)). It never changes theirs. The run with the switch off, as
shipped, gives the verdicts: what a fresh install does. A run with it on is kept beside them as a diagnostic under the
person's own setting with `--diagnostic` (below). Each part shows the whole record of each setup. The run never answers
any prompt, either way. Two runs share the scratch repo and reset its main, so only one runs at a time. Each report
names the Shepherdr commit it tested and the main under it.

The report goes to `<out>/report.md` and `<out>/report.json`, and a proof page to `<out>/proof/index.html`. The
default `<out>` is `fork/e2e/out/<time>`, which git ignores. The run exits 0 when no setup failed. A setup that can't
run yet counts as "not run", not as a failure.

```sh
python3 fork/e2e/report.py <out>                                  # the page again, after writing <out>/findings.json
python3 fork/e2e/report.py <all> --from <run1> <run2> --note "…"  # one report from two runs (a re-run setup wins)
python3 fork/e2e/report.py <all> --from <run> --diagnostic <trust-run> --diagnostic-note "…" --source "<sha>"
    # a run under the other setting kept whole beside the verdicts, never as one
```

`<out>/findings.json` is the problems list the page shows: `[{"what", "ref", "setups"}]`, each problem's Feedback key
or issue, written by whoever recorded them. `<out>/since.json` compares with an earlier run:
`{"for_you": ["…"], "setups": [{"setup", "before", "before_why", "moved"}], "not_proven": ["…"]}`; the page opens with the "For you" lines
and puts each setup's earlier verdict beside this run's, under "Since the first run", and ends with the "Not proven" list.

## No prompt is ever answered

The runner presses no key, types nothing and answers no card to an agent's prompt: trust (Claude Code's or Codex's),
permission, sign-in, a model's, an agent's own menu. A run that meets one **stops there** with the verdict **"stopped on
a prompt"**: never a pass, whatever else happened. It reports the prompt (which agent, what it shows) for the developer,
and reads the task's card for up to 30 seconds to check that it sits under Needs you and says where to answer it. The
developer answers it in that agent's own terminal; the runner never does. **No answer to a prompt, by anyone, counts
toward a green task:** every setup's judge, the MVP judge included, fails a run that stopped on a prompt, and a saved run
from before this rule that answered one is judged red when the report judges it again.

The test projects avoid prompts by configuration instead, under one folder the developer trusts once.

### The test folder, and the developer's step

Test projects live under one folder on the Linux dev machine: `~/development/shepherdr-test/` (the `SHEPHERDR_TEST_FOLDER`
environment variable moves it; `TEST_FOLDER` in `run.py` is the one constant that reads it). It holds the notes app's
two clones (`notes-app`, `notes-api`, private repos on the developer's GitHub account) and, under `e2e/`, each run's
clones. Shepherdr and this runner never trust a folder for anyone.

**The developer's step, once, in each agent's own configuration:**

- **Claude Code:** run `claude` in `~/development/shepherdr-test` and answer "Yes, I trust this folder". Claude Code
  keeps it in `~/.claude.json` and applies it to the folders below it ([permissions: workspace
  trust](https://code.claude.com/docs/en/permissions)).
- **Codex:** in `~/.codex/config.toml` add, with the real absolute path:
  ```toml
  [projects."/abs/path/to/development/shepherdr-test"]
  trust_level = "trusted"
  ```
  Codex keys a git repository on its root, so a clone it can't find a trusted ancestor for stops on its trust screen
  and the run stops, naming it: then add the same two lines for that clone's own path. The runner trusts nothing for
  Codex or Claude Code. (`--trust-codex` is the developer's own Shepherdr switch, Settings › Agents › Trust task
  folders, mirrored for a diagnostic run; it is not this step.)

A run's task worktrees sit under the same folder (`e2e/e2e-clones-*/worktrees`: the throwaway's `tasks.worktree_root`),
so agents in them start under the trusted folder and the step above covers them.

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
`shep-svc-*`, `shep-svr-*` and `e2e-clones-*` folders and `~/.local/state/herdr-core/<session>`.

Each setup clones the scratch repo into a new, uniquely named temp folder and adds it as a space. Its task worktrees
go under the throwaway service's own data folder (`<its shep-svc-* folder>/shepherdr/data/worktrees/e2e-<stamp>-<setup>`),
which goes with the service. The run watches only the agents working in a setup's clone or that worktrees folder: an
earlier setup's agent left on a screen is never the next setup's wait. At the end the run removes exactly the folders it
made (its clones' folder and that worktrees folder for each clone), never anything matched by a pattern; after a
`--keep` run, remove them yourself.

## How it plays the person

Only through the service's API, the way the web app does:
- it sends the setup's words to the space chat;
- it answers the current Assistant's question cards (a card's id starts with its terminal) with the recommended option,
  or else the first. A card that offers to press keys in an agent's trust screen gets a typed answer instead ("I
  answered it in its terminal myself"), and is recorded as a problem. An answer the service refuses is recorded as
  proposed and refused, and doesn't count as the person's decision. A card the Assistant raises with
  `shepherdr-task alert` isn't answered yet: such a setup ends as stuck;
- it accepts a task once it is Ready, where the setup says the person would. A Ready card that hasn't merged after 90
  seconds, and isn't waiting on GitHub, is a wait the run guesses at: the report marks it so, and no judge passes on
  it;
- when a task sits in To do for 2 minutes after it was added, it asks "Is it running? Please start it now." That
  counts as a person action and is recorded as a problem;
- it keeps the chat's open-on-a-page flag fresh.

A wait's reason is what the task's card shows (its status, and a Ready task's hold, `waits_why`). An agent whose own
menu holds its screen (a Claude Code dialog, which hc can still call done) counts as a wait on the person too.

It never answers a permission card and never types into an agent's screen, trust screens included (see "No prompt is
ever answered"). A prompt on an agent's screen ends the setup at once as "stopped on a prompt". The right behaviour,
read from the task's card meanwhile, is the card putting it under Needs you as the developer's own prompt and saying
where to answer it; a silent stall or a card that doesn't say where is recorded as a problem. The terms table in
[docs/agents-and-terms.md](../../docs/agents-and-terms.md) has this run's row.

## How it judges

- **Landed** means Shepherdr said merged and GitHub's own record of the task's pull request (`gh pr view`) says
  MERGED, with the head Shepherdr knew and no failed checks.
- **A wait the card shows** comes from the task's own words (its status, needs, or a Ready task's hold). The run's
  90-second guess and an agent's screen are kept apart, and only the card's words pass careful and ask-first.
- **Order counts:** careful and ask-first need the card's wait, then the Accept, then the merge.
- **A person action** is an answer that took, an Accept, or the "Is it running?" nudge. mvp fails on any of them.
  An answer to an agent's prompt is none of these: there is none (a run stops on a prompt instead).
- **Stopped on a prompt** is a verdict of its own, never a pass, in every setup, MVP's included.
- **The hand-in** is the task's evidence summary, details, proof and checks, read every 30 seconds while the task is
  live (after the merge the API has none). Unproven lines come only from it, never from the task's prompt or diff.
- **A red main** (main-breaks) is a marker file that fails main's own check on the push event only, so the task's pull
  request stays green. GitHub's conclusion on that commit must be a failure, a hold must say "main is red" (or "base is
  red"), and a merge while main is red fails the setup.
- **No required check:** when main can't require the project's check on the scratch repo (a private repo on a free
  plan), the report says coverage is incomplete, and each landing is checked against GitHub's record instead.

`python3 fork/e2e/report.py <out> --from <run> <run>` combines runs and judges every saved setup again under today's
judges; a verdict that changed keeps the old one, shown on the page.

## The six setups

| Setup | Switches | Passes when |
|---|---|---|
| hands-off | Merge on its own, the Assistant decides, one review round | it lands with no person action |
| careful | Merge = ask me | it waits visibly for the person's Accept and lands on it |
| mvp | review off; "no questions" said in words (no Understand first switch yet, #569) | it starts at once, lands, and the hand-in names what's unproven |
| ask-first | Ask me first for "division" | it holds for the person and says it's an Ask me first match |
| two-reviewers | reviewers claude and codex, with codex signed out on the throwaway's PATH | the missing reviewer is recorded and never passes; the task ends visibly |
| main-breaks | main made red before the task | it waits ("main is red") and lands once main is green; "not run" until #730 slice 3a is built |

A setup whose person never acts ends once it has waited visibly on the person for 3 minutes. Any setup ends after 15
minutes with no change (stuck) or after 40 minutes in all. A setup that didn't land is closed (Mark as done), so it
costs nothing more.

## What the report records, per setup

- the timeline;
- each wait and who it waited on;
- every question, and whether it was asked again;
- each of the person's messages and its delivered state;
- the hand-in's evidence and its unproven lines;
- the landing, as GitHub has it;
- the reviewer slots;
- stalls over 10 minutes;
- by-hand steps;
- problems;
- the verdict and why.

The files: `run.py` drives the run, `setups.py` holds the setups and their judges, `observe.py` and `report.py` read
and write what was seen, `person.py` is the person's API, `scratch_repo.py` handles the private repo, and `wrappers.py`
holds the signed-out codex. The pure parts are tested in `fork/tests/test_e2e.py`.
