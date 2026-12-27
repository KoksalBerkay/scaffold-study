import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, ArrowRight, BookOpen, Check, Database, GitBranch, Loader2, MessageSquare, Play, Plus, Sigma, Network, Trash2, Workflow, X, Cpu } from 'lucide-react'
import { api, apiRetry } from '../api'
import { iso, onDrill, pageTasks, plannedDrills, splitStart } from '../today'
import Markdown from '../components/Markdown'
import { OP, OPS, newStep, removeStep, tree } from '../drills/algebra'
import { round } from '../drills/quick'
import { LETTERS, letterForKey } from '../practice'
import TutorPanel from '../components/TutorPanel'
import { Report, usePlanDays, useRun, useSession } from '../components/session'

const DRILLS = [
  { id: 'sql', icon: Database, course: 'Databases', title: 'Write SQL', about: 'Write the query. It runs on small tables you see and on 60 hidden sets, and shows which rows are wrong. It also notices a column missing from GROUP BY.' },
  { id: 'algebra', icon: Workflow, course: 'Databases', title: 'Relational algebra', about: 'Build the expression step by step and see the rows after every step, and the tree you would draw in the exam.' },
  { id: 'architecture', icon: Cpu, course: 'Computer Architecture', title: 'Short exam questions', about: '8 new questions each time: run-length encoding, pipeline cycles, cache TAG bits, 8086 registers, sequence detectors, Hamming distance.' },
  { id: 'analysis', icon: Sigma, course: 'Analysis II', title: 'Quiz-part questions', about: '8 new questions each time: convergence sets with their ends, Fourier at a jump, poles and residues, flux, potentials, series.' },
  { id: 'networks', icon: Network, course: 'Computer Networks', title: 'Networks calculations', about: '8 new questions each time: delays with store and forward, window size and efficiency, sequence numbers, subnets, longest prefix, fragments, minimum frame, TCP window.' },
  { id: 'processes', icon: GitBranch, course: 'Operating Systems', title: 'fork, exec and semaphores', about: '8 new programs each time: how often is it printed, and which output is possible?' },
]
const QUESTIONS = 8

const KEY = 'scaffold-drills'
function load() { try { return JSON.parse(localStorage.getItem(KEY)) || {} } catch (e) { return {} } }
function store(patch) { try { localStorage.setItem(KEY, JSON.stringify({ ...load(), ...patch })) } catch (e) { /* private mode */ } }

export default function DrillsView({ drill, onAsk }) {
  const [name, ...rest] = (drill || '').split('/')
  const at = splitStart(rest.join('/')) // "sql/having" opens that exercise, "sql/today/12" what the plan's task has
  const d = DRILLS.find((x) => x.id === name)
  return (
    <div className="plan practice drills">
      {!d ? <Overview /> : (
        <>
          <div className="page-head">
            <div><a className="link small back-link" href="#/drills"><ArrowLeft size={13} /> Drills</a><h1>{d.title}</h1><p className="muted">{d.course}</p></div>
          </div>
          {d.id === 'sql' || d.id === 'algebra' ? <Tasks key={d.id} kind={d.id} at={at} /> : <Quick key={d.id} drill={d} onAsk={onAsk} />}
        </>
      )}
    </div>
  )
}

function Overview() {
  const saved = load()
  const state = (id) => {
    if (id === 'sql' || id === 'algebra') { const n = Object.values(saved[id]?.done || {}).filter((x) => x === 'alone').length; return n ? `${n} solved alone` : '' }
    const last = saved[id]?.last
    return last ? `Last round: ${last.right} of ${last.of}` : ''
  }
  return (
    <>
      <div className="page-head"><div><h1>Drills</h1><p className="muted">Short exercises that check themselves at once, without a model or any usage. Good as a 10-minute warm-up before a task of the same course.</p></div></div>
      <div className="drill-cards">
        {DRILLS.map(({ id, icon: Icon, course, title, about }) => (
          <a key={id} className="card drill-card" href={`#/drills/${id}`}>
            <span className="muted small"><Icon size={15} /> {course}</span>
            <h2>{title}</h2>
            <p className="small">{about}</p>
            <span className="drill-foot small"><span className="muted">{state(id)}</span><b>Start <ArrowRight size={13} /></b></span>
          </a>
        ))}
      </div>
    </>
  )
}

