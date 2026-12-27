import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowRight, BookOpen, Check, Eye, FileWarning, LifeBuoy, Loader2, MessageSquareText, Pencil, Play, Plus, RotateCcw, Send, SkipForward, Target, Timer, Undo2, X, Zap } from 'lucide-react'
import { api, apiRetry, setBusy } from '../api'
import Markdown from '../components/Markdown'
import AnswerBox, { Stopwatch } from '../components/AnswerBox'
import { ChoiceButtons, Options, QuizQuestion, Solution, questionLabel } from '../components/QuizQuestion'
import { Report, post, useDraft, usePlanDays, useRun, useSession } from '../components/session'
import { Segmented, useToast } from '../components/ui'
import { COUNT_LABEL, LONG, MARKS, MISTAKE_LABEL, STATE_LABEL, VERDICT_LABEL, clock, mistakesByCourse, noteText, openPapers, pickSession, practiceRoute, splitChoice, withChoice, questionNumber, quizRound } from '../practice'
import { iso, onPaper, pageTasks, plannedItems, splitStart } from '../today'
import { KIND_LABEL } from '../workspace'
import TutorPanel from '../components/TutorPanel'
import Topics from './TopicsView'

const TABS = [
  { id: 'due', label: 'Due now', icon: Target },
  { id: 'mistakes', label: 'Exam mistakes', icon: FileWarning },
  { id: 'topics', label: 'Topics', icon: BookOpen },
  { id: 'quiz', label: 'Quiz', icon: Zap },
  { id: 'exam', label: 'Timed exam', icon: Timer },
  { id: 'add', label: 'Add a question', icon: Plus },
]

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

const Images = ({ urls, label }) => (urls?.length ? <div className="practice-images">{urls.map((u, i) => <a key={u} href={u} target="_blank" rel="noreferrer"><img src={u} alt={`${label} ${i + 1}`} /></a>)}</div> : null)

