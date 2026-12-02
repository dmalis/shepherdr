---
name: fork-patch
description: Build one of this fork's own changes to Shepherdr (a patch). Use when the person asks for a change to Shepherdr (a fix, UI, a feature), when writing a patch's spec, or when building an idea taken from an upstream release.
---

# A patch to our Shepherdr

This fork is its own product (AGENTS.md: "The aim"). Every change we make is a patch: an issue here, a pull request,
and a line in the patch list the install reads. Upstream is read for ideas and fixes, never merged in.

## 1. Upstream, then the issue

1. **Check upstream first** (AGENTS.md: "Check upstream first"), before you open the issue, and again when its task
   starts building. It's where an approach or a fix may already exist:
   - **Done there?** `git fetch -q upstream --tags`, then `git log upstream/main --oneline -i --grep <word>` and
     upstream's history on the files involved since our last sync, v3.2.31:
     `git log --oneline v3.2.31..upstream/main -- <files>`.
   - **Reported?** `gh search issues -R eliasstravik/shepherdr <word> <word>`, a few times, two or three words each:
     a long query often finds nothing. No `--state`, so closed ones come too. For each match, read the close reason
     and the maintainer's words: `gh issue view <n> -R eliasstravik/shepherdr --json state,stateReason,comments`
     (`--comments` alone drops the state when its output is read by a tool).
   - **Fixed or built upstream:** we still build it here, starting from theirs: their commit (`git cherry-pick -x`)
     when it applies to ours, else their approach in our shape. The issue's "Upstream" line names it.
   - **Declined upstream:** we build our own, shaped by the maintainer's reasons (upstream-issue skill).
   - **Nothing upstream:** we build our own. Nothing is posted there.
2. Open or update an issue on dmalis/shepherdr, labelled `patch`. Before opening one, `shepherdr-task triage gate
   --folder <this space> --title "<line>"` (read only): when it names a task or an issue already on it, update that
   one instead. The issue holds:
   - **Why:** the person's words and their pain.
   - **What it does.**
   - **Acceptance criteria:** things a person can see or do.
   - **Where it lives:** files and seams.
   - **Tests:** its test files (the same ones as its `docs/specs/patches/<n>.json`).
   - **Upstream:** "Upstream checked: main <short sha>; related: <upstream issues and commits as plain text, or
     none>".

## 2. Spec, for anything bigger than a small fix

1. Write `docs/specs/<name>.md`: behaviour, acceptance criteria, edge and failure cases, and where the code goes:
   the module that owns it, its interface in words, what moves behind it and what gets deleted, and the tests at
   that interface.
2. It is a task of its own, reviewed like code. The reviewer checks it against the issue and against the Rules in
   docs/develop.md.
3. The building tasks are added `--after` it, each small enough to review in one sitting. A brief that touches UI
   names the UI skills that fit it (step 3).

## 3. Build it

- **For every Shepherdr user** where that costs nothing extra. Nothing in it is tied to the person's machines,
  projects or habits, and the default still fits a new user. What only suits them is a setting (below).
- **UI follows the industry standard** (AGENTS.md: "Industry standard first"): the common pattern of well-known apps,
  standard keys kept on every keyboard layout, and the apps you followed named in the pull request.
- **UI work uses the UI skills** (AGENTS.md: "All UI work uses the UI skills"), within Shepherdr's design system
  (`web/src/ds.css`) and those standard patterns: always `frontend-design:frontend-design`, plus every one that fits
  the change, and `web-design-guidelines` before ready. Every animation follows Shepherdr's Motion setting as well as
  `prefers-reduced-motion`. Check it in screenshots at 390px and desktop, light and dark, and name the skills used in
  the summary. Every task brief that touches UI says all of this, naming the skills that fit.
- **In the module that owns it** (AGENTS.md: "One module per shared concern"; AGENTS.md: "Built to last"): change
  the code that already owns the concern, a plugin under `web/plugins/<name>/` for a feature (docs/plugins.md), our
  pipeline's scripts in `tools/`.
- **The repo's conventions.** The Rules in docs/develop.md, its plain wording, its test style.
- **Settings.** A new setting is a new key in the existing hierarchy (Everywhere, repo, task `--set`), never a
  second config file. The person's private values stay in their settings file, never in this repo.
- **Its own file in the patch list**, in the patch's pull request: `docs/specs/patches/<n>.json`, `<n>` its issue
  number, holding `{"issue": <n>, "name": "<short name>", "files": [...], "tests": [...]}`, its files and test files
  as paths in the repo.
  - Write only that one file. Never edit another patch's file or `test/tools/test_patches.py` to register yours, so
    patches built side by side merge without a conflict.
  - The install reads the list at the commit it installs: which issue a fix is part of, and its device check
    (upstream-sync skill, step 7).
  - `tools/pipeline patch-tests --issue <n>` checks your file against the tree and runs its tests.
  - A branch from before still adds a line to `fork/patches.json`: on rebase, move that line to
    `docs/specs/patches/<n>.json` and drop the old file.
