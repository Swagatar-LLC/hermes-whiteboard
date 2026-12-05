// Run only via pytest: real renderer -> loopback bridge -> real API/store.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const root = path.resolve(__dirname, '..')
const SOURCE = fs.readFileSync(path.join(root, 'desktop/plugin.js'), 'utf8')
const harness = fs.readFileSync(path.join(__dirname, 'board.test.mjs'), 'utf8')
// Reuse the existing VM loader without running its node:test suite.
const load = new Function('SOURCE', 'vm', harness.slice(harness.indexOf('function load('), harness.indexOf('\nfunction memoryStorage(')) + '\nreturn load')(SOURCE, vm)

async function main() {
  const rest = async (route, options = {}) => {
    const response = await fetch(process.argv[2] + route, {
      method: options.method || 'GET',
      headers: { 'Content-Type': 'application/json' },
      ...(options.body === undefined ? {} : { body: JSON.stringify(options.body) })
    })
    const answer = await response.json()
    assert.ok(response.ok, `${route}: ${response.status} ${JSON.stringify(answer)}`)
    return answer
  }
  const wb = load({ rest })
  const key = wb.backendKey()
  const board = {
    id: 'legacy1', name: 'Migration evidence', chat: { id: 'chat:1' },
    items: [{ id: 'n1', kind: 'note', x: 10, y: 20, text: 'Original task',
      origin: { kind: 'person' }, influences: ['agent'],
      run: { sessionId: 'session:1', state: 'done' } }],
    sessions: [{ sessionId: 'session:1', profile: 'roundtrip-agent', title: 'WB task',
      at: 1, route: { profile: 'roundtrip-agent', gatewayId: 'captured-gateway' } }],
    links: [], view: { x: 0, y: 0, zoom: 1 }
  }
  const original = {
    'boards-v1': { activeId: board.id, boards: [{ id: board.id, name: board.name }] },
    'board:legacy1': board,
    [`settings:${key}`]: { agentProfile: 'roundtrip-agent' }
  }
  const values = new Map(Object.entries(original))
  const legacy = { get: (key, fallback) => values.has(key) ? values.get(key) : fallback,
    set: (key, value) => values.set(key, value), remove: key => values.delete(key) }
  await wb.initStorage(legacy)
  assert.equal(wb.$storageState.get().migration, 1)
  // Real API validation drops unknown keys: the migration consumer must name them,
  // refuse completion, and keep every legacy value for recovery.
  const unsupported = { ...board, custom: { evidence: 'retained locally' }, anotherCustom: 42 }
  values.set('board:legacy1', unsupported)
  assert.equal(await wb.migrateLegacy(), false)
  assert.match(wb.$toast.get().text, /Board legacy1:/)
  assert.match(wb.$toast.get().text, /custom/)
  assert.match(wb.$toast.get().text, /anotherCustom/)
  assert.match(wb.$toast.get().text, /originals kept/)
  assert.deepEqual(values.get('board:legacy1'), unsupported)
  assert.deepEqual(values.get('boards-v1'), original['boards-v1'])
  assert.equal([...values.keys()].some(key => key.startsWith('migrated.')), false)
  // A retry against the already-written canonical board still refuses the mismatch.
  assert.equal(await wb.migrateLegacy(), false)
  assert.match(wb.$toast.get().text, /custom/)
  assert.deepEqual(values.get('board:legacy1'), unsupported)
  values.set('board:legacy1', board)
  assert.equal(await wb.migrateLegacy(), true, JSON.stringify(wb.$toast.get()))
  assert.equal(wb.$settings.get().agentProfile, 'roundtrip-agent')
  const current = wb.$board.get()
  wb.setBoard({ ...current, items: current.items.map(item => ({ ...item, text: 'Edited through renderer' })) })
  wb.writeNow()
  await wb.flushStore()
  assert.equal(wb.$storageState.get().error, '')
  const saved = await rest('/boards/legacy1')
  assert.equal(saved.items[0].text, 'Edited through renderer')
  assert.deepEqual(saved.items[0].origin, board.items[0].origin)
  assert.deepEqual(saved.items[0].influences, ['agent'])
  assert.deepEqual(saved.sessions, board.sessions)
  assert.equal(saved.changes[0].kind, 'changed')
  assert.equal(saved.changes[0].text, 'Edited through renderer')
  assert.deepEqual(saved.changes[0].origin, { kind: 'person' })
  assert.deepEqual(saved.changes[0].influences, ['agent'])
  await rest('/sharing', { method: 'POST', body: { on: false } })
  await wb.loadStore()
  assert.equal(wb.$chatSharing.get(), false)
  assert.equal(wb.$board.get().items[0].text, 'Edited through renderer')
  for (const [key, value] of Object.entries(original)) assert.deepEqual(values.get(key), value)
  console.log(JSON.stringify({ saved, originalKeysPreserved: Object.keys(original), settings: wb.$settings.get() }))
}
main().catch(error => { console.error(error); process.exitCode = 1 })
