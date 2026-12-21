/* Pure logic of the relational-algebra builder (no React). A step is { op, a, b, arg, a_as, b_as }; its result is T1, T2, … */

export const OPS = [
  { id: 'select', sign: 'σ', name: 'Select rows', arg: "condition, e.g. City = 'Rome'" },
  { id: 'project', sign: 'π', name: 'Keep attributes', arg: 'attributes, e.g. RiderID, Name' },
  { id: 'join', sign: '⋈', name: 'Join', two: true, arg: 'condition, e.g. A.ID = B.ID' },
  { id: 'semi', sign: '⋉', name: 'Semi-join: left rows with a match', two: true, arg: 'condition, e.g. A.ID = B.ID' },
  { id: 'anti', sign: '▷', name: 'Anti-join: left rows without a match', two: true, arg: 'condition, e.g. A.ID = B.ID' },
  { id: 'minus', sign: '−', name: 'Difference', two: true },
  { id: 'union', sign: '∪', name: 'Union', two: true },
  { id: 'intersect', sign: '∩', name: 'Intersection', two: true },
]
export const OP = Object.fromEntries(OPS.map((o) => [o.id, o]))

/** A new step starts from the last result. */
export const newStep = (steps, tables) => ({ op: 'select', a: steps.length ? `T${steps.length}` : tables[0], b: tables[0], arg: '', a_as: '', b_as: '' })

/** Without step i: later steps that used it now use what it was made from; the numbers move down. */
export function removeStep(steps, i) {
  const gone = `T${i + 1}`
  const fix = (name) => {
    const x = name === gone ? steps[i].a : name
    const n = Number(/^T(\d+)$/.exec(x)?.[1])
    return n > i + 1 ? `T${n - 1}` : x
  }
  return steps.filter((_, k) => k !== i).map((s) => ({ ...s, a: fix(s.a), b: fix(s.b) }))
}

/** The query tree of the last step: { label, children }, as it is drawn in an exam. */
export function tree(steps, name = `T${steps.length}`, as = '') {
  const s = steps[Number(/^T(\d+)$/.exec(name)?.[1]) - 1]
  const rename = as ? ` ${as}` : ''
  if (!s) return { sign: '', label: name + rename, children: [] }
  const op = OP[s.op]
  return { sign: op.sign, label: (op.arg ? s.arg : '') + (as ? ` (as ${as})` : ''), children: [tree(steps, s.a, s.a_as), ...(op.two ? [tree(steps, s.b, s.b_as)] : [])] }
}