- **Tests before ready.** Run only the patch's own tests, plus `bunx tsc` or a build when it could break one
  (AGENTS.md: Tests). The pull request's CI runs the rest.

## 4. Build one taken from an upstream release

The upstream-releases skill files these: its issue's "What upstream did" names the release and the commit.
1. Read upstream's commit (`git show <sha>`) and our code it would touch.
2. Its commit applies to ours (`git cherry-pick -x <sha>`, then the tests pass): take it, adding our tests where it
   has none. Else build what it does in our shape, keeping what our patches already changed there.
3. It is a patch like any other: steps 3 and 5.

## 5. Done means

- The pull request links the issue with `Part of #n` (never `Closes`) and adds its `docs/specs/patches/<n>.json`, CI's
  `check` passed, and the reviewer had no must-fix finding left. A slice of a bigger issue names it in its patch
  file as `"umbrella": <n>`, and its pull request says `Part of #<umbrella>` too. `shepherdr-task ready` writes the
  line itself for each issue the task names (its brief's `Issues: #n` line, or `ready --issue <n>`, which replaces
  it), also into a `--pr-body` (its text; a file's goes as `--pr-body-file <file>`) or a description written by hand. The fork check fails a pull request that changes a patch file without the line, and names
  the line to add.
- UI work: its proof has the 390px and desktop screenshots, light and dark, and its summary names the UI skills used.
- **Only a real device can confirm it** (iOS home-screen behaviour, a real keyboard, push on a device, haptics:
  anything our headless checks can't show): the summary and the issue both say what to do on the device and what
  to see. The issue gets it as a line "Device check: <what to do>: <what to see>", e.g. "Device check: open the app
  from the iPhone home screen: the header's first row is sharp, with no gap above it". The proof lists it under "Not proven". The install then asks the person to check it (AGENTS.md:
  `device-check`).
- Every fix has its own issue, and merging never closes it. A new fix for a problem an earlier fix covers gets a
  new issue that links the earlier one, even when the earlier one is closed.
- Before ready, the issue says in plain words what the fix does and how to try it ("What it does: <one line>. Try
  it: <what to open or do, and what you should see>"), in its body or a comment. Nothing rewrites it later.
- The install that makes it live comments "Live since `ours-…` (#m)" on the issue, once per install tag
  (`tools/pipeline issues`, never by hand). It closes the issue only when Triage's fix linked to it is live; the
  person closes the rest. An issue with a "Device check" line gets `device-check` and stays open.

## 6. The record on GitHub

The open issues are what we build and what waits on the person; the patch list (`docs/specs/patches/`) is what we carry.
The full design: docs/specs/issue-loop.md ("Close and tell", "Labels").

**An issue's body stays the person's words** (or its filer's). What became of each fix is said in comments: the
install's "Live since `ours-…` (#m)", once per issue and install tag. Upstream links already on an issue stay as
history.

**Closing:** the install closes an issue as completed only when Triage's fix linked to it merged and is live. It
reads the issue again just before, and leaves one that was reopened or edited after that merge, or waits on a device
check. Every other issue is closed by the person (completed, not planned or duplicate: GitHub's own reasons).

**Undoing a fix,** when the person says so: a revert pull request (`Part of #n`) that undoes it and its part of its
`docs/specs/patches/<n>.json`, keeping every path and test another carried fix still needs. Reopen the issue first if it
is closed (`gh issue reopen <n> -R dmalis/shepherdr`) and say in a comment what is being undone and why.

**Labels** (one of each family, at most one flow label; `tools/sync/labels.py` holds the set):
- Kind: `bug` (something is broken) or `enhancement` (something new).
- Area: `patch` (Shepherdr's code, a change we carry) or `pipeline` (this fork's own machinery).
- Score: `score:1` to `score:5`, from Triage only.
- Flow: `needs-triage` (new, not scored), `ready` (the go: start a fix), `fixing` (a task is on it), `decision`
  (only the person can settle it), `blocked` (tried and couldn't), `later` (not now). The issue forms set the kind
  and `needs-triage`; an issue opened another way gets them when it is filed.
- `device-check`: a live fix only a real device can confirm (an iPhone's home screen, a real keyboard, push on a
  device, haptics), not confirmed by the person yet. The install puts it on, from the issue's "Device check" line,
  and the issue stays open. It comes off only when they confirm, and then they close it. If they say it's still
  wrong, a fix task starts with what they saw; the label stays until they confirm the new fix.
- `sync-blocked` and `fixed-upstream` are from the sync days (a release waited on the patch; upstream shipped it and
  ours was dropped): they stay on old issues, and nothing new gets them.
