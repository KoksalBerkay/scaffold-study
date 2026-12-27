import test from 'node:test'
import assert from 'node:assert/strict'
import { askAbout, sessionClock, clock, letterForKey, mistakesByCourse, noteText, openPapers, pickSession, practiceRoute, questionNumber, quizRound, sessionSteps, splitChoice, topicStatus, tutorQuestion, withChoice } from '../src/practice.js'
import { aloneFirst, appLink, checkInMessage, daySizes, firstAction, fitDay, isProject, onDrill, onPaper, openResumes, pageTasks, parseDays, plannedDrills, plannedItems, questionsIn, splitStart, startLink, resumeOf, savedMark, soloMessage, taskText, stillOpen } from '../src/today.js'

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

const LONG_DAY = `### Mon 14 Feb 2022
- [ ] [Lab 2 Kiln.java](file:///labs/lab2/src/Kiln.java) **Lab 2, last part** (~90 min, alone first): Finish \`fire()\`.
- [x] [Botany, 3 May 2021](file:///b%20c/paper.pdf) **Q4** (~60 min, new, with help): Draw it.
- [ ] [Music quiz](#/practice/quiz/30) **Q30–44** (~30 min, quiz): Answer first.
- [ ] [History](file:///h.pdf) **Q1** (~60 min, extra): Only on a longer day.
- [ ] [Latin](file:///l.pdf) **Q2** (~60 min, extra)
### Tue 15 Feb 2022
- [ ] [Latin](file:///l.pdf) **Q3** (~60 min, alone first): Read it.
`
const names = (tasks) => tasks.map((t) => t.head.split(' · ')[0])

test('earlier unfinished tasks stay in the queue, once, with their own line number', () => {
  const open = stillOpen(parseDays(PLAN), '2022-02-16')
  assert.deepEqual(names(open), ['Botany']) // the Music task is planned again today
  assert.equal(PLAN.split('\n')[open[0].line - 1], open[0].raw)
  assert.equal(stillOpen(parseDays(PLAN), '2022-03-20').length, 0)
})

test('a saved mark belongs to the task, and follows the tick in the plan', () => {
  const [lab, paper] = parseDays(LONG_DAY)[0].tasks
  const mark = (t, status, date = '2022-02-14') => ({ task: taskText(t), status, date, minutes: 45, stop: '' })
  assert.equal(savedMark(lab, [], '2022-02-14'), null)
  assert.equal(savedMark(lab, [mark(lab, 'skip')], '2022-02-14').status, 'skip')
  assert.equal(savedMark(lab, [mark(lab, 'skip')], '2022-02-15'), null)
  assert.equal(savedMark(lab, [mark(lab, 'part')], '2022-02-15').status, 'part')
  assert.equal(savedMark(lab, [mark(lab, 'done')], '2022-02-14'), null) // unticked since
  assert.deepEqual(savedMark(paper, undefined, '2022-02-14'), { status: 'done' }) // ticked in the list
  assert.equal(savedMark(paper, [mark(paper, 'done')], '2022-02-14').minutes, 45)
  const text = checkInMessage('Mon 14 Feb', [{ t: paper, m: mark(paper, 'done') }, { t: lab, m: mark(lab, 'skip') }], 'Hard one')
  assert.match(text, /- Done: Botany, 3 May 2021 Q4, 45 min \(planned ~60\)\n- Not today, back to its queue: Lab 2/)
  assert.match(text, /already saved.*\n\nHard one\n\nPlease update my plan\.$/)
})

test('extra tasks are never owed', () => {
  assert.deepEqual(names(stillOpen(parseDays(LONG_DAY), '2022-02-15')), ['Lab 2 Kiln.java Lab 2, last part', 'Music quiz Q30–44'])
})

