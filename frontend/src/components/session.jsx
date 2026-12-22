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

/** Measures a session and logs it once: when it ends, or when the page is left in the middle. */
export function useSession(kind, task) {
  const s = useRef({ started: Date.now(), counts: {}, entry: null })
  const save = async () => {
    const { started, counts, entry } = s.current
    if (entry || !Object.keys(counts).length) return entry
    s.current.entry = post('/api/practice/log', { kind, task, counts, minutes: Math.min(720, Math.max(0.1, (Date.now() - started) / 60000)) })
    try { return await s.current.entry } catch (e) { s.current.entry = null; throw e }
  }
  useEffect(() => {
    setBusy(true) // no automatic reload in the middle of a session
    return () => { setBusy(false); save().catch(() => {}) }
  }, []) // eslint-disable-line
  return { save, count: (r) => { s.current.counts[r] = (s.current.counts[r] || 0) + 1 } }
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
