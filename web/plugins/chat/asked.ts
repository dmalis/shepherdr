// What a message box's lists offer ("#" and "@": mentions.tsx, "/": slash.tsx): asked of the service for the chat
// when a list first opens, kept a minute.
import { useEffect, useState } from 'react'

/** one such list's hook. read shapes the service's answer ({} when it couldn't be asked) */
export function askedList<T>(url: string, read: (r: any) => T) {
  const asked = new Map<string, number>()
  const known = new Map<string, T>()
  const listeners = new Set<() => void>()
  function load(chatKey: string) {
    if (Date.now() - (asked.get(chatKey) ?? 0) < 60_000) return
    asked.set(chatKey, Date.now())
    fetch(`${url}?chat=${encodeURIComponent(chatKey)}`, { headers: { 'x-shepherdr': '1' } })
      .then((r) => r.json())
      .catch(() => ({}))
      .then((r) => {
        known.set(chatKey, read(r))
        listeners.forEach((f) => f())
      })
  }
  return function useAsked(chatKey: string, want: boolean): T | null {
    const [, tick] = useState(0)
    useEffect(() => {
      if (!want) return
      const on = () => tick((n) => n + 1)
      listeners.add(on)
      load(chatKey)
      return () => void listeners.delete(on)
    }, [chatKey, want])
    return known.get(chatKey) ?? null
  }
}