const Answer = ({ answer }) => <>
  {answer.answer && <Markdown source={answer.answer} />}
  <Images urls={answer.answer_images} label="Answer" />
  {answer.comment && <p className="small"><b>The examiner's comment · </b>{answer.comment}</p>}
</>

/* ================= Questions alone, marked by the tutor ================= */
/** What the marking added to the student's past-exam note, with a way back. */
function NoteUpdate({ note, setNote, itemKey, busy, run }) {
  if (!note) return null
  const call = (path) => run(async () => setNote((await post(path, { key: itemKey })).note))
  const failed = note.status === 'error'
  return (
    <div className={`note-update small ${failed ? 'failed' : ''}`} role="status">
      <BookOpen size={15} />
      <span className="grow">{failed ? <><b>Not saved to your notes.</b> {note.message}</> : <>{noteText(note)} {note.where && <span className="muted">{note.path.split('/').pop().replace(/\.md$/, '')}, {note.where}</span>}{note.message && <><br /><b>{note.message}</b></>}</>}</span>
      {note.can_undo && <button className="link" disabled={busy} onClick={() => call('/api/practice/note/undo')}><Undo2 size={13} /> Undo</button>}
      {(failed || note.status === 'undone') && <button className="link" disabled={busy} onClick={() => call('/api/practice/note')}>{failed ? 'Try again' : 'Add it again'}</button>}
    </div>
  )
}

const Parts = ({ parts, mistake }) => <>
  {parts.map((p, i) => <span key={i} className={`tag ${p.ok ? 'count-correct' : 'count-wrong'}`}>{p.ok ? <Check size={11} /> : <X size={11} />} {p.part}</span>)}
  {mistake && <span className="tag">{MISTAKE_LABEL[mistake]}</span>}
</>

/** The tutor's feedback on earlier attempts. It gives the solution away, so it opens only when asked for. */
function Earlier({ itemKey }) {
  const [list, setList] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => { api(`/api/practice/feedback?key=${encodeURIComponent(itemKey)}`).then(setList).catch((e) => setError(e.message)) }, [itemKey])
  if (error) return <div className="callout">{error}</div>
  return <div className="stack practice-earlier">{(list || []).map((a) => (
    <div key={a.ts} className="ws-answer">
      <div className="row"><b>{new Date(a.ts * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}: {VERDICT_LABEL[a.verdict]}</b><Parts parts={a.parts} mistake={a.mistake} /></div>
      <Markdown source={a.feedback} />
      {a.text && <details><summary className="muted small">Your answer</summary><pre className="practice-mine">{a.text}</pre></details>}
    </div>
  ))}</div>
}

function MistakeRow({ item, onTry }) {
  const [open, setOpen] = useState(false)
  return <>
    <div className="practice-row">
      <div className="grow"><Head item={item} /><div className="muted small">{item.source && `${item.source} · `}{item.minutes} min · {item.why}</div></div>
      {item.feedback && <button className="btn small ghost" aria-expanded={open} title="The tutor's feedback on your last tries. It shows the solution." onClick={() => setOpen(!open)}><MessageSquareText size={13} /> Feedback</button>}
      <button className="btn small" onClick={onTry} aria-label={`Try ${item.skill}`}><Play size={13} /> Try</button>
    </div>
    {open && <Earlier itemKey={item.key} />}
  </>
}

/** `reading`: the student goes on with the answer and has this next to it, to look at or to close. */
function Marked({ marked, setMarked, itemKey, busy, run, reading }) {
  const [disagree, setDisagree] = useState(false)
  const correct = (result) => run(async () => { const r = await post('/api/practice/correct', { key: itemKey, result }); setMarked({ ...marked, result, note: r.note }); setDisagree(false) })
  if (reading) {
    return <details className="ws-answer" open><summary><b>The tutor's explanation</b> <span className="muted small">Close it to try from memory</span></summary><Markdown source={marked.feedback} /></details>
  }
  return (
    <div className="ws-answer stack">
      <div className="row">
        <b className={marked.verdict === 'correct' ? 'ok' : ''}>{VERDICT_LABEL[marked.verdict]}</b>
        <Parts parts={marked.parts} mistake={marked.mistake} />
      </div>
      <Markdown source={marked.feedback} />
      <NoteUpdate note={marked.note} setNote={(note) => setMarked({ ...marked, note })} itemKey={itemKey} busy={busy} run={run} />
      {(marked.answer || marked.answer_images) && <details><summary className="muted small">Saved answer</summary><Answer answer={marked} /></details>}
      {marked.verdict !== 'stuck' && (disagree ? <MarkButtons busy={busy} onMark={correct} />
        : <div className="muted small">Counted as: {COUNT_LABEL[marked.result]}. <button className="link" onClick={() => setDisagree(true)}>Change it</button></div>)}
    </div>
  )
}

/** The topic of the question from the student's notes. Open until they can solve it alone, and one click away after that. */
function Refresher({ item, onStart }) {
  const [open, setOpen] = useState(!['independent', 'retained'].includes(item.state) && !item.again)
  const [lesson, setLesson] = useState(null)
  const [error, setError] = useState('')
  const top = useRef(null)
  useEffect(() => { if (open && !lesson) api(`/api/practice/lesson?key=${encodeURIComponent(item.key)}`).then((l) => { setLesson(l); setError('') }).catch((e) => setError(e.message)) }, [open, lesson, item.key])
  const close = () => { setOpen(false); onStart(); requestAnimationFrame(() => top.current?.scrollIntoView({ block: 'start' })) }
  return (
    <div className="practice-lesson" ref={top}>
      <button className="link practice-lesson-head" aria-expanded={open} onClick={() => setOpen(!open)}><BookOpen size={15} /> <span className="grow">Refresh the topic first: <b>{item.lesson}</b></span> <span className="muted small">{open ? 'Hide' : 'Show'}</span></button>
      {open && (error ? <div className="callout">{error}</div> : !lesson ? <p className="muted small">Loading…</p> : <>
        <Markdown source={lesson.text.replace(/^##(?=\s)/gm, '###')} className="topic-lesson" />
        <div className="row"><button className="btn primary" onClick={close}>I'm ready for the question <ArrowRight size={15} /></button><span className="muted small">You can open this again at any time.</span></div>
      </>)}
    </div>
  )
}

/** `place`: { at, of } when this question is one of several that run one after the other. onEnd gets `stopped` when the student ended it early. */
function DueSession({ items, onEnd, onAsk, place, link }) {
  const toast = useToast()
  const [busy, run] = useRun()
  const session = useSession('practice', items.length === 1 ? items[0].source || items[0].skill : 'Mixed practice', { link })
  const [queue, setQueue] = useState(items)
  const [i, setI] = useState(0)
  const [started, setStarted] = useState(Date.now)
  const [text, setText] = useState(items[0].draft)
  const [atts, setAtts] = useState([])
  const [marked, setMarked] = useState(null) // the tutor's marking
  const [answer, setAnswer] = useState(null) // the saved answer, when the tutor could not mark
  const [failed, setFailed] = useState(false)
  const [marking, setMarking] = useState('')
  const [working, setWorking] = useState(false) // going on with an answer the tutor already explained
  const [tutor, setTutor] = useState(false) // the chat beside this question. It opens once the answer was handed in
  const missed = useRef([])
  const counted = useRef(null) // the result this question has in the session, so finishing it does not count it twice
  const card = useRef(null)
  const item = queue[i]
  const drafts = useDraft(item.key)
  const type = (v) => { setText(v); drafts.change(v) }
  const tally = (result) => { if (result !== counted.current) { session.count(result, counted.current); counted.current = result } }

  const advance = async (q) => {
    if (i + 1 < q.length) {
      setQueue(q); setI(i + 1); setText(q[i + 1].draft); setAtts([]); setMarked(null); setAnswer(null); setFailed(false); setWorking(false); setTutor(false); setStarted(Date.now())
      counted.current = null
      return
    }
    onEnd(await session.save(), missed.current)
  }
  const next = async (result) => {
    const again = result === 'missed' && !item.again
    if (again) missed.current.push(item.skill)
    await advance(again && item.minutes < LONG ? [...queue, { ...item, again: true, draft: '', go_on: false, state: 'retry', why: 'Missed a moment ago: one more try' }] : queue)
  }
  const check = (stuck) => {
    setMarking(stuck ? 'stuck' : 'check')
    run(async () => {
      await drafts.drop()
      const m = await post('/api/practice/check', { key: item.key, text, stuck, helped: working, attachments: atts })
      tally(m.result); setMarked(m); setWorking(false); setFailed(false)
      return true
    })
      .then((ok) => { setMarking(''); if (!ok) setFailed(true) })
  }
  const goOn = () => {
    setWorking(true)
    requestAnimationFrame(() => { const box = card.current?.querySelector('.answer-box textarea'); box?.focus(); box?.scrollIntoView({ block: 'center' }) })
  }
  // the page was closed or reloaded after the explanation: take the attempt up again
  const resume = () => run(async () => {
    const [last] = await api(`/api/practice/feedback?key=${encodeURIComponent(item.key)}`)
    if (!text.trim()) setText(last.text)
    setMarked(last)
    goOn()
  })
  // text typed after an explanation is always finished with it, so it never counts as solved alone
  useEffect(() => { if (item.go_on && item.draft) resume() }, [i]) // eslint-disable-line
  const reveal = () => run(async () => { await drafts.drop(); setAnswer(await post('/api/practice/reveal', { key: item.key, text })) })
  const markSelf = (result) => run(async () => {
    const { note } = await post('/api/practice/result', { key: item.key, result, text })
    if (note) toast(note.status === 'error' ? { kind: 'error', text: `Not saved to your notes. ${note.message}`, timeout: 12000 } : { kind: 'success', text: noteText(note) })
    tally(result)
    await next(result)
  })
  const skip = () => run(async () => { await drafts.flush(); await post('/api/practice/skip', { key: item.key }); await advance(queue) })
  const empty = !text.trim() && !atts.length
  const closed = (!!marked && !working) || !!answer
  const { choice, work } = splitChoice(text, item.options)
  const end = () => run(async () => { await drafts.flush(); onEnd(await session.save(), missed.current, true) })
  const askTutor = <button className={`btn ${tutor ? '' : 'ghost'}`} aria-expanded={tutor} onClick={() => setTutor(!tutor)}><MessageSquareText size={15} /> {tutor ? 'Close the tutor' : 'Ask the tutor about it'}</button>
  const nextLabel = i + 1 < queue.length || (place && place.at + 1 < place.of) ? 'Next question' : 'Finish'
  const unfinished = marked && marked.verdict !== 'correct' && marked.result !== 'independent'

  return (
    <div className={tutor ? 'with-tutor' : ''}>
    <div className="card stack practice-card" ref={card}>
      <div className="row between small muted">
        <span className="row"><span>Question {place ? place.at + 1 : i + 1} of {place ? place.of : queue.length}</span>{!closed && <Stopwatch key={i} started={started} hint={`of about ${item.minutes} min`} />}</span>
        <button className="link" disabled={busy} onClick={end}>{place ? 'Save and stop' : 'End session'}</button>
      </div>
      <Head item={item} />
      <div className="practice-why small">{item.why}{item.chat && <> · <a href={`#/chat/${item.chat}`}>{item.title}</a></>}{item.source && <> · {item.source}</>}</div>
      {item.lesson && <Refresher key={i} item={item} onStart={() => !closed && setStarted(Date.now())} />}
      <Markdown source={item.prompt} />
      <Images urls={item.images} label="Question" />
      {item.options && <ChoiceButtons item={item} text={text} setText={type} disabled={busy || closed} />}
      {item.go_on && !marked && !answer && <div className="callout row"><span className="grow">The tutor explained this one to you today. You can finish that answer, or try again without help.</span>
        <button className="btn small" disabled={busy} onClick={resume}><Pencil size={13} /> Continue my answer</button></div>}
      {/* the answer stays in sight while the explanation scrolls: typing would scroll the page back to a box out of sight */}
      <div className={`stack ${closed ? '' : 'practice-pin'}`}>
        <AnswerBox rows={item.minutes >= LONG && !item.options ? 10 : 4} text={work} setText={(w) => type(withChoice(w, choice, item.options))} atts={atts} setAtts={setAtts} disabled={busy || closed} onSubmit={() => !closed && !empty && !busy && check(false)}
          placeholder={item.options ? 'Your working, if you want it checked too. You can leave this empty.' : 'Your answer, every part of the question. Help stays closed until you hand it in.'} />
        {!closed && <div className="row">
          <button className="btn primary" onClick={() => check(false)} disabled={busy || empty}>{marking === 'check' ? <Loader2 size={15} className="spin" /> : <Send size={15} />} {marking === 'check' ? 'The tutor is marking' : working ? 'Hand in again' : 'Hand in'}</button>
          <button className="btn" onClick={() => check(true)} disabled={busy}>{marking === 'stuck' ? <Loader2 size={15} className="spin" /> : <LifeBuoy size={15} />} {marking === 'stuck' ? 'The tutor is explaining' : working ? "I'm still stuck" : "I'm stuck"}</button>
          {failed && <button className="btn" onClick={reveal} disabled={busy}><Eye size={15} /> Compare it yourself</button>}
          <span className="grow" />
          {working ? <button className="btn ghost" onClick={() => run(async () => { await drafts.flush(); await next(marked.result) })} disabled={busy}>{nextLabel} <ArrowRight size={15} /></button>
            : <button className="btn ghost" onClick={skip} disabled={busy}><SkipForward size={15} /> Not today</button>}
          {working && askTutor}
        </div>}
      </div>
      {marked && !working ? <>
        <Marked marked={marked} setMarked={(m) => { if (m.result !== marked.result) tally(m.result); setMarked(m) }} itemKey={item.key} busy={busy} run={run} />
        <div className="row">
          {unfinished && <button className="btn primary" disabled={busy} onClick={goOn}><Pencil size={15} /> Keep working on my answer</button>}
          <button className={`btn ${unfinished ? '' : 'primary'}`} autoFocus={!unfinished} disabled={busy} onClick={() => run(() => next(marked.result))}>{nextLabel} <ArrowRight size={15} /></button>
          {askTutor}</div>
      </> : answer ? <div className="ws-answer"><Answer answer={answer} /><MarkButtons busy={busy} onMark={markSelf} /></div> : working && <Marked marked={marked} reading />}
    </div>
    {tutor && <TutorPanel key={item.key} exercise={{ kind: 'practice', id: item.key }} title={`${item.source ? `${item.source}: ` : ''}${item.skill}`} course={item.course}
      asks={["I don't understand. Show me this step.", 'Where does my answer go wrong?', 'Explain the whole solution from the start.']} state={() => ({ work: text, photos: atts })} onClose={() => setTutor(false)} />}
    </div>
  )
}

/* ================= The questions of a plan task ================= */
/** Worked on today and not left in the middle, or put off for today. */
const handled = (x) => x.handled_today && !(x.go_on && x.draft)
const shortName = (x, paper) => { const [p, n] = x.source.split(/, (?=Q[^,]*$)/); return p === paper ? n : `${n}, ${p}` }

/** The planned questions one after the other. Each is its own session, so the log has the minutes of every question. */
function PlannedRun({ items, paper, link, onAsk, onEnd }) {
  const [i, setI] = useState(0)
  const entries = useRef([])
  const top = useRef(null)
  useEffect(() => { if (i) top.current?.scrollIntoView({ block: 'start' }) }, [i])
  return (
    <div className="stack" ref={top}>
      <div className="topic-steps small" aria-label="Planned questions">{items.map((x, k) => <span key={x.key} className={k === i ? 'on' : k < i ? 'past' : ''}>{shortName(x, paper)}</span>)}</div>
      <DueSession key={items[i].key} items={[items[i]]} place={{ at: i, of: items.length }} link={link} onAsk={onAsk} onEnd={(entry, _, stopped) => {
        if (entry) entries.current.push(entry)
        if (stopped || i + 1 === items.length) onEnd(entries.current)
        else setI(i + 1)
      }} />
    </div>
  )
}

function PlannedReport({ entries, left, onClose }) {
  const total = Math.round(entries.reduce((sum, e) => sum + e.minutes, 0))
  return (
    <div className="card stack practice-card">
      <h2><Check size={19} className="ok" /> {left ? 'Saved' : 'All planned questions are done'}</h2>
      <div>{entries.map((e) => (
        <div key={e.id} className="practice-row small"><span className="grow">{e.task}</span>
          {Object.keys(e.counts).map((k) => <span key={k} className={`tag count-${k}`}>{COUNT_LABEL[k]}</span>)}<span className="muted">{Math.round(e.minutes) || '<1'} min</span></div>))}</div>
      <div className="muted small">{total || '<1'} min in total. They are filled in when you mark the task in your plan.{left > 0 && ` ${left} planned question${left > 1 ? 's are' : ' is'} still open.`}</div>
      <div className="row"><a className="btn primary" href="#/plan">Back to my plan <ArrowRight size={15} /></a><button className="btn ghost" onClick={onClose}>See the questions</button></div>
    </div>
  )
}

/* ================= Mistakes from graded exams ================= */
/** `at`: { rest, start, line } from splitStart. `rest` is the paper or course a plan task names; `start` opens the task's questions at once. */
function Mistakes({ data, reload, at, onAsk }) {
  const only = at.rest
  const days = usePlanDays()
  const [running, setRunning] = useState(null)
  const [report, setReport] = useState(null)
  const [run, setRun] = useState(null) // the planned questions, while they are being worked on
  const [ran, setRan] = useState(null)
  const started = useRef(false)
  const planned = days ? plannedItems(pageTasks(days, iso(new Date()), onPaper(only), at), data.items) : []
  const left = planned.filter((x) => !handled(x))
  useEffect(() => {
    if (!days || !at.start || started.current) return
    started.current = true
    if (left.length) setRun(left)
  }, [days]) // eslint-disable-line
  if (!days) return <p className="muted">Loading…</p>
  if (run) return <PlannedRun items={run} paper={only} link={`#/practice/mistakes/${encodeURIComponent(only)}`} onAsk={onAsk} onEnd={(entries) => { setRun(null); if (entries.length) setRan(entries); reload() }} />
  if (ran) return <PlannedReport entries={ran} left={left.length} onClose={() => setRan(null)} />
  if (running) return <DueSession items={running} onAsk={onAsk} onEnd={(entry, missed) => { setRunning(null); setReport(entry && { entry, missed }); reload() }} />
  if (report) return <Report {...report} onClose={() => { setReport(null); reload() }} />
  const courses = Object.entries(mistakesByCourse(data.items.filter((x) => !planned.includes(x)), only))
  const papers = only ? [] : openPapers(data.items)
  return (
    <div className="stack">
      {planned.length > 0 && <div className="card planned-card">
        <div className="row between"><div><h2>Planned for today</h2><div className="muted small">{left.length ? `${left.length} of ${planned.length} open, in this order` : 'You worked on all of them today. They come back by themselves.'}</div></div>
          {left.length > 0 ? <button className="btn primary" onClick={() => setRun(left)}><Play size={15} /> {left.length < planned.length ? 'Continue' : 'Start'}</button> : <a className="btn" href="#/plan">Back to my plan</a>}</div>
        {planned.map((x) => <MistakeRow key={x.key} item={x} onTry={() => setRunning([x])} />)}
      </div>}
      {(!planned.length || courses.length > 0) && <div className="card practice-start"><div className="grow">
        <h2>{planned.length ? 'Other questions' : only ? `Questions from ${only}` : 'Questions that cost you points'}</h2>
        <div className="muted small">{courses.length ? 'Pick one, or follow your plan. After the first retry it comes back on its own until you can do it alone on a later day.'
          : 'Add a question you lost points on, with a photo of it, and tick “I lost points on this in an exam”.'}</div>
      </div>{only && <a className="btn" href="#/practice/mistakes">Show all</a>}{!courses.length && !only && <button className="btn" onClick={() => { window.location.hash = '/practice/add' }}><Plus size={14} /> Add one</button>}</div>}
      {courses.map(([course, items]) => (
        <details key={course} open={courses.length === 1}>
          <summary><b>{course}</b> <span className="muted small">{items.filter((x) => x.state === 'retained').length} of {items.length} retained</span></summary>
          {items.map((x) => <MistakeRow key={x.key} item={x} onTry={() => setRunning([x])} />)}
        </details>
      ))}
      {papers.length > 0 && <div>
        <b>More past papers</b> <span className="muted small">New questions, for when you have extra time. They are never due on their own.</span>
        {papers.map((p) => (
          <div key={p.course + p.name} className="practice-row">
            <div className="grow">{p.name}<div className="muted small">{p.course && `${p.course} · `}{p.left} question{p.left > 1 ? 's' : ''} not tried yet</div></div>
            <a className="btn small" href={`#/practice/mistakes/${encodeURIComponent(p.name)}`}>Open</a>
          </div>
        ))}
      </div>}
    </div>
  )
}

/* ================= Due questions ================= */
function Due({ data, reload, onAsk }) {
  const [busy, run] = useRun()
  const [minutes, setMinutes] = useState(10)
  const [running, setRunning] = useState(null)
  const [report, setReport] = useState(null)
  const picked = pickSession(data.items, minutes)
  const end = (entry, missed) => { setRunning(null); setReport(entry && { entry, missed }); reload() }
  if (running) return <DueSession items={running} onEnd={end} onAsk={onAsk} />
  if (report) return <Report {...report} onClose={() => { setReport(null); reload() }} />
  const due = data.items.filter((x) => x.due)
  const waiting = data.items.filter((x) => x.from_exam && x.state === 'new').length
  const rest = data.items.filter((x) => !x.due && !((x.from_exam || x.paper) && x.state === 'new'))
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
      {waiting > 0 && <a className="small" href="#/practice/mistakes">{waiting} question{waiting > 1 ? 's' : ''} from your graded exams</a>}
      {rest.length > 0 && <details><summary className="muted small">{rest.length} not due yet</summary>{list(rest)}</details>}
    </div>
  )
}

/* ================= Multiple-choice quiz ================= */
function QuizSession({ questions, file, onEnd, onAsk }) {
  const [busy, run] = useRun()
  const session = useSession('quiz', `Quiz round, from question ${questions[0].n}`)
  const [i, setI] = useState(0)
  const missed = useRef([])
  const q = questions[i]
  const end = () => run(async () => onEnd(await session.save(), missed.current))
  return (
    <div className="card stack practice-card">
      <div className="row between small muted"><span>{i + 1} of {questions.length} · {questionLabel(q)}</span><button className="link" disabled={busy} onClick={end}>End round</button></div>
      <QuizQuestion key={q.n} q={q} file={file} onAsk={onAsk} busy={busy} nextLabel={i + 1 < questions.length ? 'Next' : 'Finish'}
        onAnswer={(r) => { session.count(r); if (r !== 'correct') missed.current.push(`Q${q.n}`) }}
        onNext={() => (i + 1 < questions.length ? setI(i + 1) : end())} />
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

/** `from`: the question a plan task starts at. Its round opens at once. */
function Quiz({ onAsk, from: planned }) {
  const toast = useToast()
  const [busy, run] = useRun()
  const [bank, setBank] = useState(null)
  const [start, setStart] = useState('')
  const [size, setSize] = useState(15)
  const [round, setRound] = useState(null)
  const [report, setReport] = useState(null)
  const show = useCallback((b) => { setBank(b); if (b.available) setStart(`Q${b.next}`) }, [])
  const opened = useRef(null)
  useEffect(() => {
    if (!planned || !bank?.available || opened.current === planned) return
    opened.current = planned
    const questions = quizRound(bank, { from: planned, size: 15 })
    if (questions.length) { setReport(null); setRound(questions) }
  }, [planned, bank])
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
  if (round) return <QuizSession key={`${round[0].n}-${round.length}`} questions={round} file={bank.path} onEnd={end} onAsk={onAsk} />
  const retry = bank.missed.length > 0 && <button className="btn" onClick={() => begin({ mistakes: true })}><RotateCcw size={15} /> Retry mistakes ({bank.missed.length})</button>
  if (report) return <Report {...report} onClose={() => setReport(null)}>{retry}</Report>
  return (
    <div className="card stack practice-card">
      <div><h2>Rapid round</h2><div className="muted small">{bank.questions.length} questions from {bank.file}, {bank.answered} answered so far. Scored at once against its answer key.</div></div>
      <form className="row practice-form" onSubmit={(e) => { e.preventDefault(); if (from) begin({ from }) }}>
        <label className="row small">Start at <input className="short" value={start} onChange={(e) => setStart(e.target.value)} placeholder="Q30" aria-label="First question" /></label>
        <Segmented small options={[10, 15, 20, 40].map((n) => ({ value: n, label: `${n}` }))} value={size} onChange={setSize} />
        <button className="btn primary" disabled={!from}><Play size={15} /> Start</button>
        {retry}
      </form>
      {bank.skipped.length > 0 && <div className="muted tiny">Not used, because they could not be read safely from the PDF: {bank.skipped.map((n) => `Q${n}`).join(', ')}.</div>}
      {files.some((f) => f !== bank.path) && <details><summary className="muted small">Use another question bank</summary>{choice}</details>}
    </div>
  )
}

/* ================= Timed exam ================= */
const examLabel = (exam, x, i) => (exam.paper && x.source ? x.source.split(', Q').at(-1).replace(/^/, 'Question ') : `Question ${i + 1}`)

function ExamRunning({ exam, onExam }) {
  const [busy, run] = useRun()
  const [answers, setAnswers] = useState(() => Object.fromEntries(exam.items.map((x) => [x.key, x.text])))
  const [left, setLeft] = useState(exam.ends - Date.now() / 1000)
  const [asking, setAsking] = useState(false) // a stray click must not show the solutions of a paper kept for this exam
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
        <span className="muted small grow">{answered} of {exam.items.length} answered. Answers stay hidden until you finish.{exam.penalty > 0 && ` A wrong answer costs ${Number(exam.penalty.toFixed(2))}, a blank costs nothing.`}</span>
        {asking && <span className="small">{answered < exam.items.length ? `${exam.items.length - answered} still blank. ` : ''}Finish and see the solutions?</span>}
        {asking && <button className="btn" onClick={() => setAsking(false)}>Keep working</button>}
        <button className="btn primary" disabled={busy} onClick={() => (asking || !exam.paper ? finish() : setAsking(true))}>{asking ? 'Yes, finish' : 'Finish exam'}</button>
      </div>
      {exam.items.map((x, i) => (
        <div key={x.key} className="card stack practice-card">
          <b className="small muted">{examLabel(exam, x, i)}</b>
          {x.question ? <>
            <p className="quiz-text">{x.question.text}</p>
            <Options q={x.question} choice={answers[x.key]} onPick={(l) => { set(x.key, l); save({ [x.key]: l }) }} />
          </> : <>
            <Markdown source={x.prompt} />
            <Images urls={x.images} label="Question" />
            {x.options ? <ChoiceButtons item={x} text={answers[x.key]} setText={(v) => { set(x.key, v); save({ [x.key]: v }) }} />
              : <textarea rows={exam.paper && x.images.length ? 12 : 5} value={answers[x.key]} aria-label={`Answer to question ${i + 1}`} onChange={(e) => set(x.key, e.target.value)} onBlur={() => save()} />}
          </>}
        </div>
      ))}
    </div>
  )
}

function ExamReview({ exam, onExam, onClosed }) {
  const [busy, run] = useRun()
  const [marking, setMarking] = useState('')
  const open = exam.items.filter((x) => !x.mark).length
  const written = !exam.items.some((x) => x.question)
  const tutor = (items) => run(async () => { // one after the other, so each mark is on screen and saved as soon as it is there
    try { for (const x of items) { setMarking(x.key); onExam(await post('/api/practice/exam/mark', { key: x.key, tutor: true })) } } finally { setMarking('') }
  })
  return (
    <div className="stack">
      <div className="card exam-bar">
        <span className="grow"><b>Exam finished{exam.score ? `: ${exam.score.points} of ${exam.score.of} points` : ''}.</b> <span className="muted small">{marking ? `The tutor is marking, ${open} to go. Stay on this page.` : open ? `${open} answer${open > 1 ? 's' : ''} to mark.` : 'Everything is marked.'}</span></span>
        {written && open > 0 && <button className="btn primary" disabled={busy} onClick={() => tutor(exam.items.filter((x) => !x.mark))}>{marking ? <Loader2 size={15} className="spin" /> : <Send size={15} />} Let the tutor mark {open === exam.items.length ? 'everything' : 'the rest'}</button>}
        <button className={`btn ${written && open ? '' : 'primary'}`} disabled={busy} onClick={() => run(async () => onClosed(await post('/api/practice/exam/close')))}>See the report</button>
      </div>
      {exam.items.map((x, i) => (
        <div key={x.key} className="card stack practice-card">
          <div className="row between"><b className="small muted">{examLabel(exam, x, i)}</b>{x.mark && <span className={`tag count-${x.mark}`}>{x.question ? { independent: 'correct', missed: 'wrong' }[x.mark] || 'blank' : COUNT_LABEL[x.mark]}</span>}</div>
          {x.question ? <>
            <p className="quiz-text">{x.question.text}</p>
            <Options q={x.question} choice={x.text} answer={x.answer} onPick={() => {}} disabled />
            {(x.why || x.pdf_key) && <details open={x.mark !== 'independent'}><summary className="muted small">Why</summary><Solution r={x} /></details>}
          </> : <>
            <Markdown source={x.prompt} />
            <Images urls={x.images} label="Question" />
            <div className="exam-mine"><span className="muted tiny">Your answer</span><p>{x.text || '(blank)'}</p></div>
            {x.marked ? <Marked marked={x.marked} itemKey={x.key} busy={busy} run={run}
              setMarked={(m) => onExam({ ...exam, items: exam.items.map((y) => (y.key === x.key ? { ...y, mark: m.result, marked: m } : y)) })} /> : <div className="ws-answer">
              {marking === x.key && <p className="muted small"><Loader2 size={13} className="spin" /> The tutor is marking this answer</p>}
              <Answer answer={x} />
              {!x.mark && <MarkButtons busy={busy} onMark={(result) => run(async () => onExam(await post('/api/practice/exam/mark', { key: x.key, result })))} />}
            </div>}
          </>}
        </div>
      ))}
    </div>
  )
}

/** `source`: what a plan task wants to be examined on. */
function Exam({ data, reload, source: planned }) {
  const [busy, run] = useRun()
  const [exam, setExam] = useState(data.exam)
  const [report, setReport] = useState(null)
  const [minutes, setMinutes] = useState(20)
  const [source, setSource] = useState(planned === 'quiz' ? 'quiz' : 'practice')
  const [quiz, setQuiz] = useState({ questions: 33, minutes: 60, penalty: 1 / 3 })
  const setNumber = (k) => (e) => setQuiz((q) => ({ ...q, [k]: Number(e.target.value) }))
  if (report) return <Report entry={report} onClose={() => { setReport(null); reload() }} />
  if (exam?.finished) return <ExamReview exam={exam} onExam={setExam} onClosed={(entry) => { setExam(null); setReport(entry) }} />
  if (exam) return <ExamRunning key={exam.id} exam={exam} onExam={setExam} />
  const wanted = planned && planned !== 'quiz' ? planned : ''
  const papers = data.papers.filter((p) => !wanted || p.name === wanted)
  return <div className="stack">
    {papers.map((p) => (
      <div key={p.course + p.name} className="card practice-start">
        <div className="grow"><h2>{p.name}</h2><div className="muted small">{p.course && `${p.course} · `}{p.questions} questions · {p.minutes} min. You see the questions when you start, and the solutions when you finish.</div></div>
        <button className="btn primary" disabled={busy} onClick={() => run(async () => setExam(await post('/api/practice/exam', { minutes: p.minutes, paper: p.name })))}><Play size={15} /> Start the clock</button>
      </div>
    ))}
    {wanted && !papers.length && <div className="callout">You already did this paper. <a href={`#/practice/mistakes/${encodeURIComponent(wanted)}`}>See its questions</a></div>}
    {!wanted && <div className="card stack practice-card">
      <div><h2>Timed exam</h2><div className="muted small">No answers and no hints until you finish or the time runs out. Then you compare, mark, and get a report.</div></div>
      <Segmented options={[{ value: 'practice', label: 'My practice questions' }, { value: 'quiz', label: 'Multiple-choice quiz' }]} value={source} onChange={setSource} />
      <div className="row practice-form">
        {source === 'practice' ? <Segmented options={[10, 20, 45, 90].map((m) => ({ value: m, label: `${m} min` }))} value={minutes} onChange={setMinutes} /> : <>
          <label className="row small"><input className="short" type="number" min="1" max="500" value={quiz.questions || ''} onChange={setNumber('questions')} /> questions</label>
          <label className="row small"><input className="short" type="number" min="5" max="240" value={quiz.minutes || ''} onChange={setNumber('minutes')} /> minutes</label>
          <label className="row small">a wrong answer costs <select value={quiz.penalty} onChange={setNumber('penalty')}>
            {[[0, 'nothing'], [0.25, '1/4'], [1 / 3, '1/3'], [0.5, '1/2'], [1, '1']].map(([v, l]) => <option key={l} value={v}>{l}</option>)}</select></label>
        </>}
        <button className="btn primary" disabled={busy} onClick={() => run(async () => setExam(await post('/api/practice/exam', source === 'quiz' ? { source, ...quiz } : { minutes, source })))}><Play size={15} /> Start the clock</button>
      </div>
    </div>}
  </div>
}

/* ================= Own question ================= */
function AddQuestion({ onAdded }) {
  const toast = useToast()
  const [busy, run] = useRun()
  const [f, setF] = useState({ skill: '', kind: 'apply', prompt: '', answer: '', course: '', source: '', from_exam: false })
  const [atts, setAtts] = useState([])
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))
  const save = (e) => {
    e.preventDefault()
    run(async () => { await post('/api/practice/custom', { ...f, attachments: atts }); toast({ kind: 'success', text: 'Added to your practice.' }); onAdded(f.from_exam) })
  }
  return (
    <form className="card stack practice-card" onSubmit={save}>
      <div className="field"><span>Question</span><AnswerBox rows={4} text={f.prompt} setText={(prompt) => setF((x) => ({ ...x, prompt }))} atts={atts} setAtts={setAtts} placeholder="Markdown and $math$ work here. A photo of the question is enough." /></div>
      <label className="field"><span>Answer (hidden until you ask for it)</span><textarea rows={4} value={f.answer} onChange={set('answer')} /></label>
      <label className="field"><span>Skill name (optional)</span><input value={f.skill} maxLength={120} onChange={set('skill')} /></label>
      <div className="row">
        <input value={f.course} maxLength={120} onChange={set('course')} placeholder="Course (optional)" aria-label="Course" />
        <input value={f.source} maxLength={200} onChange={set('source')} placeholder="Where it is from (optional)" aria-label="Source" />
      </div>
      <label className="check-row"><input type="checkbox" checked={f.from_exam} onChange={(e) => setF((x) => ({ ...x, from_exam: e.target.checked }))} /> I lost points on this in an exam</label>
      <Segmented small options={Object.entries(KIND_LABEL).map(([value, label]) => ({ value, label }))} value={f.kind} onChange={(kind) => setF((x) => ({ ...x, kind }))} />
      <div><button className="btn primary" disabled={busy || (!f.prompt.trim() && !atts.length)}><Plus size={15} /> Add question</button></div>
    </form>
  )
}

export default function PracticeView({ tab: arg, onAsk }) {
  const { tab, rest } = practiceRoute(arg)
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
        {TABS.filter((t) => t.id !== 'topics' || data?.topics || current === 'topics').map((t) => <button key={t.id} className={current === t.id ? 'on' : ''} onClick={() => go(t.id)}><t.icon size={15} /> {t.label}</button>)}
      </div>
      {error && <div className="callout">{error} <button className="link" onClick={load}>Try again</button></div>}
      {!data ? !error && <p className="muted">Loading…</p> : <>
        {current === 'due' && <Due data={data} reload={load} onAsk={onAsk} />}
        {current === 'mistakes' && <Mistakes key={rest} at={splitStart(rest)} data={data} reload={load} onAsk={onAsk} />}
        {current === 'topics' && <Topics key={rest} topic={rest} onAsk={onAsk} />}
        {current === 'quiz' && <Quiz onAsk={onAsk} from={questionNumber(rest)} />}
        {current === 'exam' && <Exam key={rest} source={rest} data={data} reload={load} />}
        {current === 'add' && <AddQuestion onAdded={(mistake) => go(mistake ? 'mistakes' : 'due')} />}
      </>}
    </div>
  )
}