/* ================= Generated questions ================= */

function Quick({ drill, onAsk }) {
  const [n, setN] = useState(0)
  return <QuickRound key={n} drill={drill} onAsk={onAsk} onAgain={() => setN(n + 1)} />
}

function QuickRound({ drill, onAsk, onAgain }) {
  const questions = useMemo(() => round(drill.id, QUESTIONS), []) // eslint-disable-line
  const session = useSession('quiz', `${drill.course} drill`)
  const [, run] = useRun()
  const [i, setI] = useState(0)
  const [chosen, setChosen] = useState(null) // an index, or -1 for "I don't know"
  const [entry, setEntry] = useState(null)
  const right = useRef(0)
  const missed = useRef([])
  const q = questions[i]

  const answer = (k) => {
    if (chosen !== null) return
    setChosen(k)
    session.count(k < 0 ? 'blank' : k === q.answer ? 'correct' : 'wrong')
    if (k === q.answer) right.current++
    else if (!missed.current.includes(q.skill)) missed.current.push(q.skill)
  }
  const next = () => {
    if (i + 1 < questions.length) { setI(i + 1); setChosen(null); return }
    store({ [drill.id]: { last: { right: right.current, of: questions.length } } })
    run(async () => setEntry(await session.save()))
  }
  useEffect(() => {
    if (entry) return undefined
    const on = (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return
      const l = letterForKey(e.key, q.options.length)
      if (l && chosen === null) answer(LETTERS.indexOf(l))
      if (e.key === 'Enter' && chosen !== null && e.target.tagName !== 'BUTTON' && e.target.tagName !== 'A') next()
    }
    window.addEventListener('keydown', on)
    return () => window.removeEventListener('keydown', on)
  })
  if (entry) return <Report entry={entry} missed={missed.current} onClose={() => { window.location.hash = '/drills' }}><button className="btn" onClick={onAgain}>Another round</button></Report>
  const ask = () => onAsk(`I got this drill question wrong or did not know it.\n\n${q.text}${q.code ? `\n\n\`\`\`\n${q.code}\n\`\`\`` : ''}\n\n${q.options.map((o, k) => `${LETTERS[k]}) ${o}`).join('\n')}\n\nThe right answer is ${LETTERS[q.answer]}${chosen >= 0 && chosen !== q.answer ? ` and I chose ${LETTERS[chosen]}` : ''}. Explain the idea I am missing, then give me a similar one to try.`, { title: q.skill })
  return (
    <div className="card stack practice-card">
      <div className="row between small muted"><span>{q.skill}</span><span>{i + 1} of {questions.length}</span></div>
      <Markdown source={q.text} className="quiz-text" />
      {q.code && <pre className="drill-code">{q.code}</pre>}
      <div className="quiz-options">
        {q.options.map((o, k) => (
          <button key={k} className={`quiz-option ${chosen !== null && k === q.answer ? 'right' : chosen === k ? 'wrong' : ''}`} disabled={chosen !== null} onClick={() => answer(k)}>
            <b>{LETTERS[k]}</b><Markdown source={o} className="inline-md" />
          </button>
        ))}
      </div>
      {chosen === null
        ? <div className="row"><button className="btn ghost small" onClick={() => answer(-1)}>I don't know</button><span className="muted tiny">Keys A–{LETTERS[q.options.length - 1]} also work.</span></div>
        : (
          <div className="stack" aria-live="polite">
            <b className={chosen === q.answer ? 'ok' : ''}>{chosen === q.answer ? 'Correct' : `The answer is ${LETTERS[q.answer]}`}</b>
            <Markdown source={q.why} />
            <div className="row">
              <button className="btn primary" autoFocus onClick={next}>{i + 1 < questions.length ? 'Next' : 'Finish'} <ArrowRight size={14} /></button>
              {chosen !== q.answer && <button className="btn ghost" onClick={ask}><MessageSquare size={14} /> Ask the tutor</button>}
            </div>
          </div>
        )}
    </div>
  )
}

/* ================= SQL and relational algebra ================= */

/** The page's nearest scrolling parent, to come back to the same place in the lesson. */
function scroller(el) {
  for (let e = el?.parentElement; e; e = e.parentElement) if (/auto|scroll/.test(getComputedStyle(e).overflowY)) return e
  return document.scrollingElement
}

const LESSON = 'lesson'

/** The lesson a plan task names, read here. A link to an exercise of this page opens it without leaving the page. */
function Lesson({ lesson, kind, count, onExercise, onRead }) {
  const [text, setText] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => { api(`/api/notes/file?path=${encodeURIComponent(lesson.path)}`).then((r) => setText(r.content.replace(/^---\n[\s\S]*?\n---\n/, ''))).catch(() => setError(`The note “${lesson.path}” could not be read.`)) }, [lesson.path])
  const click = (e) => {
    const href = e.target.closest('a')?.getAttribute('href') || ''
    if (href.startsWith(`#/drills/${kind}/`) && onExercise(href.split('/').pop())) { e.preventDefault(); e.stopPropagation() }
  }
  return (
    <div className="card stack practice-card">
      <h2>{lesson.title}</h2>
      {error ? <div className="callout">{error}</div> : text === null ? <p className="muted">Loading…</p> : <div onClickCapture={click}><Markdown source={text} className="topic-lesson" /></div>}
      <div><button className="btn primary" onClick={onRead}>{count ? `Start the exercise${count > 1 ? 's' : ''}` : 'Finish'} <ArrowRight size={15} /></button></div>
    </div>
  )
}

