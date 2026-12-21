import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowRight, Check, Eye, GraduationCap, Loader2, Play, Plus, RotateCcw, SkipForward, Target, Timer, X, Zap } from 'lucide-react'
import { api, apiRetry, setBusy } from '../api'
import Markdown from '../components/Markdown'
import { Enjoyment } from '../components/StudyLog'
import { Segmented, useToast } from '../components/ui'
import { COUNT_LABEL, LETTERS, MARKS, STATE_LABEL, clock, letterForKey, pickSession, questionNumber, quizRound, tutorQuestion } from '../practice'
import { KIND_LABEL } from '../workspace'

const TABS = [
  { id: 'due', label: 'Due now', icon: Target },
  { id: 'quiz', label: 'Quiz', icon: Zap },
  { id: 'exam', label: 'Timed exam', icon: Timer },
  { id: 'add', label: 'Add a question', icon: Plus },
]
const post = (path, body = {}) => api(path, { method: 'POST', body })

/** Runs one request at a time and shows its error. Returns undefined when it failed. */
function useRun() {
  const toast = useToast()
  const [busy, setRunning] = useState(false)
  const run = async (fn) => {
    setRunning(true)
    try { return await fn() } catch (e) { toast({ kind: 'error', text: e.message }) } finally { setRunning(false) }
  }
  return [busy, run]
}

/** Measures a session and logs it once: when it ends, or when the page is left in the middle. */
function useSession(kind, task) {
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

function Report({ entry, missed = [], children, onClose }) {
  const [, run] = useRun()
  const [e, setE] = useState(entry)
  const [minutes, setMinutes] = useState(entry.minutes)
  const patch = (body) => run(async () => setE(await api(`/api/practice/log/${e.id}`, { method: 'PATCH', body })))
  return (
    <div className="card stack practice-card">
      <h2><Check size={19} className="ok" /> Session report</h2>
      <div className="chips">
        {Object.entries(e.counts).map(([k, n]) => <span key={k} className={`tag count-${k}`}><b>{n}</b> {COUNT_LABEL[k]}</span>)}
      </div>
      {missed.length > 0 && <div className="small"><b>To retry:</b> {missed.map((m, i) => <span key={i}>{i > 0 && ', '}<Markdown source={m} className="inline-md" /></span>)}</div>}
      <label className="row small"><span>Measured time, correct it if you took a break:</span>
        <input type="number" className="short" min="0.1" max="720" step="any" value={minutes} onChange={(ev) => setMinutes(ev.target.value)}
          onBlur={() => Number(minutes) > 0 && Number(minutes) !== e.minutes && patch({ minutes: Number(minutes) })} /> min</label>
      <div className="row small"><span>Enjoyed it? (optional)</span><Enjoyment value={e.enjoyment} onChange={(enjoyment) => patch({ enjoyment })} /></div>
      <div className="row">{children}<button className="btn primary" onClick={onClose}>Done</button></div>
    </div>
  )
}

const Head = ({ item }) => (
  <div className="ws-practice-head">
    <span className={`ws-kind k-${item.kind}`}>{KIND_LABEL[item.kind] || item.kind}</span>
    <Markdown source={item.skill} className="inline-md" />
    {item.state && <span className={`tag state-${item.state}`}>{STATE_LABEL[item.state]}</span>}
  </div>
)

function MarkButtons({ busy, onMark }) {
  return <div className="row practice-marks">{MARKS.map((m) => <button key={m.id} className={`btn small mark-${m.id}`} disabled={busy} onClick={() => onMark(m.id)}>{m.label}</button>)}</div>
}

/* ================= Due questions ================= */
function DueSession({ items, onEnd }) {
  const [busy, run] = useRun()
  const session = useSession('practice', 'Mixed practice across chats')
  const [queue, setQueue] = useState(items)
  const [i, setI] = useState(0)
  const [text, setText] = useState(items[0].draft)
  const [answer, setAnswer] = useState(null)
  const missed = useRef([])
  const item = queue[i]

  const advance = async (q) => {
    if (i + 1 < q.length) { setQueue(q); setI(i + 1); setText(q[i + 1].draft); setAnswer(null); return }
    onEnd(await session.save(), missed.current)
  }
  const reveal = () => run(async () => setAnswer((await post('/api/practice/reveal', { key: item.key, text })).answer))
  const mark = (result) => run(async () => {
    await post('/api/practice/result', { key: item.key, result, text })
    session.count(result)
    const again = result === 'missed' && !item.again
    if (again) missed.current.push(item.skill)
    await advance(again ? [...queue, { ...item, again: true, draft: '', state: 'retry', why: 'Missed a moment ago: one more try' }] : queue)
  })
  const skip = () => run(async () => { await post('/api/practice/skip', { key: item.key }); await advance(queue) })

  return (
    <div className="card stack practice-card">
      <div className="row between small muted"><span>Question {i + 1} of {queue.length}</span><button className="link" disabled={busy} onClick={() => run(async () => onEnd(await session.save(), missed.current))}>End session</button></div>
      <Head item={item} />
      <div className="practice-why small">{item.why}{item.chat && <> · <a href={`#/chat/${item.chat}`}>{item.title}</a></>}{item.source && <> · {item.source}</>}</div>
      <Markdown source={item.prompt} />
      <textarea rows={4} value={text} disabled={busy} aria-label="Your answer" placeholder="Your answer (optional). Trying before you look is what makes it stick."
        onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && answer == null) { e.preventDefault(); reveal() } }} />
      {answer == null ? (
        <div className="row">
          <button className="btn primary" onClick={reveal} disabled={busy}>{busy ? <Loader2 size={15} className="spin" /> : <Eye size={15} />} Show answer</button>
          <button className="btn ghost" onClick={skip} disabled={busy}><SkipForward size={15} /> Not today</button>
        </div>
      ) : (
        <div className="ws-answer"><Markdown source={answer} /><MarkButtons busy={busy} onMark={mark} /></div>
      )}
    </div>
  )
}

