import katex from 'katex'
import 'katex/dist/katex.min.css'
import { escapeHtml } from './escape'

// 依次匹配：块级 $$..$$、块级 \[..\]、行内 \(..\)、行内 $..$。
// 块级允许跨行；行内 $..$ 不允许跨行，且在 replace 回调里做防误伤检查（见下）。
const MATH_PATTERN = /\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)|\$([^$\n]+?)\$/g

/**
 * KaTeX 渲染结果缓存。
 *
 * 流式回复每来一个增量，整篇内容都会重新走一遍 renderMarkdown，于是同一个公式会被
 * 反复 renderToString —— 一篇 240 个公式的回复在 346 帧里会调用 83040 次 KaTeX，
 * 单帧就吃掉 73ms。公式是纯函数（同样的 tex + displayMode 必然得到同样的 HTML），
 * 缓存后重渲染只需字符串拼接。
 *
 * 键带上 displayMode，避免同名 tex 在行内/块级两种模式下串味。
 */
const TEX_CACHE_LIMIT = 4096
const texCache = new Map<string, string>()

const renderTex = (tex: string, displayMode: boolean) => {
  const key = `${displayMode ? 'D' : 'I'}:${tex}`
  const cached = texCache.get(key)
  if (cached !== undefined) return cached

  let html: string
  try {
    // throwOnError: false 让坏公式渲染成红色报错文本而不是抛异常
    html = katex.renderToString(tex, { displayMode, throwOnError: false, strict: false })
  } catch {
    html = `<span class="math-render-error">${escapeHtml(displayMode ? `$$${tex}$$` : `$${tex}$`)}</span>`
  }

  // Map 保持插入序，满了就整体清空：公式种类有限，命中率高，不需要真 LRU。
  if (texCache.size >= TEX_CACHE_LIMIT) texCache.clear()
  texCache.set(key, html)
  return html
}

export interface MathPass {
  /** 数学片段已替换为 \x00MN@@ 占位符的文本 */
  text: string
  /** 把占位符换回 KaTeX HTML（必须在代码块恢复之前调用，避免误替换代码里的字面占位符） */
  restore: (html: string) => string
}

/**
 * 把文本中的 LaTeX 公式渲染成 KaTeX HTML 并替换为占位符，
 * 使其不经过后续 Markdown 行内规则的转义与格式化。
 * 流式场景下未闭合的定界符不匹配任何规则，保持原样输出，闭合后自然成型。
 */
export const extractMath = (input: string): MathPass => {
  const rendered: string[] = []

  const stash = (tex: string, displayMode: boolean) => {
    const token = `\x00M${rendered.length}\x00`
    rendered.push(renderTex(tex.trim(), displayMode))
    return token
  }

  const text = input.replace(MATH_PATTERN, (match, dollarBlock, bracketBlock, parenInline, dollarInline, offset: number) => {
    if (dollarBlock !== undefined) return stash(dollarBlock, true)
    if (bracketBlock !== undefined) return stash(bracketBlock, true)
    if (parenInline !== undefined) return stash(parenInline, false)

    // 行内 $..$ 防误伤：前一个字符是 $ 或 \（转义/相邻定界符）、
    // 内容以空白开头或结尾、闭合 $ 后紧跟数字（如“$100，成本 $50”）时不当作公式
    const previous = offset > 0 ? input.charAt(offset - 1) : ''
    const next = input.charAt(offset + match.length)
    if (previous === '$' || previous === '\\') return match
    if (/^\s/.test(dollarInline) || /\s$/.test(dollarInline) || /^\d/.test(next)) return match
    return stash(dollarInline, false)
  })

  return {
    text,
    // 单遍还原。原实现是 `reduce` + 逐个 `replace`，每个公式都要全量扫描一遍 HTML；
    // 长回复的 HTML 可达 500KB、公式数百个，单帧就是数百次全扫描。
    restore: (html: string) => {
      if (!rendered.length) return html
      return html.replace(/\x00M(\d+)\x00/g, (match, index: string) => rendered[Number(index)] ?? match)
    },
  }
}
