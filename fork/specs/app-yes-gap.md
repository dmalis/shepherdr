# The app's yes can't be told from an agent's (dmalis/shepherdr#274): what was found

A passkey (WebAuthn) design was drafted and dropped on the person's word: no passkey and no extra sign-in step. The
first slice built instead is below ("Slice 1: agents can't merge your tasks"). Upstream checked: v3.2.25, main
19bf20a5; related: none.

## The gap

- **Two ways in, both reachable by an agent.** service/auth.ts `gate` lets in a caller with the token on 127.0.0.1
  (Bearer, no Origin), or Tailscale's login header on the machine's own name from a connection tailscaled opened.
  Agents run as the person: they can read the token file, and `curl https://<machine>.<tailnet>.ts.net/...` from the
  machine itself goes through tailscale serve, which adds the person's login; curl can send the Origin and
  `x-shepherdr: 1` the write check wants. So both paths are open to an agent, not only the token (read from the
  code and #274's report; not tried here).
- **The service launders an agent's call into the app's.** An agent's own `herdr-task accept` runs in its terminal
  and is marked `--by-agent` (herdr_task/cli.py, from `in_agent_terminal()`); the vision hold (vision_hold.py
  `refused`) then refuses it. The same accept posted to the API is run by the service outside any agent terminal, so
  it is not marked and counts as the person's own Accept, vision hold included.
- **The Triage yes is only who wrote the file.** service/triage.ts `keepYes`, `answerCard` and `answerBatch` write
  `<store>/.triage-yes.json` rows with `by: "app"`; herdr_task/triage.py `yeses()` counts any row with `by: "app"`. The
  rows are bound to the exact text (`yesHash`), not to who gave them: an API call with the token writes the same row,
  and a same-user process can write the file directly.
- **Other ways to the same end stay open whatever the app does:** `gh pr merge` and `gh issue create` with the
  person's own gh sign-in, and editing Shepherdr's own files. Shepherdr's existing line is "stops mistakes, not a
  determined agent" (feedback_page.py `in_agent_terminal`); a fix can close the shortcut (a copied token, a curl to
  the app's own link), not a same-user agent set on getting around it.
- **Every app action has the gap,** not only these two yeses: sends, task actions, settings changes, Post it on a
  repo Triage doesn't file.

## Seams a fix would touch

- The riskiest two yeses: service/actions.ts `case "accept"` (runs `herdr-task accept` with the card's head and base
  pair, `visionPairArgs`), and service/main.ts's `type: "triage"` route into triage.ts `answerCard` / `answerBatch`,
  plus feedback.ts's Post it into `keepYes`.
- What herdr-task trusts: triage.py `yeses()` (also read by triage_fix.py for a start's yes), and cli.py's
  `--by-agent` mark for accept.
- A "No" never needs guarding: refusing is never the risky step.

## Slice 1: agents can't merge your tasks

No new step for the person. Three parts:

- **Who's asking, from the process family.** Every agent runs in a herdr-core terminal, so its processes descend from
  herdr-core (`herdr-core hold`, the terminal holder, or `herdr-core serve`). herdr-task (`herdr_task/caller.py`) walks
  its own parent chain, and its session leader's, through /proc on Linux or one `ps` listing on macOS: a call from that
  family is an agent's whatever HC_TERMINAL_ID says. The env check stays. Shepherdr's service (`service/caller.ts`)
  finds the process behind a loopback request (Linux: the socket's inode in /proc/net/tcp, then /proc/<pid>/fd; macOS:
  netstat or lsof, as peer.ts) and checks the same family, only when an Accept arrives. A request that came through
  tailscaled is the app's.
  - What can't be told is an agent's, never the person's yes: a process it can't read, a loop, a loopback request
    whose process can't be found, and a PID namespace of its own with no herdr-core in it (a sandbox, a container),
    told by /proc/self/ns/pid not being the kernel's first PID namespace, since a /proc mounted inside one shows a
    single NSpid. A namespace that holds herdr-core too (Shepherdr run in a container) reads its families as a host.
  - herdr-task's own action job on another machine (`herdr-task --on` runs the action there in an hc terminal
    labelled `herdr.role=action`) is the sending side's call: its family is herdr-core's, so herdr-core's label and
    the terminal's pid say so, and the sending side marks an agent's call with `--by-agent`.
- **The guard.** `herdr-task accept` and `merge` from an agent, on a task that waits for the person (it has something
  to merge and won't merge by its own Merge setting: "ask me first", or held for risk, vision or proof), merge
  nothing. The task's thread gets a card instead: "Merge <task>? Shepherdr asked. Nothing merges until you say yes."
  with Merge (the person's own Accept) and Not now (`herdr-task override --request <id> --no`). Merges by the task's
  Merge setting, and an agent marking done a task with nothing to merge, are unchanged. A vision change keeps its own
  refusal (#616).
  - A Ready task set to merge by itself merges on its setting's terms (its checks first): an agent's accept or merge
    of it is refused with no card, since an Accept is the manual way past those terms and only the person's.
  - One set to merge by itself but stopped on something (its checks never started, a failed merge) waits for the
    person instead, and its card asks them: an Accept would merge past what stopped it.
  - Only a Ready task gets a request: on one not handed in yet the agent is refused with no card, since its Ready
    card is where the person merges it. A Ready task already waits under Needs you, and the request also stays in
    the question tray of its space's Assistant and of its task until Merge or Not now, so it never waits unseen.
- **The receipt.** A merged task keeps who merged it, by which way (the app, the person's terminal, the Assistant,
  an agent, its Merge setting, GitHub, or by hand outside Shepherdr), when, and which commit landed on its base
  (GitHub's merge commit for a squash, else the commit merged): one line on its card ("Done and merged · by you in
  the app · 14:02 · a1b2c3d") and in `herdr-task show`. It is written once the commit that landed is known, and an
  Accept that found the work already merged says GitHub, or outside Shepherdr when it was already in its base here,
  not the person.

What it doesn't cover:

- A process that leaves the family on purpose (setsid and a double fork, `systemd-run`, launchd), and an agent's curl
  to the machine's own Tailscale link (tailscaled opens that connection, so its sender can't be seen). Shepherdr's
  line stays "stops mistakes, not a determined agent".
- `gh pr merge` with the person's own gh sign-in, and editing Shepherdr's files.
- Triage's Yes, Post it and settings confirmations: later slices, on the same caller check.
