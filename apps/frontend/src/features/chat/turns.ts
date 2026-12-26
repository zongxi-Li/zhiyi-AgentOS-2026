import type { Message } from './message'

/** One clickable entry of an assistant reply's outline in the history list. */
export interface TurnOutlineEntry {
  kind: 'heading' | 'paragraph'
  text: string
  level?: 1 | 2 | 3
  /** Place among the rendered h1-h3 of the reply, for jumping to the heading. */
  headingIndex?: number
}

export interface ChatTurnAssistant {
  messageId: Message['id']
  markdown: string
  outline: TurnOutlineEntry[]
}

export interface ChatTurn {
  index: number
  userMessageId: Message['id'] | null
  userText: string
  assistants: ChatTurnAssistant[]
  toolCount: number
}

const MAX_USER_PREVIEW = 600
const CODE_BLOCK_LINE = '@@CHAT_MINIMAP_CODE_BLOCK@@'

interface ParsedHeading {
  level: 1 | 2 | 3
  text: string
  headingIndex: number
}

interface ParsedOutlineBlock {
  headings: ParsedHeading[]
  paragraph: string | null
  /** Rendered h1-h3 headings in the block, including ones the outline skips. */
  headingCount: number
}

const cleanInlineText = (raw: string): string => raw
  .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '$1')
  .replace(/`([^`\n]+)`/g, '$1')
  .replace(/\*\*([^*]+)\*\*/g, '$1')
  .replace(/__([^_]+)__/g, '$1')
  .replace(/\*([^*]+)\*/g, '$1')
  .trim()

const tableCells = (line: string): string[] => line
  .trim()
  .replace(/^\|/, '')
  .replace(/\|$/, '')
  .split('|')
  .map(cell => cell.trim())

const isTableDivider = (line: string): boolean => {
  const cells = tableCells(line)
  return cells.length > 0 && cells.every(cell => /^:?-{3,}:?$/.test(cell))
}

/**
 * Mirrors the block rules of `utils/markdown.ts` where they decide which
 * headings and first paragraph an answer gets. Only those two matter here.
 */
function parseOutlineBlock(raw: string, headingOffset: number): ParsedOutlineBlock {
  const headings: ParsedHeading[] = []
  let headingCount = 0
  let firstParagraph: string | null = null
  let paragraphLines: string[] | null = null
  let previousHeading: string | null = null

  const finishParagraph = () => {
    if (paragraphLines && firstParagraph === null) {
      firstParagraph = cleanInlineText(paragraphLines.join(' ')) || null
    }
    paragraphLines = null
  }

  // `renderMarkdown` lifts fenced code blocks out before parsing lines.
  const lines = raw
    .replace(/\r\n?/g, '\n')
    .replace(/```([a-zA-Z0-9_-]+)?\n?([\s\S]*?)```/g, `\n${CODE_BLOCK_LINE}\n`)
    .split('\n')

  for (let index = 0; index < lines.length; index += 1) {
    const trimmed = (lines[index] ?? '').trim()

    if (!trimmed) {
      finishParagraph()
      // As in renderMarkdown, blank lines leave previousHeading as it was.
      continue
    }

    if (trimmed === CODE_BLOCK_LINE) {
      finishParagraph()
      previousHeading = null
      continue
    }

    if (trimmed.includes('|') && index + 1 < lines.length && isTableDivider(lines[index + 1] ?? '')) {
      finishParagraph()
      previousHeading = null
      index += 2
      while (index < lines.length && (lines[index] ?? '').trim() && (lines[index] ?? '').includes('|')) {
        index += 1
      }
      index -= 1
      continue
    }

    const heading = trimmed.match(/^(#{1,6})\s+(.+)$/)
    if (heading) {
      finishParagraph()
      const level = heading[1]!.length
      const source = heading[2]!.trim()
      const headingKey = `${level}:${source}`
      if (headingKey !== previousHeading) {
        previousHeading = headingKey
        if (level <= 3) {
          headings.push({
            level: level as 1 | 2 | 3,
            text: cleanInlineText(source),
            headingIndex: headingOffset + headingCount
          })
          headingCount += 1
        }
      }
      continue
    }

    previousHeading = null

    if (/^(-{3,}|\*{3,})$/.test(trimmed)) {
      finishParagraph()
      continue
    }

    if (/^[-*+]\s+/.test(trimmed) || /^\d+[.)]\s+/.test(trimmed) || /^>\s?/.test(trimmed)) {
      finishParagraph()
      continue
    }

    if (firstParagraph === null) {
      if (!paragraphLines) paragraphLines = []
      paragraphLines.push(trimmed)
    }
  }

  finishParagraph()
  return { headings, paragraph: firstParagraph, headingCount }
}

/** Headings of an answer (h1-h3) or, when it has none, its first paragraph. */
export function extractAssistantOutline(markdown: string): TurnOutlineEntry[] {
  return buildTurnOutline([markdown])
}

/** Outline across a reply's rendered answer blocks, keeping heading indexes aligned with the DOM. */
export function buildTurnOutline(blocks: readonly string[]): TurnOutlineEntry[] {
  const headings: TurnOutlineEntry[] = []
  let paragraph: string | null = null
  let headingOffset = 0

  for (const block of blocks) {
    const parsed = parseOutlineBlock(block, headingOffset)
    headingOffset += parsed.headingCount
    if (parsed.headings.length) {
      for (const heading of parsed.headings) {
        headings.push({
          kind: 'heading',
          level: heading.level,
          text: heading.text,
          headingIndex: heading.headingIndex
        })
      }
    } else if (paragraph === null && parsed.paragraph) {
      paragraph = parsed.paragraph
    }
  }

  if (headings.length) return headings
  return paragraph ? [{ kind: 'paragraph', text: paragraph }] : []
}

/** The markdown blocks `MessageBubble` renders as the final answer. */
export function assistantAnswerBlocks(message: Message): string[] {
  if (message.role !== 'assistant') return []
  if (message.transcript?.length) {
    let start = message.transcript.length
    while (start > 0 && message.transcript[start - 1]!.kind === 'text') start -= 1
    return message.transcript
      .slice(start)
      .map(block => block.text || '')
      .filter(text => text.trim().length > 0)
  }
  const content = (message.content || '').trim()
  return content ? [content] : []
}

export function assistantAnswerMarkdown(message: Message): string {
  return assistantAnswerBlocks(message).join('\n\n').trim()
}

/** Tool calls issued by one assistant reply, from its recorded transcript or summary. */
export function countToolCalls(message: Message): number {
  if (message.role !== 'assistant') return 0
  if (message.transcript?.length) {
    return message.transcript.filter(block => block.kind === 'tool').length
  }
  return (message.executionSummary || []).filter(item => item.stage.startsWith('tool:')).length
}

export function userMessagePreview(message: Message): string {
  const text = (message.content || '').replace(/\r\n?/g, '\n').trim()
  if (text) return text.length > MAX_USER_PREVIEW ? `${text.slice(0, MAX_USER_PREVIEW)}…` : text
  return message.fileUrl ? '[文件附件]' : '（空消息）'
}

/**
 * Groups a conversation into turns the way the history list shows them: each
 * user message opens a turn, and the assistant replies after it belong to it.
 */
export function buildChatTurns(messages: readonly Message[]): ChatTurn[] {
  const turns: ChatTurn[] = []
  let current: ChatTurn | null = null

  for (const message of messages) {
    if (message.role === 'user') {
      current = {
        index: turns.length,
        userMessageId: message.id,
        userText: userMessagePreview(message),
        assistants: [],
        toolCount: 0
      }
      turns.push(current)
      continue
    }

    if (!current) {
      current = {
        index: turns.length,
        userMessageId: null,
        userText: '',
        assistants: [],
        toolCount: 0
      }
      turns.push(current)
    }

    current.toolCount += countToolCalls(message)
    const blocks = assistantAnswerBlocks(message)
    if (blocks.length) {
      current.assistants.push({
        messageId: message.id,
        markdown: blocks.join('\n\n'),
        outline: buildTurnOutline(blocks)
      })
    }
  }

  return turns
}
