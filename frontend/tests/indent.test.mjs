import test from 'node:test'
import assert from 'node:assert/strict'
import { indent } from '../src/indent.js'

// `[` and `]` mark the selection, `|` a caret
const press = (marked, back = false) => {
  const caret = marked.indexOf('|')
  const text = marked.replace(/[[\]|]/g, '')
  const start = caret >= 0 ? caret : marked.indexOf('[')
  const end = caret >= 0 ? caret : marked.indexOf(']') - 1
  const r = indent(text, start, end, back)
  if (!r) return marked
  const out = text.slice(0, r.from) + r.insert + text.slice(r.to)
  return r.start === r.end ? `${out.slice(0, r.start)}|${out.slice(r.start)}` : `${out.slice(0, r.start)}[${out.slice(r.start, r.end)}]${out.slice(r.end)}`
}

test('Tab goes to the next stop, or replaces a selection inside one line', () => {
  assert.equal(press('|'), '    |')
  assert.equal(press('BEGIN\n|x'), 'BEGIN\n    |x')
  assert.equal(press('ab|c'), 'ab  |c')
  assert.equal(press('abcd|'), 'abcd    |')
  assert.equal(press('a[bc]d'), 'a   |d')
})

test('Tab with several lines selected indents each of them, but not empty lines', () => {
  assert.equal(press('BEGIN\n[a\n\nb]\nEND'), 'BEGIN\n[    a\n\n    b]\nEND')
  assert.equal(press('a[a\nb]b\nc'), '    a[a\n    b]b\nc')
  assert.equal(press('[a\nb\n]c'), '[    a\n    b\n]c')
})

test('Shift+Tab takes one indent back from every selected line', () => {
  assert.equal(press('    ab|', true), 'ab|')
  assert.equal(press('  |  ab', true), '|ab')
  assert.equal(press('x\n        a|b', true), 'x\n    a|b')
  assert.equal(press('\ta|', true), 'a|')
  assert.equal(press('[    a\n  b\nc]\n    d', true), '[a\nb\nc]\n    d')
  assert.equal(press('x\n    |', true), 'x\n|')
  assert.equal(press('ab|', true), 'ab|')
})
