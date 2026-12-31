// Local XCAI SDK. No network calls until the caller explicitly injects an adapter.
import { ml_dsa44 as ml } from '@noble/post-quantum/ml-dsa.js'
import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex as hex, hexToBytes, concatBytes as join } from '@noble/hashes/utils.js'
import { genesis, network, publicAddress, lockHex, members, feeForBytes } from '../m2/sdk/sdk.mjs'

const octets = Uint8Array.of.bind(Uint8Array)
const utf = text => new TextEncoder().encode(text)
const twice = data => sha256(sha256(data))
const chain = hexToBytes(genesis).reverse()
const authDomain = join(utf(network + '/xcai/v1\0'), chain)
const transactionDomain = join(utf(network + '/v1\0'), chain)
const backupDomain = utf(network + '/wallet/v1\0' + genesis)
const marker = utf('XCAI')
const maxContent = 8192
const maxPush = 16384
const word = /^[a-z][a-z0-9_.-]{0,63}$/
const key = /^[a-zA-Z][a-zA-Z0-9_.-]{0,63}$/
const validHex = (s, length) => typeof s === 'string' && s.length === 2 * length && !/[^a-f0-9]/.test(s)
const validRef = s => s === '' || validHex(s, 32)
const validWord = s => typeof s === 'string' && word.test(s)

function check(ok, reason = 'XCAI 数据格式错误') {
  if (!ok) throw new Error(reason)
}
function object(value) {
  check(value && typeof value === 'object' &&
    [null, Object.prototype].includes(Object.getPrototypeOf(value)))
  const keys = Object.keys(value)
  check(keys.length === Reflect.ownKeys(value).length &&
    keys.every(k => Object.hasOwn(Object.getOwnPropertyDescriptor(value, k), 'value')))
  return keys
}
function fields(obj, expected) {
  check(object(obj).length === expected.length && expected.every(k => Object.hasOwn(obj, k)))
}
function integer(n, max, min = 1) {
  check(Number.isSafeInteger(n) && n >= min && n <= max, '数值超出范围')
}
function le(n, length) {
  const out = new Uint8Array(length)
  const view = new DataView(out.buffer)
  if (length === 8) view.setBigUint64(0, BigInt(n), true)
  else if (length === 4) view.setUint32(0, n, true)
  else view.setUint16(0, n, true)
  return out
}
const u32 = n => le(n, 4)
const u64 = n => le(n, 8)
const push = data => join(octets(0x4d), le(data.length, 2), data)
const variable = data => join(data.length < 253 ? octets(data.length) :
  join(octets(253), le(data.length, 2)), data)

// All property names are ASCII and start with a letter. Sorting before
// JSON.stringify is therefore stable even with JS integer-property ordering.
function contentOf(content) {
  check(object(content).length > 0)
  let left = maxContent
  function normalize(x, depth) {
    check(depth <= 8 && --left >= 0, '正文过深或过长')
    if (typeof x === 'string') {
      check(x.length <= maxContent && !/[\ud800-\udfff]/u.test(x))
      left -= Math.max(0, x.length - 1)
      return x
    }
    if (Number.isSafeInteger(x)) return x
    if (Array.isArray(x)) {
      check(x.length <= maxContent && Reflect.ownKeys(x).length === x.length + 1)
      return Array.from({ length: x.length }, (_, i) => {
        check(Object.hasOwn(x, i))
        return normalize(x[i], depth + 1)
      })
    }
    const names = object(x).sort()
    check(names.length <= maxContent)
    return Object.fromEntries(names.map(k => {
      check(key.test(k))
      return [k, normalize(x[k], depth + 1)]
    }))
  }
  const normalized = normalize(content, 0)
  check(utf(JSON.stringify(normalized)).length <= maxContent, '正文超过 8192 字节')
  return normalized
}
function unsigned(record) {
  fields(record, ['namespace', 'type', 'ref', 'content'])
  const { namespace, type, ref, content } = record
  check(validWord(namespace) && validWord(type) && validRef(ref))
  return { content: contentOf(content), namespace, ref, type, version: 1 }
}
function envelopeOf(envelope) {
  fields(envelope, ['version', 'namespace', 'type', 'ref', 'content', 'auth'])
  const { version, namespace, type, ref, content, auth } = envelope
  fields(auth, ['publicKey', 'signature'])
  const { publicKey, signature } = auth
  check(version === 1 && validHex(publicKey, 1312) && validHex(signature, 2420))
  return { auth: { publicKey, signature }, ...unsigned({ namespace, type, ref, content }) }
}
function outpoint(source) {
  fields(source, ['txid', 'vout', 'value', 'address'])
  check(validHex(source.txid, 32) && members(source.address).length === 1)
  integer(source.vout, 0xfffffffe, 0)
  integer(source.value, 2100000000000000)
  return join(hexToBytes(source.txid).reverse(), u32(source.vout))
}
const authBytes = (source, core) => join(authDomain, outpoint(source), utf(JSON.stringify(core)))
function memo(envelope) {
  const payload = join(marker, utf(JSON.stringify(envelope)))
  check(payload.length <= maxPush)
  return join(octets(0, 0x6a), push(payload))
}

