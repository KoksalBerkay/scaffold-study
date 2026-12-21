import { useEffect, useState } from 'react'
import { api } from '../api'

const FRESH = 120000
let last = { at: 0, value: null, asking: null }

/** What is left of each subscription; asked at most every two minutes, and only while `on`. null: not known yet. */
export default function useLimits(on = true) {
  const [limits, setLimits] = useState(last.value)
  useEffect(() => {
    if (!on) return undefined
    let live = true
    if (Date.now() - last.at > FRESH) {
      last.asking ||= api('/api/limits').then((v) => { last = { at: Date.now(), value: v, asking: null }; return v })
        .catch(() => { last.asking = null; return last.value || {} })
    }
    if (last.asking) last.asking.then((v) => { if (live) setLimits(v) })
    else setLimits(last.value)
    return () => { live = false }
  }, [on])
  return limits
}
