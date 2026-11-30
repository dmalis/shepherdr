// MCP Apps in the chat: a call an agent made to an MCP tool that has a view shows that view under its step
// (view.tsx). The view's code is a later part (web/src/later.tsx): only a message that has one asks for it, and it is
// fetched while the page is idle after the first screen. Until it is here, the card's own loading shell holds its
// place at the same height, so the chat doesn't move when it comes.
import { useEffect, useState } from 'react'
import { definePlugin, updateNow } from '@client/kernel.ts'
import { later, laterFailed } from '@client/later.tsx'
import { Btn, I } from '@client/ui.tsx'
import type { Chat, Message } from '@shared/types.ts'
import './mcp-apps.css'

const view = later(() => import('./view.tsx'), 'mcp-apps')

function AppPart(p: { msg: Message; chat: Chat }) {
  const View = view()?.AppView
  const [, came] = useState(0)
  // the view's code couldn't be fetched: the card says so, with Reload (as the app's notice does): a browser may keep
  // a failed module fetch, so asking for the same file again can't be trusted to work, a reload can
  const [failed, setFailed] = useState(false)
  const app = p.msg.app
  useEffect(() => {
    if (!app || View || failed) return
    let on = true
    view.load().then(
      () => on && came((n) => n + 1),
      (e: unknown) => {
        if (on) setFailed(true)
        laterFailed(e)
      },
    )
    return () => void (on = false)
  }, [!!app, View, failed])
  if (!app) return null
  if (View) return <View {...p} />
  return <AppShell name={`${app.server} · ${app.tool}`} failed={failed} reload={updateNow} />
}

/** the card until its view's code is here: the view's first frame, as view.tsx draws it while it loads; or, when the
 *  code couldn't be fetched, why, with Reload (what was typed and where you were stay) */
export function AppShell(p: { name: string; failed: boolean; reload: () => void }) {
  return (
    <div className="mcpv">
      <div className="mcpv-h">
        <I n="plug" c="s16" />
        <span className="mcpv-n">{p.name}</span>
      </div>
      <div className="mcpv-b" style={{ height: 180 }}>
        {p.failed ? (
          <div className="mcpv-e" role="alert">
            <p>The view couldn't load. Check the connection, then reload.</p>
            <Btn small onClick={p.reload}>Reload</Btn>
          </div>
        ) : (
          // the same soft lines view.tsx shows until the view has started
          <div className="mcpv-sk" role="status" aria-label="Loading the view">
            <i />
            <i />
            <i />
          </div>
        )}
      </div>
    </div>
  )
}

export default definePlugin({
  name: 'mcp-apps',
  setup(reg) {
    reg.messageParts.push({ order: 45, View: AppPart })
  },
})
