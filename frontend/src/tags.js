/** #tags become styled links. The target of a link, [text](#/practice), is not a tag. */
export function tagify(src) {
  return src.split(/(```[\s\S]*?```|`[^`\n]*`|\$\$[\s\S]*?\$\$|\$[^$\n]*\$)/).map((part, i) => (i % 2 ? part : part.replace(
    /(^|\s|(?<!\])\()#([\p{L}_-][\p{L}\p{N}_\-/]*)/gmu,
    (all, pre, tag, off, str) => {
      const lineStart = str.lastIndexOf('\n', off) + 1
      if (off + pre.length === lineStart && /^#{1,6}\s/.test(str.slice(lineStart))) return all
      return `${pre}[#${tag}](tag:${tag})`
    },
  ))).join('')
}

// a fence that is still open is code too: an answer on its way has no closing fence yet
const CODE = /```[\s\S]*?(?:```|$(?![\s\S]))|`[^`\n]+`/
/** Replaces `re` everywhere except in code. */
const outside = (src, re, fn) => src.replace(new RegExp(`(${CODE.source})|${re.source}`, re.flags), (all, code, ...groups) => (code ? all : fn(...groups)))

/** Obsidian-flavoured preprocessing that keeps line numbers stable. Code stays as it is: [[ -z "$x" ]] and \( are shell there.
 *  A link never starts with a space, so a shell test that was typed without code marks stays text as well. */
export function preprocess(src) {
  let out = outside(src, /\\\[([\s\S]+?)\\\]/g, (m) => `$$${m}$$`)
  out = outside(out, /\\\((.+?)\\\)/g, (m) => `$${m}$`)
  out = outside(out, /\[\[(?!\s)([^\]|#\n]*)(#\^?[^\]|\n]*)?(?:\|([^\]\n]+))?\]\]/g, (page, anchor, label) => {
    const text = label || page || (anchor || '').replace(/^#\^?/, '')
    return `[${text}](wiki:${encodeURIComponent((page || '') + (anchor || ''))})`
  })
  out = outside(out, /([ \t]\^[\w-]+$)/gm, () => '')
  return outside(out, /^> \[!(\w+)\][-+]?[ \t]*(.*)$/gm, (kind, title) => `> **${title || kind[0].toUpperCase() + kind.slice(1)}**`)
}

export const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))

/** Small inline renderer for table cells and properties in the notes editor. `math` turns a formula into HTML. Code is
 *  taken out first: $a, ** and [[ -z "$x" ]] mean something else there. */
export function inlineMarkup(s, math) {
  const kept = []
  const keep = (html) => { kept.push(html); return `\u0000${kept.length - 1}\u0000` }
  const out = esc(s.replace(/`([^`]+)`/g, (_, c) => keep(`<code>${esc(c)}</code>`))
    .replace(/\$([^$\n]+?)\$/g, (_, m) => keep(math(m))))
    .replace(/\[\[(?!\s)([^\]|]+)\|([^\]]+)\]\]/g, '<span class="lp-wikilink" data-wiki="$1">$2</span>')
    .replace(/\[\[(?!\s)([^\]]+)\]\]/g, (_, a) => `<span class="lp-wikilink" data-wiki="${a}">${a.replace(/^#\^?/, '')}</span>`)
    .replace(/\[([^\]]+)\]\(([^)\s]+)(?:\s+&quot;[^)]*&quot;)?\)/g, '<span class="lp-link" data-href="$2">$1</span>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*])\*([^*]+)\*/g, '$1<em>$2</em>')
  return out.replace(/\u0000(\d+)\u0000/g, (_, i) => kept[+i])
}
