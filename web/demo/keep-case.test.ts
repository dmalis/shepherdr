// A plain reload keeps the demo's case (keep-case.ts): the tab opened with ?case=triage keeps it once the app rewrote
// its address, and a new tab opened without one gets the normal day. The cookie is the demo's own, by its port.
import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { caseCookie, keepCase, keepCaseScript } from './keep-case.ts'

const C = caseCookie(7799)

/** the script run in a page at this address, with this tab's sessionStorage and the cookie the server set */
function load(address: string, tab: Map<string, string>, cookie: string) {
  const g = globalThis as Record<string, unknown>
  const was = { location: g.location, sessionStorage: g.sessionStorage, document: g.document }
  const doc = { cookie }
  g.location = new URL(address)
  g.sessionStorage = { getItem: (k: string) => tab.get(k) ?? null, setItem: (k: string, v: string) => void tab.set(k, v) }
  g.document = doc
  try {
    new Function(keepCaseScript(C).replace(/^<script>|<\/script>$/g, ''))()
    return doc.cookie
  } finally {
    Object.assign(g, was)
  }
}

test('a reload keeps the case the tab was opened with; a new tab without one is the normal day', () => {
  const tab = new Map<string, string>()
  // opened with ?case=triage: the server set the cookie, the tab keeps the case
  expect(load('http://127.0.0.1:7799/?case=triage', tab, `${C}=triage`)).toBe(`${C}=triage; Path=/; SameSite=Lax`)
  // a start page the server set no case for (/shepherdr?case=triage): the address still opens it
  expect(load('http://127.0.0.1:7799/shepherdr?case=triage', new Map(), `${C}=normal`)).toBe(`${C}=triage; Path=/; SameSite=Lax`)
  // the app rewrote the address; a plain reload's start page set the cookie back to normal: the tab puts its case back
  expect(load('http://127.0.0.1:7799/?place=p%3Amac-mini%3Ashop&page=triage', tab, `${C}=normal`)).toBe(`${C}=triage; Path=/; SameSite=Lax`)
  // a new tab, opened without a case: the normal day
  expect(load('http://127.0.0.1:7799/', new Map(), `${C}=normal`)).toBe(`${C}=normal`)
  // reopened with another case: that one from then on
  load('http://127.0.0.1:7799/?case=empty', tab, `${C}=empty`)
  expect(tab.get('demo-case')).toBe('empty')
})

test('dmalis/shepherdr#466: each demo port has a cookie of its own', () => {
  expect(caseCookie(7799)).not.toBe(caseCookie(7800))
  expect(keepCaseScript(caseCookie(7800))).toContain('"demo-case-7800"')
})

test('the script is first in the start page’s head, before the app opens its socket', () => {
  const html = keepCase('<!doctype html><html><head><meta charset="utf-8"><script type="module" src="/assets/a.js"></script></head></html>', C)
  expect(html.indexOf(keepCaseScript(C))).toBe(html.indexOf('<head>') + '<head>'.length)
  expect(html.indexOf(keepCaseScript(C))).toBeLessThan(html.indexOf('type="module"'))
  // the demo serves every start page with it, under its own port's cookie
  const serve = readFileSync(join(import.meta.dir, 'serve.ts'), 'utf8')
  expect(serve).toContain('const html = keepCase(await f.text(), CASE)')
  expect(serve).toContain("return new Response(keepCase(await Bun.file(join(dist, 'index.html')).text(), CASE)")
})
