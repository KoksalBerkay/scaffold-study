import { useEffect, useRef, useState } from 'react'
import { Check } from 'lucide-react'
import { api, setBusy } from '../api'
import Markdown from './Markdown'
import { Enjoyment } from './StudyLog'
import { useToast } from './ui'
import { COUNT_LABEL, sessionClock } from '../practice'
import { parseDays } from '../today'

export const post = (path, body = {}) => api(path, { method: 'POST', body })

/** Runs one request at a time and shows its error. Returns undefined when it failed. */
export function useRun() {
  const toast = useToast()
  const [busy, setRunning] = useState(false)
  const run = async (fn) => {
    setRunning(true)
    try { return await fn() } catch (e) { toast({ kind: 'error', text: e.message }) } finally { setRunning(false) }
  }
  return [busy, run]
}

/** The days of the Quick Plan, or null while they load. Without a plan the page works as if nothing were planned. */
export function usePlanDays() {
  const [days, setDays] = useState(null)
  useEffect(() => { api('/api/planner').then((r) => setDays(parseDays(r.files?.['Quick Plan']))).catch(() => setDays([])) }, [])
  return days
}

/** Keeps what is typed for a question on the server: shortly after a change and when the page is left.
 *  `flush` saves now; `drop` forgets a waiting save, because the text is being handed in. Both wait for a save on its way. */
export function useDraft(key) {
  const ref = useRef(null)
  const d = ref.current ||= { waiting: null, timer: 0, sending: Promise.resolve() }
  const flush = () => {
    clearTimeout(d.timer)
    const body = d.waiting
    d.waiting = null
    if (body) d.sending = d.sending.then(() => api('/api/practice/draft', { method: 'POST', body, keepalive: true })).catch(() => {}) // the next change saves it again
    return d.sending
  }
  const change = (text) => {
    clearTimeout(d.timer)
    d.waiting = { key, text }
    d.timer = setTimeout(flush, 1500)
  }
  const drop = () => { clearTimeout(d.timer); d.waiting = null; return d.sending }
  useEffect(() => {
    window.addEventListener('pagehide', flush)
    return () => { window.removeEventListener('pagehide', flush); flush() }
  }, []) // eslint-disable-line
  return { change, flush, drop }
}

/** Measures a session and keeps it in the log as one entry: from the first result or the first minute on, then every minute,
 *  and when it ends or the page is left. So closing the app in the middle loses no more than a minute.
 *  `link`: the plan link it belongs to, by default the page it runs on. `before`: the counts, minutes and log entry of a session that goes on;
 *  `onLeave(minutes)` runs when the page is left, and `onEntry(id)` when the session is in the log. */
export function useSession(kind, task, { link = window.location.hash, before, onLeave, onEntry } = {}) {
  const ref = useRef(null)
  const s = ref.current ||= { clock: sessionClock(Date.now(), before?.minutes), counts: { ...before?.counts }, entry: before?.entry || null, sending: Promise.resolve(), over: false }
  const minutes = () => s.clock.minutes(Date.now())
  // one request after the other, so a session can never be added twice
  const sync = () => (s.sending = s.sending.catch(() => {}).then(async () => {
    if (!s.entry && !Object.keys(s.counts).length && minutes() < 1) return null // only looked in
    const body = { counts: s.counts, minutes: minutes() }
    const add = () => post('/api/practice/log', { kind, task, link, ...body })
    const e = await (s.entry ? api(`/api/practice/log/${s.entry}`, { method: 'PATCH', body }).catch((err) => { if (err.status === 404) return add(); throw err }) : add())
    s.entry = e.id
    onEntry?.(e.id)
    return e
  }))
  const save = async () => {
    s.over = true
    try { return await sync() } catch (e) { s.over = false; throw e }
  }
  /** `instead`: the result it replaces, when the student changed the marking. */
  const count = (r, instead) => {
    if (instead && !(s.counts[instead] -= 1)) delete s.counts[instead]
    s.counts[r] = (s.counts[r] || 0) + 1
    if (!s.over) sync().catch(() => {}) // the next one brings it
  }
  useEffect(() => {
    setBusy(true) // no automatic reload in the middle of a session
    const active = () => s.clock.active(Date.now())
    const signs = ['pointerdown', 'pointermove', 'keydown', 'wheel']
    signs.forEach((n) => window.addEventListener(n, active, { passive: true }))
    const timer = setInterval(() => { if (!s.over && !s.clock.away(Date.now())) sync().catch(() => {}) }, 60000)
    return () => {
      setBusy(false)
      clearInterval(timer)
      signs.forEach((n) => window.removeEventListener(n, active))
      if (!s.over) { onLeave?.(minutes()); sync().catch(() => {}) }
    }
  }, []) // eslint-disable-line
  return { save, minutes, count, counts: () => s.counts }
}

export function Report({ entry, missed = [], children, onClose }) {
  const [, run] = useRun()
  const [e, setE] = useState(entry)
  const [minutes, setMinutes] = useState(entry.minutes)
  const patch = (body) => run(async () => setE(await api(`/api/practice/log/${e.id}`, { method: 'PATCH', body })))
  return (
    <div className="card stack practice-card">
      <h2><Check size={19} className="ok" /> Session report</h2>
      <div className="chips">
        {e.score && <span className="tag count-guided"><b>{e.score.points}</b> of {e.score.of} points</span>}
        {Object.entries(e.counts).map(([k, n]) => <span key={k} className={`tag count-${k}`}><b>{n}</b> {COUNT_LABEL[k]}</span>)}
      </div>
      {missed[0]?.text ? <div className="small"><b>These come back tomorrow:</b><ul className="retry-list">{missed.map((m, i) => <li key={i}>{m.text} <span className="muted">{m.label}{m.guess && ', guessed'}</span></li>)}</ul></div>
        : missed.length > 0 && <div className="small"><b>To retry:</b> {missed.map((m, i) => <span key={i}>{i > 0 && ', '}<Markdown source={m} className="inline-md" /></span>)}</div>}
      <label className="row small"><span>Measured time, correct it if you took a break:</span>
        <input type="number" className="short" min="0.1" max="720" step="any" value={minutes} onChange={(ev) => setMinutes(ev.target.value)}
          onBlur={() => Number(minutes) > 0 && Number(minutes) !== e.minutes && patch({ minutes: Number(minutes) })} /> min</label>
      <div className="row small"><span>Enjoyed it? (optional)</span><Enjoyment value={e.enjoyment} onChange={(enjoyment) => patch({ enjoyment })} /></div>
      <div className="row">{children}<button className="btn primary" onClick={onClose}>Done</button></div>
    </div>
  )
}
