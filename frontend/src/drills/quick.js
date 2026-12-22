/* Generated exam-style questions (no React, no model): every question is new, and its answer is computed.
 * A generator gets a random function and returns { skill, text, code?, options, answer, why }: `answer` is the index of the
 * right option. Texts are Markdown with $math$. */

const int = (r, a, b) => a + Math.floor(r() * (b - a + 1))
const pick = (r, list) => list[int(r, 0, list.length - 1)]
export function shuffle(r, list) {
  const out = [...list]
  for (let i = out.length - 1; i > 0; i--) { const j = int(r, 0, i); [out[i], out[j]] = [out[j], out[i]] }
  return out
}

/** Four different options in random order. `wrong` are candidates, the most tempting first. */
function choices(r, right, wrong) {
  const others = [...new Set(wrong.map(String))].filter((x) => x !== String(right)).slice(0, 3)
  const options = shuffle(r, [String(right), ...others])
  return { options, answer: options.indexOf(String(right)) }
}
/** The same with the options in ascending order, for plain numbers. */
function numbers(r, right, wrong, show = String) {
  const others = [...new Set(wrong)].filter((x) => x !== right && x >= 0 && Number.isFinite(x)).slice(0, 3)
  for (let k = 1; others.length < 3; k++) if (!others.includes(right + k)) others.push(right + k)
  const all = [right, ...others].sort((a, b) => a - b)
  return { options: all.map(show), answer: all.indexOf(right) }
}

/* ---------- Computer Architecture ---------- */

export function runLengthEncode(s) {
  return (s.match(/(.)\1*/g) || []).map((run) => run[0] + run.length).join('')
}
function rle(r) {
  let s = ''
  while (s.length < 12) { const c = pick(r, ['A', 'B', 'C'].filter((x) => x !== s.at(-1))); s += c.repeat(int(r, 1, 6)) }
  const coded = runLengthEncode(s)
  const percent = Math.round((1 - coded.length / s.length) * 1000) / 10
  const ratio = Math.round((coded.length / s.length) * 1000) / 10
  const show = (x) => (x === 'none' ? 'No compression: the result is not shorter' : `A compression of ${x}%`)
  return {
    skill: 'Run-length encoding',
    text: `Run-length encode \`${s}\` (each run becomes its symbol and its length). Compression is the **reduction** in number of symbols, in percent of the original. What do you get?`,
    ...choices(r, show(percent > 0 ? percent : 'none'), [ratio, Math.round((s.length / coded.length) * 100), percent > 0 ? 'none' : 20, percent + 10, percent + 25].map(show)),
    why: `The runs give \`${coded}\`: ${coded.length} symbols instead of ${s.length}. The reduction is $1 - ${coded.length}/${s.length}$ = ${percent}%. The ratio ${ratio}% is what is left, not what was saved.`,
  }
}

function pipeline(r) {
  const k = int(r, 3, 6), n = int(r, 5, 40)
  const right = k + n - 1
  return {
    skill: 'Ideal pipeline',
    text: `An ideal pipeline has ${k} stages, each taking one clock cycle. How many cycles do ${n} instructions take, without any interlocking?`,
    ...numbers(r, right, [n * k, n + k, n, n + k - 2]),
    why: `The first instruction needs all ${k} cycles. After that, one instruction finishes every cycle: $${k} + (${n} - 1) = ${right}$. Without a pipeline it would be $${n} \\cdot ${k} = ${n * k}$.`,
  }
}

function cacheTag(r) {
  const address = pick(r, [16, 20, 24, 32]), offset = int(r, 2, 5), lines = int(r, 5, 9), ways = pick(r, [1, 2, 4])
  const way = Math.log2(ways), index = lines - way, tag = address - index - offset
  const size = (2 ** lines * 2 ** offset)
  const kind = ways === 1 ? 'direct-mapped' : `${ways}-way set-associative`
  return {
    skill: 'Cache: TAG bits',
    text: `Addresses have ${address} bits and name single bytes. A **${kind}** cache holds ${size} bytes in blocks of ${2 ** offset} bytes. How many bits does the TAG have?`,
    ...numbers(r, tag, [address - lines, address - lines - offset, address - offset, index, tag + 2]),
    why: `Offset: $\\log_2 ${2 ** offset} = ${offset}$ bits. The cache has $${size}/${2 ** offset} = ${2 ** lines}$ blocks${ways > 1 ? ` in $${2 ** lines}/${ways} = ${2 ** index}$ sets` : ''}, so the index has ${index} bits. The TAG is the rest: $${address} - ${index} - ${offset} = ${tag}$.`,
  }
}

