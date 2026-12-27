import { useEffect, useRef, useState } from 'react'
import { ExternalLink, Loader2, Sparkles, X } from 'lucide-react'
import { api } from '../api'
import ChatView from '../views/ChatView'

/** The Tutor beside an exercise. Every exercise has one chat, and it goes on there each time.
 *  `exercise`: { kind, id }. `state()`: { work, steps?, lesson? }, what the student has written now; it is sent before every message. */
export default function TutorPanel({ exercise, title, course, state, asks, onAsked, onClose }) {
  const [chat, setChat] = useState(null)
  const [error, setError] = useState('')
  const panel = useRef(null)
  useEffect(() => {
    panel.current?.scrollIntoView({ block: 'nearest' }) // with the message box in sight
    api('/api/exercise/chat', { method: 'POST', body: { exercise, title, course } })
      .then((r) => { setChat(r.chat); if (r.asked_today) onAsked?.() }).catch((e) => setError(e.message))
  }, []) // eslint-disable-line
  const before = async () => {
    await api('/api/exercise/work', { method: 'PUT', body: { exercise, ...state() } })
    onAsked?.()
  }
  return (
    <aside ref={panel} className="card tutor-panel" aria-label="Tutor">
      <div className="tutor-panel-head">
        <Sparkles size={15} /> <b className="grow">Tutor</b>
        <span className="muted tiny">sees your current answer</span>
        {chat && <a className="icon-btn" href={`#/chat/${chat}`} title="Open this chat on its own page" aria-label="Open this chat on its own page"><ExternalLink size={14} /></a>}
        <button className="icon-btn" onClick={onClose} title="Close. The chat is kept" aria-label="Close the tutor"><X size={15} /></button>
      </div>
      {error ? <div className="callout">{error}</div> : !chat ? <p className="muted small"><Loader2 size={13} className="spin" /> Opening…</p>
        : <ChatView key={chat} chatId={chat} beside={{ before, asks }} />}
    </aside>
  )
}
