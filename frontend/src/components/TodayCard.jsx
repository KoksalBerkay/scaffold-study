import { useMemo, useState } from 'react'
import { Check, Clock, X, CalendarClock, Send, Coffee, MessageSquare, Play, Target } from 'lucide-react'
import { daySizes, firstAction, fitDay, iso, nice, parseDays, withCarried } from '../today'
import LogTime from './StudyLog'
import Markdown from './Markdown'
import { Segmented } from './ui'

function TaskRow({ t, state, setState, onStudy, resume }) {
  const s = state || {}
  return (
    <div className={`today-task ${t.done ? 'was-done' : ''} ${s.status || ''}`}>
      <div className="today-task-main">
        <span className="today-task-head">{t.head}{t.from && <span className="tag today-from">from {t.from}</span>}</span>
        {t.detail && <span className="muted small">{t.detail}</span>}
        {t.slice > 0 && (
          <span className="small today-start">
            {t.partial && <b>{t.mins ? `First ${t.slice} of ~${t.mins} min. ` : `No estimate: up to ${t.slice} min today. `}</b>}
            {resume ? <>Resume: <Markdown source={resume.resume} className="inline-md" /></> : firstAction(t)}
          </span>
        )}
      </div>
      {t.done && !s.status ? <span className="pill-ok"><Check size={12} /> Done</span> : (
        <div className="today-actions">
          {resume ? <a className="btn small" href={`#/chat/${resume.chat}`}><MessageSquare size={13} /> Resume</a>
            : onStudy && <button onClick={() => onStudy(t.raw, t.slice)}><Play size={13} /> Start</button>}
          <button className={s.status === 'done' ? 'on ok' : ''} onClick={() => setState({ status: s.status === 'done' ? null : 'done', minutes: s.minutes })}><Check size={13} /> Done</button>
          <button className={s.status === 'time' ? 'on warn' : ''} onClick={() => setState({ status: s.status === 'time' ? null : 'time', minutes: s.minutes || '' })}><Clock size={13} /> Different time</button>
          <button className={s.status === 'skip' ? 'on bad' : ''} onClick={() => setState({ status: s.status === 'skip' ? null : 'skip' })}><X size={13} /> Skipped</button>
        </div>
      )}
      {s.status === 'time' && (
        <div className="today-time">
          <span className="muted small">It took about</span>
          {[30, 45, 60, 90, 120, 150].map((m) => (
            <button key={m} className={`chip ${Number(s.minutes) === m ? 'sel' : ''}`} onClick={() => setState({ ...s, minutes: m })}>{m < 60 ? `${m} min` : `${m / 60} h`}</button>
          ))}
          <input type="number" min="5" step="5" placeholder="min" value={s.minutes} onChange={(e) => setState({ ...s, minutes: e.target.value })} />
          {t.mins > 0 && <span className="muted tiny">planned ~{t.mins} min</span>}
        </div>
      )}
    </div>
  )
}

