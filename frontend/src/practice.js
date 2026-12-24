/* Pure logic of the Practice page (no React, so `node --test` can run it). */

export const STATE_LABEL = { new: 'New', retry: 'Retry', guided: 'With help', independent: 'Alone once', retained: 'Retained' }
export const MARKS = [
  { id: 'independent', label: 'Solved it alone' },
  { id: 'guided', label: 'Needed help' },
  { id: 'missed', label: 'Missed it' },
]
export const COUNT_LABEL = { independent: 'alone', guided: 'with help', missed: 'missed', correct: 'correct', wrong: 'wrong', blank: 'blank' }

export const MISTAKE_LABEL = { concept: 'The idea itself', method: 'Wrong approach', condition: 'Missed a condition or a part', calculation: 'Calculation slip', syntax: 'Syntax or notation', incomplete: 'Not finished' }
export const VERDICT_LABEL = { correct: 'Correct', partly: 'Partly right', wrong: 'Not right yet', stuck: 'Explained' }
/** What an update of the past-exam note did, in words. */
export function noteText(note) {
  if (note.status === 'undone') return 'Your note is back as it was.'
  if (note.status === 'same') return 'Already in your notes. Nothing new to add.'
  const names = { question: 'the question', solution: 'the official solution', lesson: 'a line about your mistake' }
  const did = (note.did || []).map((d) => names[d])
  return `Added ${did.length > 1 ? `${did.slice(0, -1).join(', ')} and ${did.at(-1)}` : did[0]} to your notes.`
}

export const LONG = 5 // minutes: a longer question that was missed comes back tomorrow, not in the same session

/** "quiz/30" → { tab: 'quiz', rest: '30' }: the first question. "mistakes/Paper 1" names a paper or a course. */
export function practiceRoute(arg) {
  const [tab, ...rest] = String(arg || '').split('/')
  return { tab, rest: rest.join('/') }
}

/** Mistakes from graded exams, by course: { course: items }, the ones not retained yet first. `only`: part of the course or source.
 * Questions of other past papers count once they were tried, or when `only` asks for them. */
export function mistakesByCourse(items, only = '') {
  const out = {}
  const wanted = (x) => (x.from_exam || (x.paper && (only || x.state !== 'new'))) && `${x.course} ${x.source}`.toLowerCase().includes(only.toLowerCase())
  for (const it of items.filter(wanted)) (out[it.course || 'Other'] ||= []).push(it)
  for (const list of Object.values(out)) list.sort((a, b) => (a.state === 'retained') - (b.state === 'retained') || (b.state === 'retry') - (a.state === 'retry'))
  return out
}

/** Past papers with questions not tried yet: [{ name, course, left }]. */
export function openPapers(items) {
  const out = {}
  for (const x of items.filter((i) => i.paper && i.state === 'new')) {
    const name = x.source.replace(/, Q[^,]*$/, '')
    ;(out[`${x.course}/${name}`] ||= { name, course: x.course, left: 0 }).left += 1
  }
  return Object.values(out)
}

/** The first due questions that fit in the minutes (the server sorts them). Always at least one. */
export function pickSession(items, minutes) {
  const out = []
  let used = 0
  for (const it of items) {
    if (!it.due || (out.length && used + it.minutes > minutes)) continue
    out.push(it)
    used += it.minutes
  }
  return out
}

/** "Q30", "30" or " q 30." → 30; anything else → null. */
export function questionNumber(text) {
  const m = String(text ?? '').trim().match(/^q?\s*(\d{1,4})\.?$/i)
  return m ? Number(m[1]) : null
}

/** The questions of one quiz round: from a number on, or the mistakes. */
export function quizRound(bank, { from = 1, size = 10, mistakes = false }) {
  const missed = new Set(bank.missed)
  return bank.questions.filter((q) => (mistakes ? missed.has(q.n) : q.n >= from)).slice(0, size)
}

export const LETTERS = 'ABCDE'
export const CHOICES = 'ABCDEFGH' // the letters of a multiple-choice practice question

/** The answer to a multiple-choice practice question is one text: "My choice: B. <the option>", an empty line, and the working. */
export function withChoice(work, choice, options) {
  if (!choice.length) return work
  const line = `My choice: ${choice.join(', ')}`
  const texts = choice.map((l) => options[CHOICES.indexOf(l)]).filter(Boolean)
  return `${line}${texts.length ? `. ${texts.join('; ')}` : ''}${work ? `\n\n${work}` : ''}`
}

