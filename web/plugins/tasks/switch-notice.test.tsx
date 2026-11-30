// dmalis/shepherdr#601: a Reviewer switch that didn't take effect shows on the task page as one warning line, in its own
// words, with the warning icon (never the colour alone), as a button that opens What applies here; nothing when it applied.
import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import { SwitchNotice } from './switch-notice.tsx'

const said = 'Reviewer: asked for Codex, runs on Claude Code instead, because Codex isn’t signed in here.'

test('the task page line: its words, the warning icon, a button that opens a dialog; none when it applied', () => {
  const html = renderToStaticMarkup(<SwitchNotice t={{ id: 'SHOP-1', reviewerNotice: said }} />)
  expect(html).toContain('<button type="button" class="swn" aria-haspopup="dialog">')
  expect(html).toContain(`<span><span class="vh">Warning: </span>${said}</span>`)
  expect(html).toMatch(/<svg[^>]*class="i"/)
  expect(renderToStaticMarkup(<SwitchNotice t={{ id: 'SHOP-1' }} />)).toBe('')
})