function Due({ data, reload, onAsk }) {
  const [busy, run] = useRun()
  const [minutes, setMinutes] = useState(10)
  const [running, setRunning] = useState(null)
  const [report, setReport] = useState(null)
  const picked = pickSession(data.items, minutes)
  const end = (entry, missed) => { setRunning(null); setReport(entry && { entry, missed }); reload() }
  if (running) return <DueSession items={running} onEnd={end} />
  if (report) return <Report {...report} onClose={() => { setReport(null); reload() }} />
  const due = data.items.filter((x) => x.due)
  const rest = data.items.filter((x) => !x.due)
  const list = (items) => items.map((x) => (
    <div key={x.key} className="practice-row">
      <div className="grow"><Head item={x} /><div className="muted small">{x.why}{!x.due && `, next on ${x.due_on}`}{x.title && ` · ${x.course || x.title}`}</div></div>
      <button className="btn small ghost" onClick={() => setRunning([x])} aria-label={`Practise ${x.skill}`}><Play size={13} /></button>
      <button className="btn small ghost" disabled={busy} title="Remove this question" aria-label={`Remove ${x.skill}`} onClick={() => run(async () => { await post('/api/practice/remove', { key: x.key }); reload() })}><X size={13} /></button>
    </div>
  ))
  return (
    <div className="stack">
      <div className="card practice-start">
        <div className="grow">
          <h2>{due.length ? `${due.length} question${due.length > 1 ? 's' : ''} due` : 'Nothing is due'}</h2>
          <div className="muted small">{due.length ? 'From all your chats: mistakes first, then what has waited longest.' : data.items.length ? 'Come back tomorrow, or add your own question.' : 'Add a question of your own or ask the tutor to help you start one.'}</div>
        </div>
        {due.length > 0 && <>
          <Segmented small options={[{ value: 5, label: '5 min' }, { value: 10, label: '10 min' }]} value={minutes} onChange={setMinutes} />
          <button className="btn primary" onClick={() => setRunning(picked)}><Play size={15} /> Start {picked.length}</button>
        </>}
      </div>
      {data.items.length === 0 && <div className="row">
        <button className="btn" onClick={() => { window.location.hash = '/practice/add' }}><Plus size={14} /> Add a question</button>
        <button className="btn ghost" onClick={() => onAsk?.('Help me make a practice question from something I am learning. Ask what topic or task I want to work on.')}>Ask the tutor</button>
      </div>}
      <div>{list(due)}</div>
      {rest.length > 0 && <details><summary className="muted small">{rest.length} not due yet</summary>{list(rest)}</details>}
    </div>
  )
}

/* ================= Multiple-choice quiz ================= */
function Options({ q, choice, answer, onPick, disabled }) {
  return (
    <div className="quiz-options">
      {q.options.map((text, i) => {
        const l = LETTERS[i]
        const tone = answer ? (l === answer ? 'right' : l === choice ? 'wrong' : '') : l === choice ? 'chosen' : ''
        return <button key={l} className={`quiz-option ${tone}`} aria-pressed={choice === l} disabled={disabled} onClick={() => onPick(l)}><b>{l}</b><span>{text}</span></button>
      })}
    </div>
  )
}

