import { useMemo, useState } from 'react'
import { Check, X, Clock, Send, Coffee, MessageSquare, PenLine, Play, Target, Undo2, Zap } from 'lucide-react'
import { aloneFirst, appLink, checkInMessage, daySizes, firstAction, fitDay, iso, nice, openResumes, parseDays, resumeOf, savedMark, stillOpen } from '../today'
import { api } from '../api'
import LogTime from './StudyLog'
import Markdown from './Markdown'
import { Segmented } from './ui'

/** A task that was marked done, or not today: one line and Undo. */
function MarkedRow({ t, m, onUndo, busy }) {
  const done = m.status === 'done'
  return (
    <div className={`today-task marked ${m.status}`}>
      <span className={done ? 'pill-ok' : 'tag'}>{done ? <><Check size={12} /> Done</> : 'Not today'}</span>
      <span className="today-task-head grow">{t.head}</span>
      {m.minutes > 0 && <span className="muted small">{m.minutes} min</span>}
      <button className="btn small ghost" disabled={busy} onClick={onUndo} title="Take this back"><Undo2 size={13} /> Undo</button>
    </div>
  )
}

/** An open task. Done and Did part ask for the minutes and are kept by Save; Not today is kept at once. `m` is an earlier
 *  "Did part". The minutes the app measured today are filled in, and the student can change them. */