const hex = (v, n = 4) => `${v.toString(16).toUpperCase().padStart(n, '0')}h`
/** Run a few 8086 instructions. Registers are 16 bits; AH/AL/BH/BL are halves. Returns { AX, BX }. */
export function run8086(lines) {
  const reg = { AX: 0, BX: 0 }, stack = []
  const get = (x) => (x in reg ? reg[x] : /^[AB][HL]$/.test(x) ? (x[1] === 'H' ? reg[`${x[0]}X`] >> 8 : reg[`${x[0]}X`] & 255) : parseInt(x, 16))
  const set = (x, v) => {
    if (x in reg) reg[x] = v & 0xffff
    else { const w = `${x[0]}X`; reg[w] = x[1] === 'H' ? ((v & 255) << 8) | (reg[w] & 255) : (reg[w] & 0xff00) | (v & 255) }
  }
  for (const line of lines) {
    const [op, a, b] = line.split(/[ ,]+/)
    if (op === 'MOV') set(a, get(b))
    if (op === 'XOR') set(a, get(a) ^ get(b))
    if (op === 'AND') set(a, get(a) & get(b))
    if (op === 'OR') set(a, get(a) | get(b))
    if (op === 'ADD') set(a, get(a) + get(b))
    if (op === 'PUSH') stack.push(get(a))
    if (op === 'POP') set(a, stack.pop())
  }
  return reg
}
function registers(r) {
  const word = () => hex(int(r, 1, 15) * 4096 + int(r, 0, 15) * 256 + int(r, 0, 15) * 16 + int(r, 1, 15))
  const lines = [`MOV AX, ${word()}`, `MOV BX, ${word()}`]
  const saved = r() < 0.6
  if (saved) lines.push(`PUSH ${pick(r, ['AX', 'BX'])}`)
  for (let i = 0; i < 3; i++) lines.push(pick(r, [() => `MOV ${pick(r, ['AH', 'AL'])}, ${pick(r, ['BH', 'BL'])}`, () => `MOV ${pick(r, ['BH', 'BL'])}, ${pick(r, ['AH', 'AL'])}`, () => 'XOR AX, BX', () => 'AND AL, BL', () => 'OR AH, BL'])())
  if (saved) lines.push(`POP ${pick(r, ['AX', 'BX'])}`)
  const end = run8086(lines), asked = pick(r, ['AX', 'BX'])
  const v = end[asked], swap = ((v & 255) << 8) | (v >> 8)
  return {
    skill: '8086 registers', text: `What is in **${asked}** after these instructions?`, code: lines.join('\n'),
    ...choices(r, hex(v), [hex(swap), hex(end[asked === 'AX' ? 'BX' : 'AX']), hex(run8086(lines.slice(0, -1))[asked]), hex(v ^ 0x00ff), hex(v ^ 0xff00), hex((v + 1) & 0xffff)]),
    why: `Step by step:\n\n${lines.map((l, i) => { const s = run8086(lines.slice(0, i + 1)); return `- \`${l}\` → AX = ${hex(s.AX)}, BX = ${hex(s.BX)}` }).join('\n')}\n\nAH and AL are the high and the low half of AX. PUSH and POP always move 16 bits.`,
  }
}

/** The outputs of a detector for a bit pattern: 1 whenever the pattern has just been completed. */
export function detect(bits, pattern, overlap) {
  let seen = ''
  return [...bits].map((b) => {
    seen += b
    if (!seen.endsWith(pattern)) return '0'
    if (!overlap) seen = ''
    return '1'
  }).join('')
}
function sequence(r) {
  const pattern = pick(r, ['111', '101', '11', '010'])
  let bits = ''
  for (let i = 0; i < 11; i++) bits += r() < 0.35 ? pick(r, ['0', '1']) : pattern[i % pattern.length]
  const overlap = r() < 0.4
  const right = detect(bits, pattern, overlap)
  const flip = (i) => right.slice(0, i) + (right[i] === '1' ? '0' : '1') + right.slice(i + 1)
  return {
    skill: 'Sequence detector',
    text: `A detector outputs 1 whenever the last bits were \`${pattern}\`, **${overlap ? 'with' : 'without'} overlap**. The input is \`${bits}\`. What are its outputs, each read right after its input bit was taken in?`,
    ...choices(r, `\`${right}\``, [detect(bits, pattern, !overlap), `0${right.slice(0, -1)}`, flip(pattern.length - 1), flip(10), flip(7), flip(5)].map((x) => `\`${x}\``)),
    why: `${overlap ? 'With overlap, bits of a found pattern may start the next one.' : 'Without overlap, the search starts from nothing after every found pattern.'} A Moore machine needs one state per progress (${pattern.length + 1} states here). Its output belongs to the state, so it never depends on the present input bit; in a Mealy machine it does.`,
  }
}

function distance(r) {
  const d = int(r, 2, 7), correct = Math.floor((d - 1) / 2)
  const say = (a, b) => `detects up to ${a}, corrects up to ${b}`
  return {
    skill: 'Error detection and correction', text: `The minimum Hamming distance of a code is ${d}. How many wrong bits can it detect (when used only to detect), and how many can it correct (when used to correct)?`,
    ...choices(r, say(d - 1, correct), [say(d, correct), say(d - 1, Math.floor(d / 2) === correct ? correct + 1 : Math.floor(d / 2)), say(correct, d - 1), say(d, correct + 1), say(d - 1, d - 1)]),
    why: `Up to $d - 1 = ${d - 1}$ wrong bits can't turn a valid word into another valid one, so they are noticed. To correct, the received word must stay closer to the right one: $\\lfloor (d-1)/2 \\rfloor = ${correct}$. One parity bit gives $d = 2$: it detects one error and corrects none.`,
  }
}

/* ---------- Analysis II ---------- */