/** `practice` is GET /api/practice (or null): resume points, minutes recorded today, due questions. */
export default function TodayCard({ quickPlan, budget, practice, onSend, onStudy, onLogged }) {
  const days = useMemo(() => parseDays(quickPlan), [quickPlan])
  const todayIso = iso(new Date())
  const today = days.find((d) => d.date === todayIso)
  const tasks = useMemo(() => withCarried(days, todayIso), [days, todayIso])
  const carried = tasks.filter((t) => t.from)
  const next = days.find((d) => d.date > todayIso && d.tasks.length)
  const sizes = daySizes(budget)
  const [saved, setSaved] = useState(() => { try { return Number(localStorage.getItem('scaffold-day-size')) || 100 } catch (e) { return 100 } })
  const size = (sizes.find((s) => s.value >= saved) || sizes[sizes.length - 1]).value
  const pickSize = (v) => { setSaved(v); try { localStorage.setItem('scaffold-day-size', String(v)) } catch (e) { /* private mode */ } }
  const recorded = practice?.minutes_today || 0
  const { now, later, done } = fitDay(tasks, Math.max(0, size - recorded))
  const [state, setStateMap] = useState({})
  const [note, setNote] = useState('')
  // marks belong to the task's own text and day, not its position: a plan refresh can reorder tasks
  const key = (t) => `${t.from || ''}|${t.line}|${t.text}`
  const marked = tasks.filter((t) => state[key(t)]?.status).length
  const due = practice?.items?.filter((i) => i.due).length || 0

  const send = () => {
    const lines = []
    const ticks = []
    for (const t of tasks) {
      const s = state[key(t)]
      if (!s?.status) continue
      const name = t.head + (t.from ? ` (planned for ${t.from})` : '')
      if (s.status === 'done') lines.push(`- Done: ${name}${t.mins ? ` (took about the planned ~${t.mins} min)` : ''}`)
      if (s.status === 'time') lines.push(`- ${s.minutes ? 'Done' : 'Worked on'}: ${name}, it took ${s.minutes || '?'} min${t.mins ? ` (planned ~${t.mins} min)` : ''}`)
      if (s.status === 'skip') lines.push(`- Skipped: ${name}`)
      if (s.status === 'done' || (s.status === 'time' && s.minutes)) ticks.push(t)
    }
    onSend(`Check-in for ${today ? today.label : nice(new Date())}:\n${lines.join('\n')}${note.trim() ? `\n\n${note.trim()}` : ''}\n\nPlease update my plan.`, ticks)
    setStateMap({}); setNote('')
  }
  const row = (t) => (
    <TaskRow key={key(t)} t={t} state={state[key(t)]} setState={(v) => setStateMap((m) => ({ ...m, [key(t)]: v }))} onStudy={onStudy}
      resume={practice?.resume?.find((r) => r.task && r.task.trim() === t.text.trim())} />
  )

  return (
    <section className="today card">
      <div className="today-head">
        <div>
          <div className="eyebrow">Today · {nice(new Date())}</div>
          <h2>{tasks.length ? 'How much time do you have?' : 'Nothing planned today'}</h2>
        </div>
        <div className="row today-head-actions">
          {today?.tasks.length > 0 && (
            <button className="btn ghost small" onClick={() => onSend(`I didn't study today (${today.label}). Please move today's tasks forward.`, [])}><Coffee size={14} /> I didn't study today</button>
          )}
          {tasks.length > 0 && <Segmented small options={sizes} value={size} onChange={pickSize} />}
        </div>
      </div>

      {carried.length > 0 && (
        <div className="today-carried muted small">
          <CalendarClock size={14} />
          <span className="grow">{carried.length} unfinished task{carried.length > 1 ? 's' : ''} carried forward. Your plan files are unchanged.</span>
          <button className="link" onClick={() => onSend(`I didn't finish these tasks: ${carried.map((t) => `${t.head} (${t.from})`).join('; ')}. Please spread what's left over the next days.`, [])}>Let the planner spread them</button>
        </div>
      )}

      {tasks.length > 0 ? (
        <>
          <div className="today-tasks">
            {now.map(row)}
            {!now.length && later.length > 0 && <p className="muted small">You have recorded {Math.round(recorded)} min today, which covers this day size. Anything more is optional.</p>}
          </div>
          {(later.length > 0 || done.length > 0) && (
            <details className="today-later">
              <summary className="muted small">{[later.length && `${later.length} more if you have time`, done.length && `${done.length} done`].filter(Boolean).join(' · ')}</summary>
              <div className="today-tasks">{[...later, ...done].map(row)}</div>
            </details>
          )}
          <div className="today-foot">
            <input className="grow" placeholder="Anything else? e.g. “Q4 was really hard”, “I'm busy Thursday”" value={note} onChange={(e) => setNote(e.target.value)} />
            <button className="btn primary" disabled={!marked && !note.trim()} onClick={send}><Send size={14} /> Update my plan</button>
          </div>
        </>
      ) : (
        <p className="muted">
          {next ? <>Next study day: <b>{next.label}</b>, {next.tasks.length} task{next.tasks.length > 1 ? 's' : ''}. </> : null}
          Plans change: tell the planner anytime, for example “I can only study 2 hours this week”.
        </p>
      )}

      <div className="today-extra">
        <LogTime tasks={tasks} minutesToday={recorded} onLogged={onLogged} />
        {due > 0 && <a className="btn small" href="#/practice"><Target size={13} /> Practise 5 min ({due} due)</a>}
      </div>
      {practice?.resume?.length > 0 && (
        <details className="today-later">
          <summary className="muted small">Pick up where you stopped</summary>
          {practice.resume.map((r) => (
            <a key={r.chat} className="resume-row" href={`#/chat/${r.chat}`}>
              <b>{r.course || r.title}</b><span>{r.resume}</span>
            </a>
          ))}
        </details>
      )}
    </section>
  )
}
