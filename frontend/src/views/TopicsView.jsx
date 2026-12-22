import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowRight, Calculator, Check, Play, RotateCcw, Timer } from 'lucide-react'
import { apiRetry } from '../api'
import Markdown from '../components/Markdown'
import { QuizQuestion, questionLabel } from '../components/QuizQuestion'
import { Report, post, useRun, useSession } from '../components/session'
import { sessionSteps, topicStatus } from '../practice'
import { dropSession, keepSession, nextPlace, noteSession, openSession } from '../topicSession'

const STEP = { review: 'Repeat', lesson: 'Lesson', questions: 'Questions', again: 'Once more' }
const open = (id) => { window.location.hash = id === 'exam' ? '/practice/exam/quiz' : `/practice/topics/${id}` }

/** `topic`: a topic id, "review", or nothing for the overview. */
export default function Topics({ topic, onAsk }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [report, setReport] = useState(null)
  const [repeat, setRepeat] = useState(false)
  const load = useCallback(() => {
    setData(null)
    apiRetry(`/api/topics${topic ? `/${encodeURIComponent(topic)}` : ''}`).then((d) => { setData(d); setError('') }).catch((e) => setError(e.message))
  }, [topic])
  useEffect(() => { load() }, [load])
  if (error) return <div className="card stack practice-card"><div>{error}</div>{topic && <a href="#/practice/topics">All topics</a>}</div>
  if (!data) return <p className="muted">Loading…</p>
  if (!topic) return <Overview data={data} />
  const close = () => { window.location.hash = '/practice/topics' }
  if (report) return <Report entry={report.entry} missed={report.missed} onClose={close} />
  if (!data.questions.length && !data.lesson) return <div className="card stack practice-card"><h2><Check size={19} className="ok" /> Nothing to repeat today</h2><div><a className="btn" href="#/practice/topics">All topics</a></div></div>
  const kept = openSession()
  const going = kept?.id === topic && kept.s.file === data.file ? kept : null
  if (data.finished && !going && !repeat) return <Finished s={data} onRepeat={() => setRepeat(true)} />
  return <Session s={going ? { ...going.s, lesson: data.lesson } : data} id={topic} kept={going} onAsk={onAsk} onEnd={(entry, missed) => (entry ? setReport({ entry, missed }) : close())} />
}

