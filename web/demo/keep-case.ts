// The demo's day survives a reload (serve.ts): the page is opened with `?case=radar`, the app then rewrites its address
// without it (kernel.ts urlOf keeps only its own places), and the start page sets the demo's case cookie from the
// address it was fetched at, so a plain reload fell back to the normal day. This script, first in the page's head,
// keeps the case the tab was opened with (sessionStorage: this tab only, as a reload keeps it and a new tab doesn't)
// and puts it back in the cookie before the app opens its socket, which is where the demo reads it.
// The cookie is named by the demo's port (`demo-case-7799`, caseCookie): a browser keeps cookies by host, not by
// port, so two demos on one host (a before and an after) would otherwise reset each other's day (dmalis/shepherdr#466).
const run = (cookie: string) => {
  try {
    const q = new URLSearchParams(location.search).get('case')
    if (q) sessionStorage.setItem('demo-case', q)
    // the cookie from the address too: a start page the server set none for (/shepherdr?case=radar) still opens the case
    const kept = q ?? sessionStorage.getItem('demo-case')
    if (kept && /^\w+$/.test(kept)) document.cookie = `${cookie}=${kept}; Path=/; SameSite=Lax`
  } catch {}
}

/** the cookie that holds a demo's case: one name per demo server, by its port */
export const caseCookie = (port: number) => `demo-case-${port}`

/** the script, as the page carries it, for the demo whose cookie this is */
export const keepCaseScript = (cookie: string) => `<script>(${run.toString()})(${JSON.stringify(cookie)})</script>`

/** the start page with the script first in its head */
export const keepCase = (html: string, cookie: string) => html.replace(/<head>/i, (h) => h + keepCaseScript(cookie))
