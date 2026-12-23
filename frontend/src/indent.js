// Tab in the text boxes, as in a code editor: Tab indents, Shift+Tab takes the indent back.
// Esc and then Tab moves on to the next button, so the keyboard alone still gets out of a box.
export const INDENT = 4

/** What Tab does to `text` with `start`..`end` selected: replace `from`..`to` with `insert`, then select `start`..`end`. Null if nothing changes. */
export function indent(text, start, end, back = false) {
  const first = text.lastIndexOf('\n', start - 1) + 1
  if (!back && !text.slice(start, end).includes('\n')) {
    const insert = ' '.repeat(INDENT - ((start - first) % INDENT))
    return { from: start, to: end, insert, start: start + insert.length, end: start + insert.length }
  }
  // a selection that stops at the very start of a line does not include that line
  const last = end > start && text[end - 1] === '\n' ? end - 1 : end
  const stop = text.indexOf('\n', last)
  const to = stop < 0 ? text.length : stop
  const lines = text.slice(first, to).split('\n')
  const next = lines.map((l) => {
    if (back) return l.replace(/^(\t| {1,4})/, '')
    return l.trim() ? ' '.repeat(INDENT) + l : l
  })
  const insert = next.join('\n')
  if (insert === text.slice(first, to)) return null
  // a caret keeps its place in its line, wherever the spaces before it went
  const moved = (at) => {
    let old = first, now = first
    for (let i = 0; i < lines.length; i++) {
      if (at <= old + lines[i].length) return now + Math.max(0, at - old + (at === old && !back ? 0 : next[i].length - lines[i].length))
      old += lines[i].length + 1
      now += next[i].length + 1
    }
    return now + at - old
  }
  return { from: first, to, insert, start: moved(start), end: moved(end) }
}

export function setupIndent() {
  let leaving = false // Esc was the last key: the next Tab leaves the box
  for (const type of ['focusin', 'pointerdown']) window.addEventListener(type, () => { leaving = false })
  // on window, so a box with its own use for Tab (the command menu in a chat) comes first
  window.addEventListener('keydown', (e) => {
    const box = e.target
    if (e.key !== 'Tab') { if (e.key !== 'Shift') leaving = e.key === 'Escape'; return }
    if (box.tagName !== 'TEXTAREA' || box.readOnly || e.defaultPrevented || e.isComposing || e.metaKey || e.ctrlKey || e.altKey || leaving) return
    e.preventDefault()
    const r = indent(box.value, box.selectionStart, box.selectionEnd, e.shiftKey)
    if (!r) return
    box.setSelectionRange(r.from, r.to)
    // typed in like a key press, so undo works and the page sees the change
    if (!document.execCommand(r.insert ? 'insertText' : 'delete', false, r.insert)) {
      box.setRangeText(r.insert, r.from, r.to)
      box.dispatchEvent(new Event('input', { bubbles: true }))
    }
    box.setSelectionRange(r.start, r.end)
  })
}
