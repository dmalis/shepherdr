// tools/emoji/data.ts: refreshes the emoji the picker offers (layer 4b). emojibase-data is not a dependency of the repo:
// this command fetches the pinned release, checks it against its checksum, packs its English data into
// web/plugins/reactions/emoji-data.ts (every emoji the picker offers, with the words a search finds it by, grouped like
// Slack's picker) and keeps its license beside it, which tools/supply-chain puts in THIRD_PARTY_NOTICES.txt.
//
//   bun tools/emoji/data.ts                    write both files from the pinned release
//   bun tools/emoji/data.ts --from <folder>    from an unpacked emojibase-data instead of fetching one
//   --out <folder>                             write them there instead of beside the picker
//
// In a folder of its own: the fork check compiles every file directly in tools/ as Python.
//
// A newer release: change VERSION and SHA512 (npm view emojibase-data@<version> dist.integrity), run it, commit both
// files, then `tools/supply-chain notices --write`.
import { createHash } from 'node:crypto'
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fq, withTone } from '../../web/plugins/reactions/emoji.ts'

const VERSION = '17.0.0'
const SHA512 = 'Yvgb5AWoHViHV/gq1qr5ZAarcBip+B27/ZLRsUJkbgAEaLlZ/fof9g882LTpmEpyhBNEC0m2SEmItljHsTygjA=='

/** newer emoji draw as empty boxes on phones a few years old */
const NEWEST = 15

const GROUPS: [name: string, icon: string, groups: number[]][] = [
  ['Smileys & people', '😀', [0, 1]],
  ['Animals & nature', '🐻', [3]],
  ['Food & drink', '🍔', [4]],
  ['Activities', '⚽', [6]],
  ['Travel & places', '🚗', [5]],
  ['Objects', '💡', [7]],
  ['Symbols', '🔣', [8]],
  ['Flags', '🏁', [9]],
]

interface E {
  hexcode: string
  emoji: string
  label: string
  version: number
  group?: number
  order?: number
  tags?: string[]
  skins?: { emoji: string; tone?: number | number[]; version: number }[]
}
type Shortcodes = Record<string, string | string[] | undefined>

function pack(data: E[], slack: Shortcodes) {
  /** Slack's shortcodes for it (thumbsup, +1, heart) */
  const codes = (e: E) => [slack[e.hexcode] ?? []].flat()
  /** its tags, less the words its name or shortcodes already have */
  const words = (e: E) => {
    const have = new Set([e.label, ...codes(e)].join(' ').toLowerCase().split(/[\s_]+/))
    return [...new Set((e.tags ?? []).join(' ').toLowerCase().split(/\s+/))].filter((w) => !have.has(w)).join(' ')
  }
  /** a skin tone can be put on it by the rule in emoji.ts, for all five tones */
  const toned = (e: E) => {
    const same = (e.skins ?? []).filter((s) => [s.tone].flat().every((t) => t === [s.tone].flat()[0]) && s.version <= NEWEST)
    return same.length === 5 && same.every((s) => withTone(e.emoji, [s.tone].flat()[0]!) === fq(s.emoji))
  }
  return GROUPS.map(([name, icon, groups]) => {
    const list = data
      .filter((e) => groups.includes(e.group!) && e.version <= NEWEST)
      .sort((a, b) => a.order! - b.order!)
      .map((e) => `${fq(e.emoji)}${toned(e) ? '~' : ''}|${e.label}|${codes(e).join(' ')}|${words(e)}`)
    return [name, icon, list.join('\n')]
  })
}

async function fetched(): Promise<{ folder: string; done: () => void }> {
  const url = `https://registry.npmjs.org/emojibase-data/-/emojibase-data-${VERSION}.tgz`
  const answer = await fetch(url)
  if (!answer.ok) throw new Error(`${url} answered ${answer.status}`)
  const bytes = Buffer.from(await answer.arrayBuffer())
  if (createHash('sha512').update(bytes).digest('base64') !== SHA512) throw new Error(`${url} is not the pinned release (checksum)`)
  const dir = mkdtempSync(join(tmpdir(), 'emojibase-'))
  const done = () => rmSync(dir, { recursive: true, force: true })
  const tar = Bun.spawnSync(['tar', '-xzf', '-', '-C', dir], { stdin: bytes })
  if (tar.exitCode !== 0) { done(); throw new Error(`tar: ${tar.stderr.toString()}`) }
  return { folder: join(dir, 'package'), done }
}

const arg = (name: string) => {
  const i = process.argv.indexOf(name)
  return i < 0 ? null : resolve(process.argv[i + 1] ?? '')
}
const from = arg('--from')
const out = arg('--out') ?? join(import.meta.dir, '..', '..', 'web', 'plugins', 'reactions')
const source = from ? { folder: from, done: () => {} } : await fetched()
try {
  const json = (f: string) => JSON.parse(readFileSync(join(source.folder, f), 'utf8'))
  const meta = json('package.json')
  const license = ['LICENSE', 'LICENSE.md', 'license'].map((f) => join(source.folder, f)).find(existsSync)
  if (!license) throw new Error('the package carries no license file')
  writeFileSync(
    join(out, 'emoji-data.ts'),
    `// Written by tools/emoji/data.ts from emojibase-data ${meta.version}. Do not edit.\n// Per group: its name, its tab's emoji, and one line per emoji: the emoji (~ when it takes a skin tone) | its name | its Slack shortcodes | more words it's found by\nexport default ${JSON.stringify(pack(json('en/data.json'), json('en/shortcodes/iamcal.json')), null, 0)} as [string, string, string][]\n`,
  )
  writeFileSync(join(out, 'emoji-data.license.txt'), `emojibase-data ${meta.version}\n${meta.license}\n\n${readFileSync(license, 'utf8').trimEnd()}\n`)
} finally {
  source.done()
}