function QuizSession({ questions, file, onEnd, onAsk }) {
  const [busy, run] = useRun()
  const session = useSession('quiz', `Quiz round, from question ${questions[0].n}`)
  const [i, setI] = useState(0)
  const [choice, setChoice] = useState(null)
  const [result, setResult] = useState(null)
  const missed = useRef([])
  const q = questions[i]
  const pick = (l) => {
    if (choice) return
    setChoice(l)
    run(async () => {
      const r = await post('/api/quiz/answer', { n: q.n, choice: l, file })
      session.count(r.correct ? 'correct' : 'wrong')
      if (!r.correct) missed.current.push(`Q${q.n}`)
      setResult(r)
      return true
    }).then((ok) => { if (!ok) setChoice(null) })
  }
  const end = () => run(async () => onEnd(await session.save(), missed.current))
  const next = () => { if (i + 1 < questions.length) { setI(i + 1); setChoice(null); setResult(null) } else end() }
  const pickRef = useRef(pick)
  pickRef.current = pick
  useEffect(() => {
    const k = (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return
      const letter = letterForKey(e.key, q.options.length)
      if (letter) pickRef.current(letter)
    }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [q])
  return (
    <div className="card stack practice-card">
      <div className="row between small muted"><span>{i + 1} of {questions.length} · Q{q.n}{q.id && ` · id ${q.id}`} · PDF page {q.page}</span><button className="link" disabled={busy} onClick={end}>End round</button></div>
      <p className="quiz-text">{q.text}</p>
      <Options q={q} choice={choice} answer={result?.answer} onPick={pick} disabled={!!choice} />
      {result?.note && <p className="small"><b>Study note · </b>{result.note}</p>}
      {result ? (
        <div className="row">
          <b className={result.correct ? 'ok' : 'bad-text'}>{result.correct ? 'Matches the key' : `Answer key · ${result.answer}`}</b>
          <span className="grow" />
          <button className="btn ghost" onClick={() => onAsk(tutorQuestion(q, choice, result.answer), { title: `Quiz Q${q.n}` })}><GraduationCap size={15} /> Ask the tutor why</button>
          <button key={q.n} className="btn primary" autoFocus disabled={busy} onClick={next}>{i + 1 < questions.length ? 'Next' : 'Finish'} <ArrowRight size={15} /></button>
        </div>
      ) : <div className="muted tiny">Press A–{LETTERS[q.options.length - 1]} to answer, then Enter for the next one.</div>}
    </div>
  )
}

function BankChoice({ files, current, busy, onPick }) {
  return (
    <div className="chips" role="group" aria-label="Question bank">
      {files.map((f) => <button key={f} className={`chip bank-file ${f === current ? 'sel' : ''}`} aria-pressed={f === current} disabled={busy || f === current} onClick={() => onPick(f)}>{f}</button>)}
    </div>
  )
}

function Quiz({ onAsk }) {
  const toast = useToast()
  const [busy, run] = useRun()
  const [bank, setBank] = useState(null)
  const [start, setStart] = useState('')
  const [size, setSize] = useState(10)
  const [round, setRound] = useState(null)
  const [report, setReport] = useState(null)
  const show = useCallback((b) => { setBank(b); if (b.available) setStart(`Q${b.next}`) }, [])
  const load = useCallback(() => apiRetry('/api/quiz').then(show).catch((e) => setBank({ available: false, reason: e.message })), [show])
  useEffect(() => { load() }, [load])
  if (!bank) return <p className="muted">Reading the quiz file…</p>
  const files = bank.candidates || []
  const choice = <BankChoice files={files} current={bank.path} busy={busy} onPick={(file) => run(async () => show(await post('/api/quiz/select', { file })))} />
  if (!bank.available) return <div className="card stack practice-card"><div>{bank.reason}</div>{files.length > 0 && choice}</div>
  const begin = (opts) => {
    const questions = quizRound(bank, { size, ...opts })
    if (!questions.length) { toast({ kind: 'error', text: 'There is no question from that number on.' }); return }
    setReport(null); setRound(questions)
  }
  const from = questionNumber(start)
  const end = (entry, missed) => { setRound(null); setReport(entry && { entry, missed }); load() }
  if (round) return <QuizSession key={round[0].n} questions={round} file={bank.path} onEnd={end} onAsk={onAsk} />
  const retry = bank.missed.length > 0 && <button className="btn" onClick={() => begin({ mistakes: true })}><RotateCcw size={15} /> Retry mistakes ({bank.missed.length})</button>
  if (report) return <Report {...report} onClose={() => setReport(null)}>{retry}</Report>
  return (
    <div className="card stack practice-card">
      <div><h2>Rapid round</h2><div className="muted small">{bank.questions.length} questions from {bank.file}, {bank.answered} answered so far. Scored at once against its answer key.</div></div>
      <form className="row practice-form" onSubmit={(e) => { e.preventDefault(); if (from) begin({ from }) }}>
        <label className="row small">Start at <input className="short" value={start} onChange={(e) => setStart(e.target.value)} placeholder="Q30" aria-label="First question" /></label>
        <Segmented small options={[10, 20, 40].map((n) => ({ value: n, label: `${n}` }))} value={size} onChange={setSize} />
        <button className="btn primary" disabled={!from}><Play size={15} /> Start</button>
        {retry}
      </form>
      {bank.skipped.length > 0 && <div className="muted tiny">Not used, because they could not be read safely from the PDF: {bank.skipped.map((n) => `Q${n}`).join(', ')}.</div>}
      {files.some((f) => f !== bank.path) && <details><summary className="muted small">Use another question bank</summary>{choice}</details>}
    </div>
  )
}

/* ================= Timed exam ================= */
function ExamRunning({ exam, onExam }) {
  const [busy, run] = useRun()
  const [answers, setAnswers] = useState(() => Object.fromEntries(exam.items.map((x) => [x.key, x.text])))
  const [left, setLeft] = useState(exam.ends - Date.now() / 1000)
  const latest = useRef(answers)
  latest.current = answers
  const sent = useRef(false)
  const finish = () => run(async () => {
    sent.current = true
    try { onExam(await post('/api/practice/exam/finish', { answers: latest.current })) } catch (e) { sent.current = false; throw e }
  })
  const finishRef = useRef(finish)
  finishRef.current = finish
  useEffect(() => {
    setBusy(true)
    const t = setInterval(() => {
      const s = exam.ends - Date.now() / 1000
      setLeft(s)
      if (s <= 0 && !sent.current) finishRef.current()
    }, 500)
    return () => { clearInterval(t); setBusy(false) }
  }, [exam.ends])
  // a save that fails is not shown: everything is handed in again at the end
  const save = (patch = {}) => api('/api/practice/exam', { method: 'PATCH', body: { answers: { ...latest.current, ...patch } } }).catch(() => {})
  const set = (key, v) => setAnswers((a) => ({ ...a, [key]: v }))
  const answered = Object.values(answers).filter((v) => v.trim()).length
  return (
    <div className="stack">
      <div className="card exam-bar">
        <span className={`exam-clock ${left < 60 ? 'bad-text' : ''}`} role="timer"><Timer size={17} /> {clock(left)}</span>
        <span className="muted small grow">{answered} of {exam.items.length} answered. Answers stay hidden until you finish.</span>
        <button className="btn primary" disabled={busy} onClick={finish}>Finish exam</button>
      </div>
      {exam.items.map((x, i) => (
        <div key={x.key} className="card stack practice-card">
          <b className="small muted">Question {i + 1}</b>
          {x.question ? <>
            <p className="quiz-text">{x.question.text}</p>
            <Options q={x.question} choice={answers[x.key]} onPick={(l) => { set(x.key, l); save({ [x.key]: l }) }} />
          </> : <>
            <Markdown source={x.prompt} />
            <textarea rows={5} value={answers[x.key]} aria-label={`Answer to question ${i + 1}`} onChange={(e) => set(x.key, e.target.value)} onBlur={() => save()} />
          </>}
        </div>
      ))}
    </div>
  )
}

function ExamReview({ exam, onExam, onClosed }) {
  const [busy, run] = useRun()
  const open = exam.items.filter((x) => !x.mark).length
  return (
    <div className="stack">
      <div className="card exam-bar">
        <span className="grow"><b>Exam finished.</b> <span className="muted small">{open ? `Compare and mark ${open} answer${open > 1 ? 's' : ''}.` : 'Everything is marked.'}</span></span>
        <button className="btn primary" disabled={busy} onClick={() => run(async () => onClosed(await post('/api/practice/exam/close')))}>See the report</button>
      </div>
      {exam.items.map((x, i) => (
        <div key={x.key} className="card stack practice-card">
          <div className="row between"><b className="small muted">Question {i + 1}</b>{x.mark && <span className={`tag count-${x.mark}`}>{x.question ? { independent: 'correct', missed: 'wrong' }[x.mark] || 'blank' : COUNT_LABEL[x.mark]}</span>}</div>
          {x.question ? <>
            <p className="quiz-text">{x.question.text}</p>
            <Options q={x.question} choice={x.text} answer={x.answer} onPick={() => {}} disabled />
          </> : <>
            <Markdown source={x.prompt} />
            <div className="exam-mine"><span className="muted tiny">Your answer</span><p>{x.text || '(blank)'}</p></div>
            <div className="ws-answer">
              <Markdown source={x.answer || 'You saved no answer for this question. Check it against your source.'} />
              {!x.mark && <MarkButtons busy={busy} onMark={(result) => run(async () => onExam(await post('/api/practice/exam/mark', { key: x.key, result })))} />}
            </div>
          </>}
        </div>
      ))}
    </div>
  )
}

function Exam({ data, reload }) {
  const [busy, run] = useRun()
  const [exam, setExam] = useState(data.exam)
  const [report, setReport] = useState(null)
  const [minutes, setMinutes] = useState(20)
  const [source, setSource] = useState('practice')
  if (report) return <Report entry={report} onClose={() => { setReport(null); reload() }} />
  if (exam?.finished) return <ExamReview exam={exam} onExam={setExam} onClosed={(entry) => { setExam(null); setReport(entry) }} />
  if (exam) return <ExamRunning key={exam.id} exam={exam} onExam={setExam} />
  return (
    <div className="card stack practice-card">
      <div><h2>Timed exam</h2><div className="muted small">No answers and no hints until you finish or the time runs out. Then you compare, mark, and get a report.</div></div>
      <Segmented options={[{ value: 'practice', label: 'My practice questions' }, { value: 'quiz', label: 'Multiple-choice quiz' }]} value={source} onChange={setSource} />
      <div className="row practice-form">
        <Segmented options={[10, 20, 45, 90].map((m) => ({ value: m, label: `${m} min` }))} value={minutes} onChange={setMinutes} />
        <button className="btn primary" disabled={busy} onClick={() => run(async () => setExam(await post('/api/practice/exam', { minutes, source })))}><Play size={15} /> Start the clock</button>
      </div>
    </div>
  )
}

/* ================= Own question ================= */
function AddQuestion({ onAdded }) {
  const toast = useToast()
  const [busy, run] = useRun()
  const [f, setF] = useState({ skill: '', kind: 'apply', prompt: '', answer: '' })
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))
  const save = (e) => {
    e.preventDefault()
    run(async () => { await post('/api/practice/custom', f); toast({ kind: 'success', text: 'Added to your practice.' }); onAdded() })
  }
  return (
    <form className="card stack practice-card" onSubmit={save}>
      <label className="field"><span>Question</span><textarea rows={4} value={f.prompt} onChange={set('prompt')} placeholder="Markdown and $math$ work here." /></label>
      <label className="field"><span>Answer (hidden until you ask for it)</span><textarea rows={4} value={f.answer} onChange={set('answer')} /></label>
      <label className="field"><span>Skill name (optional)</span><input value={f.skill} maxLength={120} onChange={set('skill')} /></label>
      <Segmented small options={Object.entries(KIND_LABEL).map(([value, label]) => ({ value, label }))} value={f.kind} onChange={(kind) => setF((x) => ({ ...x, kind }))} />
      <div><button className="btn primary" disabled={busy || !f.prompt.trim()}><Plus size={15} /> Add question</button></div>
    </form>
  )
}

