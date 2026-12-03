// A machine's card comes with Settings › Machines, a later part (later.tsx): never on the first screen, which has no
// room for it (web/first-screen.ts)
import { laterView } from './later.tsx'

export const MachineCard = laterView(() => import('./machine-card.tsx').then((m) => m.MachineCard))
