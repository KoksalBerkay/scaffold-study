import { Suspense, lazy, useCallback, useEffect, useState } from 'react'
import {
  CalendarCheck, MessageSquarePlus, NotebookText, Settings, GraduationCap, Menu, X, MessageSquare, PanelLeftClose,
  PanelLeftOpen, Target, Wrench,
} from 'lucide-react'
import { api, apiRetry, isBusy } from './api'
import { useAppearance } from './appearance'
import { ToastProvider, useToast } from './components/ui'
import Appearance from './components/Appearance'
import ChatSidebar from './components/ChatSidebar'
import PlanView from './views/PlanView'
import SettingsView from './views/SettingsView'
import NotesView from './views/NotesView'
import ChatView from './views/ChatView'
import PracticeView from './views/PracticeView'
import SoloView, { startSolo } from './views/SoloView'

/** A window opened before a rebuild asks for a file that is gone: offer a reload instead of a blank page. */
const ToolsMissing = () => (
  <div className="center-col"><div className="card stack"><span>The tools could not be loaded.</span><button className="btn primary" onClick={() => window.location.reload()}>Reload</button></div></div>
)
const localToolLoaders = import.meta.glob('./local-tools/index.jsx')
const loadLocalTools = localToolLoaders['./local-tools/index.jsx']
const hasLocalTools = !!loadLocalTools
const ToolsView = lazy(() => loadLocalTools
  ? loadLocalTools().catch(() => ({ default: ToolsMissing }))
  : Promise.resolve({ default: ToolsMissing }))

/** The sidebar collapsed to an icon rail (saved). Cmd+\ (Ctrl+\ elsewhere) toggles it. */
function useRail() {
  const [rail, setRail] = useState(() => { try { return localStorage.getItem('scaffold-rail') === '1' } catch (e) { return false } })
  useEffect(() => { try { localStorage.setItem('scaffold-rail', rail ? '1' : '0') } catch (e) { /* private mode */ } }, [rail])
  useEffect(() => {
    const k = (e) => {
      if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key === '\\') { e.preventDefault(); setRail((r) => !r) }
    }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [])
  return [rail, setRail]
}

const SHORTCUT = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent) ? '⌘\\' : 'Ctrl+\\'

