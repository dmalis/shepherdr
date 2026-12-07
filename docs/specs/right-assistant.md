# Messages reach the right Assistant

Issue [#1172](https://github.com/dmalis/shepherdr/issues/1172). A fix in the messaging module that already owns each
concern (communication.md's Delivery): `news.py` (send_or_hold, held_pass, the held list), `machines.py` (tell), and
`person_ask.py` (an answer to the Assistant's own card). Nothing here is a second path.

## Words

- **An Assistant's old address:** the terminal a space's Assistant had before it was started again (a restart, an
  exit, a crash). herdr-core forgets it (`hc rm`, or later on its own). `old_addresses.py` keeps which space each one
  served: a bare address for this machine, `<core id>/<address>` for another, for 30 days after it was last seen live.
  The reach map's probe (every 5 minutes) and held_pass feed it.

## What each part does

1. **Held for an Assistant that ended.** herdr-core answering `not_found` for a terminal (`base.hc_forgot`) is gone,
   never "unread" (an unreadable record still is). A message held for an Assistant carries its space from the moment
   it is held (send_or_hold), and held_pass stamps it on older ones. What was held for a gone Assistant terminal (a
   finished record, a forgotten one, or an old address) moves to its space's Assistant now, before any age limit drops
   it, as it was (mark, id, time; a request already waiting there is not moved twice); its keep counts again from the
   move. With none running, it waits up to 14 days (`news.ENDED_KEEP_MS`), its overdue row saying "its Assistant
   ended: it goes to the space's next Assistant once one runs". An answer to the person's card is never kept for a
   gone terminal: it goes back to its card (`person_ask.retries_itself`), which holds it again for the space's
   Assistant, so the card never says "as soon as its turn ends" for a terminal that is gone.
2. **tell-assistant targets.** Before the directory is searched, `machines._normal_target` writes this machine's own
   name or herdr-core id before a terminal as the bare terminal, and another machine's name or id as its route. A
   space's folder finds its Assistant. An old address (`machines._old_target`) reaches the space's Assistant now, or
   says that space has none running. A cached directory row for a terminal of this machine that has ended
   (`machines._ended_here`) is never sent to: the directory is read again first.
3. **from= replies.** From the same normalising: the from= a message carries (`<machine>/<terminal>`) is accepted by
   tell-assistant as written, with either the machine's name or its id. A reply fetched over a one-way link
   (replies_pass) for an Assistant that has ended goes to its space's Assistant now, or is held for the next one;
   the same reply left twice is one outbox entry (named by its id). `hc send` takes this machine's own name or id; a
   remote core id there is herdr-core's to resolve, so replies use tell-assistant.
4. **One delivery per message.** A request's id (`machines.request_id_of`) names an Assistant receiver by its
   machine and space (`machines.receiver_of`), so a retry by its old address, its new one, its name or its folder,
   and a copy moved to its next Assistant, are one request. A request delivered to an address is "sent" again with
   nothing typed for an hour (`news.ONCE_MS`, `.requests-delivered.json` beside the held list), and never held again
   either. The Repo settings line sorts its "also" items, so the settings file's key order is no change and no notice.
5. **An answer goes to whoever asked.** `person_ask.assistant_of` gives the answer to the Assistant that asked (`by`)
   while its agent runs (not a plain shell) as its space's Assistant; else the space's Assistant now, whose line says which card it was and that
   an earlier Assistant (named) asked it.
6. **Quota back.** Shepherdr sends no such broadcast (a plan limit's stop carries on by itself, limit-carry-on.md):
   it was an Assistant's own. templates/assistant.md: news that something is back or fixed goes once, only to the
   spaces with work stopped on it.
7. **A decision on the person's card.** templates/assistant.md: never passed on as the person's ask while their card
   for it is open; it names the card instead.
8. **An agent still starting.** hc refuses a send while the agent's program starts ("is still starting: its output has
   not settled"). send_or_hold and person_send hold it (held_pass sends it once the start settles), as the service
   already does (core/send.js `stillStarting`, #921). Other refusals are failures as before.

## Turned down

- Keeping old addresses inside each restart path (revive, restart.sh, the web's Restart): three writers of one record.
  The probe and held_pass see every Assistant while it lives instead.
- Dropping a repeated request for longer than an hour: the same words sent again later are a new message.
- Acknowledging a fetched reply only once the receiver has kept it (a two-step fetch between machines): both sides'
  shepherdr-task would have to change together. A fetched reply is held here at once instead; the gap left is a crash
  between the fetch and that hold.

## Tests

`test/test_task_news.py` (items 1, 4, 8), `test/test_other_machines.py` TellTargets and ReplyBack (items 2, 3, 4),
`test/tools/test_held_there.py` (a request's id),
`test/test_person_ask.py` (item 5), `test/test_assistant_settings.py` (item 4's notice).
