# Vision

This is where Shepherdr is going: the destination, not the road or today's state.

**What wins, in order:** the safety rules in [AGENTS.md](AGENTS.md) and the yeses [FORK.md](FORK.md) requires; then
the developer's own words and switches; then this file; then every other document, which gets fixed to match it.

**The developer says what they want, and Shepherdr gets it done without them: it comes to them only for a product
call or a prompt that is theirs to confirm.**

## What Shepherdr is

- **For any developer,** any project, any coding agent. Their own way lives in settings, plugins and project files.
- **An agentic IDE, not a chat.** It looks like a chat, but it is a workbench where coding agents do the work.
- **Settings are the structure.** The tool enforces what it controls, and says plainly what it can't.
- **Everything is visible,** nothing clever or hidden: developers adapt to what they see, so it fits ten of them.
- **No opinion on workflow, a firm one on the promises.** A broken promise is a bug in Shepherdr, fixed in the tool.

## Eight promises, in every project, with no switch

Each one says what happens when things go wrong, not only when they go right.
1. **Work never stalls unseen.** Anything stopped, stuck or waiting is shown, with why and since when.
2. **Agents always reach each other.** A message is delivered, or shown as not delivered with a way to send it again.
   The developer never carries one by hand.
3. **Nothing loses work.** What was saved (changes, answers, task records, settings) survives a crash, a restart and
   an update. Anything whose save couldn't be confirmed is flagged.
4. **Nothing is decided silently.** Every choice that changes what the developer gets is listed on the work's
   hand-in, to overturn, whatever the other switches say.
5. **Only what needs the developer is asked,** in one voice, with a recommendation, what each choice changes and
   room to answer in their own words. Never what the project or an earlier answer already settles.
6. **Nothing hard to undo without a yes:** merge, deploy, publish, delete, spend, rewrite history. Shepherdr asks
   before the ones it runs, unless a switch for that repo allows them, and its agents ask before the rest. One done
   without a yes is listed.
7. **Done means proven.** Evidence from this work. What is unproven, and any check that didn't run, is said plainly.
8. **The developer's switches are law.** Each is enforced by the tool and shows where its value comes from. A setting
   the tool can't enforce is shown as advice, never as a switch.

## Everything else is a switch

A switch is a setting in Shepherdr's Settings, for everything and per repo (a project's folder), its source shown.
- **Understand first:** talk an idea through before work starts, or start at once.
- **Review, rounds and Final check:** whether a second agent checks each task, how often, and the last fix too.
- **Proof:** what evidence a task must show.
- **Merge:** when work lands: on the developer's yes, when checks pass, or right away.
- **Who decides:** how much the Assistant settles itself: everything the project settles, or every product choice
  goes to the developer.
- **Autopilot:** whether a repo picks up its next work on its own.
- **Models:** which model each role runs on.
- **Presets:** named bundles of switches, for example one for a prototype and one for a live product.

## One voice

- **The developer is the owner:** they know the product and where it should go.
- **The project's Assistant is their CEO:** it learns what they want from them and the repo, and answers the workers.
- **Workers and reviewers ask the Assistant,** never the developer, whose attention stays in one place.
- **Only the Assistant asks the developer,** and only what it can't settle itself: the product and the vision.
- **The Assistant runs the project:** it finds solutions, helps and steers its workers, and never hands the developer
  a problem it could solve.
- **A prompt that is the developer's** (trust, permission, sign-in) is relayed with a recommendation, never pressed.
- **When the Assistant can't answer** (it isn't running, or it's stuck), a waiting question goes to the developer
  directly, marked as such, rather than waiting unseen.

## From talk to work

- **Smarter than the ask:** the Assistant finds the need behind it, how good teams solve it, pushes back and
  recommends.
- **Understand first off:** work starts at once.
- **On:** the Assistant asks its open questions one at a time, each with a recommendation and what it changes.
- **No questions left, one Start card:** what will be built, what the developer will notice, what is left out.
- **Start makes the card the spec,** the agreement workers build from and reviewers check against. It is kept with
  the task, and on its issue where the project has an issue tracker. Not yet keeps talking.
- **"Go" skips the talk, never a required yes:** work starts, and the card lists what was decided on the way.

## Project files

- **AGENTS.md is left to the standard.** Agents read it themselves, and Shepherdr builds nothing for it.
- **A vision file is optional.** The Project vision plugin uses it when it's found at its path (`VISION.md`, or any
  file in the project), and Settings shows it found, missing, unreadable or switched off. Without one, nothing
  changes and nothing reminds anyone.
- **With it:** Shepherdr itself gives every role the same copy, the task's own, whatever AGENTS.md says. The
  Assistant reads it before shaping an idea and answers workers from it. A worker's hand-in says in one line how the
  change fits. A reviewer checks against it: an unnamed clash is a finding. With review off, the hand-in says nothing
  checked the fit.
- **It is direction, not a rule:** it never overrides the safety rules or the developer's words. When an ask doesn't
  fit it, the Assistant says so in one line and offers to update the vision. It never blocks. This file too.

## Before ready

In this repo a worker answers each in one line on its hand-in, and its reviewer checks them: a miss is a finding.
1. Which promise or switch does this serve, and does it weaken a promise or clash with this file?
2. Does it hide anything, or build in one way of working that should be a switch?
3. Is any choice made for the developer left unlisted, or anything claimed that isn't built or proven?

## How this changes

An agent proposes an edit in a pull request that names the reason. Only the person's yes changes this file: they
accept that pull request themselves. The file always describes the destination: never today's state, a plan or a date.
