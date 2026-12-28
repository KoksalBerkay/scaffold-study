import { useEffect, useRef, useState } from 'react'
import { FileText, LifeBuoy, Lock, Pause, Play, Send } from 'lucide-react'
import { api, materialUrl, setBusy } from '../api'
import Markdown from '../components/Markdown'
import AnswerBox, { Stopwatch } from '../components/AnswerBox'
import { useToast } from '../components/ui'
import { isProject, soloMessage } from '../today'

const KEY = 'scaffold-solo'
const read = () => { try { return JSON.parse(localStorage.getItem(KEY)) } catch (e) { return null } }
const write = (s) => { try { s ? localStorage.setItem(KEY, JSON.stringify(s)) : localStorage.removeItem(KEY) } catch (e) { /* private mode */ } }

/** Begin a solo attempt at a plan task. Opening the same task again continues the attempt. */
export function startSolo(task) {
  const old = read()
  if (old?.task?.text !== task.text) write({ task, spent: 0, started: Date.now(), text: '', atts: [] })
}

/** One plan task alone: the question, a timer and an answer box. No help until it is handed in or the student is stuck. */
export default function SoloView({ onAsk }) {
  const toast = useToast()
  const [s, setS] = useState(read)
  const [sending, setSending] = useState(false)
  const gone = useRef(false)
  useEffect(() => { if (!gone.current) write(s) }, [s])
  useEffect(() => { setBusy(true); return () => setBusy(false) }, []) // no automatic reload in the middle
  if (!s?.task) {
    return <div className="plan practice"><header className="page-head"><div><div className="eyebrow">Solo</div><h1>No task open</h1></div></header>
      <p className="muted">Press Solo on a task in <a href="#/plan">your study plan</a>.</p></div>
  }
  const { task } = s
  const project = isProject(task)
  const set = (patch) => setS((x) => ({ ...x, ...patch }))
  const seconds = () => s.spent + (s.started ? (Date.now() - s.started) / 1000 : 0)
  const empty = !s.text.trim() && !s.atts.length
  const finish = async (stuck) => {
    setSending(true)
    const minutes = Math.min(720, Math.max(1, Math.round(seconds() / 60)))
    try {
      const entry = s.entry || await api('/api/practice/log', { method: 'POST', body: { kind: 'study', stage: 'independent', task: task.head, minutes } })
      set({ entry }) // a second press after an error does not log the time twice
      await onAsk(soloMessage(task, { minutes, answer: s.text, stuck, project }),
        { task: task.text, pinned_files: task.link.startsWith('file://') ? [task.link] : [], title: task.head.slice(0, 70), solo: entry.id }, s.atts)
      gone.current = true
      write(null)
    } catch (e) { toast({ kind: 'error', text: e.message }); setSending(false) }
  }
  const leave = () => { gone.current = true; write(null); window.location.hash = '/plan' }
  return (
    <div className="plan practice">
      <header className="page-head"><div><div className="eyebrow">Solo{task.mins > 0 && ` · about ${task.mins} min`}</div><h1>{task.head}</h1></div></header>
      <div className="card stack practice-card">
        <div className="row between">
          <Stopwatch started={s.started} spent={s.spent} hint={s.started ? '' : 'paused'} />
          <span className="row">
            <button className="btn small ghost" onClick={() => set(s.started ? { spent: seconds(), started: null } : { started: Date.now() })}>{s.started ? <><Pause size={13} /> Pause</> : <><Play size={13} /> Go on</>}</button>
            <button className="btn small ghost" onClick={leave}>Discard</button>
          </span>
        </div>
        {task.detail && <Markdown source={task.detail} />}
        {task.link.startsWith('file://') && <div><a className="btn" href={materialUrl(task.link)} target="_blank" rel="noreferrer"><FileText size={15} /> Open {task.place || 'the paper'}</a></div>}
        <div className="practice-pin stack">
          <AnswerBox rows={12} text={s.text} setText={(text) => set({ text })} atts={s.atts} disabled={sending}
            setAtts={(f) => setS((x) => ({ ...x, atts: f(x.atts) }))}
            placeholder={project ? 'Write your code in your editor. Here you can note what you did, or leave it empty.' : 'Type your answer, or drop a photo of your page here.'} />
          <div className="row">
            <button className="btn primary" disabled={sending || (empty && !project)} onClick={() => finish(false)}><Send size={15} /> Hand in for marking</button>
            <button className="btn" disabled={sending} onClick={() => finish(true)}><LifeBuoy size={15} /> I'm stuck</button>
            <span className="muted small"><Lock size={12} /> Help opens when you press one of these.</span>
          </div>
        </div>
      </div>
    </div>
  )
}