export default function PracticeView({ tab, onAsk }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const load = useCallback(() => apiRetry('/api/practice').then((d) => { setData(d); setError('') }).catch((e) => setError(e.message)), [])
  // a tab never opens with the previous tab's data: an old copy of a running exam would hand in old answers
  useEffect(() => { setData(null); load() }, [load, tab])
  const current = TABS.some((t) => t.id === tab) ? tab : data?.exam ? 'exam' : 'due'
  const go = (id) => { if (id !== current) window.location.hash = `/practice/${id}` }
  return (
    <div className="plan practice">
      <header className="page-head"><div><div className="eyebrow">Practice</div><h1>Short practice, from your own work</h1></div></header>
      <div className="tabs">
        {TABS.map((t) => <button key={t.id} className={current === t.id ? 'on' : ''} onClick={() => go(t.id)}><t.icon size={15} /> {t.label}</button>)}
      </div>
      {error && <div className="callout">{error} <button className="link" onClick={load}>Try again</button></div>}
      {!data ? !error && <p className="muted">Loading…</p> : <>
        {current === 'due' && <Due data={data} reload={load} onAsk={onAsk} />}
        {current === 'quiz' && <Quiz onAsk={onAsk} />}
        {current === 'exam' && <Exam data={data} reload={load} />}
        {current === 'add' && <AddQuestion onAdded={() => go('due')} />}
      </>}
    </div>
  )
}
