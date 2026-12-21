import test from 'node:test'
import assert from 'node:assert/strict'
import { alternatives, chatModel, isLimit, leftText, tightest } from '../src/models.js'

const limits = {
  codex: [{ label: '5 hours', left: 90 }, { label: 'week', left: 0 }],
  antigravity: [{ label: 'week', left: 0, models: 'gemini' }, { label: 'week', left: 98, models: 'other' }],
  claude_code: [{ label: 'week', left: 30 }],
}
const ready = { ready: true }
const catalog = {
  codex: { status: ready, preset: { provider: 'codex', model: 'gpt', effort: 'low' } },
  claude_code: { status: ready, preset: { provider: 'claude_code', model: 'sonnet', effort: 'low' } },
  antigravity: { status: ready, preset: { provider: 'antigravity', model: 'gemini-x', effort: 'low' }, spare: { provider: 'antigravity', model: 'claude-x', effort: 'low' } },
}

test('the window with the least left counts, per kind of model', () => {
  assert.equal(tightest(limits, 'codex', 'gpt').left, 0)
  assert.equal(tightest(limits, 'antigravity', 'gemini-x').left, 0)
  assert.equal(tightest(limits, 'antigravity', 'claude-x').left, 98)
  assert.equal(tightest(limits, 'openai', 'x'), null)
})

test('after a limit, only plans with something left are offered, the fullest first', () => {
  const names = (from, l = limits) => alternatives(catalog, l, from).map((c) => c.model)
  assert.deepEqual(names({ provider: 'codex', model: 'gpt' }), ['claude-x', 'sonnet'])
  assert.deepEqual(names({ provider: 'antigravity', model: 'gemini-x' }), ['claude-x', 'sonnet'])
  assert.deepEqual(names({ provider: 'claude_code', model: 'sonnet' }, null), ['gpt', 'gemini-x', 'claude-x'])
  assert.deepEqual(alternatives(null, null, { provider: 'codex' }), [])
})

test('a chat answers with its own choice, then its thread, then the default', () => {
  const tutor = { provider: 'openai', model: 'd', effort: '' }
  assert.equal(chatModel({ engine: { model: 'e' }, codex: { model: 'c' } }, tutor).model, 'e')
  assert.deepEqual(chatModel({ codex: { model: 'c', effort: 'low' } }, tutor), { provider: 'codex', model: 'c', effort: 'low' })
  assert.equal(chatModel({}, tutor), tutor)
})

test('the limit text and the message that offers another plan', () => {
  assert.match(leftText({ label: 'week', left: 12, resets: Date.UTC(2030, 0, 2, 12) / 1000 }, Date.UTC(2030, 0, 1)), /^12% left this week, resets Wed \d\d:\d\d$/)
  assert.equal(leftText({ label: '5 hours', left: 3 }), '3% left in this 5-hour window')
  assert.ok(isLimit("You've hit the usage limit of your ChatGPT plan"))
  assert.ok(!isLimit('Scaffold is offline'))
})
