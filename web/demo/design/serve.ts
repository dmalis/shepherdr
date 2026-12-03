// `?case=design` (dmalis/shepherdr#996, the UI's design pass): the directions for the chat, tasks and cards as still
// prototypes, drawn with the app's own tokens and classes (web/src/ds.css) and its icons, never its plugins: nothing
// here is product code. `?case=design` alone is the gallery; `&d=<scene>` one scene (proto.tsx SCENES), e.g.
// `?case=design&d=chat-a`. The design note that picks one direction each: docs/specs/ui-rebuild.md.
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = fileURLToPath(new URL('.', import.meta.url))
const root = join(here, '../../..')
let script: Promise<string> | null = null

/** the prototypes' script, bundled once per run from proto.tsx (React from the app's own node_modules) */
function bundle(): Promise<string> {
  script ??= Bun.build({ entrypoints: [join(here, 'proto.tsx')], target: 'browser', define: { 'process.env.NODE_ENV': '"production"' } })
    .then(async (r) => {
      if (!r.success) throw new Error(r.logs.map(String).join('\n'))
      return r.outputs[0]!.text()
    })
  return script
}

const PAGE = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Shepherdr · design pass</title>
<link rel="stylesheet" href="/design/inter.css"><link rel="stylesheet" href="/design/ds.css"><link rel="stylesheet" href="/design/size.css"><link rel="stylesheet" href="/design/proto.css">
</head><body><div id="root"></div><script type="module" src="/design/proto.js"></script></body></html>`

const FILES: Record<string, [string, string]> = {
  '/design/ds.css': [join(root, 'web/src/ds.css'), 'text/css'],
  '/design/size.css': [join(root, 'web/src/size.css'), 'text/css'],
  '/design/proto.css': [join(here, 'proto.css'), 'text/css'],
  '/design/inter.css': [join(root, 'node_modules/inter-ui/inter-variable.css'), 'text/css'],
  '/design/variable/InterVariable.woff2': [join(root, 'node_modules/inter-ui/variable/InterVariable.woff2'), 'font/woff2'],
  '/design/variable/InterVariable-Italic.woff2': [join(root, 'node_modules/inter-ui/variable/InterVariable-Italic.woff2'), 'font/woff2'],
}

/** the design case's answer for this request, or null when it isn't one of its own */
export async function design(url: URL): Promise<Response | null> {
  const p = url.pathname
  if (p === '/design/proto.js') return new Response(await bundle(), { headers: { 'content-type': 'text/javascript; charset=utf-8' } })
  const f = FILES[p]
  if (f) return new Response(Bun.file(f[0]), { headers: { 'content-type': f[1] } })
  if (url.searchParams.get('case') === 'design' && (p === '/' || p === '/index.html')) return new Response(PAGE, { headers: { 'content-type': 'text/html; charset=utf-8' } })
  return null
}