const frac = (p, q) => {
  const g = (a, b) => (b ? g(b, a % b) : Math.abs(a)); const d = g(p, q) || 1; const n = (p / d) * Math.sign(q || 1), m = Math.abs(q / d)
  return m === 1 ? `${n}` : `${n < 0 ? '-' : ''}\\frac{${Math.abs(n)}}{${m}}`
}
/** Where sum (a x + b)^n / n^p (with (-1)^n when `alternating`) converges: { left, right } as [p, q] fractions and which ends count. */
export function powerSeries({ a, b, p, alternating }) {
  const at = (t) => { // the series at a x + b = t, with t = 1 or -1
    if (p === 0) return false
    if (p >= 2) return true
    return (alternating ? -t : t) < 0
  }
  const ends = [{ x: [-1 - b, a], in: at(-1) }, { x: [1 - b, a], in: at(1) }]
  if (a < 0) ends.reverse()
  return { left: ends[0].x, right: ends[1].x, closedLeft: ends[0].in, closedRight: ends[1].in }
}
function power(r) {
  const o = { a: pick(r, [1, 2, 3, -1, -2]), b: int(r, -5, 7), p: pick(r, [0, 1, 1, 1, 2]), alternating: r() < 0.35 }
  const s = powerSeries(o)
  const show = (cl, cr, l = s.left, h = s.right) => `$${cl ? '[' : '('}${frac(...l)},\\ ${frac(...h)}${cr ? ']' : ')'}$`
  const inside = `${o.a === 1 ? '' : o.a === -1 ? '-' : o.a}x${o.b ? ` ${o.b < 0 ? '-' : '+'} ${Math.abs(o.b)}` : ''}`
  const top = `${o.alternating ? '(-1)^n' : ''}(${inside})^n`
  const end = (x, isIn, t) => `At $x = ${frac(...x)}$ the bracket is $${t}$ and the terms are $${o.p === 0 ? `${(o.alternating ? -t : t) < 0 ? '(-1)^n' : '1'}` : `\\frac{${(o.alternating ? -t : t) < 0 ? '(-1)^n' : '1'}}{n${o.p > 1 ? `^${o.p}` : ''}}`}$: ${isIn ? 'converges, so this end belongs to the set' : 'does not converge, so this end is out'}.`
  return {
    skill: 'Convergence set of a power series',
    text: `Find the convergence set of $\\displaystyle\\sum_{n=1}^{\\infty} ${o.p === 0 ? top : `\\frac{${top}}{n${o.p > 1 ? `^${o.p}` : ''}}`}$.`,
    ...choices(r, show(s.closedLeft, s.closedRight), shuffle(r, [show(true, false), show(false, true), show(false, false), show(true, true)])),
    why: `It converges for $|${inside}| < 1$, which gives the two ends. Then test each end by itself:\n\n- ${end(s.left, s.closedLeft, o.a > 0 ? -1 : 1)}\n- ${end(s.right, s.closedRight, o.a > 0 ? 1 : -1)}`,
  }
}

function fourier(r) {
  const [u, v] = [int(r, -4, 6), int(r, -4, 6)], w = u === v ? v + 2 : v, end = r() < 0.4
  const x = end ? pick(r, ['\\pi', '-\\pi', '3\\pi']) : pick(r, ['0', '2\\pi'])
  return {
    skill: 'Fourier series at a jump',
    text: `$f$ has period $2\\pi$, with $f(x) = ${u}$ for $-\\pi < x < 0$ and $f(x) = ${w}$ for $0 \\le x \\le \\pi$. What is the sum of its Fourier series at $x = ${x}$?`,
    ...choices(r, `$${frac(u + w, 2)}$`, [`$${w}$`, `$${u}$`, `$${frac(w - u, 2)}$`, '$0$', `$${u + w}$`, `$${w + 1}$`]),
    why: `At a jump the series converges to the mean of the two one-sided limits, whatever value $f$ has there. ${end ? 'At $\\pm\\pi$ the periodic copies meet, so there is a jump too: the limits' : 'The limits'} are ${u} and ${w}, so the sum is $\\frac{${u} + ${w < 0 ? `(${w})` : w}}{2} = ${frac(u + w, 2)}$.`,
  }
}

const FACT = [1, 1, 2, 6, 24, 120, 720, 5040]
/** Taylor coefficient of z^n. */
const COEFF = {
  sin: (n) => (n % 2 ? [n % 4 === 1 ? 1 : -1, FACT[n]] : [0, 1]),
  cos1: (n) => (n && n % 2 === 0 ? [n % 4 === 2 ? 1 : -1, FACT[n]] : [0, 1]), // 1 - cos z
  exp1: (n) => (n ? [1, FACT[n]] : [0, 1]), // e^z - 1
}
const NUMERATOR = { sin: ['\\sin z', 1, 'z - \\frac{z^3}{6} + \\dots'], cos1: ['1 - \\cos z', 2, '\\frac{z^2}{2} - \\frac{z^4}{24} + \\dots'], exp1: ['e^z - 1', 1, 'z + \\frac{z^2}{2} + \\frac{z^3}{6} + \\dots'] }
export function singular(kind, k) {
  const order = Math.max(0, k - NUMERATOR[kind][1])
  return { order, residue: COEFF[kind](k - 1) }
}
function singularity(r) {
  const kind = pick(r, Object.keys(NUMERATOR)), k = int(r, 1, 5)
  const { order, residue } = singular(kind, k), [top, low, series] = NUMERATOR[kind]
  const f = `f(z) = \\frac{${top}}{z${k > 1 ? `^${k}` : ''}}`
  if (r() < 0.5) {
    const say = (n) => (n === 0 ? 'A removable singularity' : `A pole of order ${n}`)
    return {
      skill: 'Kind of singularity', text: `What does $${f}$ have at $z = 0$?`,
      ...choices(r, say(order), [say(k), say(order + 1), say(Math.max(0, order - 1)), 'An essential singularity', say(order + 2)]),
      why: `Near 0 the numerator is $${series}$, so it starts with $z${low > 1 ? `^${low}` : ''}$. Dividing by $z${k > 1 ? `^${k}` : ''}$ leaves ${order ? `a lowest power $z^{-${order}}$: a pole of order ${order}` : 'no negative power: removable'}. The exponent below is not the order when the numerator is also 0.`,
    }
  }
  const right = `$${frac(...residue)}$`
  return {
    skill: 'Residue', text: `What is the residue of $${f}$ at $z = 0$?`,
    ...choices(r, right, ['$0$', '$1$', `$${frac(1, FACT[k])}$`, `$${frac(-1, FACT[Math.max(2, k - 1)])}$`, `$${frac(1, FACT[Math.max(2, k - 1)])}$`, '$-1$', '$2$']),
    why: `The residue is the coefficient of $z^{-1}$. That is the coefficient of $z^{${k - 1}}$ in $${series}$, which is ${right}.`,
  }
}

