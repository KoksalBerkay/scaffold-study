import { useEffect, useRef, useState } from 'react'
import { Check, Palette } from 'lucide-react'
import { ACCENTS, TEXT_SIZES, THEMES, WIDTHS } from '../appearance'

/** The theme / accent / text size / reading width menu that opens from the sidebar. */
export default function Appearance({ value, onChange, rail }) {
  const [open, setOpen] = useState(false)
  const theme = THEMES.find((t) => t.id === value.theme) || THEMES[0]
  const accent = ACCENTS.find((a) => a.id === value.accent) || ACCENTS[0]
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return
    const h = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    const k = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', h)
    document.addEventListener('keydown', k)
    return () => { document.removeEventListener('mousedown', h); document.removeEventListener('keydown', k) }
  }, [open])
  return (
    <div className={`appearance ${rail ? 'rail' : ''}`} ref={ref}>
      <button className={`icon-btn ${open ? 'on' : ''}`} onClick={() => setOpen(!open)} aria-label="Appearance" aria-expanded={open} title="Appearance">
        <Palette size={17} />
      </button>
      {open && (
        <div className="appearance-pop" role="dialog" aria-label="Appearance">
          <div className="ap-label">Theme</div>
          <div className="theme-grid">
            {THEMES.map((t) => (
              <button key={t.id} className={`theme-opt ${value.theme === t.id ? 'on' : ''}`} onClick={() => onChange({ theme: t.id })} aria-pressed={value.theme === t.id} title={t.label}>
                <span className="theme-swatch" style={{ background: t.swatch[0] }}>
                  <span style={{ background: t.swatch[1] }} />
                  <span style={{ background: t.swatch[2] }} />
                </span>
                <span className="theme-name">{t.label}</span>
              </button>
            ))}
          </div>
          <div className="ap-label">Accent <span className="ap-value">· {accent.id ? accent.label : `${theme.label}'s own`}</span></div>
          <div className="accent-row">
            {ACCENTS.map((a) => (
              <button key={a.id || 'default'} className={`accent-dot ${value.accent === a.id ? 'on' : ''} ${a.id ? '' : 'default'}`}
                style={{ background: a.color || theme.swatch[2] }} onClick={() => onChange({ accent: a.id })}
                title={a.id ? a.label : `Theme default (${theme.label}'s own accent)`} aria-label={a.id ? a.label : 'Theme default accent'} aria-pressed={value.accent === a.id}>
                {value.accent === a.id && <Check size={12} />}
              </button>
            ))}
          </div>
          <div className="ap-label">Chat text size</div>
          <div className="seg">
            {TEXT_SIZES.map((t) => (
              <button key={t.id} className={value.text === t.id ? 'on' : ''} onClick={() => onChange({ text: t.id })}>{t.label}</button>
            ))}
          </div>
          <div className="ap-label">Reading width</div>
          <div className="seg">
            {WIDTHS.map((w) => (
              <button key={w.id} className={value.width === w.id ? 'on' : ''} onClick={() => onChange({ width: w.id })}>{w.label}</button>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
