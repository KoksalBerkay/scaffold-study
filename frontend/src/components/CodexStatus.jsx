import { useEffect, useState } from 'react'
import { AlertTriangle } from 'lucide-react'
import { api } from '../api'
import { poolNotice } from '../workspace'

/** Shown only while Scaffold's Codex calls are recovering from a refused sign-in. */
export default function CodexStatus({ full }) {
  const [status, setStatus] = useState(null)
  const [now, setNow] = useState(() => Date.now() / 1000)
  useEffect(() => {
    let live = true
    let pushed = false // an event is newer than the first load
    const h = (e) => { pushed = true; setStatus(e.detail); setNow(Date.now() / 1000) }
    window.addEventListener('scaffold:codexpool', h)
    api('/api/codex/pool').then((s) => { if (live && !pushed) setStatus(s) }).catch(() => {})
    return () => { live = false; window.removeEventListener('scaffold:codexpool', h) }
  }, [])
  const active = !!status && status.state !== 'ok'
  useEffect(() => {
    if (!active) return
    const t = setInterval(() => setNow(Date.now() / 1000), 10000)
    return () => clearInterval(t)
  }, [active])
  const n = poolNotice(status, now)
  if (!n) return null
  return (
    <span className={`codex-status ${n.tone}`} role="status" title={n.detail}>
      <AlertTriangle size={12} /> {n.label}{full && <span className="codex-status-detail">{n.detail}</span>}
    </span>
  )
}