function Tasks(props) {
  const { kind } = props
  const days = usePlanDays()
  const [tasks, setTasks] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => { apiRetry('/api/drills').then((r) => setTasks(r[kind])).catch((e) => setError(e.message)) }, []) // eslint-disable-line
  if (error) return <div className="card">{error}</div>
  if (!tasks || !days) return <div className="muted"><Loader2 size={15} className="spin" /> Loading…</div>
  return <Exercises {...props} tasks={tasks} days={days} />
}

function Exercises({ kind, at, tasks, days }) {
  const today = iso(new Date())
  // fixed while the page is open: marking the task must not change the exercises under the student's hands
  const [{ lesson, ids }] = useState(() => plannedDrills(pageTasks(days, today, onDrill(kind), at), kind, tasks))
  const steps = lesson ? [LESSON, ...ids] : ids
  const [saved, setSaved] = useState(() => ({ done: {}, drafts: {}, when: {}, ...load()[kind] }))
  const doneToday = (x, s = saved) => (x === LESSON ? s.when[lesson.path] : s.when[x]) === today
  const [id, setId] = useState(() => {
    const has = (x) => tasks.some((t) => t.id === x)
    return has(at.rest) ? at.rest : steps.find((x) => !doneToday(x)) || steps.at(-1) || (tasks.find((t) => !saved.done[t.id]) || tasks[0]).id
  })
  const [all, setAll] = useState(false)
  const [entry, setEntry] = useState(null)
  const [tutor, setTutor] = useState(false) // stays open from one exercise to the next; each has its own chat
  const [, run] = useRun()
  const page = useRef(null)
  const place = useRef(0) // where the student was in the lesson
  const session = useSession('practice', kind === 'sql' ? 'Databases drill: SQL' : 'Databases drill: relational algebra', { link: `#/drills/${kind}` })
  const save = (patch) => setSaved((s) => { const next = { ...s, ...patch(s) }; store({ [kind]: next }); return next })
  const pick = (x) => {
    const box = scroller(page.current)
    if (id === LESSON) place.current = box.scrollTop
    setId(x)
    requestAnimationFrame(() => { box.scrollTop = x === LESSON ? place.current : 0 })
  }
  const solved = (how) => {
    if (!doneToday(id) || (how === 'alone' && saved.done[id] !== 'alone')) session.count(how === 'alone' ? 'independent' : 'guided')
    save((s) => ({ done: { ...s.done, [id]: s.done[id] === 'alone' ? 'alone' : how }, when: { ...s.when, [id]: today } }))
  }
  const toPlan = () => { window.location.hash = '/plan' }
  const finish = () => run(async () => { const e = await session.save(); if (e) setEntry(e); else toPlan() })
  /** What comes after step `x` once it is done: the next open step of the plan, or the end. */
  const after = (x) => {
    const open = steps.filter((y) => y !== x && !doneToday(y))
    // an exercise opened from the middle of the lesson leads back to it
    const next = open.includes(LESSON) ? LESSON : open.find((y) => steps.indexOf(y) > steps.indexOf(x)) || open[0]
    return next ? { label: next === LESSON ? 'Back to the lesson' : 'Next exercise', go: () => pick(next) } : { label: 'Finish', go: finish }
  }
  if (entry) return <Report entry={entry} onClose={toPlan} />
  const k = tasks.findIndex((t) => t.id === id)
  const next = steps.includes(id) ? after(id) : k + 1 < tasks.length ? { label: 'Next exercise', go: () => pick(tasks[k + 1].id) } : null
  const name = (x) => (x === LESSON ? lesson.title : tasks.find((t) => t.id === x).skill)
  const chips = (
    <div className="drill-list" role="group" aria-label="Exercises">
      {tasks.map((t, n) => (
        <button key={t.id} className={`chip ${t.id === id ? 'on' : ''} ${ids.includes(t.id) ? 'planned' : ''}`} title={ids.includes(t.id) ? 'Planned for today' : undefined} aria-pressed={t.id === id} onClick={() => pick(t.id)}>
          {saved.done[t.id] ? <Check size={12} className={saved.done[t.id] === 'alone' ? 'ok' : 'muted'} /> : <span className="muted">{n + 1}</span>} {t.skill}
        </button>
      ))}
    </div>
  )
  return (
    <div ref={page}>
      {steps.length > 0 && (
        <div className="plan-steps">
          <span className="muted small">Planned for today</span>
          {steps.map((x) => (
            <button key={x} className={`chip ${x === id ? 'on' : ''}`} aria-pressed={x === id} onClick={() => pick(x)}>
              {doneToday(x) ? <Check size={13} className="ok" /> : x === LESSON ? <BookOpen size={13} /> : <span className="muted">{ids.indexOf(x) + 1}</span>} {name(x)}
            </button>
          ))}
          <button className="link small" aria-expanded={all} onClick={() => setAll(!all)}>{all ? 'Hide the others' : `All ${tasks.length} exercises`}</button>
        </div>
      )}
      {(all || !steps.length) && chips}
      {lesson && <div hidden={id !== LESSON}><Lesson lesson={lesson} kind={kind} count={ids.length} onExercise={(x) => tasks.some((t) => t.id === x) && (pick(x), true)}
        onRead={() => { save((s) => ({ when: { ...s.when, [lesson.path]: today } })); after(LESSON).go() }} /></div>}
      {id !== LESSON && <Task key={id} kind={kind} task={tasks[k]} draft={saved.drafts[id]} lesson={lesson?.path} tutor={tutor} onTutor={setTutor} onSolved={solved}
        onDraft={(x) => save((s) => ({ drafts: { ...s.drafts, [id]: x } }))} next={next} />}
    </div>
  )
}

