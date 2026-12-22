import test from 'node:test'
import assert from 'node:assert/strict'
import { awayMinutes, nextPlace, resumed } from '../src/topicSession.js'

const s = { review: [], lesson: 'Text', read: false, questions: [{ n: 1 }, { n: 2 }] }
const kept = { id: 'warm', day: '2022-02-14', s, at: { step: 1, i: 0 }, again: [{ n: 1 }], answered: true, missed: [], counts: { wrong: 1 }, minutes: 6, last: 0 }

test('time away counts up to a quarter of an hour, a long break not at all', () => {
  assert.equal(awayMinutes(4 * 60000), 4)
  assert.equal(awayMinutes(40 * 60000), 15)
  assert.equal(awayMinutes(90 * 60000), 0)
})

test('the way through a session: lesson, questions, the missed ones again, end', () => {
  const places = [{ step: 0, i: 0 }]
  while (places.length < 9) { const p = nextPlace(s, [{ n: 1 }], places.at(-1)); if (!p) break; places.push(p) }
  assert.deepEqual(places.map((p) => `${p.step}.${p.i}`), ['0.0', '1.0', '1.1', '2.0'])
})

test('a session goes on after the answered question, with its missed ones and its time', () => {
  const r = resumed(kept, { now: 5 * 60000, day: '2022-02-14' })
  assert.deepEqual([r.at, r.minutes, r.answered, r.again], [{ step: 1, i: 1 }, 11, false, [{ n: 1 }]])
  assert.deepEqual(resumed({ ...kept, answered: false }, { now: 0, day: '2022-02-14' }).at, kept.at)
  assert.equal(resumed({ ...kept, at: { step: 2, i: 0 } }, { now: 0, day: '2022-02-14' }), null) // that was the last one
  assert.equal(resumed(kept, { now: 0, day: '2022-02-15' }), null)
  assert.equal(resumed(null), null)
})
