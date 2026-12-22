import { useEffect, useRef, useState } from 'react'
import { Check } from 'lucide-react'
import { api, setBusy } from '../api'
import Markdown from './Markdown'
import { Enjoyment } from './StudyLog'
import { useToast } from './ui'
import { COUNT_LABEL } from '../practice'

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

/** Measures a session and logs it once: when it ends, or when the page is left in the middle.
 *  `link`: the plan link it belongs to. `before`: the counts, minutes and log entry of a session that goes on;
 *  `onLeave(minutes)` runs when the page is left, and `onEntry(id)` when the session is in the log. */
export function useSession(kind, task, { link, before, onLeave, onEntry } = {}) {
  const s = useRef(null)
  s.current ||= { started: Date.now() - (before?.minutes || 0) * 60000, counts: { ...before?.counts }, entry: null }
  const minutes = () => Math.min(720, Math.max(0.1, (Date.now() - s.current.started) / 60000))
  const save = async () => {
    const { counts, entry } = s.current
    if (entry || !Object.keys(counts).length) return entry
    const body = { counts, minutes: minutes() }
    const add = () => post('/api/practice/log', { kind, task, link, ...body })
    s.current.entry = before?.entry ? api(`/api/practice/log/${before.entry}`, { method: 'PATCH', body }).catch((e) => { if (e.status === 404) return add(); throw e }) : add()
    try { const e = await s.current.entry; onEntry?.(e.id); return e } catch (e) { s.current.entry = null; throw e }
  }
  useEffect(() => {
    setBusy(true) // no automatic reload in the middle of a session
    return () => { setBusy(false); if (!s.current.entry) onLeave?.(minutes()); save().catch(() => {}) }
  }, []) // eslint-disable-line
  return { save, minutes, counts: () => s.current.counts, count: (r) => { s.current.counts[r] = (s.current.counts[r] || 0) + 1 } }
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
