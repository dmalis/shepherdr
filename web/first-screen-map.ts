// What each chunk of the build holds, for the first screen's size check (web/first-screen.ts): the build writes it as
// dist/.vite/first-screen.json, beside Vite's own build files. Each module of the app's code as it was rendered in its
// chunk, and which modules it imports statically, so a failed check can name the module that grew and the chain of
// imports that puts it in the first screen. A first-screen module also gets its own size as brotli, so a module whose
// code got harder to compress is named too, not only one that got longer.
//
// And the changelog's chunk is named by what every checkout of a commit shares, so the build's bytes don't follow how
// much git history a checkout has (steadyNames).
import { createHash } from 'node:crypto'
import { mkdirSync, writeFileSync } from 'node:fs'
import { isAbsolute, join, relative } from 'node:path'
import { brotliCompressSync } from 'node:zlib'
import type { Plugin } from 'vite'
import { brotliOpts } from './compress.ts'
import { CHANGELOG_ID } from './shared/changelog.ts'

export const MAP = '.vite/first-screen.json'

/** a module in the map: its chunk, its rendered bytes there, what it imports statically, whether some part imports it
 *  with import(), and (a first-screen module) its rendered code's own brotli size */
export interface Mod { chunk: string; size: number; imports: string[]; lazy?: true; br?: number }
export interface BuildMap { entry: string; modules: Record<string, Mod> }

interface Rendered { type: 'chunk'; fileName: string; isEntry: boolean; imports: string[]; modules: Record<string, { renderedLength: number; code?: string | null }> }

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
      const chunks = Object.values(bundle).filter((c) => c.type === 'chunk') as unknown as Rendered[]
      // the chunks the page loads before it runs: the entry's, and what they import statically, in turn
      const byName = new Map(chunks.map((c) => [c.fileName, c]))
      const first = new Set<string>()
      const walk = (f: string) => {
        if (first.has(f) || !byName.has(f)) return
        first.add(f)
        byName.get(f)!.imports.forEach(walk)
      }
      chunks.filter((c) => c.isEntry).forEach((c) => walk(c.fileName))
      const modules: Record<string, Mod> = {}
      let entry = ''
      for (const chunk of chunks) {
        // a module tree-shaken to nothing stays in the map (size 0): the chains of imports go through it
        for (const [id, m] of Object.entries(chunk.modules)) {
          const info = this.getModuleInfo(id)
          if (info?.isEntry) entry = rel(id)
          const code = first.has(chunk.fileName) && m.code ? Buffer.from(m.code) : null
          modules[rel(id)] = {
            chunk: chunk.fileName,
            size: m.renderedLength,
            imports: (info?.importedIds ?? []).map(rel),
            ...(info?.dynamicImporters.length ? { lazy: true as const } : {}),
            ...(code ? { br: brotliCompressSync(code, brotliOpts(code)).length } : {}),
          }
        }
      }
      // a module in no chunk (a re-export the bundle dropped) still links the chains of imports through it
      for (const id of this.getModuleIds()) {
        const info = this.getModuleInfo(id)
        if (!modules[rel(id)] && info) modules[rel(id)] = { chunk: '', size: 0, imports: info.importedIds.map(rel) }
      }
      // in .vite/, where Vite keeps its own build files
      this.emitFile({ type: 'asset', fileName: MAP, source: JSON.stringify({ entry, modules } satisfies BuildMap) })
    },
  }
}

/**
 * Chunk names for the build: each its name and its content's hash, as Vite's own, except the changelog's. That one
 * holds the git history the checkout has (web/changelog.ts), so a shallow clone (GitHub's) builds it different from a
 * full one; its hash would then change the bytes of the first-screen chunk that names it, and the first screen's size
 * with them. It is named instead by the version, the commit and CHANGELOG.md, which every checkout of a commit shares
 * and which change whenever its content can.
 */
export function steadyNames(version: string, commit: string, changelogMd: string) {
  const tag = createHash('sha256').update(`${version}\n${commit}\n${changelogMd}`).digest('base64url').slice(0, 8)
  return (c: { moduleIds: readonly string[] }) => (c.moduleIds.includes('\0' + CHANGELOG_ID) ? `assets/changelog-${tag}.js` : 'assets/[name]-[hash].js')
}

/** for a test or a build without the plugin: write a map by hand */
export function writeMap(dist: string, map: BuildMap) {
  mkdirSync(join(dist, '.vite'), { recursive: true })
  writeFileSync(join(dist, MAP), JSON.stringify(map))
}
