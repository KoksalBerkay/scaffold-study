import test from 'node:test'
import assert from 'node:assert/strict'
import { inlineMarkup, preprocess, tagify } from '../src/tags.js'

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

test('table cells in the notes editor show code as it was typed', () => {
  const html = (s) => inlineMarkup(s, (m) => `<math>${m}</math>`)
  assert.equal(html('`[[ -z "$a" ]]`'), '<code>[[ -z &quot;$a&quot; ]]</code>')
  assert.equal(html('`${d[0]}`, `${d[1]}` and `a ** b ** c`'), '<code>${d[0]}</code>, <code>${d[1]}</code> and <code>a ** b ** c</code>')
  assert.equal(html('**$x$** in [[Roots#Hairs|hairs]] < [up](#top)'), '<strong><math>x</math></strong> in <span class="lp-wikilink" data-wiki="Roots#Hairs">hairs</span> &lt; <span class="lp-link" data-href="#top">up</span>')
  assert.equal(html('[[#^one]]'), '<span class="lp-wikilink" data-wiki="#^one">one</span>')
})