const ASKS = ['What do I change now?', "I don't understand. Show me this step.", 'Show me the whole solution and explain it.']

function Task({ kind, task, draft, lesson, onDraft, onSolved, next, tutor, onTutor }) {
  const algebra = kind === 'algebra'
  const [value, setValue] = useState(draft ?? (algebra ? [] : ''))
  const [result, setResult] = useState(null)
  const [solution, setSolution] = useState(null)
  const [plan, setPlan] = useState(false) // the steps in words, before the solution
  const [asked, setAsked] = useState(false) // the tutor helped with this one today
  useEffect(() => { api(`/api/exercise/chat?kind=${kind}&id=${encodeURIComponent(task.id)}`).then((r) => r.asked_today && setAsked(true)).catch(() => {}) }, []) // eslint-disable-line
  const [busy, run] = useRun()
  const change = (v) => { setValue(v); onDraft(v) }
  const check = () => run(async () => {
    const r = await api('/api/drills/check', { method: 'POST', body: { id: task.id, [algebra ? 'steps' : 'sql']: value, text: written } })
    setResult(r)
    if (r.ok) onSolved(solution || plan || asked ? 'helped' : 'alone')
  })
  const show = () => run(async () => setSolution(await api(`/api/drills/${task.id}/solution`)))
  const written = algebra ? value.map((s, i) => `T${i + 1} = ${describe(s)}`).join('\n') : value
  return (
    <div className={`drill-task ${algebra ? '' : 'pins'} ${tutor ? 'with-tutor' : ''}`}>
      <div className="card stack">
        {/* an SQL query stays in sight while the tables scroll: typing would scroll the page back to a box out of sight */}
        <div className="drill-pin stack">
          <p className="quiz-text">{task.text}</p>
          <div className="muted small">Columns: {task.columns}</div>
          <div className="drill-editor stack">
            {algebra
              ? <Steps steps={value} tables={task.tables.map((t) => t.name)} results={result?.steps} onChange={change} />
              : <textarea className="drill-sql" rows={9} value={value} spellCheck={false} autoCapitalize="off" autoCorrect="off" aria-label="Your query" placeholder={'SELECT …\nFROM …'}
                  onChange={(e) => change(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); check() } }} />}
            <div className="row wrap">
              <button className="btn primary" disabled={busy || !value.length} onClick={check}><Play size={14} /> Check</button>
              <button className={`btn ${tutor ? '' : 'ghost'}`} aria-expanded={tutor} onClick={() => onTutor(!tutor)}><MessageSquare size={14} /> {tutor ? 'Close the tutor' : 'Ask the tutor'}</button>
              {!algebra && task.plan.length > 0 && !plan && !solution && <button className="btn ghost" onClick={() => setPlan(true)}>Show the steps in words</button>}
              {!solution && <button className="btn ghost" disabled={busy} onClick={show}>Show the solution</button>}
            </div>
          </div>
        </div>
        {plan && <div className="drill-solution"><b>The steps</b><ol>{task.plan.map((x) => <li key={x}>{x}</li>)}</ol><p className="muted small">Write only the first query, without WITH and the brackets, and press Check. It will say that this is not the answer yet, and below that you see its rows. For a later step, keep WITH and the steps so far, and end with SELECT * FROM the step.</p></div>}
        {result && <Result r={result} next={next} />}
        {solution && (
          <div className="drill-solution stack">
            <b>One solution</b>
            {algebra ? <><Tree node={tree(solution.steps)} /><pre className="drill-code">{solution.steps.map((s, i) => `T${i + 1} = ${describe(s)}`).join('\n')}</pre></> : <pre className="drill-code">{solution.sql}</pre>}
            <p className="small">{solution.why}</p>
          </div>
        )}
      </div>
      {tutor && <TutorPanel exercise={{ kind, id: task.id }} title={`${algebra ? 'Algebra' : 'SQL'}: ${task.skill}`} asks={ASKS} onAsked={() => setAsked(true)} onClose={() => onTutor(false)}
        state={() => ({ work: written, steps: algebra ? value : undefined, lesson })} />}
      <div className="drill-tables">{task.tables.map((t) => <Table key={t.name} {...t} />)}</div>
    </div>
  )
}

