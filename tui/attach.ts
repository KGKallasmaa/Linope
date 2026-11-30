import { existsSync } from 'node:fs'
import path from 'node:path'

const UNSAFE = /[^\w@%+=:,./-]/

export type AttachResult =
  | { ok: true; command: string; count: number }
  | { ok: false; message: string }

type RefHit = { path: string; end: number }

const shlexQuote = (value: string) => {
  if (!value) {
    return "''"
  }

  if (!UNSAFE.test(value)) {
    return value
  }

  return `'${value.replaceAll("'", `'"'"'`)}'`
}

const messageWithPaths = (text: string, paths: string[]) => {
  const body = text.trim()

  if (!paths.length) {
    return body
  }

  if (!body) {
    return paths.join('\n')
  }

  return `${body}\n${paths.join('\n')}`
}

const readRef = (body: string, start: number): RefHit | 'open' | null => {
  if (start >= body.length) {
    return null
  }

  const quote = body[start]

  if (quote === '"' || quote === "'") {
    const end = body.indexOf(quote, start + 1)

    if (end < 0) {
      return 'open'
    }

    const found = body.slice(start + 1, end)

    if (!found) {
      return null
    }

    return { path: found, end: end + 1 }
  }

  const match = /^[^\s]+/.exec(body.slice(start))

  if (!match?.[0]) {
    return null
  }

  return { path: match[0], end: start + match[0].length }
}

const splitCommand = (line: string) => {
  let index = 0

  while (index < line.length) {
    while (index < line.length && /\s/.test(line[index] ?? '')) {
      index += 1
    }

    if (index >= line.length) {
      break
    }

    const start = index
    const opener = line[index]

    if (opener === '"' || opener === "'") {
      index += 1

      while (index < line.length && line[index] !== opener) {
        index += 1
      }

      if (index < line.length) {
        index += 1
      }

      continue
    }

    while (index < line.length && !/\s/.test(line[index] ?? '')) {
      index += 1
    }

    if (line.slice(start, index) === '--') {
      return { head: line.slice(0, start).trim(), body: line.slice(index).trim() }
    }
  }

  return { head: line.trim(), body: null as string | null }
}

const takeRefs = (body: string): { text: string; refs: string[] } | { message: string } => {
  let text = ''
  const refs: string[] = []
  let index = 0

  while (index < body.length) {
    const atToken = body[index] === '@' && (index === 0 || /\s/.test(body[index - 1] ?? ''))

    if (atToken) {
      const hit = readRef(body, index + 1)

      if (hit === 'open') {
        return { message: 'unclosed quote after @' }
      }

      if (hit) {
        refs.push(hit.path)
        index = hit.end
        continue
      }
    }

    text += body[index]
    index += 1
  }

  return { text: text.replace(/[ \t]{2,}/g, ' ').trim(), refs }
}

export const attachmentCount = (line: string) => {
  const taken = takeRefs(line)

  if ('message' in taken) {
    return 0
  }

  return taken.refs.length
}

export const attachCommand = (
  line: string,
  cwd: string,
  exists: (absolute: string) => boolean = existsSync
): AttachResult => {
  const text = line.trim()
  const { head, body } = splitCommand(text)
  const taken = takeRefs(body ?? '')

  if ('message' in taken) {
    return { ok: false, message: taken.message }
  }

  if (!taken.refs.length) {
    const stray = takeRefs(text)

    if (!('message' in stray) && stray.refs.length) {
      return { ok: false, message: '@ belongs after --' }
    }

    return { ok: true, command: text, count: 0 }
  }

  if (body === null) {
    return { ok: false, message: '@ belongs after --' }
  }

  const paths: string[] = []

  for (const ref of taken.refs) {
    const absolute = path.resolve(cwd, ref)

    if (!exists(absolute)) {
      return { ok: false, message: `file not found: ${absolute}` }
    }

    if (!paths.includes(absolute)) {
      paths.push(absolute)
    }
  }

  const composed = messageWithPaths(taken.text, paths)

  return { ok: true, command: `${head} -- ${shlexQuote(composed)}`, count: paths.length }
}
