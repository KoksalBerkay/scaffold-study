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