function Result({ r, next }) {
  if (r.error) return <div className="drill-result bad" role="status">{r.error}</div>
  return (
    <div className="stack" role="status">
      <div className={`drill-result ${r.ok ? 'good' : r.warnings.length ? 'warn' : 'bad'}`}>
        <span>{r.ok ? <Check size={15} /> : <X size={15} />} {r.message}</span>
        {r.warnings.map((w) => <div key={w} className="small">{w}</div>)}
        {r.ok && next && <button className="btn small primary" onClick={next.go}>{next.label} <ArrowRight size={13} /></button>}
      </div>
      {r.tables && <div className="drill-counter">{r.tables.map((t) => <Table key={t.name} {...t} />)}</div>}
      <div className="drill-counter">
        <Table name={r.tables ? 'Your result on these' : 'Your result'} columns={r.columns} rows={r.result || r.rows} extra={r.repeats ? [] : r.extra} />
        {r.missing?.length > 0 && <Table name="Missing rows" columns={r.columns} rows={r.missing} />}
      </div>
    </div>
  )
}

const SHOWN = 12
function Table({ name, columns, rows, keys = 0, extra = [] }) {
  const wrong = new Set(extra.map((r) => JSON.stringify(r)))
  return (
    <div className="drill-table">
      <table>
        <caption>{name} <span className="muted">· {rows.length} row{rows.length === 1 ? '' : 's'}{wrong.size ? `, ${wrong.size} wrong` : ''}</span></caption>
        <thead><tr>{columns.map((c, i) => <th key={i}>{i < keys ? <u>{c}</u> : c}</th>)}</tr></thead>
        <tbody>{rows.slice(0, SHOWN * 2).map((r, i) => <tr key={i} className={wrong.has(JSON.stringify(r)) ? 'wrong' : ''}>{r.map((v, k) => <td key={k}>{v === null ? 'NULL' : typeof v === 'number' ? Math.round(v * 100) / 100 : v}</td>)}</tr>)}</tbody>
      </table>
      {rows.length > SHOWN * 2 && <div className="muted tiny">and {rows.length - SHOWN * 2} more</div>}
    </div>
  )
}