function flux(r) {
  const [a, b, c] = [int(r, 1, 4), int(r, -3, 4), int(r, 1, 3)], R = int(r, 1, 3), sum = a + b + c
  const t = (n, x) => `${n === 1 ? '' : n === -1 ? '-' : n}${x}`
  const show = (n, q = 3) => `$${n === 0 ? '0' : `${frac(n, q)}\\,\\pi`}$`
  const extra = pick(r, [['e^{z}', '\\cos x', 'xy'], ['y^2', 'z^3', '\\sin(xy)'], ['yz', 'xz', 'x^2']])
  return {
    skill: 'Flux through a sphere',
    text: `$F = (${t(a, 'x')} + ${extra[0]},\\ ${b ? `${t(b, 'y')} + ` : ''}${extra[1]},\\ ${t(c, 'z')} + ${extra[2]})$. What is its outward flux through the sphere of radius ${R} centred at the origin?`,
    ...choices(r, show(4 * sum * R ** 3), [show(4 * sum * R ** 2, 1), show(4 * sum * R ** 3, 1), show(4 * (a + c) * R ** 3), show(sum * R ** 3), show(0), show(4 * (sum + 1) * R ** 3)]),
    why: `The surface is closed, so use the divergence theorem. $\\operatorname{div} F = ${a} ${b < 0 ? '-' : '+'} ${Math.abs(b)} + ${c} = ${sum}$: each extra term does not contain the variable of its own component. A constant times the volume: $${sum} \\cdot \\frac{4}{3}\\pi \\cdot ${R}^3 = ${show(4 * sum * R ** 3).slice(1, -1)}$.`,
  }
}

function work(r) {
  const [p, q] = [int(r, 1, 3), int(r, 1, 4)], A = [int(r, 0, 1), int(r, 0, 2)], B = [int(r, 1, 3), int(r, 1, 3)]
  const phi = ([x, y]) => p * x * x * y + q * y
  const right = phi(B) - phi(A)
  const c = (n) => (n === 1 ? '' : n)
  return {
    skill: 'Line integral of a conservative field',
    text: `$F = (${2 * p}xy,\\ ${c(p)}x^2 + ${q})$. What is $\\int_\\gamma F \\cdot d\\gamma$ along any smooth curve from $(${A})$ to $(${B})$?`,
    ...choices(r, `$${right}$`, [phi(B), -right, phi(B) + phi(A), 0, right + p, right + q, right + 1].filter((x) => x !== right).map((x) => `$${x}$`)),
    why: `$\\partial_y(${2 * p}xy) = ${2 * p}x = \\partial_x(${c(p)}x^2 + ${q})$ on all of $\\mathbb R^2$, so $F$ has a potential: $\\varphi = ${c(p)}x^2y + ${c(q)}y$. The integral is $\\varphi(${B}) - \\varphi(${A}) = ${phi(B)} - ${phi(A)} = ${right}$. The shape of the curve does not matter; around a closed curve it is 0.`,
  }
}

function numeric(r) {
  const kinds = ['Converges absolutely', 'Converges, but not absolutely', 'Diverges']
  const k = int(r, 1, 3)
  const [term, is, why] = pick(r, [
    [`\\frac{(-1)^n}{\\sqrt{n + ${k}}}`, 1, 'The terms alternate and decrease to 0, so it converges (Leibniz). Their sizes behave like $1/n^{1/2}$, whose series diverges.'],
    [`\\frac{(-1)^n}{n^2 + ${k}}`, 0, 'The sizes are below $1/n^2$, whose series converges.'],
    [`\\frac{(-1)^n\\, n}{n + ${k}}`, 2, 'The terms do not go to 0: their size goes to 1. An alternating sign does not help then.'],
    [`\\frac{n^${k}}{${k + 1}^n}`, 0, `Ratio test: the limit is $1/${k + 1} < 1$. The exponential beats any power.`],
    [`\\frac{${k + 1}^n}{n!}`, 0, 'Ratio test: the limit is 0. The factorial beats any exponential.'],
    [`\\frac{n + ${k}}{n^2 + 1}`, 2, 'The terms are positive and behave like $1/n$, whose series diverges.'],
    [`\\frac{(-1)^n}{n + ${k}}`, 1, 'Leibniz gives convergence. The sizes behave like $1/n$, whose series diverges.'],
    [`\\frac{\\sin n}{n^2}`, 0, '$|\\sin n| \\le 1$, so the sizes are at most $1/n^2$. The sign may change without any rule.'],
  ])
  return { skill: 'Convergence of a numerical series', text: `What does $\\displaystyle\\sum_{n=1}^{\\infty} ${term}$ do?`, options: kinds, answer: is, why }
}

/* ---------- Operating Systems ---------- */

