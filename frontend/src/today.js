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
      const [label, ...rest] = text.split(/:\s/)
      // "(~90 min, alone first)" at the end of the name: the minutes and how to work
      const bracket = label.match(/\s*\(\s*(?:~|about|up to)\s*\d+\s*min\s*(?:,\s*([^)]*))?\)\s*$/i)
      const mode = bracket?.[1]?.trim() || ''
      // A whole-block budget takes precedence over estimates for subparts or fallbacks.
      const block = text.match(/\b(?:up to|about)\s+(\d+)\s*min/i)
      const mins = Number(block?.[1] || text.match(/~\s*(\d+)\s*min/i)?.[1] || 0)
      cur.tasks.push({
        raw: line, line: i + 1, done: t[1] !== ' ', text, head: bracket ? label.slice(0, bracket.index) : label, detail: rest.join(': '), mins, mode,
        place: t[2].match(/\[([^\]]+)\]\([^)]+\)/)?.[1] || '', link: t[2].match(/\]\(([^)]+)\)/)?.[1] || '',
        extra: /\bextra\b/i.test(mode),
      })
    }
  })
  return days
}

/** The plan tasks a chat was opened for: the same text, or else the only task with that name, because what follows the
 *  name can change while a chat about it is open. */
const taskName = (text) => text.split(/:\s/)[0].trim()
function tasksOf(chatTask, days) {
  const text = (chatTask || '').trim()
  const tasks = text ? days.flatMap((d) => d.tasks) : []
  const same = tasks.filter((t) => t.text.trim() === text)
  if (same.length) return same
  const named = tasks.filter((t) => taskName(t.text) === taskName(text))
  return named.length === 1 ? named : []
}

/** Where the student stopped in this task, if a chat was opened for it. */
export const resumeOf = (t, resumes, days) => (resumes || []).find((r) => tasksOf(r.task, days).some((x) => x.line === t.line))

/** Where the student stopped, without the chats whose task is ticked. */
export function openResumes(resumes, days) {
  return (resumes || []).filter((r) => {
    const tasks = tasksOf(r.task, days)
    return !tasks.length || tasks.some((t) => !t.done)
  })
}

/** The day sizes in minutes: the planned day, and one or two hours more. `budget` is the plan's daily time (0 = unknown). */
export function daySizes(budget) {
  const base = budget > 0 ? budget : 120
  return [0, 60, 120].map((more) => ({ value: base + more, label: `${Number(((base + more) / 60).toFixed(1))} h` }))
}

/** Unfinished tasks from the last two weeks, oldest first. They wait in their course's queue: nothing is owed. Extra
 *  tasks and tasks that are planned again are left out. */
export function stillOpen(days, todayIso) {
  const limit = new Date(`${todayIso}T12:00`)
  limit.setDate(limit.getDate() - 14)
  const planned = new Set(days.filter((d) => d.date >= todayIso).flatMap((d) => d.tasks.map((t) => t.text)))
  const open = new Map()
  for (const d of days) {
    if (d.date >= todayIso || d.date < iso(limit)) continue
    for (const t of d.tasks) if (!t.done && !t.extra && !planned.has(t.text) && !open.has(t.text)) open.set(t.text, { ...t, from: d.label })
  }
  return [...open.values()]
}

/** A task line without its checkbox: how the server names the task in its marks (planner.task_text). */
export const taskText = (t) => t.raw.replace(/^\s*[-*] \[[ xX]\]\s*/, '').trim()

/** What the student saved for a task: {status, minutes, stop, …}, or null. A tick in the plan counts as done, and a done mark
 *  only counts while the tick is there. "Not today" is over the next day; a partly done task stays partly done. */
export function savedMark(t, marks, todayIso) {
  const m = (marks || []).findLast((x) => x.task === taskText(t))
  if (t.done) return m?.status === 'done' ? m : { status: 'done' }
  if (!m || m.status === 'done' || (m.status === 'skip' && m.date !== todayIso)) return null
  return m
}