const secrets = new WeakMap()
function open(seed) {
  try {
    check(seed.length === 32, '备份长度错误')
    const { publicKey, secretKey } = ml.keygen(seed)
    const wallet = Object.freeze({ publicKey: hex(publicKey), address: publicAddress(hex(publicKey)) })
    secrets.set(wallet, secretKey)
    return wallet
  } finally { seed.fill(0) }
}
export function createWallet() {
  return open(crypto.getRandomValues(new Uint8Array(32)))
}

// Read the exact authenticated M2 backup format without exposing M2 wallet internals.
// Material, derived key and seed are confined to this operation.
export async function restoreWallet(data, password) {
  fields(data, ['network', 'version', 'salt', 'iv', 'ciphertext'])
  check(data.network === network && data.version === 1 && validHex(data.salt, 16) &&
    validHex(data.iv, 12) && validHex(data.ciphertext, 48), '备份格式或网络不符')
  check(typeof password === 'string' && password.length <= 1024 &&
    !/[\ud800-\udfff]/u.test(password) && Array.from(password).length >= 12, '备份口令格式错误')
  const salt = hexToBytes(data.salt), iv = hexToBytes(data.iv), cipher = hexToBytes(data.ciphertext)
  const pass = utf(password)
  try {
    check(pass.length <= 1024, '备份口令过长')
    const material = await crypto.subtle.importKey('raw', pass, 'PBKDF2', false, ['deriveKey'])
    const key = await crypto.subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations: 600000 },
      material, { name: 'AES-GCM', length: 256 }, false, ['decrypt'])
    let plain
    try {
      plain = await crypto.subtle.decrypt({ name: 'AES-GCM', iv, additionalData: backupDomain }, key, cipher)
    } catch { throw new Error('口令错误或备份已损坏') }
    return open(new Uint8Array(plain))
  } finally { pass.fill(0) }
}
export function destroyWallet(wallet) {
  secrets.get(wallet)?.fill(0)
  secrets.delete(wallet)
}

export function verifyRecord(source, envelope) {
  try {
    const { auth, ...core } = envelopeOf(envelope)
    return source.address === publicAddress(auth.publicKey) &&
      ml.verify(hexToBytes(auth.signature), authBytes(source, core), hexToBytes(auth.publicKey))
  } catch { return false }
}

// Byte-for-byte reconstruction also rejects duplicate JSON keys, a BOM,
// non-minimal pushes, trailing data and non-canonical integer spellings.
export function decodeRecord(source, script) {
  check(typeof script === 'string' && script.length <= (5 + maxPush) * 2 &&
    script.startsWith('006a4d') && script.slice(10, 18) === '58434149')
  const data = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(hexToBytes(script.slice(18)))
  const parsed = envelopeOf(JSON.parse(data))
  check(hex(memo(parsed)) === script && verifyRecord(source, parsed), '编码或签名无效')
  return parsed
}

