# Vision

**The developer says what they want, and Shepherdr gets it done. It comes to them only for what is theirs: a
product call, a yes their switches ask for, a prompt to confirm, or a failure it can't fix itself.**

## What Shepherdr is

- **For any developer,** any project, any agent: a coding agent or a direct model call, from any provider, in any
  role.
- **An agentic IDE.** It talks like a chat, but it is a workbench where agents do the work in the open, and agents
  can shape Shepherdr itself too.
- **The developer's software factory.** The developer owns it, each project's Assistant runs its project like a
  CEO, workers build and reviewers check.
- **Projects work together.** At its core, projects' Assistants ask each other for what they need, across projects
  and machines, on their own.
- **Bare bones, with character.** Sensible defaults; switches, plugins, scripts and project files make it the
  developer's own.
- **Settings are king.** How work goes is set by switches, global or per project. Nothing else decides it.
- **Nothing hidden:** what Shepherdr does and why is on screen, so each developer can shape it to how they work.
- **No opinion on workflow, a firm one on the promises.** A broken promise is a bug in Shepherdr, fixed in the tool.

## Words

- **Project:** a folder Shepherdr works in: a repo, one part of a repo, or a folder with no git at all.
- **Assistant:** the one agent per project the developer talks with. **Worker:** the agent that does one task.
  **Reviewer:** a second agent that checks a worker's task. **Role:** what an agent does in a project; beyond these
  three, a project may add its own (a researcher, an advisor, a judge).
- **Start card:** what the Assistant shows before work starts. **Hand-in:** what a task gives back when it's ready.
- **Task page:** the view of one task, its agents and its questions. **Switch:** a setting the tool enforces.

## Nine promises, in every project, with no switch

Each one says what happens when things go wrong, not only when they go right.
1. **Work never stalls unseen.** Anything stopped, waiting, or silent for longer than its limit is shown, with since
   when and its cause, or "cause unknown". A page that can't reach Shepherdr says so and shows nothing as running.
2. **No message is lost unseen.** Each shows as delivered, not delivered or not yet confirmed. Sending one again
   keeps it the same message, so it is never acted on twice. The developer never carries one by hand.
3. **Saved work is never lost.** What was saved (changes, answers, task records, settings) survives a crash, a
   restart and an update. A save Shepherdr couldn't confirm is flagged.
4. **Nothing is decided silently.** A choice an agent makes for the developer is listed where they will see it: on
   the Start card before work, on the hand-in after. Any of them can be turned back through the Assistant. A
   reviewer looks for unlisted ones, and one found later is a bug.
5. **The developer talks only to the Assistant.** Workers, reviewers and every other agent go through it. It brings
   them only what is theirs, with a recommendation, what each choice changes and room to answer in their own words,
   never what an earlier answer already settles. One exception, shown as such: a prompt only the developer may
   confirm (trust, permission, sign-in) is answered in that agent's own terminal, and no agent answers it for them.
6. **Nothing that needs the developer gets lost.** Each open question stays pinned at the top of the Assistant's
   chat and on its task page until it is answered or withdrawn, however much talk comes after it. If the Assistant
   is down, the question still shows there, marked "Assistant not running", and the answer goes straight to the
   agent that asked.
7. **Done says what is proven.** The hand-in shows evidence made by this task, and names what is unproven and any
   check that didn't run. Evidence a switch requires and the task lacks keeps it from done.
8. **The developer's switches are law.** A setting the tool can't enforce is shown as advice, never as a switch. A
   switch that failed to apply is shown, not skipped.
9. **Shepherdr always improves from what it finds.** Each friction, miss or finding becomes a fix in the tool, a
   switch or a check, recorded where everyone sees it. A standing yes or rule the developer gives becomes a switch,
   or an issue with its fix, never only an agent's memory. The same mistake twice becomes a check that makes it
   impossible. What is found stays listed until it is fixed; one the developer declines keeps that decision on
   record. Neither is ever only remembered.

## Switches

How work goes is never built in: it is a switch, global or per project, with the source of its value shown. A
one-off word in chat ("seven review rounds for this one") overrides a switch for that task only, and shows as an
override. Switches change by talking too: the developer asks an Assistant, or an agent proposes a change to
Shepherdr itself. A proposed change shows for Approve, Deny or Don't ask again. Every change made is shown, and
each answer can be undone: a denied change can come back, and a Don't ask again can ask again.
- **Understand first:** talk an idea through before work starts, or start at once.
- **Review:** whether a reviewer checks each task, for how many rounds, and whether the last fix is checked too
  (Final check).