/** The planner message for "Update my plan": what was marked today. The app has saved it already. */
export function checkInMessage(label, rows, note) {
  const said = { done: 'Done', part: 'Partly done', skip: 'Not today, back to its queue' }
  const lines = rows.map(({ t, m }) => `- ${said[m.status]}: ${t.head}${t.from ? ` (planned for ${t.from})` : ''}`
    + (m.status === 'skip' ? '' : m.minutes ? `, ${m.minutes} min${t.mins ? ` (planned ~${t.mins})` : ''}` : ', time not given')
    + (m.stop ? `. Stopped at: ${m.stop}` : ''))
  return [`Check-in for ${label}:`, lines.length ? `${lines.join('\n')}\n\nThe app has already saved this: ticks, Done list and minutes.` : '', note.trim(), 'Please update my plan.'].filter(Boolean).join('\n\n')
}

/** Today's tasks for a day of `size` minutes, in the plan's order: first the planned ones, then the extra ones a longer
 *  day has room for. The last one can be cut to a first part (`slice` minutes); a task without an estimate gets no
 *  invented one (`slice` is what is left of the day). A finished task counts with its real minutes (`spent`) when they
 *  are known, and an extra task is not started for less than half an hour. */
export function fitDay(tasks, size) {
  let left = size - tasks.filter((t) => t.done).reduce((sum, t) => sum + (t.spent || t.mins), 0)
  const now = []
  const later = []
  const open = tasks.filter((t) => !t.done)
  for (const t of [...open.filter((x) => !x.extra), ...open.filter((x) => x.extra)]) {
    if (left < (t.extra ? 30 : 5)) { later.push(t); continue }
    const slice = t.mins ? Math.min(t.mins, left) : left
    now.push({ ...t, slice, partial: !t.mins || t.mins > slice })
    left -= slice
  }
  return { now, later, done: tasks.filter((t) => t.done) }
}

/** The app's own page a task links to ("#/practice/quiz/30"), or "" when it links to a file. */
export const appLink = (t) => (t.link.startsWith('#/') ? t.link : '')

/** Whether the task's file is in a code project (a source file or a README), so the work is code and not a written answer. */
export const isProject = (t) => /\.(java|py|c|h|cpp|hpp|js|jsx|ts|tsx|go|rs|kt|swift|cs|sql|xml|gradle)$|\/readme\.md$/i.test(t.link)

/** Tasks the plan wants tried without help. */
export const aloneFirst = (t) => /\b(alone|exam conditions|no ai)\b/i.test(`${t.mode} ${t.head}`)

/** The first physical action for a task line "Course · Source · Q1–3 · ~40 min: what it covers". */
export function firstAction(t) {
  const [, ...parts] = t.head.split(' · ')
  const where = parts.filter((p) => !/(?:~|up to|about)\s*\d+\s*min/i.test(p)).join(', ') || t.place
  return `${where ? `Open ${where}` : 'Open the material'} and write down what the first part asks.`
}

/** The message that hands a solo attempt to the Tutor: to be marked, or explained when the student is stuck. */
export function soloMessage(t, { minutes, answer = '', stuck = false, project = false }) {
  const work = answer.trim() || (project ? 'My work is in the project files.' : '(see the attachments)')
  return [
    `I worked alone on this task from my plan for ${minutes} minutes: ${t.text}`,
    stuck ? `I'm stuck. This is as far as I got:\n\n${answer.trim() || '(nothing written yet)'}` : `My answer:\n\n${work}`,
    stuck
      ? 'Start from the question and the point where I stopped. Explain that part fully, no hints, then tell me what to do next.'
      : `Mark it like an examiner, part by part${project ? ' (read my code and run the tests)' : ', against the official solution if there is one'}. Check that I answered every part of the question. Say what is right, what the first mistake is and how to correct it, then what to do next.`,
    `${stuck ? 'Finish' : 'End'} with one line "Mistake type:" and one of: concept, method, condition, calculation, syntax, incomplete, none.`,
  ].join('\n\n')
}
