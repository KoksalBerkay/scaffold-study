// Files dropped on or pasted into a text box. Some programs hand over only the path of a file, as text:
// that would land in the answer as a line nobody can open, so it is refused with a reason.
const FILE_PATH = /^(?:file:\/\/|~?\/|[a-z]:\\)[^\n]*\.(?:png|jpe?g|gif|webp|heic|heif|pdf)$/i

export const isFilePath = (text) => FILE_PATH.test(String(text || '').trim().replace(/^(['"])(.*)\1$/, '$2'))

export const hasFiles = (data) => [...(data?.types || [])].includes('Files')

/** What a drop or a paste brings: { files, problem }. Neither means ordinary text. */
export function dropped(data) {
  const files = [...(data?.files || [])]
  if (files.length || !isFilePath(data?.getData?.('text/plain'))) return { files, problem: '' }
  return { files, problem: 'That is only the path of the file, not the file. Press "Add a photo" and choose it.' }
}

/** A file dropped next to a box would open in place of the app, and the answer would be gone. */
export function setupDrop() {
  for (const type of ['dragover', 'drop']) {
    window.addEventListener(type, (e) => {
      if (e.defaultPrevented || !hasFiles(e.dataTransfer)) return
      e.preventDefault()
      e.dataTransfer.dropEffect = 'none'
    })
  }
}
