import { useEffect, useRef, useState } from 'react'
import { ArrowRight, GraduationCap } from 'lucide-react'
import Markdown from './Markdown'
import { post, useRun } from './session'
import { CHOICES, LETTERS, letterForKey, splitChoice, tutorQuestion, withChoice } from '../practice'

export const questionLabel = (q) => q.source || [`Q${q.n}`, q.id && `id ${q.id}`, q.page && `PDF page ${q.page}`].filter(Boolean).join(' · ')

export function Options({ q, choice, answer, onPick, disabled }) {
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

/** The options of a multiple-choice practice question. The choice is the first line of the answer `text`; pressing it again takes it back. */
export function ChoiceButtons({ item, text, setText, disabled }) {
  const { choice, work } = splitChoice(text, item.options)
  const pick = (l) => {
    const next = choice.includes(l) ? choice.filter((x) => x !== l) : item.multi ? [...choice, l].sort() : [l]
    setText(withChoice(work, next, item.options))
  }
  return (
    <div className="stack choice-buttons">
      {item.multi && <span className="muted small">More than one can be right.</span>}
      <div className={`quiz-options ${item.options.some(Boolean) ? '' : 'letters'}`} role="group" aria-label="Your choice">
        {item.options.map((o, i) => {
          const on = choice.includes(CHOICES[i])
          return <button key={CHOICES[i]} type="button" className={`quiz-option ${on ? 'chosen' : ''}`} aria-pressed={on} disabled={disabled} onClick={() => pick(CHOICES[i])}><b>{CHOICES[i]}</b>{o && <Markdown source={o} className="inline-md" />}</button>
        })}
      </div>
    </div>
  )
}

/** The explanation, and what the PDF says when its answer key was corrected. */
export const Solution = ({ r }) => <>
  {r.pdf_key && <p className="quiz-fixed small">The answer key in the PDF says {r.pdf_key}. It is wrong, and was corrected to {r.answer}.</p>}
  {r.why ? <Markdown source={r.why} className="quiz-why" /> : r.note && <p className="small">{r.note}</p>}
</>

/** One question. It is scored at once: "Not sure" shows the answer, and "I guessed" takes a right answer back.
 *  `onAnswer` gets correct | wrong | blank, or guess when a right answer was one. Render it with a `key` per question. */
export function QuizQuestion({ q, file, onAnswer, onNext, nextLabel = 'Next', onAsk, busy: waiting }) {
  const [busy, run] = useRun()
  const [choice, setChoice] = useState(null) // a letter, or '' for "Not sure"
  const [r, setResult] = useState(null)
  const [guess, setGuess] = useState(false)
  const nextRef = useRef(null) // keeps the focus, so Enter always goes on
  const pick = (l) => {
    if (choice !== null) return
    setChoice(l)
    run(async () => {
      const res = await post('/api/quiz/answer', { n: q.n, file, ...(l ? { choice: l } : { unsure: true }) })
      setResult(res)
      onAnswer(res.correct ? 'correct' : l ? 'wrong' : 'blank')
      return true
    }).then((ok) => { if (!ok) setChoice(null) })
  }
  const guessed = () => run(async () => { await post('/api/quiz/guess', { n: q.n, file }); setGuess(true); onAnswer('guess'); nextRef.current?.focus() })
  const pickRef = useRef(pick)
  pickRef.current = pick
  useEffect(() => {
    const k = (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return
      const letter = letterForKey(e.key, q.options.length)
      if (letter) pickRef.current(letter)
      else if (e.key === 'n' || e.key === 'N') pickRef.current('')
    }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [q])
  const known = r?.correct && !guess
  return (
    <>
      <p className="quiz-text">{q.text}</p>
      <Options q={q} choice={choice} answer={r?.answer} onPick={pick} disabled={choice !== null} />
      {r ? <>
        <b className={known ? 'ok' : ''} aria-live="polite">{r.correct ? (guess ? 'Right, but a guess: it comes back tomorrow' : 'Correct') : <>{choice && <span className="bad-text">Wrong. </span>}The answer is {r.answer}</>}</b>
        {known ? (r.why || r.note || r.pdf_key) && <details><summary className="muted small">Why</summary><Solution r={r} /></details> : <Solution r={r} />}
        <div className="row quiz-next">
          <button ref={nextRef} className="btn primary" autoFocus aria-disabled={busy} disabled={waiting} onClick={() => !busy && onNext()}>{nextLabel} <ArrowRight size={15} /></button>
          {known && <button className="btn ghost" disabled={busy} onClick={guessed}>I guessed</button>}
          <span className="grow" />
          {onAsk && <button className="btn ghost" onClick={() => onAsk(tutorQuestion(q, choice, r.answer), { title: `Quiz ${questionLabel(q).split(' · ')[0]}` })}><GraduationCap size={15} /> Ask the tutor</button>}
        </div>
      </> : (
        <div className="row"><button className="btn" disabled={choice !== null} onClick={() => pick('')}>Not sure</button>
          <span className="muted tiny keys-hint">Keys: A–{LETTERS[q.options.length - 1]}, N for not sure, Enter for the next one.</span></div>
      )}
    </>
  )
}