function readRoute() {
  const h = window.location.hash.replace(/^#\/?/, '')
  const [view, ...rest] = h.split('/')
  if (view === 'tools' && !hasLocalTools) return { view: 'plan', arg: '' }
  return { view: view || 'plan', arg: decodeURIComponent(rest.join('/')) }
}

function Shell() {
  const toast = useToast()
  const [look, setLook] = useAppearance()
  const [rail, setRail] = useRail()
  const [route, setRoute] = useState(readRoute)
  const [chats, setChats] = useState([])
  const [pending, setPending] = useState(null) // first message for a new chat
  const [models, setModels] = useState(null)
  const [navOpen, setNavOpen] = useState(false)
  useEffect(() => { setNavOpen(false) }, [route.view, route.arg])

  useEffect(() => {
    const on = () => setRoute(readRoute())
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  const go = (view, arg = '') => { window.location.hash = `/${view}${arg ? '/' + encodeURIComponent(arg) : ''}` }

  const loadChats = useCallback(async () => {
    try { setChats(await apiRetry('/api/chats', { tries: 5 })) } catch (e) { /* keep the last list */ }
  }, [])
  useEffect(() => { loadChats() }, [loadChats, route.view])
  useEffect(() => {
    const h = () => loadChats()
    window.addEventListener('scaffold:chats', h)
    window.addEventListener('focus', h)
    return () => { window.removeEventListener('scaffold:chats', h); window.removeEventListener('focus', h) }
  }, [loadChats])
  useEffect(() => { api('/api/settings').then(setModels).catch(() => {}) }, [route.view])

  // Auto-update: when the app is rebuilt, reload as soon as nothing is in progress
  useEffect(() => {
    let first = null
    const t = setInterval(async () => {
      try {
        const { build } = await api('/api/version')
        if (first == null) first = build
        else if (build !== first && !isBusy() && document.visibilityState === 'visible') window.location.reload()
      } catch (e) { /* server restarting */ }
    }, 3000)
    return () => clearInterval(t)
  }, [])

  // Background events (notes written, memory updated)
  useEffect(() => {
    let es
    try {
      es = new EventSource('/api/events')
      es.onmessage = (m) => {
        const ev = JSON.parse(m.data)
        if (ev.type === 'memory') toast({ kind: 'success', title: 'Memory updated', text: ev.summary, timeout: 7000, action: { label: 'View', onClick: () => go('settings', 'memory') } })
        if (ev.type === 'notes') toast({ kind: 'success', title: 'Notes updated', text: ev.paths.join(', '), timeout: 7000, action: { label: 'Open', onClick: () => go('notes', ev.paths[0]) } })
        if (ev.type === 'chats') loadChats()
        if (ev.type === 'turn') window.dispatchEvent(new CustomEvent('scaffold:turn', { detail: ev.chat }))
        if (ev.type === 'notes_card') window.dispatchEvent(new CustomEvent('scaffold:notescard', { detail: ev }))
        if (ev.type === 'workspace') window.dispatchEvent(new CustomEvent('scaffold:workspace', { detail: ev.chat }))
        if (ev.type === 'codex_pool') window.dispatchEvent(new CustomEvent('scaffold:codexpool', { detail: ev.status }))
        if (ev.type === 'plan') { window.dispatchEvent(new Event('scaffold:plan')); toast({ kind: 'success', title: 'Study plan updated', text: 'Your schedule and time estimates are up to date.', timeout: 6000, action: { label: 'Open', onClick: () => go('plan') } }) }
        if (ev.type === 'bg_error') toast({ kind: 'error', title: ev.title || 'Background task failed', text: ev.message, timeout: 8000 })
      }
    } catch (e) { /* no events */ }
    return () => es?.close()
  }, [toast, loadChats])

  const newChat = async (firstMessage, meta, attachments) => {
    const c = await api('/api/chats', { method: 'POST', body: meta || {} })
    setPending(firstMessage || attachments?.length ? { text: firstMessage || '', attachments } : null)
    await loadChats()
    go('chat', c.id)
  }

  const studyTask = (rawLine, minutes) => {
    const clean = rawLine.replace(/^\s*[-*] \[[ xX]\]\s*/, '')
    const link = clean.match(/\]\((file:\/\/[^)]+)\)/)?.[1]
    const text = clean.replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').replace(/\*\*/g, '')
    const limit = minutes > 0 ? ` I have ${minutes} minutes. Choose a useful stopping point within that time.` : ''
    newChat(`I want to study this task from my plan: ${text}\n\nStart with the question itself and the point where I stopped, if I worked on it before. Then the first decision. Teach unfamiliar ideas as needed and let me try familiar ones.${limit}`,
      { task: text, pinned_files: link ? [link] : [], title: text.slice(0, 70) })
  }
  const soloTask = (t) => { startSolo(t); go('solo') }


  const tutor = models?.roles?.tutor
  return (
    <div className={`app ${navOpen ? 'nav-open' : ''} ${rail ? 'rail' : ''}`}>
      <button className="menu-toggle icon-btn" onClick={() => setNavOpen(!navOpen)} aria-label={navOpen ? 'Close menu' : 'Open menu'}>
        {navOpen ? <X size={18} /> : <Menu size={18} />}
      </button>
      {navOpen && <div className="nav-scrim" onClick={() => setNavOpen(false)} />}
      <aside className="sidebar sidebar-rail" aria-label="Navigation" aria-hidden={!rail}>
        <button className="icon-btn rail-btn" onClick={() => setRail(false)} title={`Expand sidebar (${SHORTCUT})`} aria-label="Expand sidebar"><PanelLeftOpen size={18} /></button>
        <button className="icon-btn rail-btn" onClick={() => newChat()} title="New chat" aria-label="New chat"><MessageSquarePlus size={18} /></button>
        <div className="rail-sep" />
        <button className={`icon-btn rail-btn ${route.view === 'plan' ? 'on' : ''}`} onClick={() => go('plan')} title="Study plan" aria-label="Study plan"><CalendarCheck size={18} /></button>
        <button className={`icon-btn rail-btn ${route.view === 'planchat' ? 'on' : ''}`} onClick={() => go('planchat')} title="Planner chat" aria-label="Planner chat"><MessageSquare size={17} /></button>
        <button className={`icon-btn rail-btn ${route.view === 'practice' ? 'on' : ''}`} onClick={() => go('practice')} title="Practice" aria-label="Practice"><Target size={18} /></button>
        {hasLocalTools && <button className={`icon-btn rail-btn ${route.view === 'tools' ? 'on' : ''}`} onClick={() => go('tools')} title="Interactive tools" aria-label="Interactive tools"><Wrench size={17} /></button>}
        <button className={`icon-btn rail-btn ${route.view === 'notes' ? 'on' : ''}`} onClick={() => go('notes')} title="Notes" aria-label="Notes"><NotebookText size={18} /></button>
        <div className="grow" />
        {rail && <Appearance value={look} onChange={setLook} rail />}
        <button className={`icon-btn rail-btn ${route.view === 'settings' ? 'on' : ''}`} onClick={() => go('settings')} title="Settings" aria-label="Settings"><Settings size={18} /></button>
      </aside>
      <aside className="sidebar sidebar-full" aria-hidden={rail}>
        <div className="brand">
          <span className="logo"><GraduationCap size={18} /></span>
          <span className="grow">Scaffold</span>
          <button className="icon-btn collapse-btn" onClick={() => setRail(true)} title={`Collapse sidebar (${SHORTCUT})`} aria-label="Collapse sidebar"><PanelLeftClose size={17} /></button>
        </div>
        <button className="btn primary block" onClick={() => newChat()}><MessageSquarePlus size={16} /> New chat</button>
        <nav className="nav">
          <button className={route.view === 'plan' ? 'on' : ''} onClick={() => go('plan')}><CalendarCheck size={17} /> Study plan</button>
          <button className={`sub ${route.view === 'planchat' ? 'on' : ''}`} onClick={() => go('planchat')}><MessageSquare size={15} /> Planner chat</button>
          <button className={route.view === 'practice' ? 'on' : ''} onClick={() => go('practice')}><Target size={17} /> Practice</button>
          {hasLocalTools && <button className={route.view === 'tools' ? 'on' : ''} onClick={() => go('tools')}><Wrench size={16} /> Interactive tools</button>}
          <button className={route.view === 'notes' ? 'on' : ''} onClick={() => go('notes')}><NotebookText size={17} /> Notes</button>
        </nav>
        <ChatSidebar
          chats={chats}
          activeId={route.view === 'chat' ? route.arg : null}
          onOpen={(id) => go('chat', id)}
          onNewChat={(folder) => newChat(null, { folder })}
          onChanged={async (deletedId) => { await loadChats(); if (deletedId && route.view === 'chat' && route.arg === deletedId) go('plan') }}
        />
        <div className="sidebar-foot">
          <button className={`nav-btn ${route.view === 'settings' ? 'on' : ''}`} onClick={() => go('settings')}>
            <Settings size={17} />
            <span className="grow">Settings</span>
            {tutor && <span className="model-pill" title="Tutor model">{tutor.model || tutor.provider}</span>}
          </button>
          {!rail && <Appearance value={look} onChange={setLook} />}
        </div>
      </aside>
      <main className="main">
        {route.view === 'plan' && <PlanView onStudy={studyTask} onSolo={soloTask} />}
        {route.view === 'solo' && <SoloView onAsk={newChat} />}
        {route.view === 'practice' && <PracticeView tab={route.arg} onAsk={newChat} />}
        {hasLocalTools && route.view === 'tools' && <Suspense fallback={<div className="center muted">Loading…</div>}><ToolsView tool={route.arg} /></Suspense>}
        {route.view === 'notes' && <NotesView initial={route.arg} />}
        {route.view === 'settings' && <SettingsView section={route.arg} onSaved={setModels} />}
        {route.view === 'planchat' && <ChatView key="studyplanner" chatId="studyplanner" onChanged={loadChats} />}
        {route.view === 'chat' && route.arg && (
          <ChatView key={route.arg} chatId={route.arg} firstMessage={pending} onConsumedFirst={() => setPending(null)} onChanged={loadChats} />
        )}
      </main>
    </div>
  )
}

export default function App() {
  return <ToastProvider><Shell /></ToastProvider>
}
