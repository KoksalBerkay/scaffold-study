import test from 'node:test'
import assert from 'node:assert/strict'
import { dropped, hasFiles, isFilePath } from '../src/drop.js'

const data = (files, text = '') => ({ files, types: files.length ? ['Files'] : ['text/plain'], getData: () => text })

test('a dropped photo is attached, also when its path comes along', () => {
  const photo = { name: 'page.jpg' }
  assert.deepEqual(dropped(data([photo], '/Users/me/My Notes/page.jpg')), { files: [photo], problem: '' })
  assert.equal(hasFiles(data([photo])), true)
})

test('a path without the file is refused with a reason', () => {
  for (const p of ['/Users/me/My Notes/page 1.jpg', 'file:///Users/me/page.PNG', '~/scan.pdf', "'/tmp/a.heic'", 'C:\\photos\\a.png']) assert.ok(dropped(data([], p)).problem, p)
})

test('ordinary text goes in the box', () => {
  for (const t of ['The answer is in page.jpg', 'y1 = Y0 / S', '/usr/bin/env python', 'https://example.com/a.png', '/a.png\nand more']) assert.equal(isFilePath(t), false, t)
  assert.deepEqual(dropped(data([], 'S = 0')), { files: [], problem: '' })
})
