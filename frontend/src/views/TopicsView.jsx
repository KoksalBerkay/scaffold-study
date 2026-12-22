import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowRight, Calculator, Check, Play, RotateCcw, Timer } from 'lucide-react'
import { apiRetry } from '../api'
import Markdown from '../components/Markdown'
import { QuizQuestion, questionLabel } from '../components/QuizQuestion'
import { Report, post, useRun, useSession } from '../components/session'
import { sessionSteps, topicStatus } from '../practice'

const STEP = { review: 'Repeat', lesson: 'Lesson', questions: 'Questions', again: 'Once more' }
const open = (id) => { window.location.hash = id === 'exam' ? '/practice/exam/quiz' : `/practice/topics/${id}` }

/** `topic`: a topic id, "review", or nothing for the overview. */
export default function Topics({ topic, onAsk }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [report, setReport] = useState(null)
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
  return <Session s={data} onAsk={onAsk} onEnd={(entry, missed) => (entry ? setReport({ entry, missed }) : close())} />
}

function Overview({ data }) {
  const ready = data.topics.filter((t) => t.ready).length
  const next = data.topics.find((t) => t.id === data.next)
  const title = next ? next.title : data.next === 'review' ? 'Repeat what is due' : 'A timed exam round'
  return (
    <div className="stack">
      <div className="card practice-start">
        <div className="grow">
          <div className="muted small">{data.course} · {ready} of {data.topics.length} topics ready{data.due > 0 && ` · ${data.due} older question${data.due > 1 ? 's' : ''} to repeat`}</div>
          <h2>{title}</h2>
          {next && <div className="muted small">{topicStatus(next)} · about {next.minutes} min</div>}
        </div>
        <button className="btn primary" autoFocus onClick={() => open(data.next)}><Play size={15} /> Continue</button>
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

function Session({ s, onEnd, onAsk }) {
  const [busy, run] = useRun()
  const session = useSession('quiz', `${s.course}: ${s.title}`)
  const [again, setAgain] = useState([]) // missed or guessed in this session: asked once more at the end
  const [at, setAt] = useState({ step: 0, i: 0 })
  const missed = useRef([])
  const top = useRef(null)
  const steps = sessionSteps(s, again)
  const step = steps[at.step]
  const q = step.questions?.[at.i]
  useEffect(() => { top.current?.scrollIntoView({ block: 'nearest' }) }, [at])

  const end = () => run(async () => onEnd(await session.save(), missed.current))
  const next = () => {
    if (step.questions && at.i + 1 < step.questions.length) setAt({ ...at, i: at.i + 1 })
    else if (at.step + 1 < steps.length) setAt({ step: at.step + 1, i: 0 })
    else end()
  }
  const answered = (r) => {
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
        <QuizQuestion key={`${step.id}-${q.n}`} q={q} file={s.file} onAsk={onAsk} busy={busy} onAnswer={answered} onNext={next}
          nextLabel={!last ? 'Next' : after ? { lesson: 'To the lesson', questions: 'To the questions', again: 'The missed ones once more' }[after.id] : 'Finish'} />
        {s.lesson && step.id !== 'review' && <details className="topic-peek"><summary className="muted small">Look at the lesson</summary><Markdown source={s.lesson} className="topic-lesson" /></details>}
      </>}
    </div>
  )
}
