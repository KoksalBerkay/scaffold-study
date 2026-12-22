import test from 'node:test'
import assert from 'node:assert/strict'
import { GENERATORS, SETS, congestionWindow, detect, efficiency, forkOutput, fragments, minimumFrame, possibleOutputs, powerSeries, round, route, run8086, runLengthEncode, sequenceBits, singular, subnet, transferTime } from '../src/drills/quick.js'

function seeded(seed) { return () => { seed = (seed * 1664525 + 1013904223) % 4294967296; return seed / 4294967296 } }

test('every generator gives different options and a valid answer', () => {
  for (const [name, make] of Object.entries(GENERATORS)) {
    for (let s = 1; s <= 400; s++) {
      const q = make(seeded(s * 7919))
      assert.ok(q.options.length >= 3, `${name} ${s}: ${q.options}`)
      assert.equal(new Set(q.options).size, q.options.length, `${name} ${s}: ${q.options}`)
      assert.ok(q.answer >= 0 && q.answer < q.options.length, name)
      assert.ok(!/undefined|NaN|\+ -|- -/.test(q.text + q.why.replace(/`[^`]*`/g, '') + q.options), `${name} ${s}: ${q.text} ${q.why} ${q.options}`)
      assert.equal((q.text.match(/\$/g) || []).length % 2, 0)
    }
  }
})

test('run-length encoding', () => {
  assert.equal(runLengthEncode('BBBBACCCAA'), 'B4A1C3A2')
})

test('8086: AX becomes zero and BX is restored', () => {
  assert.deepEqual(run8086(['MOV BX, 5678h', 'PUSH BX', 'MOV AX, BX', 'XOR AX, BX', 'MOV BL, AL', 'POP BX']), { AX: 0, BX: 0x5678 })
  assert.equal(run8086(['MOV AX, 1234h', 'MOV AL, AH']).AX, 0x1212)
})

test('sequence detector with and without overlap', () => {
  assert.equal(detect('11111', '111', false), '00100')
  assert.equal(detect('11111', '111', true), '00111')
  assert.equal(detect('10101', '101', false), '00100')
})

test('power series ends agree with partial sums', () => {
  for (const a of [1, 2, 3, -1, -2]) for (const b of [-5, 0, 7]) for (const p of [0, 1, 2]) for (const alternating of [false, true]) {
    const s = powerSeries({ a, b, p, alternating })
    const [l, h] = [s.left[0] / s.left[1], s.right[0] / s.right[1]]
    assert.ok(l < h)
    const converges = (x) => { // the sums over blocks of terms must shrink
      const block = (n) => { let t = 0; for (let k = n; k < 2 * n; k++) t += ((alternating && k % 2 ? -1 : 1) * Math.round((a * x + b) * 1e6) / 1e6) ** 1 && (alternating && k % 2 ? -1 : 1) * Math.round(a * x + b) ** k / k ** p; return Math.abs(t) }
      return block(4001) < 0.01
    }
    assert.equal(s.closedLeft, converges(l), JSON.stringify({ a, b, p, alternating, end: l }))
    assert.equal(s.closedRight, converges(h), JSON.stringify({ a, b, p, alternating, end: h }))
  }
})

test('residues and pole orders agree with a contour integral', () => {
  const num = { sin: (x, y) => [Math.sin(x) * Math.cosh(y), Math.cos(x) * Math.sinh(y)], cos1: (x, y) => [1 - Math.cos(x) * Math.cosh(y), Math.sin(x) * Math.sinh(y)], exp1: (x, y) => [Math.exp(x) * Math.cos(y) - 1, Math.exp(x) * Math.sin(y)] }
  for (const kind of Object.keys(num)) for (let k = 1; k <= 5; k++) {
    const coefficient = (n) => { // of z^n in f, by the mean over the unit circle
      let t = 0
      for (let i = 0; i < 256; i++) { const w = (2 * Math.PI * i) / 256; const [u, v] = num[kind](Math.cos(w), Math.sin(w)); const q = -w * (k + n); t += u * Math.cos(q) - v * Math.sin(q) }
      return t / 256
    }
    const { order, residue } = singular(kind, k)
    assert.ok(Math.abs(coefficient(-1) - residue[0] / residue[1]) < 1e-9, `${kind} ${k}`)
    let lowest = 0
    for (let n = -k; n < 0; n++) if (Math.abs(coefficient(n)) > 1e-9) { lowest = -n; break }
    assert.equal(order, lowest, `${kind} ${k}`)
  }
})

test('fork counts agree with running every process one by one', () => {
  const simulate = (steps) => {
    const out = {}
    const run = (code, pid) => { // code: remaining flat steps
      for (let i = 0; i < code.length; i++) {
        const [op, x] = code[i]
        if (op === 'print' || op === 'exec') out[x] = (out[x] || 0) + 1
        if (op === 'exec') return
        if (op === 'fork') { run(code.slice(i + 1), 0); pid = 1 }
        if (op === 'if-child' || op === 'if-parent') { if ((pid === 0) === (op === 'if-child')) return run([...x, ...code.slice(i + 1)], pid) }
      }
    }
    run(steps, 1)
    return out
  }
  const P = (c) => ['print', c], F = ['fork'], E = (c) => ['exec', c]
  const programs = [[P('X'), F, P('Y'), F, F, E('Z')], [F, ['if-child', [F, P('Y')]], F, P('Z')], [F, ['if-parent', [E('Y')]], P('X'), F, E('Z'), P('Z')],
    [F, ['if-child', [F]], ['if-child', [P('A')]], P('B')], [F, F, ['if-parent', [P('Y')]], P('Z'), P('Z')]]
  for (const p of programs) assert.deepEqual(forkOutput(p).count, simulate(p), JSON.stringify(p))
  assert.deepEqual(forkOutput(programs[0]).count, { X: 1, Y: 2, Z: 8 })
})

test('semaphore outputs', () => {
  const p = [[['print', 'A'], ['post', 's']], [['wait', 's'], ['print', 'B']], [['print', 'C']]]
  assert.deepEqual([...possibleOutputs(p, { s: 0 })].sort(), ['ABC', 'ACB', 'CAB'])
  for (let s = 1; s < 200; s++) assert.equal(GENERATORS.semaphores(seeded(s * 31)).options.length, 4)
})

test('a round uses every kind before one comes again', () => {
  const kinds = new Set(round('architecture', 6, seeded(5)).map((q) => q.skill))
  assert.equal(kinds.size, 6)
  for (const set of Object.keys(SETS)) assert.equal(round(set, 8, seeded(9)).length, 8)
})

test('the algebra builder removes a step and draws the tree', async () => {
  const { removeStep, tree } = await import('../src/drills/algebra.js')
  const s = (op, a, b = '', arg = '', a_as = '') => ({ op, a, b, arg, a_as, b_as: '' })
  const steps = [s('select', 'RIDE', '', 'x > 1'), s('project', 'T1', '', 'y'), s('minus', 'RIDER', 'T2')]
  assert.deepEqual(removeStep(steps, 0).map((x) => [x.a, x.b]), [['RIDE', ''], ['RIDER', 'T1']])
  assert.deepEqual(removeStep(steps, 1).map((x) => [x.a, x.b]), [['RIDE', ''], ['RIDER', 'T1']])
  const t = tree(steps)
  assert.equal(t.sign, '−')
  assert.deepEqual(t.children.map((c) => c.label), ['RIDER', 'y'])
  assert.equal(t.children[1].children[0].children[0].label, 'RIDE')
})

test('networks: known results', () => {
  assert.ok(Math.abs(transferTime({ bits: 80000, packets: 1, links: 3, mbps: 0.08, km: 0 }) - 3000) < 1e-6)
  assert.ok(Math.abs(transferTime({ bits: 80000, packets: 10, links: 3, mbps: 0.08, km: 0 }) - 1200) < 1e-6)
  assert.equal(efficiency(1, 2), 0.2)
  assert.equal(efficiency(5, 2), 1)
  assert.deepEqual([[7, 1], [8, 1], [4, 4], [5, 4]].map(([t, r]) => sequenceBits(t, r)), [3, 4, 3, 4])
  assert.deepEqual(subnet(0xc0a80a45, 26), { mask: '255.255.255.192', network: '192.168.10.64', broadcast: '192.168.10.127', hosts: 62 })
  assert.deepEqual(fragments(4000, 1500), [{ length: 1500, offset: 0, more: true }, { length: 1500, offset: 185, more: true }, { length: 1040, offset: 370, more: false }])
  assert.equal(minimumFrame(1000, 10), 12.5)
  assert.deepEqual(congestionWindow(9, 8, { 6: 'timeout' }), [1, 2, 4, 8, 9, 10, 1, 2, 4])
  assert.deepEqual(congestionWindow(8, 8, { 6: 'acks' }), [1, 2, 4, 8, 9, 10, 5, 6])
  const table = [[0xc8171000, 20, 'a'], [0xc8171200, 23, 'b'], [0, 0, 'c']]
  assert.deepEqual([0xc81712aa, 0xc81716a1, 0x08080808].map((x) => route(table, x)), ['b', 'a', 'c'])
})

test('networks: packets simulated one by one arrive at the computed time', () => {
  for (const packets of [1, 3, 10]) for (const links of [1, 2, 4]) {
    const p = { bits: 60000, packets, links, mbps: 2, km: 200 }, tx = p.bits / packets / 2000, free = Array(links).fill(0)
    let arrived = 0
    for (let k = 0; k < packets; k++) {
      arrived = 0
      for (let l = 0; l < links; l++) { free[l] = Math.max(free[l], arrived) + tx; arrived = free[l] + 1 }
    }
    assert.ok(Math.abs(arrived - transferTime(p)) < 1e-9, JSON.stringify(p))
  }
})
