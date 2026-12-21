import { memo, useState } from 'react'
import { Check, Eye, EyeOff, Loader2, PanelRightClose, Pencil, Pin, PinOff, RefreshCw, RotateCcw, X } from 'lucide-react'
import { api } from '../api'
import Markdown from './Markdown'
import { useToast } from './ui'
import { FIELDS, KIND_LABEL, hasContent } from '../workspace'

/** One part of the workspace. Editing or pinning keeps the student's text; unpinning goes back to the automatic one. */
function Field({ def, field, onPatch }) {
  const [draft, setDraft] = useState(null) // null = not editing
  const [saving, setSaving] = useState(false)
  const value = field?.value || ''
  const patch = async (body) => {
    setSaving(true)
    const ok = await onPatch(body)
    setSaving(false)
    return ok
  }
  const save = async () => { if (await patch({ set: { [def.id]: draft } })) setDraft(null) }
  return (
    <section className={`ws-field ws-${def.id}`} aria-label={def.label}>
      <div className="ws-label">
        <span>{def.label}</span>
        {draft == null && (
          <span className={`ws-tools ${field?.pinned ? 'pinned' : ''}`}>
            <button className="msg-act" onClick={() => setDraft(value)} title="Edit (your text is kept)" aria-label={`Edit ${def.label}`}><Pencil size={12} /></button>
            <button className="msg-act" disabled={saving || (!value && !field?.pinned)} aria-pressed={!!field?.pinned}
              onClick={() => patch(field?.pinned ? { unpin: [def.id] } : { pin: [def.id] })}
              title={field?.pinned ? 'Pinned: automatic updates do not change it. Click to go back to the automatic text' : 'Pin: keep this text as it is'}
              aria-label={field?.pinned ? `Unpin ${def.label}` : `Pin ${def.label}`}>
              {field?.pinned ? <PinOff size={12} /> : <Pin size={12} />}
            </button>
          </span>
        )}
      </div>
      {draft != null ? (
        <div className="ws-edit">
          <textarea autoFocus value={draft} rows={def.id === 'solution' || def.id === 'exercise' ? 8 : 3} disabled={saving}
            aria-label={def.label} onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') { e.preventDefault(); setDraft(null) }
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save() }
            }} />
          <div className="row">
            <button className="btn small primary" onClick={save} disabled={saving}>{saving ? <Loader2 size={13} className="spin" /> : 'Save and pin'}</button>
            <button className="btn small ghost" onClick={() => setDraft(null)} disabled={saving}>Cancel</button>
          </div>
        </div>
      ) : value ? <Markdown source={value} /> : <div className="muted small">{def.empty}</div>}
      {draft == null && field?.newer && (
        <button className="link tiny" onClick={() => patch({ unpin: [def.id] })} disabled={saving}>A newer automatic version is available: use it</button>
      )}
    </section>
  )
}

/** One practice question. Its answer is fetched only when the student asks for it, and kept only in this card. */
function PracticeCard({ item, chatId, onWorkspace }) {
  const toast = useToast()
  const [answer, setAnswer] = useState(null)
  const [busy, setBusy] = useState(false)
  const base = `/api/chats/${chatId}/workspace/practice/${item.id}`
  const run = async (fn) => {
    setBusy(true)
    try { await fn() } catch (e) { toast({ kind: 'error', text: e.message }) }
    setBusy(false)
  }
  const reveal = () => run(async () => {
    const r = await api(`${base}/reveal`, { method: 'POST' })
    setAnswer(r.answer)
    onWorkspace(r.workspace)
  })
  const result = (value) => run(async () => {
    onWorkspace(await api(`${base}/result`, { method: 'POST', body: { result: value } }))
    setAnswer(null)
  })
  const dismiss = () => run(async () => onWorkspace(await api(base, { method: 'DELETE' })))
  return (
    <article className={`ws-practice ${item.status}`}>
      <div className="ws-practice-head">
        <span className={`ws-kind k-${item.kind}`}>{KIND_LABEL[item.kind] || item.kind}</span>
        <Markdown source={item.skill} className="inline-md" />
        {item.status === 'got_it' && <Check size={13} className="ok" aria-label="Got it" />}
        {item.status === 'again' && <RotateCcw size={12} className="muted" aria-label="Practise again" />}
        <button className="msg-act ws-dismiss" onClick={dismiss} disabled={busy} title="Remove this question" aria-label="Remove this question"><X size={12} /></button>
      </div>
      <Markdown source={item.prompt} />
      {item.source && <div className="muted tiny">From: {item.source}</div>}
      {answer == null ? (
        <button className="btn small" onClick={reveal} disabled={busy}>{busy ? <Loader2 size={13} className="spin" /> : <Eye size={13} />} Show answer</button>
      ) : (
        <div className="ws-answer">
          <Markdown source={answer} />
          <div className="row">
            <button className="btn small" onClick={() => result('got_it')} disabled={busy}><Check size={13} /> Got it</button>
            <button className="btn small" onClick={() => result('again')} disabled={busy}><RotateCcw size={13} /> Not yet</button>
            <button className="btn small ghost" onClick={() => setAnswer(null)}><EyeOff size={13} /> Hide</button>
          </div>
        </div>
      )}
    </article>
  )
}

/** The panel beside the chat. Memoized: typing a message must not re-render its Markdown and math. */
export default memo(function ExerciseWorkspace({ chatId, workspace, behind, canRefresh, onWorkspace, onClose }) {
  const toast = useToast()
  const [refreshing, setRefreshing] = useState(false)
  const patch = async (body) => {
    try { onWorkspace(await api(`/api/chats/${chatId}/workspace`, { method: 'PATCH', body })); return true } catch (e) {
      toast({ kind: 'error', text: e.message })
      return false
    }
  }
  const refresh = async () => {
    setRefreshing(true)
    try { onWorkspace(await api(`/api/chats/${chatId}/workspace/refresh`, { method: 'POST' })) } catch (e) {
      toast({ kind: 'error', title: 'Workspace not updated', text: e.message })
    }
    setRefreshing(false)
  }
  const content = hasContent(workspace)
  return (
    <aside className="workspace" aria-label="Exercise workspace">
      <header className="ws-head">
        <div className="grow">
          <h3>Exercise workspace</h3>
          <div className="muted tiny">
            {refreshing ? 'Updating from the chat…' : !workspace?.covers_ts ? 'Updates by itself while you work'
              : behind > 0 ? `${behind} newer message${behind > 1 ? 's' : ''} not included yet` : 'Up to date'}
          </div>
        </div>
        <button className="icon-btn ghost" onClick={refresh} disabled={refreshing || !canRefresh} title="Update from the chat now" aria-label="Update the workspace now">
          <RefreshCw size={15} className={refreshing ? 'spin' : ''} />
        </button>
        <button className="icon-btn ghost" onClick={onClose} title="Close the workspace" aria-label="Close the workspace"><PanelRightClose size={16} /></button>
      </header>
      <div className="ws-body">
        {!content && <p className="muted small">Nothing here yet. It fills in after an answer or two. For an older chat, press the update button above.</p>}
        {FIELDS.map((f) => <Field key={f.id} def={f} field={workspace?.fields?.[f.id]} onPatch={patch} />)}
        {workspace?.practice?.length > 0 && (
          <section className="ws-field" aria-label="Practice">
            <div className="ws-label"><span>Practice</span></div>
            {workspace.practice.map((p) => <PracticeCard key={p.id} item={p} chatId={chatId} onWorkspace={onWorkspace} />)}
          </section>
        )}
      </div>
    </aside>
  )
})
