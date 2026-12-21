import { useState } from 'react'
import { Check, Star, Timer } from 'lucide-react'
import { api } from '../api'
import { useToast } from './ui'

const STAGES = [
  { id: 'first', label: 'First time' },
  { id: 'guided', label: 'With help' },
  { id: 'independent', label: 'Alone' },
  { id: 'retry', label: 'Retry' },
]

/** Optional 1–5 rating. Clicking the chosen star clears it. */
export function Enjoyment({ value, onChange }) {
  return (
    <span className="enjoy" role="group" aria-label="How enjoyable was it? Optional">
      {[1, 2, 3, 4, 5].map((n) => (
        <button key={n} type="button" className={n <= (value || 0) ? 'on' : ''} aria-label={`${n} of 5`} aria-pressed={value === n}
          onClick={() => onChange(value === n ? null : n)}><Star size={15} /></button>
      ))}
    </span>
  )
}

/** Log real minutes in a few clicks. It is saved at once and no model runs; the planner reads it next time. */
export default function LogTime({ tasks, minutesToday, onLogged }) {
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const empty = { task: '', minutes: '', stage: '', enjoyment: null }
  const [f, setF] = useState(empty)
  const set = (patch) => setF((x) => ({ ...x, ...patch }))
  const save = async () => {
    setBusy(true)
    try {
      await api('/api/practice/log', { method: 'POST', body: { kind: 'study', task: f.task, minutes: Number(f.minutes), stage: f.stage || null, enjoyment: f.enjoyment } })
      setF(empty); setOpen(false); onLogged()
    } catch (e) { toast({ kind: 'error', text: e.message }) }
    setBusy(false)
  }
  if (!open) {
    return (
      <div className="row log-time-row">
        <button className="btn small" onClick={() => setOpen(true)}><Timer size={13} /> Log minutes</button>
        <span className="muted small">{minutesToday > 0 ? `${Math.round(minutesToday)} min recorded today` : 'No minutes recorded today'}</span>
      </div>
    )
  }
  return (
    <div className="log-time">
      <select value={f.task} onChange={(e) => set({ task: e.target.value })} aria-label="What did you work on?">
        <option value="">Something else</option>
        {tasks.map((t, i) => <option key={i} value={t.head}>{t.head}</option>)}
      </select>
      <div className="chips">
        {[10, 20, 45, 60, 90].map((m) => <button key={m} className={`chip ${Number(f.minutes) === m ? 'sel' : ''}`} onClick={() => set({ minutes: m })}>{m} min</button>)}
        <input type="number" min="1" max="720" placeholder="min" aria-label="Minutes" value={f.minutes} onChange={(e) => set({ minutes: e.target.value })} />
      </div>
      <div className="chips">
        {STAGES.map((s) => <button key={s.id} className={`chip ${f.stage === s.id ? 'sel' : ''}`} aria-pressed={f.stage === s.id} onClick={() => set({ stage: f.stage === s.id ? '' : s.id })}>{s.label}</button>)}
      </div>
      <div className="row">
        <span className="muted small">Enjoyed it? (optional)</span>
        <Enjoyment value={f.enjoyment} onChange={(enjoyment) => set({ enjoyment })} />
        <span className="grow" />
        <button className="btn small ghost" onClick={() => setOpen(false)}>Cancel</button>
        <button className="btn small primary" disabled={busy || !(Number(f.minutes) > 0)} onClick={save}><Check size={13} /> Save</button>
      </div>
    </div>
  )
}
