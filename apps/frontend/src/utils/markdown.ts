import { extractMath } from './math'
import { escapeHtml } from './escape'

const isSafeUrl = (url: string) => /^(https?:\/\/|mailto:|\/)/i.test(url)

const renderInline = (raw: string) => {
  let text = escapeHtml(raw)
  text = text.replace(/\[([^\]]+)]\(([^)]+)\)/g, (_all, label, url) => {
    const safeUrl = String(url || '').trim()
    if (!isSafeUrl(safeUrl)) return label
    return `<a href="${escapeHtml(safeUrl)}" target="_blank" rel="noopener noreferrer">${label}</a>`
  })
  text = text.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  text = text.replace(/__([^_]+)__/g, '<strong>$1</strong>')
  text = text.replace(/\*([^*]+)\*/g, '<em>$1</em>')
  return text
}

const tableCells = (line: string) => line
  .trim()
  .replace(/^\|/, '')
  .replace(/\|$/, '')
  .split('|')
  .map(cell => cell.trim())

const isTableDivider = (line: string) => {
  const cells = tableCells(line)
  return cells.length > 0 && cells.every(cell => /^:?-{3,}:?$/.test(cell))
}

/**
 * Render the Markdown subset emitted by workflow reports without trusting raw HTML.
 * All source text is escaped before inline formatting is applied.
 */
export const renderMarkdown = (raw: string): string => renderMarkdownBlocks(raw).join('\n')

// Each entry is one complete top-level block. Compare the rendered blocks, not
// source lines: closing a fence or formula can change previously parsed lines.
export const renderMarkdownBlocks = (raw: string): string[] => {
  if (!raw) return []
  // Reserve NUL for internal tokens, normalizing it as in HTML text input.
  raw = raw.replace(/\0/g, '\uFFFD')

  const codeBlocks: string[] = []
  const stripped = raw.replace(/```([a-zA-Z0-9_-]+)?\n?([\s\S]*?)```/g, (_match, lang, code) => {
    const language = String(lang || '').trim()
    const className = language ? ` class="language-${escapeHtml(language)}"` : ''
    const token = `\x00B${codeBlocks.length}\x00`
    codeBlocks.push(`<pre><code${className}>${escapeHtml(String(code || '').replace(/\n$/, ''))}</code></pre>`)
    return token
  })

  const inlineCodes: string[] = []
  const withInlineCode = stripped.replace(/`([^`\n]+)`/g, (_match, code) => {
    inlineCodes.push(`<code>${escapeHtml(String(code))}</code>`)
    return `\x00I${inlineCodes.length - 1}\x00`
  })

  const mathPass = extractMath(withInlineCode)
  const lines = mathPass.text.split(/\r?\n/)
  const output: string[] = []
  const paragraph: string[] = []
  let listType: 'ul' | 'ol' | null = null
  // 重试续写偶尔会把同一标题连续写入文档两次；逐字相同的连续标题只保留第一个。
  let previousHeading: string | null = null

  let listStart = 0
  const closeList = () => {
    if (!listType) return
    output.push(`</${listType}>`)
    output.push(output.splice(listStart).join('\n'))
    listType = null
  }

  const openList = (type: 'ul' | 'ol') => {
    if (listType === type) return
    closeList()
    listStart = output.length
    output.push(`<${type}>`)
    listType = type
  }

  const closeParagraph = () => {
    if (!paragraph.length) return
    output.push(`<p>${paragraph.join('\n')}</p>`)
    paragraph.length = 0
  }

  for (let index = 0; index < lines.length; index += 1) {
    const trimmed = lines[index].trim()
    if (!trimmed) {
      closeParagraph()
      closeList()
      continue
    }

    if (/^\x00B\d+\x00$/.test(trimmed)) {
      closeParagraph()
      closeList()
      previousHeading = null
      output.push(trimmed)
      continue
    }

    if (trimmed.includes('|') && index + 1 < lines.length && isTableDivider(lines[index + 1])) {
      closeParagraph()
      closeList()
      previousHeading = null
      const headers = tableCells(trimmed)
      const rows: string[][] = []
      index += 2
      while (index < lines.length && lines[index].trim() && lines[index].includes('|')) {
        rows.push(tableCells(lines[index]))
        index += 1
      }
      index -= 1
      output.push([
        '<div class="markdown-table-wrap"><table><thead><tr>',
        ...headers.map(cell => `<th>${renderInline(cell)}</th>`),
        '</tr></thead><tbody>',
        ...rows.map(row => `<tr>${headers.map((_, cellIndex) => `<td>${renderInline(row[cellIndex] || '')}</td>`).join('')}</tr>`),
        '</tbody></table></div>'
      ].join('\n'))
      continue
    }

    const heading = trimmed.match(/^(#{1,6})\s+(.+)$/)
    if (heading) {
      closeParagraph()
      closeList()
      const level = heading[1].length
      const headingKey = `${level}:${heading[2].trim()}`
      if (headingKey !== previousHeading) {
        output.push(`<h${level}>${renderInline(heading[2])}</h${level}>`)
      }
      previousHeading = headingKey
      continue
    }

    if (trimmed) previousHeading = null

    if (/^(-{3,}|\*{3,})$/.test(trimmed)) {
      closeParagraph()
      closeList()
      output.push('<hr>')
      continue
    }

    const unorderedItem = trimmed.match(/^[-*+]\s+(.+)$/)
    if (unorderedItem) {
      closeParagraph()
      openList('ul')
      const task = unorderedItem[1].match(/^\[([ xX])\]\s+(.+)$/)
      if (task) {
        const checked = task[1].toLowerCase() === 'x'
        output.push(`<li class="markdown-task-item"><input type="checkbox" disabled${checked ? ' checked' : ''}>${renderInline(task[2])}</li>`)
      } else {
        output.push(`<li>${renderInline(unorderedItem[1])}</li>`)
      }
      continue
    }

    const orderedItem = trimmed.match(/^\d+[.)]\s+(.+)$/)
    if (orderedItem) {
      closeParagraph()
      openList('ol')
      output.push(`<li>${renderInline(orderedItem[1])}</li>`)
      continue
    }

    const quote = trimmed.match(/^>\s?(.*)$/)
    if (quote) {
      closeParagraph()
      closeList()
      output.push(`<blockquote>${renderInline(quote[1])}</blockquote>`)
      continue
    }

    closeList()
    // A soft source newline is still part of the same Markdown paragraph.
    // Only blank lines/block boundaries create paragraphs; explicit Markdown
    // hard breaks retain their line break without adding paragraph spacing.
    const hardBreak = /(?: {2,}|\\)$/.test(lines[index])
    paragraph.push(renderInline(hardBreak ? trimmed.replace(/\\$/, '') : trimmed) + (hardBreak ? '<br>' : ''))
  }

  closeParagraph()
  closeList()
  return output.map(block => {
    const html = mathPass.restore(block)
    if (!inlineCodes.length && !codeBlocks.length) return html
    return html.replace(/\x00([IB])(\d+)\x00/g, (match, kind, index) =>
      (kind === 'I' ? inlineCodes : codeBlocks)[Number(index)] ?? match)
  })
}
