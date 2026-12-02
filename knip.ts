// Knip (https://knip.dev), the TypeScript and JavaScript half of `tools/dead-code` (docs/develop.md, "Finding dead code").
// It reports unused files and exports in web/, service/ and core/. Everything below says how code is REACHED here without
// an import Knip can follow: an entry point is code something starts or loads by name, so it is never reported, and
// what it imports is used. Add a line here (with its why) when a report is a false positive; never `ignore` a real one.
import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const here = (p: string) => fileURLToPath(new URL(p, import.meta.url))

// A plugin is loaded by the registry web/generated/client-plugins.ts, written from web/plugins.json by web/build-plugins.ts
// and gitignored, so nothing Knip can see imports a plugin's client.tsx: the entry points are the ones the list names.
// A client.tsx the list does not name is dead, and is reported.
const plugins: string[] = existsSync(here('./web/plugins.json')) ? JSON.parse(readFileSync(here('./web/plugins.json'), 'utf8')).plugins : []

// A program that copies or starts a file by a name written as a string (machines.py copies core/markup.js beside
// shepherdr-artifact on other machines; the installer and install.sh lay files down and run them) reaches it with no import
// Knip can follow. Such a file is an entry point, so what it imports is used too. A name with a folder in it ("core/x.js")
// is that path from the repo's root, whatever variable leads it ("$here/core/x.js" in install.sh, "{ROOT}/core/x.js" in an
// f-string); a bare one ("x.js") is any file of that name in the app's folders. Quoted code only: a name in a comment (in
// Python a `#` outside a string, in install.sh a `#` after a space) names nothing.
const NAMERS = ['mods/tasks/bin/shepherdr_task/machines.py', 'bin/shepherdr', 'install.sh']
const codeOf = (line: string, shell: boolean) => {
  for (let i = 0, q = ''; i < line.length; i++) {
    const c = line[i]
    if (q) { if (c === '\\') i++; else if (c === q) q = '' } else if (c === '"' || c === "'") q = c
    else if (c === '#' && (!shell || i === 0 || /\s/.test(line[i - 1]!))) return line.slice(0, i)
  }
  return line
}
const named: string[] = [...new Set(NAMERS.flatMap((p) => {
  if (!existsSync(here(`./${p}`))) return []
  const code = readFileSync(here(`./${p}`), 'utf8').split('\n').map((l) => codeOf(l, p.endsWith('.sh'))).join('\n')
  return [...code.matchAll(/["'](?:\$\{?\w+\}?\/|\{\w+\}\/)?((?:[\w.-]+\/)*[\w.-]+\.(?:js|mjs|cjs|ts|tsx))["']/g)].map((m) => m[1]!)
}))].map((n) => (n.includes('/') ? n : `{web,service,core,herdr}/**/${n}`))

export default {
  entry: [
    ...named,
    // the web app: index.html's script (the vite plugin does not look in web/), the service worker it registers
    'web/src/main.tsx',
    'web/public/sw.js',
    ...plugins.map((name) => `web/plugins/${name}/client.tsx`),
    // scripts run by path: the build and its checks, the demo and its browser checks (docs/develop.md, "Checks")
    'web/*.ts',
    'web/demo/*.{ts,tsx}',
    // programs bin/shepherdr starts by path (`shepherdr web serve-from`, `shepherdr secrets move-to`), and MCP's stand-in
    'service/main.ts',
    'service/mcp/{cli,standin}.ts',
    'service/{serve-from,secrets-move}.ts',
    // test helpers other tests run or load: timing runs, the e2e and flow harness, the page helper
    'test/**/*.ts',
    // the Herdr app's mods: Herdr loads their main.js, nothing imports it
    'herdr/**/*.js',
  ],
  project: ['web/**/*.{ts,tsx,js}', 'service/**/*.{ts,js}', 'core/**/*.js', 'herdr/**/*.js', 'test/**/*.ts'],
  // what is only generated or vendored is not ours to clean
  ignore: ['web/generated/**', 'service/vendor/**', 'web/shared/protocol-gen.ts', 'web/plugins/reactions/emoji-data.ts'],
  // an export used inside its own file is not dead code: dropping its `export` removes no line, so it is not worth a report
  ignoreExportsUsedInFile: true,
  ignoreDependencies: [
    // the font's files reach the page by the font-family name in ds.css; test_repo keeps the package
    'inter-ui',
    // the data source web/plugins/reactions/emoji-data.ts is written from (tools/supply-chain DATA_SOURCES)
    'emojibase-data',
    // what Herdr's window runtime gives its mods (herdr/*/main.js imports them; herdr-app resolves them, not node)
    'gpui-kit',
    'gpui-base',
    'herdr',
  ],
}