test('a day follows the order of the plan, and a longer day adds the extra tasks', () => {
  const tasks = parseDays(LONG_DAY)[0].tasks
  assert.deepEqual(tasks.map((t) => [t.mins, t.mode, t.extra]), [[90, 'alone first', false], [60, 'new, with help', false], [30, 'quiz', false], [60, 'extra', true], [60, 'extra', true]])
  const day = (size) => fitDay(tasks, size).now.map((t) => t.head.split(' ')[0])
  assert.deepEqual(day(180), ['Lab', 'Music'])
  assert.deepEqual(day(240), ['Lab', 'Music', 'History'])
  assert.deepEqual(day(300), ['Lab', 'Music', 'History', 'Latin'])
  assert.equal(fitDay(tasks, 180).later.length, 2)
  const quick = tasks.map((t) => (t.done ? { ...t, spent: 10 } : t)) // 10 real minutes instead of the planned 60
  assert.deepEqual(fitDay(quick, 100).now.map((t) => [t.head.split(' ')[0], t.slice]), [['Lab', 90]])
  assert.deepEqual(fitDay(quick, 150).now.map((t) => t.slice), [90, 30]) // 20 minutes left: no extra task
  const today = parseDays(PLAN)[1].tasks
  assert.deepEqual(fitDay(today, 100).now.map((t) => [t.head.split(' · ')[0], t.slice, t.partial]), [['Pottery', 60, false], ['Music', 30, false], ['History', 10, true]])
})

test('day sizes start at the planned hours', () => {
  assert.deepEqual(daySizes(180).map((s) => s.label), ['3 h', '4 h', '5 h'])
  assert.deepEqual(daySizes(90).map((s) => [s.value, s.label]), [[90, '1.5 h'], [150, '2.5 h'], [210, '3.5 h']])
  assert.equal(daySizes(0)[0].value, 120)
})

test('a task knows where its work happens', () => {
  const [lab, paper, quiz] = parseDays(LONG_DAY)[0].tasks
  assert.deepEqual([lab, paper, quiz].map(isProject), [true, false, false])
  assert.deepEqual([lab, paper, quiz].map(aloneFirst), [true, false, false])
  assert.deepEqual([lab, paper, quiz].map(appLink), ['', '', '#/practice/quiz/30'])
  assert.equal(paper.head, 'Botany, 3 May 2021 Q4')
  assert.match(firstAction(paper), /^Open Botany, 3 May 2021 and/)
})

