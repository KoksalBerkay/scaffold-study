import { useMemo, useState } from 'react'
import { Check, X, Clock, Send, Coffee, MessageSquare, PenLine, Play, Target, Zap } from 'lucide-react'
import { aloneFirst, appLink, daySizes, firstAction, fitDay, iso, nice, parseDays, stillOpen } from '../today'
import LogTime from './StudyLog'
import Markdown from './Markdown'
import { Segmented } from './ui'

function TaskRow({ t, state, setState, onStudy, onSolo, resume }) {
  const s = state || {}
  const toggle = (status) => setState(s.status === status ? {} : { ...s, status })
  const solo = onSolo && <button key="solo" className={aloneFirst(t) ? 'lead' : ''} onClick={() => onSolo(t)} title="Question, timer and answer box. Help stays closed until you hand it in."><PenLine size={13} /> Solo</button>
  const tutor = onStudy && <button key="tutor" className={aloneFirst(t) ? '' : 'lead'} onClick={() => onStudy(t.raw, t.slice)}><Play size={13} /> With the tutor</button>
  return (
    <div className={`today-task ${t.done ? 'was-done' : ''} ${s.status || ''}`}>
      <div className="today-task-main">
        <span className="today-task-head">{t.head}{t.extra && <span className="tag today-from">extra</span>}{t.from && <span className="tag today-from">{t.from}</span>}</span>
        <span className="muted small">{[t.mins > 0 && `${t.mins} min`, !t.extra && t.mode].filter(Boolean).join(' · ')}</span>
        {t.detail && <div className="muted small"><Markdown source={t.detail} className="inline-md" /></div>}
        {t.slice > 0 && (t.partial || resume || !t.detail) && (
          <span className="small today-start">
            {t.partial && <b>{t.mins ? `First ${t.slice} of ~${t.mins} min. ` : `No estimate: up to ${t.slice} min today. `}</b>}
            {resume ? <>Resume: <Markdown source={resume.resume} className="inline-md" /></> : !t.detail && firstAction(t)}
          </span>
        )}
      </div>
      {t.done && !s.status ? <span className="pill-ok"><Check size={12} /> Done</span> : (
        <div className="today-actions">
          {appLink(t) ? <a className="btn small primary" href={appLink(t)}><Zap size={13} /> {appLink(t).includes('/quiz') ? 'Open the quiz' : 'Open the questions'}</a>
            : resume ? <><a className="btn small primary" href={`#/chat/${resume.chat}`}><MessageSquare size={13} /> Resume</a>{solo}</>
              : aloneFirst(t) ? [solo, tutor] : [tutor, solo]}
          <button className={s.status === 'done' ? 'on ok' : ''} onClick={() => toggle('done')}><Check size={13} /> Done</button>
          <button className={s.status === 'part' ? 'on warn' : ''} onClick={() => toggle('part')}><Clock size={13} /> Did part</button>
          {!t.extra && !t.from && <button className={s.status === 'skip' ? 'on' : ''} onClick={() => toggle('skip')}><X size={13} /> Not today</button>}
        </div>
      )}
      {(s.status === 'done' || s.status === 'part') && (
        <div className="today-time">
          <span className="muted small">Took about</span>
          {[30, 45, 60, 90, 120].map((m) => (
            <button key={m} className={`chip ${Number(s.minutes) === m ? 'sel' : ''}`} onClick={() => setState({ ...s, minutes: m })}>{m} min</button>
          ))}
          <input type="number" min="5" step="5" placeholder="min" aria-label="Minutes" value={s.minutes || ''} onChange={(e) => setState({ ...s, minutes: e.target.value })} />
          {s.status === 'part' && <input className="grow" placeholder="Where did you stop? e.g. “query done, HAVING open”" aria-label="Where did you stop?" value={s.stop || ''} onChange={(e) => setState({ ...s, stop: e.target.value })} />}
        </div>
      )}
    </div>
  )
}

const SIZE_KEY = 'scaffold-day-size'
/** The size chosen today. Every new day starts at the planned hours again. */
function savedSize(todayIso) {
  try {
    const s = JSON.parse(localStorage.getItem(SIZE_KEY))
    return s?.date === todayIso ? Number(s.minutes) : 0
  } catch (e) { return 0 }
}

