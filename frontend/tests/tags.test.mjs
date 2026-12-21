import test from 'node:test'
import assert from 'node:assert/strict'
import { tagify } from '../src/tags.js'

test('tags are marked, links into the app and headings are left alone', () => {
  assert.equal(tagify('see #exam and (#os/fork)'), 'see [#exam](tag:exam) and ([#os/fork](tag:os/fork))')
  for (const same of ['[Drills](#/drills/sql) first', '[x](#/practice/mistakes/1%20May)', '[up](#top)', '# Title', '`#code`', 'C#x'])
    assert.equal(tagify(same), same)
})
