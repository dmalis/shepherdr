// The demo's day survives a reload (serve.ts): the page is opened with `?case=radar`, the app then rewrites its address
// without it (kernel.ts urlOf keeps only its own places), and the start page sets the `demo-case` cookie from the
// address it was fetched at, so a plain reload fell back to the normal day. This script, first in the page's head,
// keeps the case the tab was opened with (sessionStorage: this tab only, as a reload keeps it and a new tab doesn't)
// and puts it back in the cookie before the app opens its socket, which is where the demo reads it.
const run = () => {
  try {
    const q = new URLSearchParams(location.search).get('case')
    if (q) sessionStorage.setItem('demo-case', q)
    // the cookie from the address too: a start page the server set none for (/shepherdr?case=radar) still opens the case
    const kept = q ?? sessionStorage.getItem('demo-case')
    if (kept && /^\w+$/.test(kept)) document.cookie = `demo-case=${kept}; Path=/; SameSite=Lax`
  } catch {}
}

/** the script, as the page carries it */
export const KEEP_CASE = `<script>(${run.toString()})()</script>`

/** the start page with the script first in its head */
export const keepCase = (html: string) => html.replace(/<head>/i, (h) => h + KEEP_CASE)
