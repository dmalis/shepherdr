// The page starts here: the styles, this device's look, the plugins that are on, the link to the server.
import './styles.css'
import './prefs.ts'
import './awake.ts'
import './warnings.tsx'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import plugins, { enabled, user } from '../generated/client-plugins.ts'
import { App } from './App.tsx'
import { boot } from './boot.ts'
import { connect, getState, registry, setUI, subscribe } from './kernel.ts'
import { warmLater } from './later.tsx'
import { OfflineLine } from './offline-line.tsx'
import { applySizes } from './resize.ts'
import { UpdateChip } from './update-chip.tsx'
import { watchViewport } from './viewport.ts'
import { LiveRegion } from './ui.tsx'

/** Your phone can't reach Shepherdr: a thin line saying since when (offline-line.tsx, fork #596) */
registry.topBars.push(OfflineLine, UpdateChip)

async function start() {
  // fork #163: api/me and the link at once, the plugins side by side (boot.ts). api/me is bounded: a service that never
  // answers must not keep the page blank (it then says Loading…, then can't reach)
  const off = await boot({ plugins, enabled, user, me: () => fetch('api/me', { signal: AbortSignal.timeout(3000) }), connect })
  applySizes()
  watchViewport((up) => setUI({ keyboard: up }))
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
      {/* the one live region (live.ts), beside the app so the first snapshot doesn't replace it */}
      <LiveRegion />
    </StrictMode>,
  )
  // the parts that come later (later.tsx): fetched once the first snapshot is here and the page is idle
  const warm = () => {
    if (!getState().snap) return false
    warmLater(off)
    return true
  }
  if (!warm()) {
    const stop = subscribe(() => warm() && stop())
  }
}
void start()
