// Offline, synthetic fixtures. The mocked RPC tests only the adapter contract.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { network, genesis, lockHex } from '../../m2/sdk/sdk.mjs'
import * as m2 from '../../m2/sdk/sdk.mjs'
import * as sdk from '../sdk.mjs'

const wallet = sdk.createWallet()
const source = { txid: 'ac'.repeat(32), vout: 7, value: 100000000, address: wallet.address }
const record = { namespace: 'local.tools', type: 'notice', ref: '',
  content: { title: '履约 ☘️', items: [2, { tag: '001' }], constructor: 1 } }
const rate = 137
const flip = s => (s.startsWith('0') ? '1' : '0') + s.slice(1)
const digest = raw => createHash('sha256').update(raw).digest()
const txid = wire => digest(digest(Buffer.from(wire, 'hex'))).reverse().toString('hex')
const results = { offline: true }

function exercise() {
  const tx = sdk.buildRecord(wallet, source, record, rate)
  const { envelope, bytes, fee, hex } = tx
  assert.equal(hex.slice(0, 8), '01000000')
  assert.throws(() => sdk.buildRecord(wallet, source, record, rate, 2))
  assert.throws(() => sdk.buildRecord(wallet, source, { ...record, version: 2 }, rate))
  for (let n = 1; n < 10; n++)
    assert.throws(() => sdk.buildRecord(wallet, { ...source, value: fee+n }, record, rate))
  assert.equal(sdk.quote({ ...source, value: fee+10 }, record, rate).change, 10)
  assert.equal(tx.txid, txid(hex))
  assert.equal(bytes * 2, hex.length)
  assert.equal(fee, Math.ceil(rate * bytes / 1000))
  assert.deepEqual(sdk.quote(source, record, rate), { bytes, fee, rate, change: source.value - fee })
  assert.ok(sdk.verifyRecord(source, envelope))
  assert.ok(sdk.verifyTransaction(source, hex, envelope, rate))
  const tail = hex.indexOf('006a4d', (4 + 1 + 36 + 3 + 3740 + 4 + 1 + 8 + 38 + 8 + 3) * 2)
  assert.ok(tail > 0)
  const script = hex.slice(tail, -8)
  assert.deepEqual(sdk.decodeRecord(source, script), envelope)
  const malformed = [
    script + '00', script.slice(0, -2), '00' + script, script.replace('006a4d', '006a4c'),
    script.replace('58434149', '58434148')
  ]
  const data = Buffer.from(script.slice(18), 'hex').toString('utf8')
  const variants = [
    ' ' + data, data.replace('{', '{"version":1,'), data.replace('"version":1', '"version":1.0'),
    data.replace('履', '\\u5c65'), '\ufeff' + data
  ]
  for (const str of variants) {
    const bytes = Buffer.from('XCAI' + str)
    const n = Buffer.alloc(2)
    n.writeUInt16LE(bytes.length)
    malformed.push('006a4d' + n.toString('hex') + bytes.toString('hex'))
  }
  for (const s of malformed) assert.throws(() => sdk.decodeRecord(source, s))
  const changed = [
    { ...envelope, version: 2 }, { ...envelope, type: 'different' }, { ...envelope, namespace: 'other' },
    { ...envelope, ref: source.txid }, { ...envelope, content: { text: '替换' } },
    { ...envelope, extra: 1 },
    { ...envelope, auth: { ...envelope.auth, signature: flip(envelope.auth.signature) } },
    { ...envelope, auth: { ...envelope.auth, publicKey: flip(envelope.auth.publicKey) } }
  ]
  for (const obj of changed) assert.equal(sdk.verifyRecord(source, obj), false)
  for (const obj of [{ ...source, txid: flip(source.txid) }, { ...source, vout: 8 }]) {
    assert.equal(sdk.verifyRecord(obj, envelope), false)
  }
  for (const offset of [47, 3000, 3789, bytes - 10, bytes - 1]) {
    const mutated = hex.slice(0, offset * 2) + flip(hex.slice(offset * 2))
    assert.equal(sdk.verifyTransaction(source, mutated, envelope, rate), false)
  }
  assert.equal(sdk.verifyTransaction({ ...source, value: source.value - 1 }, hex, envelope, rate), false)
  results.wireBytes = bytes
  results.fee = fee
  results.invalidFramingOrJSON = malformed.length
  results.invalidAuth = changed.length + 2
  results.invalidNative = 6
}

