// dmalis/shepherdr#724: an MCP app's view is a later part. Until its code is here, its card shows the view's first
// frame at the same height; when the code can't be fetched, the card says so with Reload, not "Loading" for good.
import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import { AppShell } from './client.tsx'

test('while the view comes: its header and the view’s loading lines at its first height', () => {
  const html = renderToStaticMarkup(<AppShell name="figma · board" failed={false} reload={() => undefined} />)
  expect(html).toContain('figma · board')
  expect(html).toContain('style="height:180px"')
  expect(html).toContain('<div class="mcpv-sk" role="status" aria-label="Loading the view"><i></i><i></i><i></i></div>')
  expect(html).not.toContain('Reload')
})

test('when its code could not be fetched: why, with Reload, in the same place', () => {
  const html = renderToStaticMarkup(<AppShell name="figma · board" failed reload={() => undefined} />)
  expect(html).toContain('style="height:180px"')
  expect(html).toContain('role="alert"')
  expect(html).toContain("The view couldn&#x27;t load. Check the connection, then reload.")
  expect(html).toContain('>Reload</button>')
  expect(html).not.toContain('mcpv-sk')
})
