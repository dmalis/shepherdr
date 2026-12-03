// Layer 11c, #600: a prompt only the developer may answer (trust, permission, sign-in) carries a recommendation, in
// words: never an answer, a choice or a key pressed (VISION.md promise 5: answered in that agent's own terminal, and no
// agent answers it for them). Read only from what its card already knows. A held command's recommendation is its row's
// own words (shepherdr_task/guard_intent.py ask_developer); any other question's is its agent's.
import type { Question } from './types.ts'

/** the one line of advice a prompt's card shows, else null */
export function promptAdvice(q: Question): string | null {
  if (q.trust) {
    if (q.trust.matched) return 'Recommended: trust it if you started this work here: it’s its own folder.'
    // not matched may only mean the matcher couldn't tell (a path spelt another way): advice, never a no
    if (q.trust.folder) return 'Recommended: trust it only if you know this folder: Shepherdr couldn’t match it to a folder this agent was started in.'
    return 'Recommended: trust it only if you know the folder it names.'
  }
  if (q.login) return 'Recommended: sign in with the account this agent should use, in its own terminal.'
  if (q.command !== undefined) return 'Recommended: allow it once only if you expected this command; otherwise decline.'
  return null
}
