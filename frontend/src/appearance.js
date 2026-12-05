// Appearance: theme, accent color, chat text size and reading width. Stored in this browser (localStorage) and
// applied as attributes on <html>, so the CSS does all the work. index.html applies the saved values before the
// first paint, so there is no flash of the wrong theme.
import { useCallback, useEffect, useState } from 'react'

export const THEMES = [
  { id: 'dark', label: 'Dark', mode: 'dark', swatch: ['#0e1015', '#161a22', '#8aa2ff'] },
  { id: 'light', label: 'Light', mode: 'light', swatch: ['#f6f5f2', '#ffffff', '#3f5bd9'] },
  { id: 'black', label: 'Black', mode: 'dark', swatch: ['#000000', '#0c0c0e', '#8aa2ff'] },
  { id: 'arctic', label: 'Arctic', mode: 'dark', swatch: ['#2e3440', '#3b4252', '#88c0d0'] },
  { id: 'night', label: 'Purple night', mode: 'dark', swatch: ['#22212c', '#282a36', '#bd93f9'] },
  { id: 'sol-dark', label: 'Solarized dark', mode: 'dark', swatch: ['#002b36', '#073642', '#268bd2'] },
  { id: 'sol-light', label: 'Solarized light', mode: 'light', swatch: ['#fdf6e3', '#fffbef', '#268bd2'] },
  { id: 'paper', label: 'Paper', mode: 'light', swatch: ['#f4ecd8', '#fbf6ea', '#a0522d'] },
]

// '' = the theme's own accent
export const ACCENTS = [
  { id: '', label: 'Theme default' },
  { id: 'blue', label: 'Blue', color: '#5b7cfa' },
  { id: 'violet', label: 'Violet', color: '#9b6cf0' },
  { id: 'teal', label: 'Teal', color: '#1fa8a0' },
  { id: 'green', label: 'Green', color: '#3fa55b' },
  { id: 'orange', label: 'Orange', color: '#e0812a' },
  { id: 'pink', label: 'Pink', color: '#e0559a' },
]

export const TEXT_SIZES = [
  { id: 's', label: 'Small' },
  { id: 'm', label: 'Default' },
  { id: 'l', label: 'Large' },
  { id: 'xl', label: 'Larger' },
]

export const WIDTHS = [
  { id: 'narrow', label: 'Narrow' },
  { id: 'normal', label: 'Default' },
  { id: 'wide', label: 'Wide' },
]

const DEFAULTS = { theme: 'dark', accent: '', text: 'm', width: 'normal' }
const KEYS = { theme: 'scaffold-theme', accent: 'scaffold-accent', text: 'scaffold-text', width: 'scaffold-width' }
const VALID = {
  theme: THEMES.map((t) => t.id),
  accent: ACCENTS.map((a) => a.id),
  text: TEXT_SIZES.map((t) => t.id),
  width: WIDTHS.map((w) => w.id),
}

function read() {
  const out = { ...DEFAULTS }
  for (const k of Object.keys(KEYS)) {
    try {
      const v = localStorage.getItem(KEYS[k])
      if (v !== null && VALID[k].includes(v)) out[k] = v
    } catch (e) { /* private mode */ }
  }
  return out
}

function apply(a) {
  const el = document.documentElement
  el.dataset.theme = a.theme
  el.dataset.mode = THEMES.find((t) => t.id === a.theme)?.mode || 'dark'
  if (a.accent) el.dataset.accent = a.accent
  else delete el.dataset.accent
  el.dataset.text = a.text
  el.dataset.width = a.width
}

export function useAppearance() {
  const [a, setA] = useState(read)
  useEffect(() => {
    apply(a)
    for (const k of Object.keys(KEYS)) {
      try { localStorage.setItem(KEYS[k], a[k]) } catch (e) { /* private mode */ }
    }
  }, [a])
  const set = useCallback((patch) => setA((cur) => ({ ...cur, ...patch })), [])
  return [a, set]
}