function TaskRow({ t, m, state, setState, onSave, onUndo, busy, onStudy, onSolo, resume }) {
  const s = state || {}
  const toggle = (status) => {
    if (s.status) return setState(s.status === status ? {} : { ...s, status })
    setState({ status, loading: true })
    api('/api/planner/recorded', { method: 'POST', body: { text: t.raw, head: t.head } }).catch(() => ({ sessions: [], failed: true })) // then it is typed
      .then((r) => setState((x) => (x?.loading ? { ...x, loading: false, recorded: r, minutes: x.minutes ?? (Math.round(r.minutes) || '') } : x)))
  }
  const measured = s.recorded?.sessions || []
  const save = (e) => { e.preventDefault(); if (!busy) onSave(s) }
  const solo = onSolo && <button key="solo" className={aloneFirst(t) ? 'lead' : ''} onClick={() => onSolo(t)} title="Question, timer and answer box. Help stays closed until you hand it in."><PenLine size={13} /> Solo</button>
  const tutor = onStudy && <button key="tutor" className={aloneFirst(t) ? '' : 'lead'} onClick={() => onStudy(t.raw, t.slice)}><Play size={13} /> With the tutor</button>
  return (
    <div className={`today-task ${s.status || ''}`}>
      <div className="today-task-main">
        <span className="today-task-head">{t.head}{t.extra && <span className="tag today-from">extra</span>}{t.from && <span className="tag today-from">{t.from}</span>}</span>
        <span className="muted small">{[t.mins > 0 && `${t.mins} min`, !t.extra && t.mode].filter(Boolean).join(' · ')}</span>
        {t.detail && <div className="muted small"><Markdown source={t.detail} className="inline-md" /></div>}
        {m && (
          <span className="small today-partly">
            <Clock size={12} /> <span>Partly done{m.minutes ? `, ${m.minutes} min` : ''}{m.stop && `. Stopped at: ${m.stop}`}</span>
            <button className="link" disabled={busy} onClick={onUndo}>Undo</button>
          </span>
        )}
        {t.slice > 0 && (t.partial || resume || !t.detail) && (
          <span className="small today-start">
            {t.partial && <b>{t.mins ? `First ${t.slice} of ~${t.mins} min. ` : `No estimate: up to ${t.slice} min today. `}</b>}
            {resume ? <>Resume: <Markdown source={resume.resume} className="inline-md" /></> : !t.detail && firstAction(t)}
          </span>
        )}
      </div>
      <div className="today-actions">
          {appLink(t) ? <a className="btn small primary" href={appLink(t)}><Zap size={13} /> {appLink(t).includes('/quiz') ? 'Open the quiz' : 'Open the questions'}</a>
            : resume ? <><a className="btn small primary" href={`#/chat/${resume.chat}`}><MessageSquare size={13} /> Resume</a>{solo}</>
              : aloneFirst(t) ? [solo, tutor] : [tutor, solo]}
          <button aria-expanded={s.status === 'done'} className={s.status === 'done' ? 'on ok' : ''} onClick={() => toggle('done')}><Check size={13} /> Done</button>
          <button aria-expanded={s.status === 'part'} className={s.status === 'part' ? 'on warn' : ''} onClick={() => toggle('part')}><Clock size={13} /> Did part</button>
          {!t.extra && !t.from && <button disabled={busy} onClick={() => onSave({ status: 'skip' })}><X size={13} /> Not today</button>}
      </div>
      {(s.status === 'done' || s.status === 'part') && (
        <form className="today-time" onSubmit={save}>
          <span className="muted small">{measured.length ? 'In total today' : 'Took about'}</span>
          {[30, 45, 60, 90, 120].map((m) => (
            <button key={m} type="button" className={`chip ${Number(s.minutes) === m ? 'sel' : ''}`} onClick={() => setState({ ...s, minutes: m })}>{m} min</button>
          ))}
          <input type="number" min="1" max="720" step="any" placeholder="min" aria-label="Minutes" value={s.minutes ?? ''} onChange={(e) => setState({ ...s, minutes: e.target.value })} />
          {s.status === 'part' && <input className="grow" placeholder="Where did you stop? e.g. “query done, HAVING open”" aria-label="Where did you stop?" value={s.stop || ''} onChange={(e) => setState({ ...s, stop: e.target.value })} />}
          <button className="btn small primary" disabled={busy || s.loading}><Check size={13} /> {s.status === 'done' ? 'Save as done' : 'Save'}</button>
          {(measured.length > 0 || s.recorded?.failed) && <span className="muted small today-measured">{s.recorded.failed ? 'Your measured minutes could not be loaded. Type them in.'
            : `Measured today: ${measured.map((x) => `${x.task || 'entered earlier'} ${Math.round(x.minutes) || '<1'} min`).join(' · ')}. Change the total if it is wrong.`}</span>}
        </form>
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
export default function TodayCard({ quickPlan, budget, practice, marks, onMark, onSend, onStudy, onSolo, onLogged }) {
  const days = useMemo(() => parseDays(quickPlan), [quickPlan])
  const todayIso = iso(new Date())
  const today = days.find((d) => d.date === todayIso)
  const tasks = today?.tasks || []
  const open = useMemo(() => stillOpen(days, todayIso), [days, todayIso])
  // an earlier task that was finished today stays in sight, so it can be undone
  const caughtUp = days.filter((d) => d.date < todayIso).flatMap((d) => d.tasks.filter((t) => t.done).map((t) => ({ ...t, from: d.label })))
    .filter((t) => savedMark(t, marks, todayIso).date === todayIso)
  const next = days.find((d) => d.date > todayIso && d.tasks.length)
  const sizes = daySizes(budget)
  const [chosen, setChosen] = useState(() => savedSize(todayIso))
  const size = (sizes.find((s) => s.value === chosen) || sizes[0]).value
  const pickSize = (v) => { setChosen(v); try { localStorage.setItem(SIZE_KEY, JSON.stringify({ date: todayIso, minutes: v })) } catch (e) { /* private mode */ } }
  const recorded = practice?.minutes_today || 0
  const resumes = openResumes(practice?.resume, days)
  const markOf = (t) => savedMark(t, marks, todayIso)
  const closed = (t) => ['done', 'skip'].includes(markOf(t)?.status)
  const skipped = tasks.filter((t) => markOf(t)?.status === 'skip')
  // what was put off makes the day shorter; it does not pull in extra tasks
  const { now, later } = fitDay(tasks.filter((t) => !skipped.includes(t)).map((t) => (t.done ? { ...t, spent: markOf(t).minutes } : t)), size - skipped.reduce((sum, t) => sum + (t.extra ? 0 : t.mins), 0))
  const doneCount = tasks.filter((t) => t.done).length
  const shown = new Map(now.map((t) => [t.line, t])) // with the part of the task that fits today
  const [state, setStateMap] = useState({})
  const [note, setNote] = useState('')
  // marks belong to the task's own text and day, not its position: a plan refresh can reorder tasks
  const key = (t) => `${t.from || ''}|${t.line}|${t.text}`
  const all = [...tasks, ...caughtUp, ...open]
  const saved = all.map((t) => ({ t, m: markOf(t) })).filter(({ m }) => m?.date === todayIso)
  const [busy, setBusy] = useState(false)
  const change = async (path, bodies, after) => {
    setBusy(true)
    if (await onMark(path, bodies)) after?.()
    setBusy(false)
  }
  const body = (t, s) => ({ line: t.line, text: t.raw, head: t.head, status: s.status, minutes: Number(s.minutes) || null, stop: s.stop || '' })
  const clear = (t) => setStateMap((x) => ({ ...x, [key(t)]: {} }))
  const undo = (t) => change('unmark', [{ line: t.line, text: t.raw }], () => clear(t))
  const due = practice?.items?.filter((i) => i.due).length || 0

  const send = () => { onSend(checkInMessage(today ? today.label : nice(new Date()), saved, note)); setNote('') }
  const row = (t) => (closed(t)
    ? <MarkedRow key={key(t)} t={t} m={markOf(t)} busy={busy} onUndo={() => undo(t)} />
    : <TaskRow key={key(t)} t={t} m={markOf(t)} state={state[key(t)]} setState={(v) => setStateMap((x) => ({ ...x, [key(t)]: typeof v === 'function' ? v(x[key(t)]) : v }))}
        busy={busy} onSave={(s) => change('mark', [body(t, s)], () => clear(t))} onUndo={() => undo(t)} onStudy={onStudy} onSolo={onSolo}
        resume={resumeOf(t, practice?.resume, days)} />
  )

  return (
    <section className="today card">
      <div className="today-head">
        <div>
          <div className="eyebrow">Today · {nice(new Date())}</div>
          <h2>{!tasks.length ? 'Nothing planned today' : !now.length ? 'Done for today' : doneCount ? `${doneCount} done, ${now.length} to go` : 'Start with the first one'}</h2>
        </div>
        <div className="row today-head-actions">
          {now.length > 0 && !saved.length && !doneCount && (
            <button className="btn ghost small" disabled={busy} title="Marks today's tasks as Not today" onClick={() => change('mark', tasks.filter((t) => !t.extra).map((t) => body(t, { status: 'skip' })))}><Coffee size={14} /> No study today</button>
          )}
          {tasks.length > 0 && <Segmented small options={sizes} value={size} onChange={pickSize} />}
        </div>
      </div>

      {tasks.length > 0 ? (
        <>
          <div className="today-tasks">{tasks.filter((t) => closed(t) || shown.has(t.line)).map((t) => row(shown.get(t.line) || t))}</div>
          {later.length > 0 && (
            <details className="today-later">
              <summary className="muted small">{later.length} more for a longer day</summary>
              <div className="today-tasks">{later.map(row)}</div>
            </details>
          )}
        </>
      ) : (
        <p className="muted">
          {next ? <>Next study day: <b>{next.label}</b>, {next.tasks.length} task{next.tasks.length > 1 ? 's' : ''}. </> : null}
          Plans change: tell the planner anytime, for example “I can only study 2 hours this week”.
        </p>
      )}
      {caughtUp.length > 0 && <div className="today-tasks">{caughtUp.map(row)}</div>}
      {open.length > 0 && (
        <details className="today-later">
          <summary className="muted small">{open.length} earlier task{open.length > 1 ? 's' : ''} in the queue. Nothing to catch up on</summary>
          <div className="today-tasks">{open.map(row)}</div>
        </details>
      )}
      {all.length > 0 && (
        <div className="today-foot">
          <input className="grow" placeholder="Anything else? e.g. “Q4 was really hard”, “I'm busy Thursday”" value={note} onChange={(e) => setNote(e.target.value)} />
          <button className="btn primary" disabled={!saved.length && !note.trim()} onClick={send} title="Sends today's marks and your note to the planner, which rearranges the next days"><Send size={14} /> Update my plan</button>
          <span className="muted small today-foot-hint">Done, Did part and Not today are saved without AI. “Update my plan” asks the planner to rearrange the coming days.</span>
        </div>
      )}

      <div className="today-extra">
        <LogTime tasks={all} minutesToday={recorded} onLogged={onLogged} />
        {due > 0 && <a className="btn small" href="#/practice"><Target size={13} /> Practise 5 min ({due} due)</a>}
      </div>
      {resumes.length > 0 && (
        <details className="today-later">
          <summary className="muted small">Pick up where you stopped</summary>
          {resumes.map((r) => (
            <a key={r.chat} className="resume-row" href={`#/chat/${r.chat}`}>
              <b>{r.course || r.title}</b><Markdown source={r.resume} className="inline-md" />
            </a>
          ))}
        </details>
      )}
    </section>
  )
}
