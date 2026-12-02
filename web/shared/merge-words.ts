/** dmalis/shepherdr#882: Merge's values in the Settings row's words (settings.py MERGE_WORDS' short names). Its own
 *  file so a first-screen reader (overrides.ts) takes these words without all of applies.ts (web/first-screen.ts). */
export const MERGE_WORDS: Record<string, string> = { decides: 'Your Assistant decides', ask: 'Ask the developer first', checks: 'On its own when checks pass', auto: 'On its own when checks pass' }
