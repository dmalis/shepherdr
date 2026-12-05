// layer 11f: "Shepherdr may install and restart itself" on Settings › Agents and models, a space's page only, with the
// space's last run under it (the demo's shop turned it on and ran one restart).
import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { snapshot } from '../demo/data.ts'
import { getState } from './kernel.ts'
import { Section } from './settings.tsx'

const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;|&#x2019;/g, '’').replace(/&amp;/g, '&').replace(/\s+/g, ' ')

test('on a space’s page with its last run; not on Everything’s or a repo’s', () => {
  const snap = snapshot('settings') as Snapshot
  const was = getState().snap
  Object.assign(getState(), { snap })
  try {
  const shop = Object.keys(snap.config!.mayInstall!.spaces)[0]!
  const draw = (place: string) => text(renderToStaticMarkup(<Section snap={snap} place={place} sec="Agents and models" />))
  const page = draw(shop)
  expect(page).toContain('Shepherdr may install and restart itself')
  expect(page).toContain('herdr-core and Shepherdr Insiders stay yours.')
  expect(page).toContain('Last run: `systemctl --user restart shepherdr.service`, 5 Dec 14:02.')
  expect(renderToStaticMarkup(<Section snap={snap} place={shop} sec="Agents and models" />)).toMatch(/aria-checked="true"|checked=""/)
  expect(draw('all')).not.toContain('may install and restart')
  const repo = snap.config!.repos!.find((r) => r.name === 'shop')!.key
  expect(draw(`repo:${repo}`)).not.toContain('may install and restart')
  } finally {
    // the shared store as this file found it (mock-module.test.ts probes it after each file)
    Object.assign(getState(), { snap: was })
  }
})
