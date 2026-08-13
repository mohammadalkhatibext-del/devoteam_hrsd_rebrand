// Returns the first non-empty line of `text`, with leading list markers (-•*)
// stripped and a trailing ellipsis if the line exceeds `max` characters.
export function firstLine(text, max = 90) {
  const line = (text || '').split('\n').find(l => l.trim())?.trim() ?? ''
  const clean = line.replace(/^[-•*]\s+/, '')
  return clean.length > max ? clean.slice(0, max - 1) + '…' : clean
}
