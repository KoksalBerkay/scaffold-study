import { useEffect, useRef, useState } from 'react'
import { ImagePlus, Loader2, Timer, X } from 'lucide-react'
import { upload } from '../api'
import { useToast } from './ui'
import { clock } from '../practice'
import { dropped, hasFiles } from '../drop'

/** Counts up from `started` (ms), with `spent` seconds from before. `started` null = paused. */
export function Stopwatch({ started, spent = 0, hint }) {
  const [, tick] = useState(0)
  useEffect(() => { const t = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(t) }, [])
  return <span className="solo-clock" role="timer"><Timer size={15} /> {clock(Math.floor(spent + (started ? (Date.now() - started) / 1000 : 0)))}{hint && <span className="muted small"> {hint}</span>}</span>
}

/** Photos of handwritten work: chosen, or pasted or dropped on the box that uses `onPaste` and `onDrop`. */
export function useAttachments(atts, setAtts) {
  const toast = useToast()
  const [uploading, setUploading] = useState(false)
  const add = async (files) => {
    if (!files.length) return
    setUploading(true)
    for (const f of files) {
      try { const r = await upload(f); setAtts((a) => [...a, { id: r.id, name: r.name, kind: r.kind, url: r.url }]) } catch (e) { toast({ kind: 'error', text: e.message }) }
    }
    setUploading(false)
  }
  const take = (e, data) => {
    const { files, problem } = dropped(data)
    if (!files.length && !problem) return // plain text: the browser puts it in the box
    e.preventDefault()
    if (problem) toast({ kind: 'error', text: problem })
    else add(files)
  }
  return { uploading, add, onPaste: (e) => take(e, e.clipboardData), onDrop: (e) => take(e, e.dataTransfer) }
}

export default function AnswerBox({ text, setText, atts, setAtts, disabled, rows = 6, placeholder, onSubmit }) {
  const file = useRef(null)
  const { uploading, add, onPaste, onDrop } = useAttachments(atts, setAtts)
  const [over, setOver] = useState(false)
  const canDrop = !disabled && !uploading
  return (
    <div className={`answer-box ${over ? 'over' : ''}`}
      onDragOver={(e) => { if (canDrop && hasFiles(e.dataTransfer)) { e.preventDefault(); setOver(true) } }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOver(false) }}
      onDrop={(e) => { setOver(false); if (canDrop) onDrop(e); else e.preventDefault() }}>
      <textarea rows={rows} value={text} disabled={disabled} aria-label="Your answer" placeholder={placeholder} onPaste={onPaste}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); onSubmit?.() } }} />
      <div className="row">
        <button type="button" className="btn small ghost" disabled={disabled || uploading} onClick={() => file.current.click()}>
          {uploading ? <Loader2 size={13} className="spin" /> : <ImagePlus size={13} />} Add a photo</button>
        <input ref={file} type="file" hidden multiple accept="image/*,.pdf" onChange={(e) => { add([...e.target.files]); e.target.value = '' }} />
        {atts.map((a) => (
          <span key={a.id} className="chip">{a.kind === 'image' && <img src={a.url} alt="" />}{a.name}<button type="button" className="link" disabled={disabled} aria-label={`Remove ${a.name}`} onClick={() => setAtts((x) => x.filter((y) => y.id !== a.id))}><X size={12} /></button></span>
        ))}
      </div>
    </div>
  )
}
