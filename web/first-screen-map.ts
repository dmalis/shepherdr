// What each chunk of the build holds, for the first screen's size check (web/first-screen.ts): the build writes it as
// dist/.vite/first-screen.json, beside Vite's own build files. Each module of the app's code as Rollup rendered it in
// its chunk, and which modules it imports statically, so a failed check can name the module that grew and the chain
// of imports that puts it in the first screen.
import { mkdirSync, writeFileSync } from 'node:fs'
import { isAbsolute, join, relative } from 'node:path'
import type { Plugin } from 'vite'

export const MAP = '.vite/first-screen.json'

/** a module in the map: its chunk, its rendered bytes there, what it imports statically, and whether some part imports it with import() */
export interface Mod { chunk: string; size: number; imports: string[]; lazy?: true }
export interface BuildMap { entry: string; modules: Record<string, Mod> }

export function firstScreenMap(root: string): Plugin {
  // a file by its path in the repo; a virtual module (\0…) by its own name
  const rel = (id: string) => {
    const p = id.replace(/^\0/, '').replace(/\?.*$/, '')
    return isAbsolute(p) ? relative(root, p) : p
  }
  return {
    name: 'shepherdr-first-screen-map',
    apply: 'build',
    generateBundle(_, bundle) {
      const modules: Record<string, Mod> = {}
      let entry = ''
      for (const chunk of Object.values(bundle)) {
        if (chunk.type !== 'chunk') continue
        // a module tree-shaken to nothing stays in the map (size 0): the chains of imports go through it
        for (const [id, m] of Object.entries(chunk.modules)) {
          const info = this.getModuleInfo(id)
          if (info?.isEntry) entry = rel(id)
          modules[rel(id)] = {
            chunk: chunk.fileName,
            size: m.renderedLength,
            imports: (info?.importedIds ?? []).map(rel),
            ...(info?.dynamicImporters.length ? { lazy: true as const } : {}),
          }
        }
      }
      // written beside the build, not emitted into it: Vite's own files go in .vite/ too
      this.emitFile({ type: 'asset', fileName: MAP, source: JSON.stringify({ entry, modules } satisfies BuildMap) })
    },
  }
}

/** for a test or a build without the plugin: write a map by hand */
export function writeMap(dist: string, map: BuildMap) {
  mkdirSync(join(dist, '.vite'), { recursive: true })
  writeFileSync(join(dist, MAP), JSON.stringify(map))
}
