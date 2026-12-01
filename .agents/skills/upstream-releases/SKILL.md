---
name: upstream-releases
description: Read each new upstream Shepherdr release and file what is worth taking here as an issue of ours. Use for the "Read upstream releases" schedule's runs, or when asked what upstream's latest release brings.
---

# Reading upstream's releases

This fork is its own product (FORK.md: "The aim"). Nothing of upstream's merges in: upstream's releases are a source
of ideas and fixes, read once each, and what is worth having becomes an issue of ours, built here like any other
(fork-patch skill). Run it from this space's folder; it changes no file in the repo.

## 1. What to read

The record of the last release read is `.private/upstream-releases.json`, `{"read": "vX.Y.Z", "unsent": [...]}`.
1. **No record yet** (the first run): before anything else, write `{"read": "<tag>", "unsent": []}` with the tag of
   the last sync, `fork/sync/last-sync.json`'s `tag` (v3.2.31). Every later write keeps both keys, so a run that
   stops part way never leaves a record the check refuses.
2. `fork/bin/release-check`. Its lines are the run's work, in order:
   - "filed issue not handed to the Assistant yet: <link>": hand each to the Assistant first (step 3's handoff).
   - "new upstream release vX.Y.Z": the releases to read, only those, oldest first.

   Exit 1: **nothing new**, go to step 4. Exit 255: the record or upstream can't be read: report its words and end
   the run (step 4) without writing the record.

## 2. Read each release

For each release, its notes (`gh release view <tag> -R eliasstravik/shepherdr --json name,body,publishedAt`) and its
`CHANGELOG.md` lines (`git show <tag>:CHANGELOG.md`). Weigh every item, in this order:
1. **Fixes for a new Claude Code or Codex version** (a changed screen, flag, hook, model list or session log). These
   come first: our agents run the same CLIs, so the break is likely ours too. Check whether ours breaks the same way
   (the files upstream's commit touched, `git show <its sha> --stat`, against ours).
2. **Other bug fixes** that our code shares: the same file or function still does what upstream fixed.
3. **Features and changes** that fit VISION.md and the person's open issues.

An item is **worth taking** when our Shepherdr has the same problem, or the feature serves VISION.md, and we don't
already do it. Everything else is **left**: note it for the report, in a few words with why.

Before filing one, check our own record: `git log origin/main --oneline -i --grep <word>`, then
`shepherdr-task triage gate --folder <this space> --json --title "<line>" --details "<what upstream changed>"` (read
only). Every item ends **settled**, by its `go`:
- `post` (its words start "New"): file it (step 3).
- `attach`: a task not done is on it. With an open issue the task lists, comment the upstream release and commit
  there; else tell this space's Assistant (`shepherdr-task tell-assistant <this space> "<the task's title>: upstream
  release vX.Y.Z fixed the same in <commit>"`), never the task's own chat. Settled once the comment or message went.
- `comment`: an open issue has it: comment the upstream release and commit on it. Settled once the comment went.
- `held`: it may be fixed already (the commit, task or issue it names): read that against our main. Fixed there:
  left, with that name. Not fixed: file it, naming the one you read.
- `maybe`: read the candidates it names. A task not done is the same: as `attach`. An open issue is the same:
  comment there. Only a closed one, or none, is the same: file it, naming the closed one.
- The gate fails ("GitHub couldn't be read"): the item stays **open**. Try once more; still failing, stop the run
  here (step 4).

A release is **read** only when every one of its items is settled.

## 3. File what is worth taking

One issue per item, on dmalis/shepherdr, written to a file in your scratch folder and passed through
`fork/bin/sync public-check <file>` first:
- **Title:** what changes for the person, in our words.
- **Body:** "Why:" (what goes wrong here, or what the person gains), "What upstream did:" (in a few lines, with
  "upstream release vX.Y.Z" and the commit's short SHA as plain text: no `#`, no link), "What it does here:" and
  "Acceptance criteria:". How we build it is the task's choice: upstream's commit (`git cherry-pick -x`) when it
  applies cleanly to ours, else written in our shape.
- **Labels:** its kind (`bug` or `enhancement`), `patch`, and `needs-triage`. Triage scores it.
- **Milestone** (FORK.md: "Work moves by milestone"): a fix for a new Claude Code or Codex version that breaks our
  agents stops work, so it joins the open milestone with the lowest number; the rest join the last open milestone.

**The handoff.** Right after `gh issue create` succeeds, add its link to the record's `unsent` (keep `read` as it
is), so no filed issue is lost if what follows fails. Then hand it to this space's Assistant: `shepherdr-task
tell-assistant <this space> "Filed from upstream release vX.Y.Z: <title> (<link>)"`, and take its link off `unsent`
once that command exits 0 ("Delivered", or "Not delivered yet" held or left: Shepherdr delivers those itself). A
failed one stays in `unsent`: `fork/bin/release-check` starts a run for it, and step 1 sends it first. The Assistant
shapes it into work like any other ask (shaping-a-request skill). An item is settled once its issue is filed, even
while its handoff is still in `unsent`.

## 4. Record and report

1. Write the newest release that is **read** (step 2), oldest first with no gap, to
   `.private/upstream-releases.json`'s `read`, keeping its `unsent`. A release with an item still open, or a
   `gh issue create` that failed, is not read: `read` stays before it, so the next run reads it again, and the report
   says which item stopped it and why. Before filing an item of a release read again, look for the issue an earlier
   run filed for it (`gh search issues -R dmalis/shepherdr "upstream release vX.Y.Z"`).
2. End the run with `shepherdr-task ready <this run's key> --folder <this space>` and one of:
   - `--nothing`: no new release, or nothing in it worth taking and nothing left to tell.
   - `--told "<words>"`: for the person, who doesn't code: each release read, the issues filed by what they are with
     their link after ("Codex 0.9's new sign-in screen (#850)"), in one line what was left and why, and what stopped
     the run, when a release stays unread.
