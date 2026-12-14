import { Fragment, type ReactNode } from 'react'

/**
 * Minimal Markdown renderer for the project's own docs (headings, paragraphs, lists, tables,
 * code blocks, block quotes, inline code/bold/links). Builds React elements; never injects
 * HTML, so the docs cannot run scripts.
 */
function inline(text: string, key: string): ReactNode[] {
  const out: ReactNode[] = []
  const pattern = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)\s]+\))/g
  let last = 0
  let i = 0
  for (const m of text.matchAll(pattern)) {
    const idx = m.index ?? 0
    if (idx > last) out.push(text.slice(last, idx))
    const tok = m[0]
    const k = `${key}-${i++}`
    if (tok.startsWith('`')) {
      out.push(
        <code key={k} className="rounded bg-slate-100 px-1 text-[0.9em] dark:bg-slate-800">
          {tok.slice(1, -1)}
        </code>,
      )
    } else if (tok.startsWith('**')) {
      out.push(<strong key={k}>{tok.slice(2, -2)}</strong>)
    } else {
      const lm = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(tok)
      const href = lm?.[2] ?? ''
      const safe = /^(https?:|#|\/)/.test(href)
      out.push(
        safe ? (
          <a
            key={k}
            href={href}
            className="text-brand-700 underline dark:text-brand-50"
            {...(href.startsWith('http') ? { target: '_blank', rel: 'noopener noreferrer' } : {})}
          >
            {lm?.[1]}
          </a>
        ) : (
          <Fragment key={k}>{lm?.[1] ?? tok}</Fragment>
        ),
      )
    }
    last = idx + tok.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

function slug(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9\s-]/g, '')
    .trim()
    .replace(/\s+/g, '-')
}

function cells(row: string): string[] {
  return row
    .trim()
    .replace(/^\||\|$/g, '')
    .split(/(?<!\\)\|/)
    .map((c) => c.trim().replace(/\\\|/g, '|'))
}

export function Markdown({
  source,
  headingOffset = 0,
}: {
  source: string
  headingOffset?: number
}) {
  const lines = source.replace(/\r\n/g, '\n').split('\n')
  const blocks: ReactNode[] = []
  let i = 0
  let n = 0
  while (i < lines.length) {
    const line = lines[i] ?? ''
    const key = `b${n++}`
    if (!line.trim()) {
      i++
      continue
    }
    if (line.startsWith('```')) {
      const body: string[] = []
      i++
      while (i < lines.length && !(lines[i] ?? '').startsWith('```')) body.push(lines[i++] ?? '')
      i++
      blocks.push(
        <pre
          key={key}
          className="overflow-x-auto rounded-md bg-slate-100 p-3 text-xs dark:bg-slate-800"
          tabIndex={0}
        >
          <code>{body.join('\n')}</code>
        </pre>,
      )
      continue
    }
    const h = /^(#{1,6})\s+(.*)$/.exec(line)
    if (h) {
      const level = Math.min(6, (h[1] ?? '#').length + headingOffset)
      const text = h[2] ?? ''
      const Tag = `h${level}` as 'h2'
      const size = level <= 2 ? 'text-xl' : level === 3 ? 'text-lg' : 'text-base'
      blocks.push(
        <Tag key={key} id={slug(text)} className={`mt-6 font-semibold ${size}`}>
          {inline(text, key)}
        </Tag>,
      )
      i++
      continue
    }
    if (line.trim().startsWith('|') && (lines[i + 1] ?? '').includes('---')) {
      const head = cells(line)
      i += 2
      const rows: string[][] = []
      while (i < lines.length && (lines[i] ?? '').trim().startsWith('|'))
        rows.push(cells(lines[i++] ?? ''))
      blocks.push(
        <div key={key} className="my-3 overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr>
                {head.map((c, j) => (
                  <th
                    key={j}
                    scope="col"
                    className="border border-slate-200 bg-slate-50 px-2 py-1 text-left font-medium dark:border-slate-700 dark:bg-slate-800"
                  >
                    {inline(c, `${key}h${j}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri}>
                  {r.map((c, j) => (
                    <td
                      key={j}
                      className="border border-slate-200 px-2 py-1 align-top dark:border-slate-700"
                    >
                      {inline(c, `${key}r${ri}c${j}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      )
      continue
    }
    if (/^\s*([-*]|\d+\.)\s+/.test(line)) {
      const ordered = /^\s*\d+\./.test(line)
      const items: string[] = []
      while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i] ?? '')) {
        items.push((lines[i] ?? '').replace(/^\s*([-*]|\d+\.)\s+/, ''))
        i++
      }
      const List = ordered ? 'ol' : 'ul'
      blocks.push(
        <List key={key} className={`my-2 space-y-1 pl-6 ${ordered ? 'list-decimal' : 'list-disc'}`}>
          {items.map((it, j) => (
            <li key={j}>{inline(it, `${key}-${j}`)}</li>
          ))}
        </List>,
      )
      continue
    }
    if (line.startsWith('>')) {
      const quote: string[] = []
      while (i < lines.length && (lines[i] ?? '').startsWith('>'))
        quote.push((lines[i++] ?? '').replace(/^>\s?/, ''))
      blocks.push(
        <blockquote
          key={key}
          className="my-3 border-l-4 border-brand-600 pl-3 text-slate-700 dark:text-slate-200"
        >
          {inline(quote.join(' '), key)}
        </blockquote>,
      )
      continue
    }
    const para: string[] = []
    while (
      i < lines.length &&
      (lines[i] ?? '').trim() &&
      !/^(#{1,6}\s|```|>|\s*([-*]|\d+\.)\s+|\s*\|)/.test(lines[i] ?? '')
    )
      para.push(lines[i++] ?? '')
    blocks.push(
      <p key={key} className="my-2 leading-relaxed">
        {inline(para.join(' '), key)}
      </p>,
    )
  }
  return <div className="max-w-none text-sm">{blocks}</div>
}