function limits() {
  const nested = count => {
    let node = 'leaf'
    for (let i = 0; i < count; ++i) node = { item: node }
    return node
  }
  sdk.quote(source, { ...record, content: nested(8) }, rate)
  const content = { a: 'a'.repeat(8192 - 8) }
  const tx = sdk.buildRecord(wallet, source, { ...record, content }, rate)
  assert.equal(Buffer.byteLength(JSON.stringify(tx.envelope.content)), 8192)
  assert.ok(sdk.verifyTransaction(source, tx.hex, tx.envelope, rate))
  const invalid = [
    {}, false, [], null, { x: null }, { x: true }, { x: 1.1 }, { x: Infinity },
    { x: Number.MAX_SAFE_INTEGER + 1 }, { x: '\udfff' }, { '0': 'a' },
    { 'invalid name': 1 }, { x: new Array(1) }, { a: content.a + '!' }, nested(9)
  ]
  for (const value of invalid) assert.throws(() => sdk.quote(source, { ...record, content: value }, rate))
  for (const namespace of ['', 'a'.repeat(65), 'Site', '含中文', 'abc\n']) {
    assert.throws(() => sdk.quote(source, { ...record, namespace }, rate))
  }
  for (const ref of ['0', 'BA'.repeat(32)]) assert.throws(() => sdk.quote(source, { ...record, ref }, rate))
  assert.throws(() => sdk.quote({ ...source, value: 1 }, record, rate))
  assert.throws(() => sdk.quote(source, record, 0))
  results.maxContentBytes = 8192
  results.invalidContent = invalid.length
}

async function transport() {
  let broadcasts = 0
  const rpc = async (method, ...params) => {
    switch (method) {
      case 'getblockchaininfo': return { chain: network }
      case 'getblockhash': assert.deepEqual(params, [0]); return genesis
      case 'gettxout':
        assert.deepEqual(params, [source.txid, source.vout, true])
        return { value: 1, scriptPubKey: { hex: lockHex(source.address) } }
      case 'sendrawtransaction': broadcasts++; return txid(params[0])
      default: throw new Error('unexpected RPC method')
    }
  }
  for (const [op, result] of [['getblockchaininfo', { chain: 'other' }],
    ['getblockhash', '00'.repeat(32)], ['gettxout', null],
    ['gettxout', { value: 2, scriptPubKey: { hex: lockHex(source.address) } }],
    ['gettxout', { value: 1, scriptPubKey: { hex: '00' } }]]) {
    const bad = (method, ...params) => method === op ? result : rpc(method, ...params)
    await assert.rejects(sdk.publish(bad, wallet, source, record, rate))
  }
  assert.equal(broadcasts, 0)
  const intent = structuredClone(record)
  const pending = sdk.publish(rpc, wallet, source, intent, rate)
  intent.content.title = 'changed while waiting'
  const tx = await pending
  assert.deepEqual(tx.envelope.content, record.content)
  assert.equal(broadcasts, 1)
  const filters = { address: wallet.address, namespace: 'xchain.credit', kind: 'honest', ref: source.txid }
  assert.deepEqual(await sdk.history(async f => [f], filters), [filters])
  await assert.rejects(sdk.history(async f => [f], { ...filters, sql: 'invalid' }))
  await assert.rejects(sdk.history(async () => null))
  results.mockAdapter = true
}

async function restoreIdentity() {
  const original = m2.createWallet()
  const { address, publicKey } = original
  const password = crypto.randomUUID() + '🔐'
  let vault, second
  try {
    vault = await m2.backupWallet(original, password)
    second = await m2.backupWallet(original, password)
  } finally { m2.destroyWallet(original) }
  assert.ok(vault.ciphertext !== second.ciphertext)
  const input = { ...source, address }
  const first = await sdk.restoreWallet(vault, password)
  let tx
  try {
    assert.deepEqual(Object.keys(first).sort(), ['address', 'publicKey'])
    assert.ok(first.address === address && first.publicKey === publicKey)
    tx = sdk.buildRecord(first, input, record, rate)
  } finally { sdk.destroyWallet(first) }
  assert.throws(() => sdk.buildRecord(first, input, record, rate))
  const next = await sdk.restoreWallet(second, password)
  try {
    assert.ok(next.address === address && next.publicKey === publicKey)
    assert.ok(sdk.verifyTransaction(input, tx.hex, tx.envelope, rate))
    const change = { txid: tx.txid, vout: 0, value: input.value - tx.fee, address }
    const follow = sdk.buildRecord(next, change, { ...record, ref: tx.txid }, rate)
    assert.ok(sdk.verifyTransaction(change, follow.hex, follow.envelope, rate))
  } finally { sdk.destroyWallet(next) }
  await assert.rejects(sdk.restoreWallet(vault, password + '!'))
  await assert.rejects(sdk.restoreWallet({ ...vault, ciphertext: flip(vault.ciphertext) }, password))
  await assert.rejects(sdk.restoreWallet({ ...vault, network: 'other' }, password))
  await assert.rejects(sdk.restoreWallet({ ...vault, version: 2 }, password))
  results.m2Restore = { independentBackups: 2, sameIdentity: true, signedChange: true,
    rejectedWrongPassword: true, rejectedTamper: true, rejectedNetworkOrVersion: true,
    rejectedAfterDestroy: true }
}

try {
  exercise()
  limits()
  await restoreIdentity()
  await transport()
} finally { sdk.destroyWallet(wallet) }
assert.throws(() => sdk.buildRecord(wallet, source, record, rate))
console.log(JSON.stringify({ ...results, destroyed: true, passed: true }))
