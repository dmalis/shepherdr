# The Feedback page, triaged into the layers (2026-12-03)

The Feedback page held 474 rows on 2026-12-03 (398 told, 76 found); rows that came in after are not in it. This file sorts them by the problem underneath, not their wording, and gives each problem one verdict, so what belongs to the foundation (layers 1 to 12, channels phase 2 and the must-lands on #850) lands before the checkpoint ([rebuild.md, Part 5](rebuild.md#5-the-foundation-checkpoint)).

Each row's private details stay on the Feedback page; the words here are Shepherdr's own. A row is named by its key, which `shepherdr-task feedback --show <key>` prints in full.

## The verdicts

- **a, fixed on main:** a merged pull request fixed it, named in the row. A fix that waits only for Stable's update counts here; a fix that sits behind a rollout switch still off does not, and stays b. Each of these rows is tied on the Feedback page to the finished task that merged its fix (`--fixed-by <task key>`), so it leaves Found.
- **b, the foundation's, not fixed:** it belongs to a layer from 1 to 12, the runner (R), channels phase 2 or a must-land on #850. Each is a must-keep comment on its layer's issue, which names the keys already there.
- **c, a later layer's:** layers 13 to 19, or later work with an issue of its own (#570, #502, #503, labelled later). Each layer's rows are a must-keep comment on its issue.
- **d, not Shepherdr's, or no longer true:** what retired with the upstream sync or the old E2E harness, a withdrawn report, the machine's own shell guards and other tools, and this repo's development tooling (demo shots, the test harness, flaky or machine-bound tests), which no layer builds and which stays on the Feedback page for its own task.

## The counts

| Verdict | Problems | Rows |
|---|---|---|
| a, fixed on main | 33 | 91 |
| b, foundation, not fixed | 39 | 173 |
| c, a later layer | 18 | 125 |
| d, not Shepherdr's, or no longer true | 5 | 85 |
| All | 95 | 474 |

Problems and rows by layer, for b and c:

| Layer | Issue | Problems | Rows |
|---|---|---|---|
| 1 (b) | #827 | 1 | 2 |
| R (b) | #861 | 1 | 2 |
| 3 (b) | #829 | 1 | 5 |
| 4 (b) | #846 | 3 | 21 |
| channels phase 2 (b) | #848 | 1 | 1 |
| 5 (b) | #844 | 4 | 11 |
| 6 (b) | #830 | 3 | 11 |
| 7 (b) | #831 | 1 | 4 |
| 8 (b) | #832 | 12 | 61 |
| 9 (b) | #833 | 5 | 28 |
| 10 (b) | #834 | 4 | 13 |
| 11 (b) | #847 | 1 | 3 |
| 12 (b) | #837 | 1 | 4 |
| 13 (a must-land on #850) (b) | #835 | 1 | 7 |
| 13 (c) | #835 | 6 | 38 |
| 14 (c) | #845 | 2 | 12 |
| 15 (c) | #836 | 4 | 38 |
| 17 (c) | #839 | 1 | 5 |
| 18 (c) | #840 | 3 | 21 |
| later (#503, #502) (c) | - | 1 | 2 |
| later (#570) (c) | - | 1 | 9 |

## The foundation's open problems, by layer

What the Assistant starts fixes from (verdict b), each named by its number in the table below.

- **Layer 1** (#827): 69. Layer 1's leftovers: row 1's wording, the notices drift test and an older tree's pack.
- **The runner (R)** (#861): 70. The runner's U2 and U6 grading leftovers.
- **Layer 3** (#829): 68. Layer 3c follow-ups before its switch goes on; an Assistant adds a task and never starts it (3d's start intent, #939, is behind its switch, off); the settings-note budget; an old test env name pointing at real settings.
- **Layer 4** (#846): 38. The install's words name a commit or a bare title, not the merged task in plain words; 39. Install health and the service's start: Assistants compared by terminal id, a first install with no core record, a hold cleared in the same run, 'already running' for any bind failure; 40. Layer 4 follow-ups: Insiders' stop and start safety, the scheduler's stop on every platform, the switch-over runbook's edges, the logs' leftovers.
- **Channels phase 2** (#848): 41. Stable's held install names an old commit and its finish loops.
- **Layer 5** (#844): 34. The 'task list busy' refusal: a write gives up at once on the list's lock; a Done task's ask says busy; 35. list leaves archived tasks out without saying so; 36. Task store follow-ups before its switches go on: keys allocated across lists, the archive's majors, the fence's directory sync, the launch claim, a filtered panel that looks empty; 37. A worker's terminal address from its labels reads as a slot, not its task.
- **Layer 6** (#830): 42. Agent state: a worker blocked by its own permissions read as Working; a trust screen read as running; a reviewer missing from the task's agents; no last activity on a long wait; 43. A role that can't run (Claude's sandbox on restricted bubblewrap) isn't named as blocked; 44. Layer 6 follow-ups: the raw-status guard, the Auto mode screen (#925), the round's remaining findings.
- **Layer 7** (#831): 45. Alerts and the outbox before their switches go on; an ask to a busy Assistant resent by hand.
- **Layer 8** (#832): 46. The review packet cuts issue text and comments, and leaves out the Assistant's scope changes, so the reviewer can't check them; 47. A reviewer that couldn't run, or ended with no words, is recorded as passed or must-fix; a task with no commit gets a round with no reviewer; 48. The Assistant misreads how many rounds are left; 49. A refused reviewer's retry has no tap; ban-risk holds' fixes unproven end to end; 50. A transient GitHub error on merge or push came back as a fix-it; 51. A cancelled or description-triggered check run reads as failing; 52. A ready card said Merging while main was red; 53. Checks don't run on the merged result, so two parallel merges can leave main red; Merge gate follow-ups; 54. The Assistant claimed a fix was on main while its pull request was open; 55. The vision hold wasn't kept on a VISION.md task's settings; 56. ask read 'review left 2 blockers' as a passed review; the Assistant's question is checked for false verdicts only by full title; 72. reviewed's flags (--pr-body, --pr-body-file, --proof, --commit, --vision) and the brief disagree.
- **Layer 9** (#833): 57. wait-for: a message that arrived while it waited never showed; it returned silently; 58. An ask the Assistant answered by chat closes as unanswered; 59. A message announced to a task agent never arrived, and nothing said so; a send's delivery unknown after a timeout; 60. ask's 300-character limit is found only by hitting it; no room for a decision's context; 61. Send-gate and settlement leftovers (9d's fixes, #973, are behind safe-delivery, off): one gate read before typing, a startup hold past its limit shown as stalled, the dialog hold's reason, a many-part card, the hand-up must-keeps.
- **Layer 10** (#834): 62. A wait-for on an ask or on another task; the review edge cases as tests; 63. A home (~) space's waits go to Everything's Assistant but count as the developer's; 64. Main moved: heads-ups to a paused task, and no early word to a task whose files main changed; 65. An Assistant's card asking the developer to Accept a task lost its options; layer 10's sequence follow-up.
- **Layer 11** (#847): 66. An Assistant offered to press keys in a trust screen; recommended doing a task's work outside Shepherdr after a refusal; 11's items before its switch goes on (built in #977, behind guard-intent, off).
- **Layer 12** (#837): 67. The page: a card's buttons hidden on a phone, a doubled period, a layer switch read as on, 'Sent' for an uncertain try.
- **Layer 13 (a must-land on #850)** (#835): 71. ready's code-size check guesses CI's inputs (base, title, how the list runs).

## Every problem

| # | The problem underneath | Verdict | Layer | Link | Rows |
|---|---|---|---|---|---|
| 1 | ready refused a hand-in after the rounds were used, though the Assistant said hand it in; one review round meant more (Merge's default (your Assistant decides at ready) and one round means one) | a | 8 | #950, #896 | 11: 6e7dd02b0c, 946b55b3ab, ea5cd139bd, 23fdee0e4b, ffaa14ad02, 319fee4018, 9b20161a7a, e771e31d0b, ac843213b9, b5543f8c1a, b9eab0b187 |
| 2 | A recorded review didn't carry over a rebase onto main (ready keeps a round when the task's own changes are unchanged) | a | 8 | #583, #950 | 3: 2380c01641, 00f3967953, d9953156f7 |
| 3 | A landing decision was asked again after a rebase that kept the task's own diff (a decision carries over a true replay of its commits; the edges left are in the layer 8 row below) | a | 8 | #950 | 6: 27afa6345f, b435bbfc40, ef3cadb69d, 2c44b1bfd0, 8f2058e807, 14c7469cff |
| 4 | A must-fix on the last round had no way to have its fix checked (the Final check setting) | a | 8 | #566 | 2: 845fa60230, 2686928a19 |
| 5 | The developer's extra review round couldn't be started (extra rounds as the setting allows) | a | 8 | #652 | 3: 7df5e3152a, e3b342617f, df09984b21 |
| 6 | A reviewer the provider refused left no way to hand in; no design-review step (hand in after a refusal, design rounds) | a | 8 | #561 | 3: bcecc306f4, c9ffcc8272, 733fa14308 |
| 7 | ready read honest words as a claim that the review passed, without quoting them (ready reads only a verdict as a passed review, and quotes it) | a | 8 | #968 | 5: f6e8679522, c8cf1ad5ac, ac9f7164ed, 4d04d3ce3f, c016f185fd |
| 8 | ready didn't run the code-size checks before hand-in (the edges left (CI's exact inputs) are the layer 13 row below) | a | 1 | #911 | 3: 452b09c80f, 98b6a2eed6, 0e9265f1b6 |
| 9 | At the size ceiling, every fix hunted for dead code by hand; main carried unused code (the dead-code finder and its sweep) | a | 1 | #909, #919, #931 | 3: 16057f844d, f990158615, 0d5212fb82 |
| 10 | The first screen's script sat at its size budget (Settings' code left the first screen) | a | 12 | #985 | 1: d322bc873d |
| 11 | wait-for said turn 0 or failed while the reviewer was starting or working (a reviewer working in its first turn shows as working) | a | 6 | #969 | 5: af51b1e6b1, e2fad3e7c5, 9972f06092, e1426096a3, ddb9fc5f48 |
| 12 | wait-for's long wait was moved to the background by the agent's own CLI (one wait length everywhere (90 s, in the foreground)) | a | 6 | #615 | 1: 8ff6e7ccbd |
| 13 | Main went red after two layers merged side by side (OwnerGuard) (the checks on the merged result are the layer 8 row below) | a | 5 | #957 | 2: 1a05d6fff2, b122a0b1cd |
| 14 | The check's final job failed while other jobs were still running | a | 1 | #918 | 2: 7c789aee82, 943310996b |
| 15 | Flaky checks: a half-written line, a port inside a commit id, a spring-back, a slow task-list test, two asks tests | a | 1 | #758, #869, #952, #974 | 6: 2048eea59e, 015d4ffb99, 7377635d50, ac3b688264, b10d798a8f, 31f47573ac |
| 16 | Tests stood in for GitHub and agents one file at a time (layer 3b's in-memory adapters) | a | 3 | #877 | 2: 1537d3fb35, e553767bc7 |
| 17 | The developer's words could stay unsent in an Assistant's box | a | 9 | #978 | 1: 216eff17f9 |
| 18 | A message sent while Claude Code's own dialog held the Assistant read as sent (messages held while a dialog is open; its leftovers are the layer 9 row below) | a | 9 | #785 | 1: 9b5130b555 |
| 19 | A held answer said it was sent (held answers say held) | a | 9 | #547 | 1: 2f288a1d17 |
| 20 | A decision sent to a task arrived cut off (messages are never cut silently) | a | 2 | #769 | 1: 08e1826117 |
| 21 | Herdr's own notices to agents carried no mark | a | 2 | #664 | 1: 35f1316268 |
| 22 | A save on another machine flushed the whole disk | a | 7 | #976 | 1: cf13e44c7f |
| 23 | An Assistant couldn't ask for a project setting under Needs you | a | 10 | #981 (#928) | 2: 73f9535361, 58ae1efa8c |
| 24 | A merge published the personal email as author | a | 8 | #895 (#889) | 1: e12ef56416 |
| 25 | A hand-in with review off didn't say so (a hand-in always names what is unproven) | a | 15 | #949 | 1: 18db379f47 |
| 26 | Vision answers at hand-in: forgotten on a re-hand-in, no command to print the questions (re-ready keeps vision answers; shepherdr-task vision) | a | 15 | #798, #627 | 2: b95d7c564a, 9c140b781c |
| 27 | No read-only way to see a Feedback row in full (feedback --show) | a | 18 | #546 | 1: fec2b4e882 |
| 28 | The Insiders install: a crash at its baseline, a scheduler on the old release, a failed release run or fallen back to, Stable's held-message retry (the edges left are on #846) | a | 4 | #865, #900, #901, #916 | 4: fc2f6a56bf, 9c2e49823d, d5bf11ee27, 1a5c09bf74 |
| 29 | Layer follow-ups built by their next part: 1b's corrections, the contract's six fixes | a | 1, 2 | #871, #885 | 2: 6d941004f5, 9171522949 |
| 30 | Landing follow-ups built by their next task: a decision stays answerable, a check hold retries, one approval record, the tray's settle recovery | a | 8 | #904, #907, #922, #930 | 4: e0a4c12d8c, 7cd9d34fa9, 71eee94ad6, d1b7ac174a |
| 31 | The chat's task-line follow-ups (#898's tests are must-keeps on #837) | a | 12 | #927 (#898) | 3: f9b7cbbf0b, e37fa6772d, ac8776d264 |
| 32 | The runner's prompt checks, trusted clone folders and live-agent reset (the runner's grading leftovers are the R row below) | a | R | #884, #902, #910, #915 | 6: be4d593e30, 78828f83eb, eedbaed370, ad6a5e128d, 99babb81eb, 16c2f58fac |
| 33 | A test's core stop wasn't bound to the socket it checked | a | 1 | #906 | 1: b9eb9cc67d |
| 34 | The 'task list busy' refusal: a write gives up at once on the list's lock; a Done task's ask says busy (5b's owner serves writes; the switch is still off) | b | 5 | rebuild.md layer 5 must-add (631898790e) | 4: 631898790e, df67bdb278, 773e63ec31, 84faa17648 |
| 35 | list leaves archived tasks out without saying so | b | 5 | rebuild.md layer 5 must-add (a85f87e2ee) | 1: a85f87e2ee |
| 36 | Task store follow-ups before its switches go on: keys allocated across lists, the archive's majors, the fence's directory sync, the launch claim, a filtered panel that looks empty | b | 5 | #844 | 5: d34559d655, c44e9539ee, b50ae619c1, 52e6cbc1bd, bf62be784f |
| 37 | A worker's terminal address from its labels reads as a slot, not its task (caller() and the contract's address) | b | 5 | #844 | 1: 5ba7474f33 |
| 38 | The install's words name a commit or a bare title, not the merged task in plain words (layer 4: its note names the task, not only the commit) | b | 4 | #846 | 10: a8bf036837, 1e89f8f6fe, d458e01496, 0b1d5e6107, a60756cbfd, 06e31b523c, 6e920e140a, 04cad5499a, 7e15be8229, faf572560b |
| 39 | Install health and the service's start: Assistants compared by terminal id, a first install with no core record, a hold cleared in the same run, 'already running' for any bind failure | b | 4 | #846 | 5: 87b2cf6065, 346d6dd01e, 6f64f09715, b199005732, 29fd506491 |
| 40 | Layer 4 follow-ups: Insiders' stop and start safety, the scheduler's stop on every platform, the switch-over runbook's edges, the logs' leftovers | b | 4 | #846 (4300aa5b32's cases are there) | 6: 4300aa5b32, 5ac3294bc8, e62aab738c, 9082dca92e, fb918bdd40, d6f7cad178 |
| 41 | Stable's held install names an old commit and its finish loops | b | channels phase 2 | #848 | 1: 903fe7bdef |
| 42 | Agent state: a worker blocked by its own permissions read as Working; a trust screen read as running; a reviewer missing from the task's agents; no last activity on a long wait | b | 6 | #830 (e648c03419, ef59c9f004 are there) | 7: e648c03419, ef59c9f004, d171be5298, 6782222e63, 09c962e817, 8f54e1fcf7, a3272533e0 |
| 43 | A role that can't run (Claude's sandbox on restricted bubblewrap) isn't named as blocked | b | 6 | #830 (#605) | 1: e3cd812d49 |
| 44 | Layer 6 follow-ups: the raw-status guard, the Auto mode screen (#925), the round's remaining findings | b | 6 | #830 (#925 is there) | 3: 8f99698187, e11a3663f9, 85f0886a35 |
| 45 | Alerts and the outbox before their switches go on; an ask to a busy Assistant resent by hand | b | 7 | #831 (4b5aa9627a is there) | 4: 4b5aa9627a, d1a7346bf8, fb73bd8bcc, 3333789d71 |
| 46 | The review packet cuts issue text and comments, and leaves out the Assistant's scope changes, so the reviewer can't check them | b | 8 | #832 (packet carries every amendment and refuses a cut), #890 | 13: edbc08d082, 5e4b8b216e, ad766d3272, f79f44ad2e, 16af1b995f, aeb87a555e, 9816f77bde, b7905b8a60, 97d5347fdc, b8176c487b, 13db1c7e38, 0b9798f908, 00c3bfb1bb |
| 47 | A reviewer that couldn't run, or ended with no words, is recorded as passed or must-fix; a task with no commit gets a round with no reviewer | b | 8 | #832 (a9da88ed30, a5b6da64eb are there; #787) | 7: a9da88ed30, a5b6da64eb, f0d69426fe, 26c5d9b252, d97d03d2c9, bc8c95f8c0, c0b5c5c437 |
| 48 | The Assistant misreads how many rounds are left (the round cap read from the ledger) | b | 8 | #832 | 2: 39014cd4bc, 5436948293 |
| 49 | A refused reviewer's retry has no tap; ban-risk holds' fixes unproven end to end | b | 8 | #832 (#747, #750) | 2: f52e9fdf93, 3b59f642a2 |
| 50 | A transient GitHub error on merge or push came back as a fix-it | b | 8 | #832 (55b8129382 is there) | 3: 55b8129382, 6b5ddcd986, d07ad2d82c |
| 51 | A cancelled or description-triggered check run reads as failing (the one observer of checks) | b | 8 | #832 | 3: e84d70ba69, fc1b776177, a9f5602353 |
| 52 | A ready card said Merging while main was red | b | 8 | #832 (1f2583b6ff is there) | 1: 1f2583b6ff |
| 53 | Checks don't run on the merged result, so two parallel merges can leave main red; Merge gate follow-ups | b | 8 | #832, #934 (must-land) | 7: 4d153ce95a, 08e633d369, d6255ab67c, 43b0228c73, 3822dd1c1b, 7afd5e2b0a, d9b74a3530 |
| 54 | The Assistant claimed a fix was on main while its pull request was open (merged(t)) | b | 8 | #832 | 1: d7d95d86d1 |
| 55 | The vision hold wasn't kept on a VISION.md task's settings | b | 8 | #832 (#655, #658) | 1: 711b39c017 |
| 56 | ask read 'review left 2 blockers' as a passed review; the Assistant's question is checked for false verdicts only by full title | b | 8 | #832 (rounds by facts, not wording) | 2: 211ac5fea6, 55156c029f |
| 57 | wait-for: a message that arrived while it waited never showed; it returned silently | b | 9 | #833 (b6d0009aef, 04a23bf77c are there) | 4: b6d0009aef, 04a23bf77c, ee4c73911b, 606d099145 |
| 58 | An ask the Assistant answered by chat closes as unanswered | b | 9 | #833 (a typed reply settles its card by a tested rule, #572) | 3: f653d48a01, f30fc65563, d7b2220428 |
| 59 | A message announced to a task agent never arrived, and nothing said so; a send's delivery unknown after a timeout (Delivered only from evidence, ids and state) | b | 9 | #833 | 3: 7257fe9cad, 7f1c604f03, c618dd244a |
| 60 | ask's 300-character limit is found only by hitting it; no room for a decision's context (ask is layer 9's wrapper) | b | 9 | #833, #828 (356a24ff47, 55dbdb788a, b4bd07d918 are there) | 11: ce5f18fd52, b4bd07d918, 55dbdb788a, 356a24ff47, 30b68d0424, 925a04684b, 5fc6a40d4c, 8f84a5f7fc, d6b9574f4c, b490c0ea43, 2b3109a8e7 |
| 61 | Send-gate and settlement leftovers (9d's fixes, #973, are behind safe-delivery, off): one gate read before typing, a startup hold past its limit shown as stalled, the dialog hold's reason, a many-part card, the hand-up must-keeps | b | 9 | #833 (4ac69f60a4, f4ebd0f099 via SD-691) | 7: 6301d655a2, 35ab48e91f, 8915de1c15, 403539da5a, 347a9cb7c2, 4ac69f60a4, f4ebd0f099 |
| 62 | A wait-for on an ask or on another task; the review edge cases as tests | b | 10 | #834 (56e9c3f4ef, bd96aa3d5b are there); rebuild.md Part 3 | 3: 56e9c3f4ef, bd96aa3d5b, 86df3bbcb2 |
| 63 | A home (~) space's waits go to Everything's Assistant but count as the developer's (who owns a wait) | b | 10 | #834 | 2: 0cae0bc0ae, 90e1209ddc |
| 64 | Main moved: heads-ups to a paused task, and no early word to a task whose files main changed | b | 10 | #834 (8j); b31508bb21 in rebuild.md | 6: b31508bb21, af6bebb92f, d298e729b5, 9f64f20199, 37c97ce2e1, 9d0a6bee11 |
| 65 | An Assistant's card asking the developer to Accept a task lost its options; layer 10's sequence follow-up | b | 10 | #834 | 2: ba8f231713, 61b65aaff0 |
| 66 | An Assistant offered to press keys in a trust screen; recommended doing a task's work outside Shepherdr after a refusal; 11's items before its switch goes on (built in #977, behind guard-intent, off) (promise 5; a refusal says why and what fixes it) | b | 11 | #847 | 3: 296b6a2db0, be3eb38d8f, d0cdf7ea6f |
| 67 | The page: a card's buttons hidden on a phone, a doubled period, a layer switch read as on, 'Sent' for an uncertain try | b | 12 | #837 | 4: 41a72cfa85, 0742d09781, b7f5e5ab6c, f2d855484a |
| 68 | Layer 3c follow-ups before its switch goes on; an Assistant adds a task and never starts it (3d's start intent, #939, is behind its switch, off); the settings-note budget; an old test env name pointing at real settings | b | 3 | #829 (4c06cb56c3, 66b22543d2 are there) | 5: 2ca5648774, 1425952fcd, 4c06cb56c3, 66b22543d2, f073dac835 |
| 69 | Layer 1's leftovers: row 1's wording, the notices drift test and an older tree's pack | b | 1 | #827 | 2: 8a7f43e571, edb034347d |
| 70 | The runner's U2 and U6 grading leftovers (the Assistant reads U2/U6 evidence by hand until then) | b | R | #861 | 2: de0de21208, 0ffc0b690d |
| 71 | ready's code-size check guesses CI's inputs (base, title, how the list runs) (#850 lists it as a known gap before Stable's checkpoint; #835 builds it) | b | 13 (a must-land on #850) | #835 (#897) | 7: 54768c63e9, 3b86988a1b, f57e2a4e79, 1c0272fa1d, 8192f87228, 05c9ae4480, d7d4a945c9 |
| 72 | reviewed's flags (--pr-body, --pr-body-file, --proof, --commit, --vision) and the brief disagree (rounds by facts, not wording; reviewed takes --pr-body since #561, yet refuses it on some tasks Herdr starts a reviewer for) | b | 8 | #832 and #835 (e5c310dc22, 27f3fc40e1, 81d7461edc are there) | 19: 642b8606ff, 9d46d7b7cb, 5dda39ce08, 1bc59a8b19, 17d80653fb, e5c310dc22, 27f3fc40e1, 81d7461edc, 1f4a1b35db, 42786060c4, a1ffc45158, 6938a1451b, 4337ac4e34, e98520b6cb, 45274f6b6f, 4c8c97c5a5, 37d8732105, 5e0cb07d22, ef6043837b |
| 73 | The landing decision is asked again after a CI-only fix, or right after it was given; it lacks the diff and the agent's answer | c | 15 | #836 (b13957e95f, 9a87768324 are there) | 12: b13957e95f, 9a87768324, 07b65e3de3, 59d1d6080a, 7bb9fe60a7, 33afe6ccd0, 937a15e044, 48a74a6a95, e72be575f1, 1047549b13, e7f9b71a2d, 9e6988e4bb |
| 74 | A task's pull request or brief doesn't name the issue it fixes | c | 15 | #836 (#771) | 11: 447aaad493, bf45e6f145, a76d11cd87, d6f1e30e4f, ddcb397d7c, 8d0738a567, 26567bc836, 452ab70bb0, f73b552983, 09b0a15ef9, 21bf41b402 |
| 75 | The hand-in: ready's words and its --vision flag, an Assistant asking for work after ready on an auto-merging task, 'done' that closes without merging, a must-fix moved to a follow-up | c | 15 | #836 | 6: 8395180fd2, 3819a0a945, 98150c2cff, df414b22c5, a57628b967, 0e386ccf6b |
| 76 | Proof pages and artifacts: preview shots, a stale preview link, the store by folder, Markdown, editing a version, table wrapping, proof before review, docs-only proof (promise 7, the hand-in's evidence) | c | 15 | #836 | 9: 932f6a25b4, 95e420a128, 452f2a5bca, f239e71f72, e40e3e8b2d, fab2380cc5, 13f33ab9ee, bb4fe4c78c, fbcca19fc6 |
| 77 | The Assistant's mid-task changes: two decisions where one replaced the other, an ask against the brief (amend as a revisioned directive) | c | 13 | #835 (#890) | 3: c34cf3a5d6, 4e5f8eeb05, 4bd1a2ac84 |
| 78 | A task built on another open pull request: diffs against main, a missing number, no word when it merges, one task with two pull requests | c | 13 | #835 (9f, 9g) | 6: 19d9933014, 084b1bbce7, 4de9e2f0a9, 77380f4bf6, 2967912782, abe9eb3ca8 |
| 79 | A brief names files, tests, commands, labels or premises that are wrong (brief review before start) | c | 13 | #835 (#618) | 12: f1ad68950b, 8ef40c2faf, 1bfddf4982, e05004b927, f0fa405608, 5b018aa3d7, 967bf26fb2, 855d9cb201, e1dee48a0b, 2a29d7d7d0, 8333bc9330, f322b9ff03 |
| 80 | Waiting on a task's own reviewer takes many 90-second wait-for calls; a round's findings need the task list's JSON | c | 13 | #835 (#698) | 6: b8493a7438, 6db17b5f3f, b71dd7c4ed, 9b613cb1c5, c57b861b9a, af70fff43a |
| 81 | Status's Next: line names an old commit or a round that doesn't apply | c | 13 | #835 | 4: b55b0ac408, 99f17ccc57, eb38f4c436, a3b24082c8 |
| 82 | Task and schedule commands: add --here's name, a reused branch name, auto's help, a stale schedule prompt, a done task's reviewer left running, plan-limit races | c | 13 | #835 | 7: 90cbddeb2a, b5ed400be7, fc6e69e779, 89711a4eed, 73400aba24, fa28acf5fd, 99acb1bf4b |
| 83 | A reviewer's sandbox can't run the checks: /tmp, builds, npm, sockets, git index, disk, short paths; a rebase during review | c | 14 | #845 (97e45bfe27 is also on #832, as could-not-run) | 8: 97e45bfe27, 80701f627d, 88414bbb09, fc4b9a1dad, bdec66c540, e96a2cdca4, 4e327b7c8b, c0ff7de019 |
| 84 | The checks before ready miss what CI runs (flow check, test files that read another module, the fork check) (the repo's declared list of checks) | c | 14 | #845 | 4: 261cff95e2, 31ba605767, 3c892cd853, e50187a73c |
| 85 | Settings: a dead Backup agent row, which key an Applies-to writes, a redundant override, advice by space not repo, Codex trust per space | c | 17 | #839 (b0afcaae10 is there) | 5: 30f8cda57e, b97f385fe7, b0afcaae10, 032d45878b, 5d4bfc70dd |
| 86 | The brief tells an agent two contradicting things, or rules from before a change | c | 18 | #840 (2fc27949c4, 7857b2b695 are there) | 9: 578fee7b10, 5ca40b6e5e, ee7c0a7e13, d020fe5736, accfbb72eb, ea87e16e16, 2fc27949c4, 7857b2b695, e4363d6daf |
| 87 | The status ritual: --done and --left forms, '~', --folder's place, the 40-character cut, a Done task's status (--done is a percent since #546) | c | 18 | #840 | 8: e36a360f8c, 8b3e66d425, 100f42e339, ceb47e6795, ed2b959d4d, 5b3b815c68, d824400332, ac6149c629 |
| 88 | The rebuild's own ratchet: the shared budget unseen, a layer's PR title, the closed-sets count, the name forms (layer 18 closes the entry) | c | 18 | #840 | 4: b760ff9fb3, e30003ca24, fbc009d2f6, e165ed612d |
| 89 | Triage and the Feedback loop: stale reports filed, the gate matching a task's own issue, --repro (no numbered layer: Triage as one process) | c | later (#570) | #570 | 9: 7d71703168, ce95aa4d98, f1bc0318da, e82003a844, 7ba45c99bc, 7c161b7408, 3b87ec4e87, 5292f1bbb1, 943e8f3a49 |
| 90 | Reviews: a backup reviewer after a provider's filter; rounds with a focus (5 · Roadmap) | c | later (#503, #502) | #503, #502 | 2: 637e3cfc54, c501cf2825 |
| 91 | The upstream sync and carried patches (no longer true: the sync was retired and the fork folded into one layout) | d | - | #849, #866 | 11: 8241013dd9, 157e99f1e2, 2019cdd9ac, 8116721b9a, 078615f38c, 8ef8c401d6, 6bfaa3d27b, 2db504b641, 5d8274ad0e, fa397b677e, 9304ae9b07 |
| 92 | The old E2E harness (no longer true: replaced by the runner (R)) | d | - | #862 | 2: 4ccf569e98, ebefe211b0 |
| 93 | A report its own author withdrew; one that needs no fix (no longer true) | d | - | - | 3: 107a5421c9, 427828f2dc, 9ce64d922f |
| 94 | The machine's own shell hooks (heredocs, python3 -c, rm), rtk, gh and herdr-core (not Shepherdr's: the machine's guards and other tools; briefs now name the allowed forms) | d | - | - | 10: a1204d080a, 929c04069b, 3686266c0f, 14b0c4a47f, 563dae4c94, aedeb049d9, 1bfe1eacb1, b1ae893013, acada10b0e, d47f6474e3 |
| 95 | This repo's development tooling: demo shots, the test harness and throwaway cores, flaky or machine-bound tests, the flow check's messages, repo scripts (not the product: tooling no layer builds; stays on the Feedback page for its own task) | d | - | - | 59: ad627b2eb5, e0d243d5d0, 778e7f7028, 1bff594f2b, 4ca3cc1215, 53555fcf79, 50d9bd5929, 552b422109, a66046da6e, a515405dc6, 750577ed1f, b07bd2c26c, 0de8d8d4f1, 8f89594a2b, 957e2a76de, 91c0714f62, c0c4a772b9, f221c026a2, aa4041a421, 51f348d680, 0de104902e, 4f6d9241c4, d72dfa6b77, bcf658f6fe, e29a075b1d, 2cd03d1ad5, 4501cbb602, 1014d6bb46, 21f7abe61a, 0c29e39905, edbb64ae8e, 223b9f1acb, b3336cb106, e5ea4efb6d, 373cfb922f, bfde905467, 4cc59e0e0d, b7990ee492, b7571c6bf1, 9132ee8664, f85e5348f9, a00d298abe, 09daa06397, bd62e9c468, 35037fe9f2, e1192cc785, 878186b108, df249b19f5, 4c30f95e05, 49e9c87ac2, 90a969f14f, ee2d83324f, 40203bbdf4, c33546047f, 83036ed220, 51cd4f401f, f6aad82417, f76c827acb, 996e4f3a1d |
