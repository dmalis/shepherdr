# A proof only the person's device can give (dmalis/shepherdr#274)

## The problem

The service lets in any caller with its token on 127.0.0.1, or Tailscale's login header on the machine's own name
(service/auth.ts `gate`). Every agent runs as the person, so it can read the token file, or `curl` the machine's own
Tailscale link (tailscale serve adds the person's login, and curl can send any Origin). The service then runs the
call as the app's: an agent's `accept` through the API is run by the service, outside any agent terminal, so it is
not marked `--by-agent` the way `herdr-task accept` from an agent's own terminal is; and the Triage yes the service
keeps (`.triage-yes.json`, `by: "app"`) is exactly what an agent's call would write. The service can't tell the app
from an agent, for every action.

## What we add: a passkey on the person's device (WebAuthn)

The two riskiest yeses, the ones that let work merge or post publicly, ask the person's passkey, the browser's own
prompt (Face ID, Touch ID, Windows Hello, an Android screen lock or a security key). The passkey's private key never
leaves the device's authenticator (or the person's own passkey sync, such as iCloud Keychain or Google Password
Manager), so no process on the machine can make the signature, whatever files it reads.

How others do it: GitHub's sudo mode asks a passkey again before a risky step (deleting a repo, adding a key);
1Password and Bitwarden ask the device's unlock again before showing or exporting secrets; Apple Pay asks Face ID for
each payment. We take the per-step prompt and bind it to the exact thing confirmed, like a payment.

### The flow, for one yes

1. The app is about to send a yes (Accept on a Ready task's card; Yes on a Triage card, the backlog's batch Yes, or
   Post it on a row Triage files).
2. It asks the service for a challenge for that action (`POST /api/proof {do: "begin", action: <the body it will
   send>}`). The service works out the action's **lines**, what it means in its own records, as it will when the yes
   comes, and answers with a challenge `sha256("shepherdr yes v1\n" + nonce + "\n" + lines.join("\n"))`, a fresh
   random nonce (single use, 2 minutes), the rpId and the registered credential ids.
3. The browser's passkey prompt (`navigator.credentials.get`, `userVerification: "required"`). The person confirms.
4. The app sends the yes with the assertion attached (`proof: {nonce, id, authenticatorData, clientDataJSON,
   signature}`).
5. The service checks it on top of the existing gate (the token or Tailscale checks are unchanged, and run first):
   the nonce is one it issued and unused; the lines it works out now are the ones it issued the nonce for; the
   credential is registered; clientData says `webauthn.get`, the challenge, the app's own origin and no cross-origin
   frame; authenticatorData's rpId hash is the machine's name and its flags say user present and verified; the
   signature verifies with the registered public key. Anything missing or wrong refuses the action, with words the
   card shows ("Confirm it's you with your passkey" / "That passkey isn't one this Shepherdr knows").
6. It does the action and keeps the proof with it: a Triage yes row gets `proof: {v, lines, nonce, id,
   authenticatorData, clientDataJSON, signature}`.

The lines, one per thing confirmed:
- a Triage draft's Yes (its card or Post it): `draft <key> <rev> <hash>`;
- the backlog's batch Yes: one `draft <key> <rev> <hash>` per ticked draft, plus `batch <batch hash>`;
- an issue's Start Yes: `start <repo> <issue> <hash>`;
- Accept: `accept <task id> <head> <base>` (the pair its card showed, or `-`).

A No needs no proof: refusing is never the risky step.

### herdr-task refuses a yes without it

`triage.yeses()` counts a yes row only when its proof verifies here, from the rows alone: the credential is in the
devices file, the signature is good over the challenge rebuilt from the row's `nonce` and `lines`, the row's own line
is one of its `lines`, and the origin, rpId hash and flags hold. A row whose proof is missing or doesn't verify
doesn't count, so a row written by hand (or by an agent with the token, through the service) never posts. The
signature is checked in pure Python (ES256, P-256 ECDSA; RS256 for Windows Hello), as herdr-task has no packages.
herdr-task never checks the nonce's age: it can't, and a proof replayed for the very same lines is the person's own
yes to that very text.