/** Count what a program prints. Steps: ['print', c], ['fork'], ['exec', c] (prints c, then the process is replaced), ['if-child' | 'if-parent', steps]. */
export function forkOutput(steps) {
  const count = {}
  const add = (c, n) => { count[c] = (count[c] || 0) + n }
  // every group of processes that behave the same: how many, and what the last fork returned
  let groups = [{ n: 1, child: false }]
  const go = (list, from) => {
    let now = from
    for (const [op, x] of list) {
      const size = now.reduce((s, g) => s + g.n, 0)
      if (op === 'print' || op === 'exec') add(x, size)
      if (op === 'exec') return []
      if (op === 'fork') now = [{ n: size, child: false }, { n: size, child: true }]
      if (op === 'if-child' || op === 'if-parent') {
        const inside = now.filter((g) => g.child === (op === 'if-child')), rest = now.filter((g) => g.child !== (op === 'if-child'))
        now = [...rest, ...go(x, inside)]
      }
    }
    return now
  }
  groups = go(steps, groups)
  return { count, alive: groups.reduce((s, g) => s + g.n, 0) }
}
const C_LINE = { print: (c) => `printf("${c}");`, fork: () => 'pid = fork();', exec: (c) => `execlp("echo", "echo", "${c}", NULL);` }
function cSource(steps, pad = '  ') {
  return steps.flatMap(([op, x]) => (op.startsWith('if') ? [`${pad}if (pid ${op === 'if-child' ? '==' : '>'} 0) {`, ...cSource(x, `${pad}  `), `${pad}}`] : [pad + C_LINE[op](x)]))
}
function fork(r) {
  const inner = () => pick(r, [[['print', 'Y']], [['fork'], ['print', 'Y']], [['exec', 'Y']], [['fork']]])
  const middle = pick(r, [() => ['fork'], () => [pick(r, ['if-child', 'if-parent']), inner()], () => [pick(r, ['if-child', 'if-parent']), inner()]])
  const steps = [['fork'], middle(), ...(r() < 0.35 ? [['print', 'X']] : []), ...(r() < 0.5 ? [['fork']] : []), pick(r, [['print', 'Z'], ['exec', 'Z']]), ...(r() < 0.4 ? [['print', 'Z']] : [])]
  const { count } = forkOutput(steps), asked = pick(r, Object.keys(count))
  const n = count[asked]
  return {
    skill: 'Processes: fork and exec',
    text: `How many times is **${asked}** printed? (Output is not buffered and every call succeeds.)`,
    code: ['int main() {', '  pid_t pid;', '  setbuf(stdout, 0);', ...cSource(steps), '  return 0;', '}'].join('\n'),
    ...numbers(r, n, [n * 2, n + 1, n - 1, n / 2, n + 2].filter((x) => Number.isInteger(x) && x > 0)),
    why: `Follow the number of processes line by line. Each \`fork()\` doubles the processes that reach it. In the child \`pid\` is 0, in the parent it is positive; a later fork gives \`pid\` a new value. After a successful \`exec\` nothing of the old program runs, so later lines are not printed by that process. In total: ${Object.entries(count).map(([k, v]) => `${k} ×${v}`).join(', ')}.`,
  }
}

/** Every output that processes with these steps can print. A step is ['wait' | 'post', semaphore] or ['print', c]. */
export function possibleOutputs(processes, start) {
  const out = new Set(), seen = new Set()
  const go = (at, sem, text) => {
    const key = JSON.stringify([at, sem, text])
    if (seen.has(key)) return
    seen.add(key)
    let moved = false
    processes.forEach((p, i) => {
      const step = p[at[i]]
      if (!step || (step[0] === 'wait' && !sem[step[1]])) return
      moved = true
      const next = [...at]; next[i]++
      go(next, step[0] === 'print' ? sem : { ...sem, [step[1]]: sem[step[1]] + (step[0] === 'post' ? 1 : -1) }, text + (step[0] === 'print' ? step[1] : ''))
    })
    if (!moved) out.add(text)
  }
  go(processes.map(() => 0), start, '')
  return out
}
const permutations = (s) => (s.length < 2 ? [s] : [...new Set([...s].flatMap((c, i) => permutations(s.slice(0, i) + s.slice(i + 1)).map((x) => c + x)))])
const SEMAPHORES = [
  { start: { s: 0, t: 0 }, p: [[['print', 'A'], ['post', 's'], ['print', 'B']], [['wait', 's'], ['print', 'C'], ['post', 't']], [['wait', 't'], ['print', 'D']]] },
  { start: { s: 0, m: 1 }, p: [[['wait', 'm'], ['print', 'A'], ['print', 'B'], ['post', 'm'], ['post', 's']], [['wait', 'm'], ['print', 'C'], ['post', 'm']], [['wait', 's'], ['print', 'D']]] },
  { start: { s: 0, t: 0 }, p: [[['print', 'A'], ['post', 's'], ['wait', 't'], ['print', 'B']], [['print', 'C'], ['post', 't'], ['wait', 's'], ['print', 'D']]] },
  { start: { s: 0 }, p: [[['print', 'A'], ['post', 's']], [['print', 'B'], ['post', 's']], [['wait', 's'], ['wait', 's'], ['print', 'C'], ['print', 'D']]] },
  { start: { s: 0, t: 0 }, p: [[['print', 'A'], ['post', 's'], ['post', 's']], [['wait', 's'], ['print', 'B'], ['post', 't']], [['wait', 's'], ['print', 'C'], ['post', 't']], [['wait', 't'], ['wait', 't'], ['print', 'D']]] },
  { start: { s: 1, t: 0 }, p: [[['wait', 's'], ['print', 'A'], ['post', 't'], ['wait', 's'], ['print', 'B']], [['wait', 't'], ['print', 'C'], ['post', 's'], ['print', 'D']]] },
]
function semaphores(r) {
  const { start, p } = pick(r, SEMAPHORES), letters = shuffle(r, ['A', 'B', 'C', 'D'])
  const name = (c) => letters['ABCD'.indexOf(c)]
  const processes = p.map((x) => x.map(([op, v]) => [op, op === 'print' ? name(v) : v]))
  const can = possibleOutputs(processes, start)
  const cannot = shuffle(r, permutations('ABCD').filter((x) => !can.has(x)))
  const right = pick(r, [...can])
  return {
    skill: 'Semaphores: possible outputs',
    text: `These processes run at the same time. At the start ${Object.entries(start).map(([k, v]) => `\`${k} = ${v}\``).join(' and ')}. Which output is **possible**?`,
    code: processes.map((x, i) => `P${i + 1}: ${x.map(([op, v]) => (op === 'print' ? `print ${v}` : `${op}(${v})`)).join('; ')}`).join('\n'),
    ...choices(r, right, cannot),
    why: `Write down only the orders that are forced: inside one process the lines keep their order, and a \`wait\` on a semaphore at 0 comes after a matching \`post\`. Everything else can happen in any order. Here ${can.size === 1 ? 'only one output is' : `${can.size} outputs are`} possible: ${[...can].sort().join(', ')}.`,
  }
}

