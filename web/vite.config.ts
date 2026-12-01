import react from '@vitejs/plugin-react'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import { writeRegistry } from './build-plugins.ts'
import { zoomCss } from './zoom-css.ts'
import { buildStamp } from './build-stamp.ts'
import { STAMP_ID, stampJson } from './shared/build-stamp.ts'
import { changelog, onTopCount } from './changelog.ts'
import { CHANGELOG_ID } from './shared/changelog.ts'
import { compressAssets } from './compress.ts'
import { firstScreenMap } from './first-screen-map.ts'

const at = (p: string) => fileURLToPath(new URL(p, import.meta.url))

writeRegistry(at('./'))

// the version this build is, in its index.html: Settings › About says it, "Updated to …" after an update, and the
// service tells pages the version of the web app it serves from the same line (SHEP-337)
const VERSION = (JSON.parse(readFileSync(at('../package.json'), 'utf8')) as { version: string }).version
// and which build of it, beside the version (fork patch #44): none for a build without git
const STAMP = buildStamp(at('../'), VERSION)
// what changed in each version (fork patch #70): its own chunk, loaded when About or the update toast asks for it
const LOG = changelog(at('../'), VERSION)
if (STAMP) STAMP.onTop = onTopCount(LOG, VERSION)

// Relative base: the app works under any path (tailscale serve --set-path /shepherdr).
export default defineConfig({
  root: at('./'),
  base: './',
  plugins: [react(), { name: 'shepherdr-version', transformIndexHtml: () => [{ tag: 'meta', attrs: { name: 'shepherdr-version', content: VERSION }, injectTo: 'head' }, ...(STAMP ? [{ tag: 'script', attrs: { type: 'application/json', id: STAMP_ID }, children: stampJson(STAMP), injectTo: 'head' as const }] : [])] },
    { name: 'shepherdr-changelog', resolveId: (id) => (id === CHANGELOG_ID ? '\0' + id : null), load: (id) => (id === '\0' + CHANGELOG_ID ? `export default ${JSON.stringify(LOG)}` : null) },
    // a brotli and a gzip copy of each hashed file, for the service to send (fork patch #148)
    compressAssets(),
    // what each chunk holds, for the first screen's size check to name what grew (web/first-screen.ts)
    firstScreenMap(at('../'))],
  // Zoom (Settings › General): every px of the CSS times --zoom
  css: { postcss: { plugins: [zoomCss()] } },
  resolve: { alias: { '@shared': at('./shared'), '@client': at('./src'), '@plugins': at('./plugins'), '@core': at('../core') } },
  // The first screen's script is one file (dmalis/shepherdr#724): every module the page imports statically ($initial),
  // so the code it shares with a later part isn't cut into many small files, each compressed on its own. Later parts
  // import from it; what comes later stays in chunks of its own. And it names them by keys an import map in index.html
  // turns into their hashed files (chunkImportMap, dmalis/shepherdr#728): a key follows a chunk's modules, not its
  // content, so the script's bytes, and the size the check holds, don't move with another file's hash (the changelog's
  // changes with every commit, and with how much git history a checkout has). A changed file still gets a new name,
  // which the page (never cached: service/static.ts) maps to.
  build: { outDir: at('./dist'), emptyOutDir: true, chunkImportMap: true, chunkSizeWarningLimit: 900, rolldownOptions: { output: { codeSplitting: { groups: [{ name: 'first', tags: ['$initial'] }] } } } },
  server: { host: '127.0.0.1', allowedHosts: ['.ts.net'], proxy: { '/api': { target: process.env.SHEPHERDR_API_URL || `http://127.0.0.1:${process.env.SHEPHERDR_PORT || 7788}`, ws: true } } },
})
