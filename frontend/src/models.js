/* Pure logic of choosing models and showing what is left of each plan (no React, so `node --test` can run it). */

export const PROVIDER_NAME = { codex: 'ChatGPT', claude_code: 'Claude', antigravity: 'Antigravity', openai: 'OpenAI API', anthropic: 'Anthropic API' }
export const SUBSCRIPTIONS = ['codex', 'claude_code', 'antigravity'] // these can also work in a project folder

/** The plan windows that count for this model (Antigravity has separate ones for Gemini and for other models). */
export function windowsFor(limits, provider, model = '') {
  const kind = String(model).startsWith('gemini') ? 'gemini' : 'other'
  return (limits?.[provider] || []).filter((w) => !w.models || w.models === kind)
}

/** The window with the least left, or null when the provider does not say. */
export function tightest(limits, provider, model) {
  return windowsFor(limits, provider, model).reduce((a, b) => (a && a.left <= b.left ? a : b), null)
}

/** "12% left this week, resets Tue 01:08" */
export function leftText(w, now = Date.now()) {
  if (!w) return ''
  const span = w.label === 'week' ? 'this week' : `in this ${w.label.replace(/^(\d+) hours$/, '$1-hour')} window`
  if (!w.resets || w.resets * 1000 < now) return `${w.left}% left ${span}`
  const at = new Date(w.resets * 1000)
  const time = at.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
  const day = at.toDateString() === new Date(now).toDateString() ? '' : `${at.toLocaleDateString('en-GB', { weekday: 'short' })} `
  return `${w.left}% left ${span}, resets ${day}${time}`
}

/** What a chat answers with: its own choice, its Codex thread's model, or the Tutor's model from Settings. */
export function chatModel(chat, tutor) {
  if (chat?.engine) return chat.engine
  const thread = chat?.codex || chat?.project
  return thread ? { provider: 'codex', model: thread.model || '', effort: thread.effort || '' } : tutor
}

export const inProject = (chat) => !!(chat?.codex || chat?.project)

export const isLimit = (message) => /usage limit/i.test(message || '')

/** Where to continue when `from` has nothing left: the other ready subscriptions with their preset, the fullest first. */
export function alternatives(catalog, limits, from) {
  return SUBSCRIPTIONS.filter((p) => catalog?.[p]?.status?.ready && catalog[p].preset)
    .flatMap((p) => (p === 'antigravity' ? [catalog[p].preset, catalog[p].spare].filter(Boolean) : [catalog[p].preset]))
    .filter((c) => c.provider !== from.provider || (c.provider === 'antigravity' && c.model.startsWith('gemini') !== String(from.model).startsWith('gemini')))
    .map((c) => ({ ...c, left: tightest(limits, c.provider, c.model)?.left ?? null }))
    .filter((c) => c.left !== 0)
    .sort((a, b) => (b.left ?? 50) - (a.left ?? 50))
}
