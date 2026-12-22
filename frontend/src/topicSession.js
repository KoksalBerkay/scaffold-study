// A topic session that was left in the middle (to ask the tutor, or by closing the window) goes on where it stopped.
import { sessionSteps } from './practice.js'

const KEY = 'scaffold-topic-session'
const PAUSE = 15, BREAK = 60 // minutes away: at most PAUSE of them count, and after BREAK it was a break (as in practice.py)
const today = () => new Date().toLocaleDateString('sv')

/** The minutes that count for the time between leaving a session and coming back. */
export const awayMinutes = (ms) => { const m = ms / 60000; return m < 0 || m > BREAK ? 0 : Math.min(m, PAUSE) }

/** The next place in a session, or null at its end. `again`: the questions to ask once more. */
export function nextPlace(s, again, at) {
  const steps = sessionSteps(s, again)
  if (at.i + 1 < (steps[at.step]?.questions?.length || 0)) return { ...at, i: at.i + 1 }
  return at.step + 1 < steps.length ? { step: at.step + 1, i: 0 } : null
}

/** What a saved session goes on with, or null when it is from another day or already over. */
export function resumed(saved, { now = Date.now(), day = today() } = {}) {
  if (!saved || saved.day !== day) return null
  const at = saved.answered ? nextPlace(saved.s, saved.again, saved.at) : saved.at // an answered question is not asked again
  return at && { ...saved, at, answered: false, minutes: saved.minutes + awayMinutes(now - saved.last) }
}

const read = () => { try { return JSON.parse(localStorage.getItem(KEY)) } catch (e) { return null } }
const write = (v) => { try { localStorage.setItem(KEY, JSON.stringify(v)) } catch (e) { /* it only cannot be resumed */ } }

export const openSession = () => resumed(read())
export const keepSession = (v) => { const old = read(); write({ entry: old?.id === v.id ? old.entry : undefined, chat: old?.id === v.id ? old.chat : undefined, day: today(), last: Date.now(), ...v }) }
/** Adds to the kept session, if there is one. */
export const noteSession = (more) => { const old = read(); if (old) write({ ...old, ...more }) }
export const dropSession = () => { try { localStorage.removeItem(KEY) } catch (e) { /* nothing kept */ } }
/** The link back from the tutor chat that was opened in the middle of a session. */
export const wayBack = (chat) => { const v = openSession(); return v && chat && v.chat === chat ? `#/practice/topics/${v.id}` : null }