/* ---------- Computer Networks ---------- */

/** Milliseconds, at most 3 significant decimals. */
const ms = (x) => `${Math.round(x * 1000) / 1000} ms`
/** The last bit of a file reaches the receiver after this many ms: `packets` equal packets over `links` equal links, store and forward. */
export const transferTime = ({ bits, packets, links, mbps, km }) => (bits / packets / mbps / 1000) * (packets + links - 1) + links * km * 0.005

function storeForward(r) {
  const p = { bits: pick(r, [100, 200, 400, 800]) * 1000, packets: pick(r, [1, 1, 4, 10]), links: int(r, 2, 4), mbps: pick(r, [1, 2, 10]), km: pick(r, [100, 200, 600]) }
  const t = p.bits / p.packets / p.mbps / 1000, prop = p.km * 0.005, right = transferTime(p)
  return {
    skill: 'Delay with store and forward',
    text: `A file of ${p.bits / 1000} kbit is sent as ${p.packets === 1 ? 'one packet' : `${p.packets} equal packets, one right after the other,`} over ${p.links} links with ${p.links - 1} store-and-forward node${p.links > 2 ? 's' : ''} between them. Every link has ${p.mbps} Mbit/s and is ${p.km} km long. The signal needs 5 µs per km. Headers and processing are ignored. When has the receiver got the whole file?`,
    ...numbers(r, right, [t * p.packets + p.links * prop, t * p.packets * p.links + p.links * prop, t * (p.packets + p.links - 1) + prop, right + t, right + 2 * t].map((x) => Math.round(x * 1e6) / 1e6), ms),
    why: `Sending one packet takes ${p.bits / p.packets / 1000} kbit / ${p.mbps} Mbit/s = ${ms(t)}. ${p.packets === 1 ? `Each of the ${p.links} links sends the whole packet again: ${p.links} × ${ms(t)}` : `The first link needs ${p.packets} × ${ms(t)}. ${p.links === 2 ? 'The second link' : `Each of the other ${p.links - 1} links`} adds only one packet time, because the packets overlap: (${p.packets} + ${p.links - 1}) × ${ms(t)}`} = ${ms(t * (p.packets + p.links - 1))}. Propagation: ${p.links} × ${p.km} km × 5 µs = ${ms(p.links * prop)}. Together **${ms(right)}**.`,
  }
}
/** The part of the time the sender uses the channel. a = propagation / transmission time. */
export const efficiency = (w, a) => Math.min(1, w / (1 + 2 * a))
function windowUse(r) {
  const tx = pick(r, [1, 2, 4]), a = pick(r, [2, 4.5, 7, 12, 24.5]), full = 1 + 2 * a, w = pick(r, [1, 1, 2, 3, 5, 10, 60])
  const e = efficiency(w, a), show = (x) => `${Math.round(x * 1000) / 10}%`
  const wrong = [w / (1 + a), w / (2 * a), w / full / 2, 1 / full, (w + 1) / full, 0.5, 0.25, 1].map((x) => Math.min(1, x))
  return {
    skill: 'Window size and efficiency',
    text: `${w === 1 ? 'Stop-and-wait' : `Go-Back-N with a transmission window of ${w} packets`} is used on a link without errors. Sending one packet takes ${tx} ms and the propagation delay is ${a * tx} ms. ACKs take no time to send. What is the efficiency?`,
    ...choices(r, show(e), wrong.map(show)),
    why: `$a = t_p / T_{TX}$ = ${a * tx} / ${tx} = ${a}. The ACK of the first packet is back after $1 + 2a$ = ${full} packet times. ${w >= full ? `The window (${w}) is at least that large, so the sender never stops: **100%**.` : `In that time the sender may send only ${w} packet${w > 1 ? 's' : ''}: ${w} / ${full} = **${show(e)}**.`} The smallest window with 100% is ${Math.ceil(full)}.`,
  }
}
export const sequenceBits = (wt, wr) => Math.ceil(Math.log2(wt + wr))
function sequenceSpace(r) {
  const sr = r() < 0.4, wt = pick(r, [3, 4, 7, 8, 10, 15, 16, 20, 31, 32]), wr = sr ? wt : 1, k = sequenceBits(wt, wr)
  return {
    skill: 'Bits for the sequence number',
    text: `${sr ? `Selective repeat with $W_T = W_R = ${wt}$` : `Go-Back-N with $W_T = ${wt}$`} is used on a channel that keeps the order. How many bits does the sequence number need at least?`,
    ...numbers(r, k, [k - 1, k + 1, Math.ceil(Math.log2(wt)), k + 2]),
    why: `The rule is $W_T + W_R \\le 2^k$. ${sr ? '' : 'In Go-Back-N the receiver window is $W_R = 1$. '}Here ${wt} + ${wr} = ${wt + wr}, and $2^{${k - 1}} = ${2 ** (k - 1)}$ is too small while $2^{${k}} = ${2 ** k}$ is enough: **${k} bits**.`,
  }
}
const dotted = (n) => [24, 16, 8, 0].map((s) => (n >>> s) & 255).join('.')
export function subnet(address, prefix) {
  const mask = prefix ? (0xffffffff << (32 - prefix)) >>> 0 : 0, network = (address & mask) >>> 0
  return { mask: dotted(mask), network: dotted(network), broadcast: dotted((network | ~mask) >>> 0), hosts: 2 ** (32 - prefix) - 2 }
}
function subnets(r) {
  const prefix = int(r, 25, 29), size = 2 ** (32 - prefix), last = int(r, 1, 254), base = pick(r, [0xc0a80a00, 0x0a000300, 0x82c00100])
  const s = subnet(base + last, prefix), ask = pick(r, ['network', 'broadcast', 'same', 'mask'])
  const head = `A host has the address ${dotted(base + last)}/${prefix}. `, start = last - (last % size)
  const steps = `A /${prefix} leaves ${32 - prefix} host bits, so the networks are ${size} addresses long: they start at .0, .${size}${2 * size < 256 ? `, .${2 * size}` : ''}… The ${last} is in the block that starts at .${start}.`
  if (ask === 'same') {
    const inside = [...Array(size - 2)].map((_, i) => start + 1 + i).filter((x) => x !== last)
    const outside = shuffle(r, [start - 1, start - 2, start + size + 1, start + size + 2, start + size + 9, start - 9, start + size + 30].filter((x) => x > 0 && x < 255))
    return { skill: 'Subnets', text: `${head}To which of these can it send **directly**, without a router?`, ...choices(r, dotted(base + pick(r, inside)), outside.map((x) => dotted(base + x))),
      why: `${steps} It ends at .${start + size - 1}. Only addresses in this block give the same network when you AND them with the mask ${s.mask}.` }
  }
  if (ask === 'mask') return { skill: 'Subnets', text: `Which mask is /${prefix}, and how many hosts fit in such a network?`,
    ...choices(r, `${s.mask}, ${s.hosts} hosts`, [`${s.mask}, ${size} hosts`, `${subnet(0, prefix - 1).mask}, ${subnet(0, prefix - 1).hosts} hosts`, `${subnet(0, prefix + 1).mask}, ${subnet(0, prefix + 1).hosts} hosts`]),
    why: `/${prefix} means ${prefix} ones. The last byte has ${prefix - 24} ones: 256 − ${size} = ${256 - size}. With ${32 - prefix} host bits there are ${size} addresses. The first is the network and the last is the broadcast, so ${size} − 2 = **${s.hosts} hosts**.` }
  const other = [dotted(base + start), dotted(base + start + size - 1), dotted(base), dotted(base + 255), dotted(base + start + 1), dotted(base + Math.max(0, start - size)), dotted(base + Math.min(255, start + size))]
  return { skill: 'Subnets', text: `${head}What is its ${ask === 'network' ? 'network address' : 'broadcast address'}?`, ...choices(r, s[ask], other.filter((x) => x !== s[ask])),
    why: `${steps} The first address of the block is the network (${s.network}), the last one is the broadcast (${s.broadcast}).` }
}
/** The output of the most specific matching row of [[network, prefix, output], …]. */
export function route(table, address) {
  return table.filter(([n, p]) => p === 0 || (n >>> (32 - p)) === (address >>> (32 - p))).sort((a, b) => b[1] - a[1])[0]?.[2]
}
function longestPrefix(r) {
  const second = int(r, 16, 200), third = 16 * int(r, 1, 14), base = ((200 << 24) | (second << 16)) >>> 0
  const table = [[base, 16, 1], [base + (third << 8), 20, 2], [base + ((third + 2) << 8), 23, 3], [0, 0, 4]]
  const target = pick(r, [base + ((third + pick(r, [2, 3])) << 8) + int(r, 1, 250), base + ((third + pick(r, [2, 3])) << 8) + int(r, 1, 250), base + ((third + pick(r, [5, 9, 1])) << 8) + int(r, 1, 250), base + (((third + 40) % 256) << 8) + 7, base + 65536 * 3 + 9])
  const right = route(table, target)
  const row = table.find((x) => x[2] === right)
  return {
    skill: 'Longest prefix match',
    text: `A router has this table. Where does a packet to ${dotted(target)} go?`,
    code: table.map(([n, p, o]) => `${`${dotted(n)}/${p}`.padEnd(20)} output ${o}`).join('\n'),
    options: ['Output 1', 'Output 2', 'Output 3', 'Output 4'], answer: right - 1,
    why: `Several rows can match. The router takes the one with the **longest prefix**. ${row[1] ? `${dotted(row[0])}/${row[1]} covers ${dotted(row[0])} to ${subnet(row[0], row[1]).broadcast}, and no more specific row matches.` : 'Only 0.0.0.0/0, the default route, matches: it matches everything, so it is used last.'}`,
  }
}
/** The fragments of a datagram with a 20-byte header: [{ length, offset (in 8-byte units), more }]. */
export function fragments(length, mtu) {
  const per = Math.floor((mtu - 20) / 8) * 8, out = []
  for (let at = 0; at < length - 20; at += per) {
    const data = Math.min(per, length - 20 - at)
    out.push({ length: data + 20, offset: at / 8, more: at + data < length - 20 })
  }
  return out
}
function fragmentation(r) {
  const mtu = pick(r, [1500, 1500, 820, 620]), length = pick(r, [2400, 3000, 4000, 5000]), list = fragments(length, mtu)
  const last = list.at(-1), show = (f) => `length ${f.length}, offset ${f.offset}, more-fragments ${f.more ? 1 : 0}`
  const per = list[0].length - 20
  return {
    skill: 'IP fragments',
    text: `An IP datagram of ${length} bytes (20 of them header) must cross a link with an MTU of ${mtu} bytes. What does the header of the **last** fragment say?`,
    ...choices(r, show(last), [show({ ...last, length: last.length - 20 }), show({ ...last, more: true }), show({ ...last, offset: last.offset * 8 }), show({ ...last, offset: last.offset + per / 8 })]),
    why: `Each fragment has its own 20-byte header, so it carries at most ${per} data bytes. There are ${length - 20} data bytes: ${list.length} fragments, the last with ${last.length - 20} data bytes and the header: **${last.length}**. The offset counts in units of 8 bytes: ${list.length - 1} × ${per} / 8 = **${last.offset}**. Only the last fragment has more-fragments 0.`,
  }
}
/** Bytes a CSMA/CD frame needs so that its sender still transmits when the farthest collision comes back. */
export const minimumFrame = (metres, mbps) => (2 * metres / 2e8) * mbps * 1e6 / 8
function smallestFrame(r) {
  const mbps = pick(r, [10, 100, 1000]), metres = pick(r, [200, 400, 800, 1000, 2000]), right = minimumFrame(metres, mbps), show = (x) => `${Math.round(x * 100) / 100} bytes`
  return {
    skill: 'Minimum frame of CSMA/CD',
    text: `A CSMA/CD network runs at ${mbps} Mbit/s. The two farthest stations are ${metres} m apart, and the signal travels at $2 \\cdot 10^8$ m/s. How long must a frame be at least, so that a collision is always detected?`,
    ...numbers(r, right, [right / 2, right * 8, right * 2, right / 8], show),
    why: `The sender must still be sending when the collision comes back from the far end: $T_{frame} \\ge 2\\tau$. $\\tau$ = ${metres} m / (2·10⁸ m/s) = ${metres / 200} µs, so $2\\tau$ = ${metres / 100} µs. In that time ${mbps} Mbit/s sends ${(metres / 100) * mbps} bit = **${show(right)}**.`,
  }
}
/** cwnd in segments at the start of each round trip. `events`: { round: 'timeout' | 'acks' } (three duplicate ACKs), TCP Reno as on the slides. */
export function congestionWindow(rounds, threshold, events = {}) {
  const out = [1]
  let w = 1, limit = threshold
  for (let i = 1; i < rounds; i++) {
    if (events[i]) { limit = Math.max(2, Math.floor(w / 2)); w = events[i] === 'timeout' ? 1 : limit } else w = w < limit ? Math.min(2 * w, limit) : w + 1
    out.push(w)
  }
  return out
}
function tcpWindow(r) {
  const threshold = pick(r, [8, 16]), lossAt = int(r, 5, 7), kind = pick(r, ['timeout', 'acks', null]), rounds = kind ? lossAt + int(r, 1, 3) : int(r, 5, 8)
  const events = kind ? { [lossAt]: kind } : {}, list = congestionWindow(rounds, threshold, events), right = list.at(-1), before = list[lossAt - 1]
  return {
    skill: 'TCP congestion window',
    text: `TCP Reno starts with cwnd = 1 segment and ssthresh = ${threshold}. ${kind ? `In round trip ${lossAt} ${kind === 'timeout' ? 'a **timeout** expires' : '**three duplicate ACKs** arrive'}. Everything else goes well.` : 'No segment is lost.'} How large is cwnd in round trip ${rounds}?`,
    ...numbers(r, right, [2 ** (rounds - 1), right + 1, right - 1, kind ? before : threshold, right * 2].filter((x) => x > 0 && x < 200)),
    why: `cwnd per round trip: ${list.join(', ')}. It doubles until ssthresh, then grows by 1 per round trip.${kind ? ` At the loss cwnd was ${before}, so ssthresh becomes ${Math.max(2, Math.floor(before / 2))}. ${kind === 'timeout' ? 'After a timeout cwnd starts again at 1.' : 'After three duplicate ACKs cwnd continues from that half.'}` : ''}`,
  }
}

export const SETS = {
  architecture: [rle, pipeline, cacheTag, registers, sequence, distance],
  analysis: [power, power, fourier, singularity, flux, work, numeric],
  networks: [storeForward, windowUse, sequenceSpace, subnets, longestPrefix, fragmentation, smallestFrame, tcpWindow],
  processes: [fork, semaphores],
}
export const GENERATORS = { rle, pipeline, cacheTag, registers, sequence, distance, power, fourier, singularity, flux, work, numeric, storeForward, windowUse, sequenceSpace, subnets, longestPrefix, fragmentation, smallestFrame, tcpWindow, fork, semaphores }

/** A round of `count` questions: every kind once before any comes again. */
export function round(set, count, r = Math.random) {
  const out = []
  let bag = []
  while (out.length < count) {
    if (!bag.length) bag = shuffle(r, SETS[set])
    const q = bag.pop()(r)
    if (!out.some((x) => x.text === q.text && x.code === q.code)) out.push(q)
  }
  return out
}
