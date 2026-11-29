// fork #596: the open asks (questions, secret requests) of a conversation an Assistant not started kept from before
// (kernel.ts shown()). Nobody waits on them any more, so they stay readable as history, never with answer buttons, and
// nothing counts them as waiting (asking-box.tsx openCard), even once the link is live. In memory only, by object: the
// kept messages are the same objects through every chat and patch that keeps them.
const kept = new WeakSet<object>()

/** an ask shown from a conversation kept from before */
export const markPast = (ask: object) => void kept.add(ask)
/** whether it is one: history, not waiting */
export const isPast = (ask: object | undefined) => !!ask && kept.has(ask)
