// dmalis/shepherdr#848 (fork/specs/channels.md, "The app says which one you're in"): the words the app shows for a
// channel. Stable shows nothing new: a snapshot without `channel` is Stable's.
import type { Snapshot } from './types.ts'

/** the app's name, as its tab says it: "Shepherdr", or "Shepherdr Insiders" */
export const appName = (snap: Snapshot | null | undefined) => (snap?.channel ? `Shepherdr ${snap.channel.label}` : 'Shepherdr')

/** the words in a space's message box's place when its project runs on another channel, or null */
export const elsewhereWords = (label: string | undefined) => (label ? `This project runs on ${label}` : null)