test('a solo attempt asks for marking, or for a full explanation when stuck', () => {
  const [lab, paper] = parseDays(LONG_DAY)[0].tasks
  assert.match(soloMessage(paper, { minutes: 20, answer: 'x = 2' }), /20 minutes[^]*x = 2[^]*every part[^]*Mistake type:/)
  assert.match(soloMessage(lab, { minutes: 5, project: true }), /project files[^]*run the tests/)
  const stuck = soloMessage(paper, { minutes: 9, stuck: true })
  assert.match(stuck, /I'm stuck[^]*nothing written yet[^]*Explain that part fully/)
  assert.doesNotMatch(stuck, /examiner/)
})

test('a practice address can name the first question or a paper', () => {
  assert.deepEqual(practiceRoute('quiz/30'), { tab: 'quiz', rest: '30' })
  assert.deepEqual([practiceRoute('due'), practiceRoute(''), practiceRoute('mistakes/Paper 1/2')], [{ tab: 'due', rest: '' }, { tab: '', rest: '' }, { tab: 'mistakes', rest: 'Paper 1/2' }])
})

test('exam mistakes are grouped by course, retained ones last', () => {
  const items = [{ from_exam: true, course: 'Botany', state: 'retained', key: 1 }, { from_exam: true, course: 'Botany', state: 'new', key: 2 },
    { from_exam: true, course: 'Botany', state: 'retry', key: 3 }, { from_exam: false, course: 'Botany', key: 4 }, { from_exam: true, course: '', state: 'new', key: 5 }]
  const got = mistakesByCourse(items)
  assert.deepEqual(Object.fromEntries(Object.entries(got).map(([c, l]) => [c, l.map((x) => x.key)])), { Botany: [3, 2, 1], Other: [5] })
  assert.deepEqual(Object.keys(mistakesByCourse(items, 'botany')), ['Botany'])
})

test('questions of an older paper wait behind the paper until they are tried', () => {
  const items = [{ paper: true, course: 'Botany', source: '3 May 2021, Q4', state: 'new' }, { paper: true, course: 'Botany', source: '3 May 2021, Q5', state: 'retry' },
    { paper: true, course: 'Botany', source: '3 May 2021, Q6', state: 'new' }, { from_exam: true, course: 'Botany', source: '4 June 2021, Q1', state: 'new' }]
  assert.deepEqual(openPapers(items), [{ name: '3 May 2021', course: 'Botany', left: 2 }])
  assert.deepEqual(mistakesByCourse(items).Botany.map((x) => x.source), ['3 May 2021, Q5', '4 June 2021, Q1'])
  assert.equal(mistakesByCourse(items, '3 May 2021').Botany.length, 3)
})

test('a task starts with a named place', () => {
  assert.match(firstAction({ head: 'Botany · Paper A · Q2 · ~40 min', place: '' }), /^Open Paper A, Q2 and/)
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
  assert.match(text, /answer is A\) one/)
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

test('not being sure asks the tutor for a full explanation', () => {
  const text = tutorQuestion({ n: 3, text: 'Pick.', options: ['one', 'two', 'three'] }, '', 'C')
  assert.match(text, /not sure\. The answer is C\) three/)
  assert.doesNotMatch(text, /undefined/)
})

test('a topic session: what is due, the lesson once, the questions, the missed ones again', () => {
  const ids = (s, again) => sessionSteps(s, again).map((x) => x.id)
  const s = { review: [{ n: 1 }], lesson: 'Text', read: false, questions: [{ n: 2 }] }
  assert.deepEqual(ids(s), ['review', 'lesson', 'questions'])
  assert.deepEqual(ids({ ...s, review: [], read: true }, [{ n: 2 }]), ['questions', 'again'])
})

test('the state of a topic in one line', () => {
  const t = { marks: ['new', 'new'], new: 2, helped: 1, back: null }
  assert.equal(topicStatus(t), '2 questions, 1 seen before with help')
  assert.equal(topicStatus({ ...t, marks: ['safe', 'new'], new: 1 }), '1 of 2 answered')
  const done = { marks: ['safe', 'once'], new: 0, back: '2022-02-14' }
  assert.equal(topicStatus(done, '2022-02-10'), '1 of 2 safe, back on 14 Feb')
  assert.equal(topicStatus(done, '2022-02-14'), '1 of 2 safe, repeat today')
  assert.equal(topicStatus({ marks: ['safe'], new: 0, ready: true }), 'Ready')
})

test('a note update says what was added', () => {
  assert.equal(noteText({ status: 'saved', did: ['question', 'solution', 'lesson'] }), 'Added the question, the official solution and a line about your mistake to your notes.')
  assert.equal(noteText({ status: 'saved', did: ['lesson'] }), 'Added a line about your mistake to your notes.')
  assert.match(noteText({ status: 'same', did: [] }), /Nothing new/)
  assert.match(noteText({ status: 'undone', did: ['lesson'] }), /back as it was/)
})

test('a choice and its working are one text and come apart again', () => {
  const options = ['$\\frac{1}{2}$', 'none. Really', '', 'x; y']
  for (const [choice, work] of [[['A'], ''], [['B'], 'because\n\n1 + 1 '], [['C'], '\nlate'], [['A', 'D'], 'two'], [[], 'only working']])
    assert.deepEqual(splitChoice(withChoice(work, choice, options), options), { choice, work })
  assert.equal(withChoice('', ['A'], options), 'My choice: A. $\\frac{1}{2}$')
  assert.equal(withChoice('', ['C'], options), 'My choice: C')
  assert.deepEqual(splitChoice('My choice: A', undefined), { choice: [], work: 'My choice: A' })
})

test('asking about a marked question brings the question, the options, the try and the explanation', () => {
  const item = { skill: 'Leaf count', prompt: 'How many?', source: 'Paper 1, Q2', options: ['two', 'three'] }
  const said = askAbout(item, 'My choice: A. two', { feedback: 'Count again.' })
  for (const part of ['Paper 1, Q2', 'How many?', 'B. three', 'My choice: A. two', 'Count again.']) assert.ok(said.includes(part), part)
  assert.ok(askAbout({ ...item, options: ['', ''] }, ' ', { feedback: 'x' }).includes('did not know how to start'))
  assert.ok(!askAbout({ ...item, options: ['', ''] }, '', { feedback: 'x' }).includes('A. '))
})

test('a session counts quiet work but not a long break', () => {
  const min = 60000, c = sessionClock(0, 5)
  c.active(10 * min)
  assert.equal(c.minutes(30 * min), 35) // 20 quiet minutes on paper
  assert.equal(c.away(30 * min), false)
  assert.equal(c.minutes(400 * min), 45) // asleep: half an hour of it at most
  assert.equal(c.away(400 * min), true)
  c.active(400 * min)
  assert.equal(c.minutes(402 * min), 47)
  assert.equal(sessionClock(0).minutes(0), 0.1)
})

test('a chat is offered for its own task, also when the plan text changed, and not once it is done', () => {
  const days = parseDays('### Mon 9 Nov\n- [ ] **Leaves Q1** (~30 min): Read the page first.\n- [x] **Roots Q2** (~30 min): Draw it.\n- [x] Review: chapter 1\n- [ ] Review: chapter 2\n')
  const [leaves, roots, one, two] = days[0].tasks
  const resumes = [{ chat: 'a', task: 'Leaves Q1 (~30 min): Name three.' }, { chat: 'b', task: roots.text }, { chat: 'c', task: '' },
    { chat: 'd', task: 'An old one: x' }, { chat: 'e', task: 'Review: chapter 1' }]
  assert.equal(resumeOf(leaves, resumes, days).chat, 'a')
  assert.equal(resumeOf(one, resumes, days).chat, 'e')
  assert.equal(resumeOf(two, resumes, days), undefined)
  assert.deepEqual(openResumes(resumes, days).map((r) => r.chat), ['a', 'c', 'd'])
  assert.deepEqual(openResumes(undefined, days), [])
})

test('a task opens at its own questions, in working order', () => {
  assert.deepEqual(questionsIn('Q4–6 and Q9, 20 min'), [4, 5, 6, 9])
  assert.deepEqual(questionsIn('Q1, Q2 and Q9'), [1, 2, 9])
  const src = ['### Sun 9 May', '- [ ] [Botany, 3 May 2021](#/practice/mistakes/3%20May%202021) **Q2 and Q5** (~60 min, alone first): First do Q4 of [1 April 2021](#/practice/mistakes/1%20April%202021) once more from blank. Then the two. If time runs out, leave Q7 for Tuesday.',
    '- [ ] [Botany, 2 June 2021](#/practice/mistakes/2%20June%202021) **The whole paper** (~60 min): Warm up with Q1 from the same paper.'].join('\n')
  const [day] = parseDays(src)
  const item = (source) => ({ source })
  const items = ['3 May 2021, Q2', '3 May 2021, Q5', '3 May 2021, Q7', '1 April 2021, Q4', '2 June 2021, Q1', '2 June 2021, Q3'].map(item)
  assert.deepEqual(plannedItems([day.tasks[0]], items).map((x) => x.source), ['1 April 2021, Q4', '3 May 2021, Q2', '3 May 2021, Q5'])
  assert.deepEqual(plannedItems([day.tasks[1]], items).map((x) => x.source), ['2 June 2021, Q1', '2 June 2021, Q3'])
  assert.equal(startLink(day.tasks[0]), '#/practice/mistakes/3%20May%202021/today/2')
  assert.deepEqual(splitStart('3 May 2021/today/2'), { rest: '3 May 2021', start: true, line: 2 })
  assert.deepEqual(splitStart('3 May 2021'), { rest: '3 May 2021', start: false, line: 0 })
  assert.deepEqual(pageTasks([day], day.date, onPaper('3 May 2021')).map((t) => t.line), [2])
  assert.deepEqual(pageTasks([day], day.date, onPaper(''), { start: true, line: 3 }).map((t) => t.line), [3])
})

test('a drill task opens at its lesson and its exercises', () => {
  const list = [{ id: 'one', skill: 'Count first' }, { id: 'two', skill: 'The best' }, { id: 'three', skill: 'Below' }]
  const plan = (line) => plannedDrills(parseDays(`### Sun 9 May\n${line}`)[0].tasks, 'sql', list)
  assert.deepEqual(plan('- [ ] [Drills](#/drills/sql/three) **Steps** (~30 min): Read [[Course/Steps|Steps]] first, then **The best** and **Count first**.'),
    { lesson: { path: 'Course/Steps.md', title: 'Steps' }, ids: ['two', 'one'] })
  assert.deepEqual(plan('- [ ] [Drills](#/drills/sql) **Exercises 2 to 3** (~30 min): Go.').ids, ['two', 'three'])
  assert.deepEqual(plan('- [ ] [Drills](#/drills/sql/three) **Steps** (~30 min): Go.').ids, ['three'])
  assert.deepEqual(plan('- [ ] [Drills](#/drills/sql) **Warm-up** (~10 min): Go.'), { lesson: null, ids: [] })
  const [t] = parseDays('### Sun 9 May\n- [ ] [Drills](#/drills/sql/one) **Steps** (~30 min): Go.')[0].tasks
  assert.equal(startLink(t), '#/drills/sql/today/2')
  assert.ok(onDrill('sql')(t) && !onDrill('algebra')(t))
})
