import test from 'node:test'
import assert from 'node:assert/strict'
import { preprocess, tagify } from '../src/tags.js'

test('tags are marked, links into the app and headings are left alone', () => {
  assert.equal(tagify('see #exam and (#os/fork)'), 'see [#exam](tag:exam) and ([#os/fork](tag:os/fork))')
  for (const same of ['[Drills](#/drills/sql) first', '[x](#/practice/mistakes/1%20May)', '[up](#top)', '# Title', '`#code`', 'C#x'])
    assert.equal(tagify(same), same)
})

test('note links and math are read, but never in code', () => {
  assert.equal(preprocess('see [[Botany/Leaves|leaves]] and [[Roots#Hairs]]'), 'see [leaves](wiki:Botany%2FLeaves) and [Roots](wiki:Roots%23Hairs)')
  assert.equal(preprocess('\\(x\\) and \\[y\\]'), '$x$ and $$y$$')
  assert.equal(preprocess('> [!note] Hi `[[ a ]]`\ntext ^id'), '> **Hi `[[ a ]]`**\ntext')
  for (const same of ['`[[ "$day" != "XX" ]]`', '```bash\nif [[ -z "$a" ]]; then\nfind . \\( -name x \\)\necho a ^b\n```', '```bash\nif [[ -z "$a" ]]', 'I typed [[ "$day" != "XX" ]] here', '`\\(a\\)`'])
    assert.equal(preprocess(same), same)
})