/** `practice` is GET /api/practice (or null): resume points, minutes recorded today, due questions. */
export default function TodayCard({ quickPlan, budget, practice, onSend, onStudy, onSolo, onLogged }) {
  const days = useMemo(() => parseDays(quickPlan), [quickPlan])
  const todayIso = iso(new Date())
  const today = days.find((d) => d.date === todayIso)
  const tasks = today?.tasks || []
  const open = useMemo(() => stillOpen(days, todayIso), [days, todayIso])
  const next = days.find((d) => d.date > todayIso && d.tasks.length)
  const sizes = daySizes(budget)
  const [saved, setSaved] = useState(() => savedSize(todayIso))
  const size = (sizes.find((s) => s.value === saved) || sizes[0]).value
  const pickSize = (v) => { setSaved(v); try { localStorage.setItem(SIZE_KEY, JSON.stringify({ date: todayIso, minutes: v })) } catch (e) { /* private mode */ } }
  const recorded = practice?.minutes_today || 0
  const { now, later, done } = fitDay(tasks, size)
  const [state, setStateMap] = useState({})
  const [note, setNote] = useState('')
  // marks belong to the task's own text and day, not its position: a plan refresh can reorder tasks
  const key = (t) => `${t.from || ''}|${t.line}|${t.text}`
  const all = [...tasks, ...open]
  const marked = all.filter((t) => state[key(t)]?.status).length
  const due = practice?.items?.filter((i) => i.due).length || 0

  const send = () => {
    const lines = []
    const ticks = []
    for (const t of all) {
      const s = state[key(t)]
      if (!s?.status) continue
      const name = t.head + (t.from ? ` (planned for ${t.from})` : '')
      const took = s.minutes ? `, ${s.minutes} min${t.mins ? ` (planned ~${t.mins})` : ''}` : ', time not given'
      if (s.status === 'done') { lines.push(`- Done: ${name}${took}`); ticks.push(t) }
      if (s.status === 'part') lines.push(`- Partly done: ${name}${took}${s.stop?.trim() ? `. Stopped at: ${s.stop.trim()}` : ''}`)
      if (s.status === 'skip') lines.push(`- Not today, back to its queue: ${name}`)
    }
    onSend(`Check-in for ${today ? today.label : nice(new Date())}:\n${lines.join('\n')}${note.trim() ? `\n\n${note.trim()}` : ''}\n\nPlease update my plan.`, ticks)
    setStateMap({}); setNote('')
  }
  const row = (t) => (
    <TaskRow key={key(t)} t={t} state={state[key(t)]} setState={(v) => setStateMap((m) => ({ ...m, [key(t)]: v }))} onStudy={onStudy} onSolo={onSolo}
      resume={practice?.resume?.find((r) => r.task && r.task.trim() === t.text.trim())} />
  )

  return (
    <section className="today card">
      <div className="today-head">
        <div>
          <div className="eyebrow">Today · {nice(new Date())}</div>
          <h2>{!tasks.length ? 'Nothing planned today' : now.length ? 'Start with the first one' : 'Done for today'}</h2>
        </div>
        <div className="row today-head-actions">
          {tasks.length > 0 && !done.length && (
            <button className="btn ghost small" onClick={() => onSend(`I didn't study today (${today.label}). Please put today's tasks back in their queues.`, [])}><Coffee size={14} /> No study today</button>
          )}
          {tasks.length > 0 && <Segmented small options={sizes} value={size} onChange={pickSize} />}
        </div>
      </div>

      {tasks.length > 0 ? (
        <>
          <div className="today-tasks">{now.map(row)}</div>
          {(later.length > 0 || done.length > 0) && (
            <details className="today-later">
              <summary className="muted small">{[later.length && `${later.length} more for a longer day`, done.length && `${done.length} done`].filter(Boolean).join(' · ')}</summary>
              <div className="today-tasks">{[...later, ...done].map(row)}</div>
            </details>
          )}
        </>
      ) : (
        <p className="muted">
          {next ? <>Next study day: <b>{next.label}</b>, {next.tasks.length} task{next.tasks.length > 1 ? 's' : ''}. </> : null}
          Plans change: tell the planner anytime, for example “I can only study 2 hours this week”.
        </p>
      )}
      {open.length > 0 && (
        <details className="today-later">
          <summary className="muted small">{open.length} earlier task{open.length > 1 ? 's' : ''} in the queue. Nothing to catch up on</summary>
          <div className="today-tasks">{open.map(row)}</div>
        </details>
      )}
      {all.length > 0 && (
        <div className="today-foot">
          <input className="grow" placeholder="Anything else? e.g. “Q4 was really hard”, “I'm busy Thursday”" value={note} onChange={(e) => setNote(e.target.value)} />
          <button className="btn primary" disabled={!marked && !note.trim()} onClick={send}><Send size={14} /> Check in</button>
        </div>
      )}

      <div className="today-extra">
        <LogTime tasks={all} minutesToday={recorded} onLogged={onLogged} />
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