Accept: the service checks the proof before it runs `herdr-task accept`. herdr-task itself records nothing new in this
slice; an `accept` from an agent's own terminal is still marked `--by-agent` as today.

### Setting up: the first yes asks for it

With no passkey registered, Accept and the Triage yes are **refused**, never let through: the first one opens a sheet,
"Add a passkey to confirm it's you. Shepherdr asks for it before work merges or anything is posted for you.", with
Add a passkey. That is the browser's create prompt (`navigator.credentials.create`, rpId the machine's Tailscale name,
resident key preferred, user verification required, ES256 or RS256, attestation `none`), then the yes's own prompt.
The service keeps the passkey in `<herdr-task store>/.devices.json` (owner-only, written only by the service):
credential id, public key (SPKI), algorithm, a name from the device ("iPhone", "Mac"), when it was added and the
origin. herdr-task reads it, never writes it.

Adding a second passkey, once one exists, first asks one already registered (GitHub's "Confirm access" before adding
a key), so a token alone can never add one. Settings › General lists the passkeys with their names and when each was
added: one added that the person didn't add is there to see.

Through Tailscale serve: the app's origin is `https://<machine>.<tailnet>.ts.net` (with its port when not 443), a
secure context with a real certificate, so WebAuthn works on phone and desktop, in the browser and in the iPhone's
home-screen app (iOS 16+). The rpId is the machine's whole Tailscale name, never the tailnet's: another machine's page
on the tailnet can't ask for this machine's passkey. A passkey synced through iCloud Keychain or Google Password
Manager works on the person's other devices; on a device outside that sync the browser offers its own "use a phone"
QR code (hybrid). One passkey per machine whose app the person uses (usually one: the serving machine).
On 127.0.0.1 (the window, the CLI) there's no browser, so these two yeses can't be given there; nothing else changes.

### What it can't stop (said plainly)

Agents run as the same user. An agent that rewrites Shepherdr's own files (the devices file, herdr-task's code) or
runs `gh pr merge` itself can still do what the person can: this proof stops the shortcut, a copied token or a
`curl` to the app's own link, and makes any forgery a deliberate change that shows (a passkey in the list the person
didn't add). A page an agent serves on the same Tailscale name could ask for the passkey; the person would see the
browser's passkey prompt where they didn't expect one. Before the first passkey is added, whoever adds one first owns
it (the person would then see their own passkey refused, and reset it).

### Recovery (slice 1: by hand)

A lost passkey is rare with sync. Until recovery is built, the person resets it by deleting `.devices.json` in
herdr-task's store, then adds a passkey again on their next yes. The later slice: a reset in Settings that asks a
still-working passkey, and a reset command in the person's own terminal that is refused from an agent's terminal.

## Left for later

Every other app action (sends, task actions, Post it on a repo Triage doesn't file), settings changes (including
turning the plugin that hosts this off), device recovery and revoke (Remove on a passkey), and herdr-task checking an
Accept's proof itself.

## Where it lives

- `service/device-proof.ts` (new): the devices file, challenges, registration and assertion checks (WebCrypto).
- `service/main.ts`: one route, `/api/proof` (begin, register-begin, register), and one call before Accept and the
  Triage yes calls; `service/actions.ts` and `service/triage.ts`: the proof passed in and kept on the row.
- `mods/tasks/bin/herdr_task/device_proof.py` (new): the devices file and the signature check; `triage.yeses()` one
  call.
- `web/shared/device-proof.ts` (new): `withProof(body)` for the app, and the setup sheet; the Tasks card's Accept and
  the Triage cards' Yes call it. Settings › General: the passkeys list.

## Tests

- `service/device-proof.test.ts`: a yes or Accept with only the token, or only the Tailscale header, is refused; with a
  valid proof (a real P-256 key made in the test) it passes; a proof for other lines, a reused nonce, another origin
  or rpId, a missing UV flag, an unknown credential: refused. Registration: a second passkey without the first's
  proof is refused.
- `test/test_triage.py`: a yes row without a proof, with a bad signature, or for other lines doesn't count; a row with
  a real proof does.
