# The app's yes can't be told from an agent's (dmalis/shepherdr#274): what was found

Findings only. A passkey (WebAuthn) design was drafted and dropped on the person's word: no passkey and no extra
sign-in step. A different approach comes as a new direction. Upstream checked: v3.2.25, main 19bf20a5; related: none.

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