// One input, one positive change output to its owner, one zero-valued record.
function layout(source, envelope, rate, wireVersion = 1) {
  const prev = outpoint(source)
  const record = memo(envelope)
  const lock = variable(hexToBytes(lockHex(source.address)))
  const version = u32(wireVersion), seq = u32(0xffffffff), locktime = u32(0)
  const outputs = value => join(u64(value), lock, u64(0), variable(record))
  const encode = (unlock, pay) => join(version, octets(1), prev, variable(unlock),
    seq, octets(2), pay, locktime)
  const bytes = encode(new Uint8Array(3740), outputs(0)).length
  const fee = feeForBytes(bytes, rate)
  check(source.value > fee, '没有足够余额用于手续费和找零')
  if (wireVersion === 1) check(source.value - fee >= 10, 'DUST')
  const pay = outputs(source.value - fee)
  const digest = twice(join(version, twice(prev), twice(seq), prev, lock, u64(source.value),
    seq, twice(pay), locktime, u32(0x41)))
  const raw = signature => encode(join(push(join(signature, octets(0x41))),
    push(join(octets(1), hexToBytes(envelope.auth.publicKey)))), pay)
  return { bytes, fee, message: join(transactionDomain, digest), raw }
}
export function quote(source, record, rate) {
  const auth = { publicKey: '00'.repeat(1312), signature: '00'.repeat(2420) }
  const { bytes, fee } = layout(source, { auth, ...unsigned(record) }, rate)
  return { bytes, fee, rate, change: source.value - fee }
}
export function buildRecord(wallet, source, record, rate) {
  quote(source, record, rate) // Before signing the envelope.
  const core = unsigned(record)
  const secret = secrets.get(wallet)
  check(secret && source.address === wallet.address, '需要本次测试钱包的单签来源')
  const signature = hex(ml.sign(authBytes(source, core), secret))
  const envelope = { auth: { publicKey: wallet.publicKey, signature }, ...core }
  const { bytes, fee, message, raw } = layout(source, envelope, rate)
  const wire = raw(ml.sign(message, secret))
  check(wire.length === bytes, '签后长度不符')
  const rawHex = hex(wire)
  check(verifyTransaction(source, rawHex, envelope, rate), '签名复核失败')
  return { hex: rawHex, txid: hex(twice(wire).reverse()), bytes, fee, envelope }
}
export function verifyTransaction(source, rawHex, envelope, rate) {
  try {
    const checked = envelopeOf(envelope)
    if (!verifyRecord(source, checked)) return false
    // Reconstruct a v2 message only to verify already signed bytes.
    const { bytes, message, raw } = layout(source, checked, rate, rawHex.startsWith('02000000') ? 2 : 1)
    if (!validHex(rawHex, bytes)) return false
    // First push starts after version, input count, outpoint and CompactSize.
    const signature = hexToBytes(rawHex.slice(47 * 2, (47 + 2420) * 2))
    return hex(raw(signature)) === rawHex &&
      ml.verify(signature, message, hexToBytes(checked.auth.publicKey))
  } catch { return false }
}

export async function publish(rpc, wallet, source, record, rate) {
  outpoint(source)
  const input = { ...source }
  const { namespace, type, ref, content } = unsigned(record)
  check(secrets.has(wallet) && wallet.address === input.address, '需要本次测试钱包的单签来源')
  quote(input, { namespace, type, ref, content }, rate)
  check((await rpc('getblockchaininfo')).chain === network &&
    await rpc('getblockhash', 0) === genesis, '仅允许本机隔离链')
  const utxo = await rpc('gettxout', input.txid, input.vout, true)
  check(utxo && utxo.value === input.value / 100000000 &&
    utxo.scriptPubKey.hex === lockHex(input.address), '来源不匹配或已花费')
  const tx = buildRecord(wallet, input, { namespace, type, ref, content }, rate)
  check(await rpc('sendrawtransaction', tx.hex) === tx.txid, '节点未确认接收')
  return tx
}
export async function history(query, filters = {}) {
  check(object(filters).every(k => ['address', 'namespace', 'kind', 'ref'].includes(k)))
  if (Object.hasOwn(filters, 'address')) check(members(filters.address).length === 1)
  if (Object.hasOwn(filters, 'namespace')) check(validWord(filters.namespace))
  if (Object.hasOwn(filters, 'kind')) check(validWord(filters.kind))
  if (Object.hasOwn(filters, 'ref')) check(validRef(filters.ref))
  const rows = await query({ ...filters })
  check(Array.isArray(rows), '索引返回格式错误')
  return rows
}

import { orderBody } from '../m2/sdk/sdk.mjs'
export { orderDigest, verifyOrderMessage } from '../m2/sdk/sdk.mjs'
export function orderMessage(wallet,...args) {
  const {body,data}=orderBody(wallet.address,...args)
  const secret=secrets.get(wallet)
  check(secret,'请先解锁钱包')
  return {...body,proof:{publicKey:wallet.publicKey,signature:hex(ml.sign(data,secret))}}
}
