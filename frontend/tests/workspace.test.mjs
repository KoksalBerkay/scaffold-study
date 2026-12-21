import test from 'node:test'
import assert from 'node:assert/strict'
import { hasContent, newerWorkspace, panelOpen, poolNotice, uncovered } from '../src/workspace.js'

test('a slow, older response does not replace a newer workspace', () => {
  const shown = { rev: 5 }
  assert.equal(newerWorkspace(shown, { rev: 4 }), shown)
  assert.equal(newerWorkspace(shown, { rev: 6 }).rev, 6)
  assert.equal(newerWorkspace(shown, null), shown)
  assert.equal(newerWorkspace(null, { rev: 0 }).rev, 0)
})

test('content and messages not covered yet', () => {
  assert.equal(hasContent(null), false)
  assert.equal(hasContent({ fields: { resume: { value: '' } }, practice: [] }), false)
  assert.equal(hasContent({ fields: { resume: { value: 'x' } }, practice: [] }), true)
  const messages = [{ role: 'user', ts: 1 }, { role: 'assistant', ts: 2 }, { role: 'event', ts: 3 }, { role: 'user', ts: 4 }]
  assert.equal(uncovered({ covers_ts: 2 }, messages), 1)
  assert.equal(uncovered({ covers_ts: 0 }, messages), 0)
})

test('the panel opens by itself only on a wide window with something to show', () => {
  const base = { choice: null, wide: true, preference: null, content: true }
  assert.equal(panelOpen(base), true)
  assert.equal(panelOpen({ ...base, content: false }), false)
  assert.equal(panelOpen({ ...base, wide: false }), false)
  assert.equal(panelOpen({ ...base, preference: '0' }), false)
  assert.equal(panelOpen({ ...base, wide: false, choice: true }), true)
  assert.equal(panelOpen({ ...base, choice: false }), false)
})

test('the Codex notice covers pause, retry and sign-in', () => {
  assert.equal(poolNotice({ state: 'ok' }, 0), null)
  assert.match(poolNotice({ state: 'paused', retry_at: 300 }, 0).detail, /about 5 min/)
  assert.match(poolNotice({ state: 'paused', retry_at: 300 }, 400).detail, /next call/)
  assert.match(poolNotice({ state: 'signed_out' }, 0).detail, /codex login/)
})
