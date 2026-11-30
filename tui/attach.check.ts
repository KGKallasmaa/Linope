import assert from 'node:assert/strict'
import path from 'node:path'

import { attachCommand, attachmentCount } from './attach.ts'

const cwd = 'D:/work'
const present = new Set([
  path.resolve(cwd, '.\\截图.png'),
  path.resolve(cwd, 'C:\\我的 图片.png'),
  path.resolve(cwd, 'note.txt'),
  path.resolve(cwd, 'shot.png')
])
const exists = (absolute: string) => present.has(absolute)

const picture = attachCommand('model run -- 看这张图 @.\\截图.png', cwd, exists)
assert.equal(picture.ok, true)
if (picture.ok) {
  const absolute = path.resolve(cwd, '.\\截图.png')
  assert.equal(picture.count, 1)
  assert.equal(picture.command, `model run -- '看这张图\n${absolute}'`)
}

const spaced = path.resolve(cwd, 'C:\\我的 图片.png')
const quoted = attachCommand(`model run -- 看 @"${spaced}"`, cwd, exists)
assert.equal(quoted.ok, true)
if (quoted.ok) {
  assert.equal(quoted.command, `model run -- '看\n${spaced}'`)
}

const refused = attachCommand('process list @note.txt', cwd, exists)
assert.deepEqual(refused, { ok: false, message: '@ belongs after --' })

const missing = attachCommand('model run -- 看 @missing.png', cwd, exists)
assert.equal(missing.ok, false)
if (!missing.ok) {
  assert.match(missing.message, /^file not found: /)
}

const plain = attachCommand('process list', cwd, exists)
assert.deepEqual(plain, { ok: true, command: 'process list', count: 0 })

assert.equal(attachmentCount('model run -- 看 @a.png @b.png'), 2)
assert.equal(attachmentCount('process list'), 0)