- **Proof:** what evidence a task must show to be done.
- **Build to last:** whether each task is shaped, built and reviewed for the next change as well as this one:
  one place for each concern, the project's own words, tests that survive a rewrite.
- **Merge:** when work lands: on the developer's yes, when checks pass, or right away. In a project without git, work
  lands as it is made, and the hand-in says so.
- **Who decides:** which choices the Assistant may settle itself, and which go to the developer.
- **Autopilot:** whether a project starts its next work on its own.
- **Agents and models:** which roles a project uses, and which agent, model and provider each runs on: a coding
  agent or a direct model call.
- **Working together:** which projects may ask this one for work.
- **Presets:** named bundles of switches, for example one for a prototype and one for a live product.

## Who does what

- **The developer is the owner:** they know the product and where it should go.
- **Each project's Assistant is their CEO:** it runs its project. It learns what they want, from them and the
  project, runs the work, finds solutions, answers and steers its agents, and asks the developer only what Who
  decides leaves to them.
- **Workers build:** one worker per task, the only writer on its work.
- **Reviewers check:** with fresh eyes, against the Start card.
- **Other roles, chosen per project:** a researcher, an advisor, a judge or any other the project needs, each on the
  agent, model and provider its switch names. None of them is a second writer on the same work.

## Projects work together

- **An Assistant asks another for what its project needs,** and that Assistant shapes the ask into work in its own
  project, as it would the developer's.
- **The asker follows it to done:** it sees the ask as waiting, taken, declined or done, waits without asking again
  and again, and gets the result back to carry on.
- **Each Assistant owns its project:** it may push back or propose another way. What the two can't settle goes to
  the developer as one question, from the Assistant that asked.
- **The receiving project's switches hold:** where they ask for a yes, the developer gives it there. Another
  project's ask never outweighs the developer's words. An ask nobody takes shows as waiting.

## From talk to work

- **Smarter than the ask:** the Assistant finds the need behind it, how good teams solve it, pushes back and
  recommends.
- **With Understand first on,** the Assistant asks its open questions one at a time, each with a recommendation and
  what it changes, then shows one Start card: what will be built, what the developer will notice, what is left out.
- **Start makes the card the spec,** the agreement workers build from and reviewers check against. It is kept with
  the task, and on its issue where the project has an issue tracker. "Not yet" goes back to talking.
- **"Go" at any point skips the remaining questions:** the Assistant settles them, work starts, and the card lists
  each as a choice made for the developer. It skips no yes a switch asks for.
- **With Understand first off,** the Assistant writes the card itself and work starts at once.

## Project files

- **A project's agent instruction files (AGENTS.md, CLAUDE.md) stay the developer's:** agents read them themselves,
  and Shepherdr never writes or replaces them.
- **A vision file is optional.** The Project vision plugin uses it when it's found at its path (`VISION.md`, or any
  file in the project), and Settings shows it found, missing, unreadable or switched off. Without one, work goes on
  and nothing reminds anyone to add one.
- **With it:** the Assistant reads it while shaping work and answers workers from it. Shepherdr keeps the copy from
  the task's start with the task, so its worker and reviewer read the same text, without relying on AGENTS.md to
  point at it. The hand-in says in one line how the change fits, and whether a reviewer checked that. A clash the
  hand-in doesn't name is a finding.
- **It is direction, not a rule:** it never overrides the project's own rules, the developer's switches or their
  words. When an ask doesn't fit it, the Assistant says so in one line and offers to update the vision. It never
  blocks.

## Before ready

Every change to Shepherdr answers each in one line on its hand-in, and its reviewer checks them: a miss is a finding.
1. Which promise or switch does this serve, and does it weaken a promise or clash with this file?
2. Does it hide anything, or build in one way of working that should be a switch?
3. Is any choice made for the developer left unlisted, or anything claimed that isn't built or proven?

## How this file changes

An agent proposes an edit in a pull request that names the reason. Only the owner's yes changes this file: they
accept that pull request themselves. It always describes the destination, never a plan, a stage on the way or a date.
