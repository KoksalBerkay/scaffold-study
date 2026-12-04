// Zoom in the desktop app. A browser zooms by itself; the native window needs us to ask for it.
const KEY = 'scaffold-zoom'
const nativeZoom = () => window.pywebview?.api?.zoom

// Which way a key press zooms: 1 in, -1 out, 0 reset, null if it is not a zoom shortcut.
// Cmd+Shift+. / Cmd+Shift+, work too; what Shift+. and Shift+, type depends on the keyboard layout.
function direction(e) {
  if (!e.metaKey || e.ctrlKey || e.altKey) return null
  if (e.key === '+' || e.key === '=') return 1
  if (e.shiftKey && (e.code === 'Period' || e.key === '.')) return 1
  if (e.key === '-' || e.key === '_') return -1
  if (e.shiftKey && (e.code === 'Comma' || e.key === ',')) return -1
  if (e.key === '0') return 0
  return null
}

export function setupZoom() {
  window.addEventListener('keydown', async (e) => {
    const d = direction(e)
    if (d === null || !nativeZoom()) return
    e.preventDefault()
    e.stopPropagation()
    const level = await nativeZoom()(d, null)
    try { localStorage.setItem(KEY, level) } catch (err) { /* private mode */ }
  }, true)

  // restore the last zoom level once the app bridge is there
  const restore = () => {
    let saved = null
    try { saved = Number(localStorage.getItem(KEY)) } catch (err) { /* private mode */ }
    if (saved && nativeZoom()) nativeZoom()(0, saved)
  }
  if (nativeZoom()) restore()
  else window.addEventListener('pywebviewready', restore, { once: true })
}
