import { afterAll, mock } from 'bun:test'

// dmalis/shepherdr#687: a test file's module mock, put back when the file ends. Bun keeps a mock.module for the rest of
// the run, mock.restore() doesn't undo it, and it changes the module's exports in place: a mock left behind changes
// every later test file in the same bun process (another file's useSnap, a stub Markdown), so a file passed alone and
// failed with others, or in another order. Every web test mocks a module through this (mock-module.test.ts checks).
// The mock is keyed by the module's plain path: a file:// URL (import.meta.resolve's) also caught a test's fresh
// `./kernel.ts?n` imports, so last-known.test.ts lost its own kernel per test.

type Exports = Record<string, any>

/** mock `spec` (resolved from the test file, `import.meta`) as its real exports with `make`'s on top, for this test file
 * only; returns a copy of the real exports, taken before the mock (the module's own namespace changes with it) */
export async function mockModule<T extends Exports = Exports>(from: ImportMeta, spec: string, make: (real: T) => Exports): Promise<T> {
  const path = Bun.resolveSync(spec, from.dir)
  const real = { ...(await import(path)) } as T
  mock.module(path, () => ({ ...real, ...make(real) }))
  afterAll(() => void mock.module(path, () => real))
  return real
}

/** `obj`'s own fields as they are now, put back when this test file ends: a shared store a test fills, as the kernel's
 * registry when a test sets up a plugin on it (another file's list then draws that plugin's parts). Only for an object
 * kept in place: the kernel's getState() is a new object after each change, so a file puts its snap and UI back itself */
export function putBack(obj: object): void {
  const o = obj as Exports
  const saved = Object.entries(o).map(([k, v]) => ({ k, v, copy: Array.isArray(v) ? [...v] : v && typeof v === 'object' ? { ...v } : v }))
  afterAll(() => {
    for (const k of Object.keys(o)) if (!saved.some((s) => s.k === k)) delete o[k]
    for (const { k, v, copy } of saved) {
      // in place: a module may hold the list itself
      if (Array.isArray(v)) v.splice(0, v.length, ...copy)
      else if (v && typeof v === 'object') {
        for (const x of Object.keys(v)) delete v[x]
        Object.assign(v, copy)
      }
      o[k] = v
    }
  })
}