/** The way back: { choice: ['B'], work }. Text that does not start with a choice is all working. */
export function splitChoice(text, options) {
  const m = options && /^My choice: ([A-H](?:, [A-H])*)(?:\. [^\n]*)?(?:\n\n([\s\S]*))?$/.exec(text || '')
  return m ? { choice: m[1].split(', '), work: m[2] || '' } : { choice: [], work: text || '' }
}

/** The option a key press picks ("c" or "3" → "C"), or null when the question has no such option. */
export function letterForKey(key, count) {
  if (key?.length !== 1) return null
  const at = Math.max(LETTERS.indexOf(key.toUpperCase()), '12345'.indexOf(key))
  return at >= 0 && at < count ? LETTERS[at] : null
}

/** The message that asks the Tutor about one quiz question, with the option the student picked. */
export function tutorQuestion(q, choice, answer) {
  const line = (l) => `${l}) ${q.options[LETTERS.indexOf(l)]}`
  return [
    `Quiz question ${q.n}${q.id ? ` (quiz id ${q.id})` : ''}:`, q.text, q.options.map((_, i) => line(LETTERS[i])).join('\n'),
    !choice ? `I was not sure. The answer is ${line(answer)}. Explain it from the start, and why each other option is wrong.`
    : choice === answer ? `I chose ${line(choice)}, which is marked as correct. Explain why it is right and why each other option is wrong.`
      : `I chose ${line(choice)}\nThe answer is ${line(answer)}\n\nExplain why my choice is wrong, what would make it tempting, and why the right one is right. If you think this answer is wrong, say so.`,
  ].join('\n\n')
}

const AWAY = 30 * 60000
/** Measures a session. Half an hour without a sign of the student can be work on paper; what is longer was a break, or the
 *  computer slept, and does not count. `before`: minutes from earlier. */
export function sessionClock(now, before = 0) {
  let started = now - (before || 0) * 60000, last = now
  const gap = (t) => Math.max(0, t - last - AWAY)
  return {
    active: (t) => { started += gap(t); last = t },
    away: (t) => gap(t) > 0,
    minutes: (t) => Math.min(720, Math.max(0.1, (t - started - gap(t)) / 60000)),
  }
}

/** The message that opens a chat about a practice question the tutor just marked. */
export function askAbout(item, answer, marked) {
  return [
    `I have a question about this exercise${item.source ? ` (${item.source})` : ''}: ${item.skill}`, item.prompt,
    item.options?.some(Boolean) && item.options.map((o, i) => `- ${CHOICES[i]}. ${o}`).join('\n'),
    answer.trim() ? `My answer:\n\n${answer.trim()}` : 'I did not know how to start.',
    `You explained:\n\n${marked.feedback}`,
    'I still do not fully understand it. Ask me first which step is unclear, then explain that step from the beginning.',
  ].filter(Boolean).join('\n\n')
}

export function clock(seconds) {
  const s = Math.max(0, Math.ceil(seconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

/** The steps of a topic session. A lesson that was read before is not a step again. `again`: the questions missed so far; they come once more at the end. */
export function sessionSteps(s, again = []) {
  return [
    { id: 'review', questions: s.review },
    { id: 'lesson' },
    { id: 'questions', questions: s.questions },
    { id: 'again', questions: again },
  ].filter((x) => (x.id === 'lesson' ? !!s.lesson && !s.read : x.questions.length))
}

/** One line on where a topic stands. `today`: YYYY-MM-DD, for tests. */
export function topicStatus(t, today = new Date().toLocaleDateString('sv')) {
  const n = t.marks.length
  if (t.ready) return 'Ready'
  if (t.new === n) return `${n} questions${t.helped ? `, ${t.helped} seen before with help` : ''}`
  if (t.new) return `${n - t.new} of ${n} answered`
  const safe = `${t.marks.filter((m) => m === 'safe').length} of ${n} safe`
  if (!t.back || t.back <= today) return `${safe}, repeat today`
  return `${safe}, back on ${new Date(`${t.back}T12:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}`
}
