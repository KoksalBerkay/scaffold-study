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
