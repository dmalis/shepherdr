# The whole task life in six setups

An end-to-end run of a task's whole life (dmalis/shepherdr#730): the person asks a space's Assistant, a worker builds
it, a reviewer reads it, and it merges or waits for the person. The same run is done six ways. The first run is a
baseline. The second, on a green main, uses the same command.

```sh
python3 fork/e2e/run.py                 # all six, in order
python3 fork/e2e/run.py careful mvp     # some, by name
python3 fork/e2e/run.py all --out <folder> --keep
```

The report goes to `<out>/report.md` and `<out>/report.json`, and a proof page to `<out>/proof/index.html`. The
default `<out>` is `fork/e2e/out/<time>`, which git ignores. The run exits 0 when no setup failed. A setup that can't
run yet counts as "not run", not as a failure.

```sh
python3 fork/e2e/report.py <out>                                  # the page again, after writing <out>/findings.json
python3 fork/e2e/report.py <all> --from <run1> <run2> --note "…"  # one report from two runs (a re-run setup wins)
```

`<out>/findings.json` is the problems list the page shows: `[{"what", "ref", "setups"}]`, each problem's Feedback key
or issue, written by whoever recorded them.

## What it needs

- `gh` signed in to an account that can make a **private** repo. The run creates or reuses
  `<you>/shepherdr-e2e-scratch`, refuses a public one, and puts a tiny project on its main: `project/`, one module, a
  test and a CI check. Each run resets main to that project, closes open pull requests and deletes other branches. It
  never deletes the repo.
- `claude` and `codex` installed and signed in, as you use them. The run only starts them with their documented flags.
  It never reads plan usage and never touches their settings or sign-in files.
- `bun` (the service), `hc` (herdr-core) and Python 3.

Cost: the Assistant runs on Claude Sonnet, the worker on Claude Haiku, and the reviewer on Codex gpt-6-luna at low
effort. Each task is one function with one test and at most one review round.

## What it touches

Only throwaways. `test/throwaway.py`'s `Service` starts a service and a herdr-core of its own, with their own session,
runtime folder, data folder, task store, settings file and Herdr app home. All of them are removed at the end, or on
Ctrl-C or SIGTERM sent to the Python process itself. A SIGKILL, or a tool that kills the shell around it, skips that:
then run `XDG_RUNTIME_DIR=<its run folder> HC_SESSION=<the printed session> hc server stop`, and remove its
`shep-svc-*`, `shep-svr-*` and `e2e-clones-*` folders and `~/.local/state/herdr-core/<session>`.

Each setup clones the scratch repo into a new, uniquely named temp folder and adds it as a space. Its task worktrees
go under `~/.local/share/shepherdr/worktrees/e2e-<stamp>-<setup>`, so remove those after a `--keep` run.

## How it plays the person

Only through the service's API, the way the web app does:
- it sends the setup's words to the space chat;
- it answers the Assistant's question cards with the recommended option, or else the first. A card that offers to
  press keys in an agent's trust screen gets a typed answer instead ("I answered it in its terminal myself"), and is
  recorded as a problem;
- it accepts a task once it is Ready, where the setup says the person would. A Ready card that hasn't merged after 90
  seconds, and isn't waiting on GitHub, counts as a wait on the person;
- when a task sits in To do for 2 minutes after it was added, it asks "Is it running? Please start it now." That
  counts as a person action and is recorded as a problem;
- it keeps the chat's open-on-a-page flag fresh.

A wait's reason is what the task's card shows (its status, and a Ready task's hold, `waits_why`). An agent whose own
menu holds its screen (a Claude Code dialog, which hc can still call done) counts as a wait on the person too.

It never answers a permission card and never types into an agent's screen. The one exception is a folder-trust prompt
on its own throwaway session, which it answers and records under "By hand".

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
- the reviewer slots;
- stalls over 10 minutes;
- by-hand steps;
- problems;
- the verdict and why.

The files: `run.py` drives the run, `setups.py` holds the setups and their judges, `observe.py` and `report.py` read
and write what was seen, `person.py` is the person's API, `scratch_repo.py` handles the private repo, and `wrappers.py`
holds the signed-out codex. The pure parts are tested in `fork/tests/test_e2e.py`.
