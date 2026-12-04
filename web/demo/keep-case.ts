// The demo's day survives a reload (serve.ts): the page is opened with `?case=triage`, the app then rewrites its address
// without it (kernel.ts urlOf keeps only its own places), and the start page sets the demo's case cookie from the
// address it was fetched at, so a plain reload fell back to the normal day. This script, first in the page's head,
// keeps the case the tab was opened with (sessionStorage: this tab only, as a reload keeps it and a new tab doesn't)
// and puts it back in the cookie before the app opens its socket.
// Each page's case is its own (dmalis/shepherdr#466): the cookie is named by the demo's port (`demo-case-7799`,
// caseCookie), as a browser keeps cookies by host and not by port, so two demos on one host never reset each other;
// and the script tags the tab's own fetches to the demo (`x-demo-case`, read before the cookie) and puts its case back
// in the cookie as it opens its socket, so two tabs of one demo don't either. The cookie stays for what no script
// sends (a picture's address).
const run = (cookie: string) => {
  try {
    const q = new URLSearchParams(location.search).get('case')
    if (q) sessionStorage.setItem('demo-case', q)
    // the cookie from the address too: a start page the server set none for (/shepherdr?case=triage) still opens the case
    const kept = q ?? sessionStorage.getItem('demo-case')
    if (kept && /^\w+$/.test(kept)) document.cookie = `${cookie}=${kept}; Path=/; SameSite=Lax`
    const kase = kept && /^\w+$/.test(kept) ? kept : 'normal'
    const ours = (u: string | URL) => {
      try { const x = new URL(u, location.href); return x.host === location.host && /\/api\//.test(x.pathname) ? x : null } catch { return null }
    }
    const f = window.fetch
    window.fetch = function (input: RequestInfo | URL, init?: RequestInit) {
      if (!ours(input instanceof Request ? input.url : input)) return f.call(this, input, init)
      const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined))
      headers.set('x-demo-case', kase)
      return f.call(this, input, { ...init, headers })
    } as typeof fetch
    // its socket's address stays as the app makes it (checks route it by that): the cookie is the tab's case again
    // just as the socket opens, and the handshake carries it
    const W = window.WebSocket
    window.WebSocket = class extends W {
      constructor(u: string | URL, p?: string | string[]) {
        if (ours(u)) document.cookie = `${cookie}=${kase}; Path=/; SameSite=Lax`
        super(u, p)
      }
    }
  } catch {}
}

/** the cookie that holds a demo's case: one name per demo server, by its port */
export const caseCookie = (port: number) => `demo-case-${port}`

/** the script, as the page carries it, for the demo whose cookie this is */
export const keepCaseScript = (cookie: string) => `<script>(${run.toString()})(${JSON.stringify(cookie)})</script>`

/** the start page with the script first in its head */
export const keepCase = (html: string, cookie: string) => html.replace(/<head>/i, (h) => h + keepCaseScript(cookie))

/** the case a call to the demo is for: the tab's own tag first, else the demo's cookie */
export function caseOf(req: Request, cookie: string): string | undefined {
  const tagged = req.headers.get('x-demo-case')
  if (tagged && /^\w+$/.test(tagged)) return tagged
  return new RegExp(`(?:^|;\\s*)${cookie}=(\\w+)`).exec(req.headers.get('cookie') ?? '')?.[1]
}