/** A topic whose questions are all answered, opened again before any of them is due. */
function Finished({ s, onRepeat }) {
  const { marks, next, back } = s.finished
  const missed = marks.filter((m) => m === 'missed').length
  return (
    <div className="card stack practice-card">
      <h2><Check size={19} className="ok" /> {s.title}: all {marks.length} questions answered</h2>
      <div className="chips"><span className="tag count-correct"><b>{marks.length - missed}</b> right</span>{missed > 0 && <span className="tag count-wrong"><b>{missed}</b> missed or guessed</span>}</div>
      {back && <div>{missed ? 'The missed ones come' : 'They come'} back by themselves from {new Date(`${back}T12:00`).toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' })}.</div>}
      <div className="row">
        {next && <a className="btn primary" href={`#/practice/topics/${next.id}`}>Next topic: {next.title} <ArrowRight size={15} /></a>}
        <button className="btn" onClick={onRepeat}><RotateCcw size={14} /> {missed ? `Repeat the ${missed} missed now` : 'Repeat them now'}</button>
        <a className="btn ghost" href="#/practice/topics">All topics</a>
      </div>
      {s.lesson && <details className="topic-peek"><summary className="muted small">Look at the lesson</summary><Markdown source={s.lesson} className="topic-lesson" /></details>}
    </div>
  )
}

function Overview({ data }) {
  const ready = data.topics.filter((t) => t.ready).length
  const next = data.topics.find((t) => t.id === data.next)
  const kept = openSession()
  const title = next ? next.title : data.next === 'review' ? 'Repeat what is due' : 'A timed exam round'
  return (
    <div className="stack">
      <div className="card practice-start">
        <div className="grow">
          <div className="muted small">{data.course} · {ready} of {data.topics.length} topics ready{data.due > 0 && ` · ${data.due} older question${data.due > 1 ? 's' : ''} to repeat`}</div>
          <h2>{kept ? kept.s.title : title}</h2>
          {kept ? <div className="muted small">You are in the middle of this session.</div> : next && <div className="muted small">{topicStatus(next)} · about {next.minutes} min</div>}
        </div>
        <button className="btn primary" autoFocus onClick={() => open(kept ? kept.id : data.next)}><Play size={15} /> Continue</button>
      </div>
      <div className="muted tiny topic-key"><i className="d-new" /> new <i className="d-missed" /> missed or guessed <i className="d-once" /> right once <i className="d-safe" /> right on two days. A topic is ready when every question is.</div>
      <div>
        {data.topics.map((t, i) => (
          <a key={t.id} className="practice-row topic-row" href={`#/practice/topics/${t.id}`}>
            <span className="topic-n">{t.ready ? <Check size={16} className="ok" /> : i + 1}</span>
            <div className="grow"><div>{t.title}</div><div className="muted small">{topicStatus(t)}</div></div>
            <span className="topic-dots" aria-hidden="true">{t.marks.map((m, k) => <i key={k} className={`d-${m}`} />)}</span>
          </a>
        ))}
      </div>
      <div className="row">
        <a className="btn" href="#/practice/topics/review"><RotateCcw size={14} /> Weak questions</a>
        <a className="btn" href="#/drills/networks"><Calculator size={14} /> Calculations</a>
        <a className="btn" href="#/practice/exam/quiz"><Timer size={14} /> Exam round</a>
      </div>
    </div>
  )
}

/** `kept`: the same session, left in the middle earlier today. */
function Session({ s, id, kept, onEnd, onAsk }) {
  const [busy, run] = useRun()
  const over = useRef(false)
  const session = useSession('quiz', `${s.course}: ${s.title}`, { link: `#/practice/topics/${id}`, before: kept,
    onLeave: (minutes) => !over.current && noteSession({ minutes, last: Date.now() }), onEntry: (entry) => !over.current && noteSession({ entry }) })
  const [again, setAgain] = useState(kept?.again || []) // missed or guessed in this session: asked once more at the end
  const [at, setAt] = useState(kept?.at || { step: 0, i: 0 })
  const [done, setDone] = useState(false) // the question on the screen is answered
  const missed = useRef(kept?.missed || [])
  const top = useRef(null)
  const steps = sessionSteps(s, again)
  const step = steps[at.step]
  const q = step.questions?.[at.i]
  useEffect(() => { top.current?.scrollIntoView({ block: 'nearest' }) }, [at])

  useEffect(() => { keepSession({ id, s, at, again, answered: done, missed: missed.current, counts: session.counts(), minutes: session.minutes() }) }, [at, again, done]) // eslint-disable-line

  const end = () => run(async () => { const entry = await session.save(); over.current = true; dropSession(); onEnd(entry, missed.current) })
  const next = () => {
    const place = nextPlace(s, again, at)
    if (place) { setAt(place); setDone(false) } else end()
  }
  const answered = (r) => {
    setDone(true)
    if (step.id === 'again') return // practice from memory: it is already planned for tomorrow
    if (r !== 'guess') session.count(r)
    if (r !== 'correct') { missed.current.push({ label: questionLabel(q).split(' · ')[0], text: q.text, guess: r === 'guess' }); setAgain((a) => [...a, q]) }
  }
  const last = !!step.questions && at.i + 1 === step.questions.length
  const after = steps[at.step + 1]
  return (
    <div className="card stack practice-card topic-session" ref={top}>
      <div className="row between small">
        <div className="topic-steps">{steps.map((x, k) => (
          <span key={x.id} className={k === at.step ? 'on' : k < at.step ? 'past' : ''}>{STEP[x.id]}{x.questions && (k === at.step ? ` ${at.i + 1}/${x.questions.length}` : ` (${x.questions.length})`)}</span>))}</div>
        <button className="link muted" disabled={busy} onClick={end}>Save and stop</button>
      </div>
      {step.id === 'lesson' ? <>
        <h2>{s.title}</h2>
        <Markdown source={s.lesson} className="topic-lesson" />
        <div><button key="lesson" className="btn primary" disabled={busy} onClick={() => run(async () => { await post(`/api/topics/${encodeURIComponent(s.id)}/read`); next() })}>{after ? `Start the ${after.questions.length} questions` : 'Finish'} <ArrowRight size={15} /></button></div>
      </> : <>
        <div className="muted tiny">{step.id === 'again' ? 'You missed or guessed this one. Try it from memory.' : step.id === 'review' ? `From an earlier day · ${questionLabel(q)}` : questionLabel(q)}</div>
        <QuizQuestion key={`${step.id}-${q.n}`} q={q} file={s.file} onAsk={onAsk && ((text, meta) => onAsk(text, { ...meta, topicSession: true }))} busy={busy} onAnswer={answered} onNext={next}
          nextLabel={!last ? 'Next' : after ? { lesson: 'To the lesson', questions: 'To the questions', again: 'The missed ones once more' }[after.id] : 'Finish'} />
        {s.lesson && step.id !== 'review' && <details className="topic-peek"><summary className="muted small">Look at the lesson</summary><Markdown source={s.lesson} className="topic-lesson" /></details>}
      </>}
    </div>
  )
}
