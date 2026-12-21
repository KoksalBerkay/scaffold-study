import test from 'node:test'
import assert from 'node:assert/strict'
import { clock, letterForKey, pickSession, questionNumber, quizRound, tutorQuestion } from '../src/practice.js'
import { daySizes, firstAction, fitDay, parseDays, withCarried } from '../src/today.js'

const PLAN = `---
hours_per_day: 2
---
## This week
### Mon 14 Feb 2022
- [x] **Botany** · [Paper A](file:///a.pdf) · **Q1** · ~30 min: leaves
- [ ] **Botany** · [Paper A](file:///a.pdf) · **Q2** · ~40 min: roots
- [ ] **Music** · [Sheet](file:///b.pdf) · **Ex 1** · ~30 min: scales
### Wed 16 Feb 2022
- [ ] **Pottery** · Lab 3 · **Part 1** · ~60 min: glazes
- [ ] **Music** · [Sheet](file:///b.pdf) · **Ex 1** · ~30 min: scales
- [ ] **History** · [Mock exam](file:///c.pdf) · **Q4** · ~50 min: maps
`

test('unfinished tasks are carried once, with their own line number', () => {
  const tasks = withCarried(parseDays(PLAN), '2022-02-16')
  assert.deepEqual(tasks.map((t) => [t.head.split(' · ')[0], !!t.from]), [['Botany', true], ['Pottery', false], ['Music', false], ['History', false]])
  assert.equal(PLAN.split('\n')[tasks[0].line - 1], tasks[0].raw)
  assert.equal(withCarried(parseDays(PLAN), '2022-03-20').length, 0) // too old to carry
})

test('a short day keeps exam work and drops the lab', () => {
  const tasks = withCarried(parseDays(PLAN), '2022-02-16')
  const day = fitDay(tasks, 100)
  assert.deepEqual(day.now.map((t) => [t.head.split(' · ')[0], t.slice, t.partial]), [['Botany', 40, false], ['Music', 30, false], ['History', 30, true]])
  assert.deepEqual(day.later.map((t) => t.head.split(' · ')[0]), ['Pottery'])
  assert.deepEqual(fitDay(tasks, 20).now.map((t) => t.slice), [20])
  assert.equal(fitDay(tasks, 0).now.length, 0)
})

test('day sizes are capped to the budget', () => {
  assert.deepEqual(daySizes(0).map((s) => s.value), [20, 100, 180])
  assert.deepEqual(daySizes(120).map((s) => s.value), [20, 100, 120])
  assert.deepEqual(daySizes(60).map((s) => s.label), ['Minimum 20 min', 'Budget 60 min'])
})

test('a task starts with a named place', () => {
  assert.match(firstAction({ head: 'Botany · Paper A · Q2 · ~40 min' }), /^Open Paper A, Q2 and/)
})

test('a session holds the due questions that fit, at least one', () => {
  const items = [{ due: true, minutes: 3 }, { due: false, minutes: 1 }, { due: true, minutes: 3 }, { due: true, minutes: 1 }]
  assert.equal(pickSession(items, 5).length, 2)
  assert.equal(pickSession(items, 1).length, 1)
  assert.equal(pickSession([], 5).length, 0)
})

test('quiz rounds start at a number or take the mistakes', () => {
  assert.deepEqual(['Q30', ' 30. ', 'q 7', 'x', ''].map(questionNumber), [30, 30, 7, null, null])
  const bank = { questions: [{ n: 1 }, { n: 2 }, { n: 4 }], missed: [1, 4] }
  assert.deepEqual(quizRound(bank, { from: 2, size: 5 }).map((q) => q.n), [2, 4])
  assert.deepEqual(quizRound(bank, { mistakes: true }).map((q) => q.n), [1, 4])
})

test('the tutor gets the chosen distractor and the key', () => {
  const text = tutorQuestion({ n: 30, id: '9981', text: 'Pick a letter.', options: ['one', 'two', 'three'] }, 'B', 'A')
  assert.match(text, /question 30 \(quiz id 9981\)/)
  assert.match(text, /I chose B\) two/)
  assert.match(text, /key says A\) one/)
})

test('the clock never goes below zero', () => {
  assert.equal(clock(61), '1:01')
  assert.equal(clock(-3), '0:00')
})

test('the block limit takes priority over an optional exercise estimate', () => {
  const tasks = parseDays('### Thu 10 Feb 2022\n- [ ] Lab deadline · up to 45 min. Optional (~20 min).\n- [ ] Quiz. About 35 min.')[0].tasks
  assert.deepEqual(tasks.map(t => t.mins), [45, 35])
  assert.equal(fitDay(tasks, 20).now[0].slice, 20)
  assert.match(fitDay(tasks, 20).now[0].head, /Lab deadline/)
})

test('fifth option survives a request for help', () => {
  const text = tutorQuestion({ n: 7, text: 'Choose', options: ['one','two','three','four','five'] }, 'B', 'E')
  assert.match(text, /E\) five/)
  assert.doesNotMatch(text, /undefined/)
})

test('keys pick an option only when the question has it', () => {
  assert.deepEqual([letterForKey('e', 5), letterForKey('5', 5), letterForKey('A', 3)], ['E', 'E', 'A'])
  assert.deepEqual([letterForKey('e', 4), letterForKey('Enter', 5), letterForKey('', 5), letterForKey('x', 5)], [null, null, null, null])
})
