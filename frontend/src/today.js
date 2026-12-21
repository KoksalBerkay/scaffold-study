/* Pure logic of the Today card (no React, so `node --test` can run it). It only reads the Quick Plan, never changes it. */

const MONTHS = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11 }
export const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
export const nice = (d) => d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })

/** The year a "9 Nov" heading without a year most likely means: the one closest to today. */
function nearestYear(month, day) {
  const now = new Date()
  let best = now.getFullYear()
  for (const y of [best - 1, best, best + 1]) {
    if (Math.abs(new Date(y, month, day) - now) < Math.abs(new Date(best, month, day) - now)) best = y
  }
  return best
}

/** Parse day headings ("### Mon 9 Nov 2026", "### Mon 9 Nov — today, …", "### 9 November") and their "- [ ]" tasks. */
export function parseDays(src) {
  const days = []
  let cur = null
  ;(src || '').split('\n').forEach((line, i) => {
    const h = line.match(/^#{2,4}\s+(?:[A-Za-z]{3,9}\.?,?\s+)?(\d{1,2})\s+([A-Za-z]{3,9})\.?(?:,?\s+(\d{4}))?(?![\w–-])/)
    if (h && MONTHS[h[2].slice(0, 3).toLowerCase()] != null) {
      const month = MONTHS[h[2].slice(0, 3).toLowerCase()]
      const day = Number(h[1])
      const d = new Date(h[3] ? Number(h[3]) : nearestYear(month, day), month, day)
      cur = { date: iso(d), label: nice(d), tasks: [] }
      days.push(cur)
      return
    }
    if (/^#{1,3}\s/.test(line)) { cur = null; return }
    const t = line.match(/^\s*[-*] \[([ xX])\]\s+(.*)$/)
    if (t && cur) {
      const text = t[2].replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').replace(/\*\*/g, '')
      // A whole-block budget takes precedence over estimates for subparts or fallbacks.
      const block = text.match(/\b(?:up to|about)\s+(\d+)\s*min/i)
      const mins = Number(block?.[1] || text.match(/~\s*(\d+)\s*min/i)?.[1] || 0)
      const [head, ...rest] = text.split(/:\s/)
      cur.tasks.push({ raw: line, line: i + 1, done: t[1] !== ' ', text, head, detail: rest.join(': '), mins })
    }
  })
  return days
}

/** The day sizes, capped to the daily budget (minutes, or 0 when unknown). Sizes the cap makes equal are shown once. */
export function daySizes(budget) {
  const out = []
  for (const [label, minutes] of [['Minimum', 20], ['Target', 100], ['Full', 180]]) {
    const value = budget > 0 ? Math.min(minutes, budget) : minutes
    if (!out.some((o) => o.value === value)) out.push({ value, label: `${value < minutes ? 'Budget' : label} ${value} min` })
  }
  return out
}

const isLab = (t) => /\blabs?\b|\blaborator(y|ies)\b/i.test(t.text) && !/\b(exam|mock)\b/i.test(t.text)
const urgent = (t) => /\b(deadline|submission due|due today)\b/i.test(t.text)

/** Today's tasks plus unfinished ones from the last two weeks, oldest first. A task the planner already moved to today
 *  or later is not listed twice. */
export function withCarried(days, todayIso) {
  const limit = new Date(`${todayIso}T12:00`)
  limit.setDate(limit.getDate() - 14)
  const planned = new Set(days.filter((d) => d.date >= todayIso).flatMap((d) => d.tasks.map((t) => t.text)))
  const carried = new Map()
  for (const d of days) {
    if (d.date >= todayIso || d.date < iso(limit)) continue
    for (const t of d.tasks) if (!t.done && !planned.has(t.text) && !carried.has(t.text)) carried.set(t.text, { ...t, from: d.label })
  }
  return [...carried.values(), ...(days.find((d) => d.date === todayIso)?.tasks || [])]
}

/** Choose what fits in `minutes`. Labs only get what exam work leaves. The last task can be cut to a first part
 *  (`slice` minutes); a task without an estimate gets no invented one (`slice` is what is left of the day). */
export function fitDay(tasks, minutes) {
  const open = tasks.filter((t) => !t.done)
  let left = minutes
  const now = []
  const later = []
  const priority = (t) => urgent(t) ? 0 : isLab(t) ? 2 : 1
  for (const t of open.sort((a, b) => priority(a) - priority(b))) {
    if (left < 5) { later.push(t); continue }
    const slice = t.mins ? Math.min(t.mins, left) : left
    now.push({ ...t, slice, partial: !t.mins || t.mins > slice })
    left -= slice
  }
  return { now, later, done: tasks.filter((t) => t.done) }
}

/** The first physical action for a task line "Course · Source · Q1–3 · ~40 min: what it covers". */
export function firstAction(t) {
  const [, ...parts] = t.head.split(' · ')
  const where = parts.filter((p) => !/(?:~|up to|about)\s*\d+\s*min/i.test(p)).join(', ')
  return `${where ? `Open ${where}` : 'Open the material'} and write down what the first part asks.`
}