function describe(s) {
  const op = OP[s.op], side = (n, as) => (as ? `${n} as ${as}` : n)
  const arg = op.arg ? ` [${s.arg}]` : ''
  return op.two ? `${side(s.a, s.a_as)} ${op.sign}${arg} ${side(s.b, s.b_as)}` : `${op.sign}${arg} (${side(s.a, s.a_as)})`
}

function Steps({ steps, tables, results, onChange }) {
  const set = (i, patch) => onChange(steps.map((s, k) => (k === i ? { ...s, ...patch } : s)))
  const source = (i, side, s) => (
    <span className="drill-source">
      <select value={s[side]} aria-label={side === 'a' ? 'From' : 'And'} onChange={(e) => set(i, { [side]: e.target.value })}>
        {[...tables, ...steps.slice(0, i).map((_, k) => `T${k + 1}`)].map((t) => <option key={t}>{t}</option>)}
      </select>
      <input className="drill-as" value={s[`${side}_as`]} placeholder="as…" aria-label="New name (optional)" title="A new name, needed when a table is joined with itself" onChange={(e) => set(i, { [`${side}_as`]: e.target.value })} />
    </span>
  )
  return (
    <div className="stack">
      {steps.map((s, i) => {
        const op = OP[s.op]
        return (
          <div key={i} className="drill-step">
            <b className="mono">T{i + 1}</b>
            <div className="drill-step-body">
              {source(i, 'a', s)}
              <select className="drill-op" value={s.op} aria-label="Operator" onChange={(e) => set(i, { op: e.target.value })}>{OPS.map((o) => <option key={o.id} value={o.id}>{o.sign} {o.name}</option>)}</select>
              {op.two && source(i, 'b', s)}
              {op.arg && <input className="mono grow" value={s.arg} placeholder={op.arg} aria-label="Condition or attributes" spellCheck={false} autoCapitalize="off" onChange={(e) => set(i, { arg: e.target.value })} />}
            </div>
            {results?.[i] && <span className="muted tiny" title={results[i].columns.join(', ')}>{results[i].rows.length} rows</span>}
            <button className="icon-btn" aria-label={`Remove step T${i + 1}`} onClick={() => onChange(removeStep(steps, i))}><Trash2 size={14} /></button>
          </div>
        )
      })}
      <div><button className="btn small" onClick={() => onChange([...steps, newStep(steps, tables)])}><Plus size={13} /> {steps.length ? 'Add a step' : 'Add the first step'}</button></div>
      {steps.length > 0 && <details><summary className="muted small">The tree, as you would draw it</summary><Tree node={tree(steps)} /></details>}
    </div>
  )
}

function Tree({ node }) {
  return (
    <div className="drill-tree">
      <div className="drill-node">{node.sign && <b>{node.sign}</b>} <span className="mono">{node.label}</span></div>
      {node.children.length > 0 && <div className="drill-branches">{node.children.map((c, i) => <Tree key={i} node={c} />)}</div>}
    </div>
  )
}
