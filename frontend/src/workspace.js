/* Pure logic of the exercise workspace and the Codex status chip (no React, so `node --test` can run it). */

export const FIELDS = [
  { id: 'source', label: 'Source', empty: 'File and page or question' },
  { id: 'exercise', label: 'Exercise', empty: 'The statement you are working on' },
  { id: 'objective', label: 'Objective', empty: 'What this exercise asks for' },
  { id: 'solution', label: 'Solution so far', empty: 'Finished and open parts' },
  { id: 'decision', label: 'Current decision', empty: 'The choice you face now' },
  { id: 'resume', label: 'Resume here', empty: 'The exact next action' },
]

export const KIND_LABEL = { memorize: 'Memorize', derive: 'Derive', look_up: 'Look up', apply: 'Apply' }

/** Keep the newer copy: a slow response must not replace what a later one already showed. */
export function newerWorkspace(current, incoming) {
  if (!incoming) return current
  return current && (incoming.rev ?? 0) < (current.rev ?? 0) ? current : incoming
}

export function hasContent(ws) {
  return !!ws && (FIELDS.some((f) => ws.fields?.[f.id]?.value) || ws.practice?.length > 0)
}

/** How many messages the automatic part has not seen yet. */
export function uncovered(ws, messages) {
  if (!ws?.covers_ts) return 0
  return messages.filter((m) => (m.role === 'user' || m.role === 'assistant') && (m.ts || 0) > ws.covers_ts).length
}

/** Open by the student's choice in this chat; otherwise only on a wide window, when there is something to show. */
export function panelOpen({ choice, wide, preference, content }) {
  if (choice != null) return choice
  return wide && preference !== '0' && content
}

/** What the status chip says about Scaffold's Codex calls, or null when all is well. `now` in seconds. */
export function poolNotice(status, now) {
  if (!status || status.state === 'ok') return null
  if (status.state === 'signed_out') {
    return { tone: 'bad', label: 'Codex sign-in needed', detail: 'Codex refused the sign-in. Run `codex login` in a terminal; Scaffold picks it up at your next message.' }
  }
  const wait = Math.ceil((status.retry_at || 0) - now)
  const when = wait > 60 ? `in about ${Math.ceil(wait / 60)} min` : wait > 0 ? 'in under a minute' : 'with the next call'
  return { tone: 'warn', label: wait > 0 ? 'Codex recovering' : 'Codex retrying next', detail: `Codex refused the sign-in of Scaffold's fast calls. Answers still work through slower one-off calls; the fast ones are tried again ${when}.` }
}
