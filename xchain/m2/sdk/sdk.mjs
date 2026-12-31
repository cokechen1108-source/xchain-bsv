// Browser/Node implementation for the isolated xChain network only.
// Adapted from the archived wallet's tagged-key, hashing and LE wire utilities.
import { ml_dsa44 as ml } from '@noble/post-quantum/ml-dsa.js'
import { sha256 as hash } from '@noble/hashes/sha2.js'
import { bytesToHex as hex, hexToBytes, concatBytes as join } from '@noble/hashes/utils.js'

// Only the two wallet builders supply this constant. Standalone SDK defaults to fast.
const fieldPin = typeof XCHAIN_FIELD_PIN === 'undefined' ? null : XCHAIN_FIELD_PIN
export const network = fieldPin === null ? 'xchain-pq-fast-v4' : 'xchain-pq-v4'
export const genesis = fieldPin ?? '071a2aca7be97cc7ac37533d3640a72d4acd9362d34a45cf5ce9a362d04b0908'
const b = (...args) => Uint8Array.of(...args)
const utf = text => new TextEncoder().encode(text)
const twice = data => hash(hash(data))
const txDomain = join(utf(network + '/v1\0'), hexToBytes(genesis).reverse())
const webDomain = join(utf(network + '/web/v1\0'), hexToBytes(genesis).reverse())
const splitDomain = join(utf(network + '/proportional/v1\0'), hexToBytes(genesis).reverse())
const vaultDomain = utf(network + '/wallet/v1\0' + genesis)
const maxMoney = 2100000000000000
const check = (ok, msg) => { if (!ok) throw new Error(msg) }
function fields(obj, names) {
  check(obj && typeof obj === 'object' && !Array.isArray(obj) &&
    [null, Object.prototype].includes(Object.getPrototypeOf(obj)) &&
    Reflect.ownKeys(obj).length === names.length &&
    Object.keys(obj).length === names.length &&
    names.every(name => Object.hasOwn(obj, name) &&
      Object.hasOwn(Object.getOwnPropertyDescriptor(obj, name), 'value')), '字段缺失或多余')
}
function digits(value, max = maxMoney, min = 1) {
  check(Number.isSafeInteger(value) && value >= min && value <= max, '数值不在允许范围')
  return value
}
function bytes(s, length) {
  check(typeof s === 'string' && s.length === 2 * length && !/[^0-9a-f]/.test(s), '十六进制编码错误')
  return hexToBytes(s)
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
const push = data => join(b(0x4d), le(data.length, 2), data)
const variable = s => join(s.length < 253 ? b(s.length) : join(b(253), le(s.length, 2)), s)

// Addresses contain one or two tagged public-key digests, never a script digest.
// Selected once by the bundle's fixed network. A caller cannot switch signing domains.
const prefix = {
  'xchain-pq-v4': 'xccl',
  'xchain-pq-fast-v4': 'xcft',
  'xchain-pq-load-v4': 'xcld'
}[network]
check(prefix, '未识别的钱包网络')
function address(payload) {
  const body = prefix + (payload.length === 64 ? '1:' : '2:') + payload
  return body + hex(hash(utf(body))).slice(0, 8)
}
export function publicAddress(publicKey) {
  return address(hex(hash(join(b(1), bytes(publicKey, 1312)))))
}
export function members(account) {
  check(typeof account === 'string' && [78, 142].includes(account.length), '收款目标必须是本链抗量子单签或有序双签地址')
  check(account.slice(0,6) === prefix + (account.length === 78 ? '1:' : '2:'),
    '地址不属于当前网络或使用旧前缀，请向收款人重新核对地址')
  const payload = account.slice(6, -8)
  bytes(payload, payload.length / 2)
  check(account === address(payload), '网络或地址校验码错误')
  if (payload.length === 64) return [account]
  const a = payload.slice(0, 64), c = payload.slice(64)
  check(a < c, '双签公钥摘要必须互不相同、严格按升序排列')
  return [address(a), address(c)]
}
// Only for authenticated old records. Never use as a fallback on payment input.
export function readLegacyAddress(account) {
  check(typeof account === 'string' && [78,142].includes(account.length) &&
    account.slice(0,6) === (account.length === 78 ? 'xcpq1:' : 'xcpq2:') &&
    account.slice(-8) === hex(hash(utf(account.slice(0,-8)))).slice(0,8), '旧记录地址无效')
  const current = address(account.slice(6,-8))
  members(current)
  return current
}
export function jointAddress(a, c) {
  check(members(a).length === 1 && members(c).length === 1 && a !== c, '需要两个不同的单签地址')
  return address([a, c].map(s => s.slice(6, -8)).sort().join(''))
}
export function lockHex(account) {
  const parties = members(account)
  return parties.map((who, i) => '76a820' + who.slice(6, -8) +
    (i + 1 === parties.length ? '88ac' : '88ad')).join('')
}

// Keep key material outside enumerable properties, backups and page requests.
const secrets = new WeakMap()
function open(seed) {
  const { publicKey, secretKey } = ml.keygen(seed)
  const wallet = Object.freeze({ address: publicAddress(hex(publicKey)), publicKey: hex(publicKey) })
  secrets.set(wallet, { seed, secretKey })
  return wallet
}
function state(wallet) {
  const key = secrets.get(wallet)
  check(key, '请先解锁钱包')
  return key
}
const random = n => crypto.getRandomValues(new Uint8Array(n))
export function createWallet() { return open(random(32)) }
export function destroyWallet(wallet) {
  const key = secrets.get(wallet)
  if (key) { key.seed.fill(0); key.secretKey.fill(0); secrets.delete(wallet) }
}
function wellFormed(s) {
  return typeof s === 'string' && !/[\ud800-\udfff]/u.test(s)
}
export async function vaultKey(password, salt) {
  check(wellFormed(password) && Array.from(password).length >= 12 && utf(password).length <= 1024,
    '备份口令至少 12 个字符，且不超过 1024 字节')
  const passwordBytes = utf(password)
  try {
    const material = await crypto.subtle.importKey('raw', passwordBytes, 'PBKDF2', false, ['deriveKey'])
    return await crypto.subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations: 600000 },
      material, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt'])
  } finally { passwordBytes.fill(0) }
}
export async function backupWallet(wallet, password) {
  const salt = random(16), iv = random(12)
  const key = await vaultKey(password, salt)
  const ciphertext = await crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: vaultDomain },
    key, state(wallet).seed)
  return { network, version: 1, salt: hex(salt), iv: hex(iv), ciphertext: hex(new Uint8Array(ciphertext)) }
}
export async function restoreWallet(data, password) {
  fields(data, ['network', 'version', 'salt', 'iv', 'ciphertext'])
  check(data.network === network && data.version === 1, '备份网络或版本不符')
  const iv = bytes(data.iv, 12), cipher = bytes(data.ciphertext, 48)
  const key = await vaultKey(password, bytes(data.salt, 16))
  let plaintext
  try {
    plaintext = await crypto.subtle.decrypt({ name: 'AES-GCM', iv, additionalData: vaultDomain }, key, cipher)
  } catch { throw new Error('口令错误或备份已损坏') }
  return open(new Uint8Array(plaintext))
}

function sign(wallet, message) {
  return { publicKey: wallet.publicKey, signature: hex(ml.sign(message, state(wallet).secretKey)) }
}
function verify(message, proof) {
  fields(proof, ['publicKey', 'signature'])
  return ml.verify(bytes(proof.signature, 2420), message, bytes(proof.publicKey, 1312))
}
function webBytes(origin, message) {
  check(typeof origin === 'string' && origin.length <= 255 &&
    /^https?:\/\/[a-z0-9.-]+(:[0-9]+)?$/.test(origin), '网页来源错误')
  const url = new URL(origin)
  check(url.origin === origin && (!url.port || Number(url.port) > 0) &&
    (url.protocol === 'https:' || ['127.0.0.1', 'localhost'].includes(url.hostname)) &&
    url.hostname.split('.').every(s => /^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$/.test(s)),
    '网页来源须使用规范化 HTTPS 或本机地址')
  check(wellFormed(message) && message.length && utf(message).length <= 16384, '消息长度错误')
  const m = utf(message), o = utf(origin)
  return join(webDomain, u32(o.length), o, u32(m.length), m)
}
export function signMessage(wallet, origin, message) { return sign(wallet, webBytes(origin, message)) }
export function verifyMessage(origin, message, proof) {
  try { return verify(webBytes(origin, message), proof) } catch { return false }
}

// The plan is an intent for one UTXO. No script, change destination or fee
// supplied by an untrusted page is passed through to the signed bytes.
function input(source) {
  fields(source, ['txid', 'vout', 'value', 'address'])
  bytes(source.txid, 32)
  digits(source.vout, 0xfffffffe, 0)
  digits(source.value)
  return members(source.address)
}
const script = account => hexToBytes(lockHex(account))
function price(source, targets, rate) {
  return cost(input(source).length, targets.map(to => script(to).length), rate)
}
export function feeForBytes(size, rate) {
  digits(size, 1000000)
  check(Number.isSafeInteger(rate) && rate >= 1 && rate <= 100000000, 'FEE_RATE')
  return Number((BigInt(size) * BigInt(rate) + 999n) / 1000n)
}
function cost(owners, lengths, rate) {
  const size = 10 + 36 + 3 + 3740 * owners + 4 +
    lengths.reduce((n, length) => n + 9 + length, 0)
  return { bytes: size, rate, fee: feeForBytes(size, rate) }
}
function outputValue(value) {
  check(digits(value) >= 10, 'DUST')
  return value
}
function planOf(source, outputs, rate) {
  for (const out of outputs) {
    fields(out, ['address', 'value'])
    outputValue(out.value)
    // Construct only a canonical native lock; never forward a page-supplied script.
    lockHex(out.address)
  }
  return { network, source: { ...source }, outputs, rate }
}
export function payment(source, to, amount, rate) {
  check(input(source).length === 1, '直付必须使用单签来源')
  members(to)
  return pay(source, to, amount, rate, source.address)
}
function pay(source, to, amount, rate, changeAddress) {
  const outputs = [{ address: to, value: outputValue(amount) }]
  const remainder = source.value - amount
  if (remainder !== price(source, [to], rate).fee) {
    const change = remainder - price(source, [to, changeAddress], rate).fee
    check(change > 0, '余额不足以支付金额及手续费')
    outputs.push({ address: changeAddress, value: change })
  }
  return planOf(source, outputs, rate)
}
export function release(source, to, rate) {
  const who = input(source)
  check(who.length === 2 && who.includes(to), '放款地址须为双方之一')
  return planOf(source, [{ address: to, value: digits(source.value - price(source, [to], rate).fee) }], rate)
}
export function split(source, rate) {
  const who = input(source)
  check(who.length === 2, '需要双方签名来源')
  const net = source.value - price(source, who, rate).fee
  const first = digits(Math.floor(net / 2))
  return planOf(source, [{ address: who[0], value: first }, { address: who[1], value: net - first }], rate)
}
export function proportional(source, buyer, sellerBps, rate) {
  const who = input(source)
  check(who.length === 2 && who.includes(buyer), '买家须为共签双方之一')
  check(Number.isSafeInteger(sellerBps) && sellerBps >= 1 && sellerBps <= 9999,
    '卖家比例须为 1 到 9999 的整数万分比')
  const seller = who.find(owner => owner !== buyer)
  const net = source.value - price(source, who, rate).fee
  check(net > 0, '余额不足以支付手续费')
  // Multiplication can exceed Number.MAX_SAFE_INTEGER even for valid amounts.
  const amount = Number(BigInt(net) * BigInt(sellerBps) / 10000n)
  check(amount >= 10 && net - amount >= 10, 'DUST')
  const outputs = [{ address: buyer, value: net - amount }, { address: seller, value: amount }]
  return { ...planOf(source, outputs, rate), kind: 'proportional', buyer, sellerBps,
    version: 1, sequence: 0xffffffff, locktime: 0 }
}
export function refund(source, buyer, rate, expectedHeight, margin = 6) {
  const locktime = digits(expectedHeight, 499999999) + digits(margin, 499999999, 0) + 36
  check(locktime < 500000000, '退款高度越界')
  return { ...release(source, buyer, rate), kind: 'refund', buyer, expectedHeight, margin,
    version: 1, sequence: 0xfffffffe, locktime }
}
// Inclusive seller net amounts. Use the same native output lengths and fee
// rounding as actual plans. A small lock can support only a full settlement.
export function cumulativeQuote(value, rate) {
  digits(value)
  const one = script(address('00'.repeat(32))).length
  const full = value - cost(2, [one], rate).fee
  const high = value - cost(2, [one, one], rate).fee - 10
  const lowGap = Math.max(10, high + 1)
  return {withChange:high >= 10 ? [10, high] : null, full:full >= 10 ? full : null,
          gap:lowGap < full ? [lowGap, full - 1] : null}
}
export function cumulative(source, seller, amount, rate) {
  const who = input(source)
  check(who.length === 2 && who.includes(seller), '卖家须为共签双方之一')
  return { ...pay(source, seller, amount, rate, who.find(a => a !== seller)), kind: 'cumulative',
    seller, version: 1, sequence: 0xffffffff, locktime: 0 }
}
export function refundWindow(plan, height, pause = 30) {
  quote(plan)
  check(plan.kind === 'refund', '需要退款计划')
  const earliest = plan.locktime + 1, remaining = earliest - digits(height, 0x7fffffff, 0)
  return { earliest, remaining, paused: remaining < digits(pause, 499999999) }
}
export function quote(plan) {
  const common = ['network', 'source', 'outputs', 'rate']
  const kind = plan?.kind
  if (kind === undefined) fields(plan, common)
  else {
    check(['refund', 'cumulative', 'proportional'].includes(kind), '未知交易计划')
    const extra = { refund: ['buyer', 'expectedHeight', 'margin'], cumulative: ['seller'],
      proportional: ['buyer', 'sellerBps'] }[kind]
    fields(plan, [...common, 'kind', 'version', 'sequence', 'locktime', ...extra])
  }
  const { source, outputs, rate } = plan
  check(plan.network === network && Array.isArray(outputs) && [1, 2].includes(outputs.length),
    '交易网络或输出数量错误')
  for (const out of outputs) { fields(out, ['address', 'value']); outputValue(out.value) }
  const { address, value } = outputs[0]
  let wanted
  if (kind === 'refund') wanted = refund(source, plan.buyer, rate, plan.expectedHeight, plan.margin)
  else if (kind === 'cumulative') wanted = cumulative(source, plan.seller, value, rate)
  else if (kind === 'proportional') wanted = proportional(source, plan.buyer, plan.sellerBps, rate)
  else if (input(source).length === 1) wanted = payment(source, address, value, rate)
  else wanted = outputs.length === 1 ? release(source, address, rate) : split(source, rate)
  if (kind) check(['version', 'sequence', 'locktime'].every(k => wanted[k] === plan[k]) &&
    (kind !== 'refund' || wanted.margin === plan.margin), '版本、输入标记或高度不匹配')
  check(wanted.outputs.length === outputs.length && wanted.outputs.every((out, i) =>
    out.address === outputs[i].address && out.value === outputs[i].value), '收款、找零或手续费错误')
  return price(source, outputs.map(o => o.address), rate)
}

function tx(plan, unlock, wireVersion = 1) {
  quote(plan)
  const { source, outputs } = plan
  const prev = join(bytes(source.txid, 32).reverse(), u32(source.vout))
  const pay = join(...outputs.map(o => join(u64(o.value), variable(script(o.address)))))
  check(!plan.kind || wireVersion === 1, '订单仅支持版本 1')
  const version = u32(wireVersion), seq = u32(plan.kind ? plan.sequence : 0xffffffff)
  const locktime = u32(plan.kind ? plan.locktime : 0)
  if (unlock) return join(version, b(1), prev, variable(unlock), seq, b(outputs.length), pay, locktime)
  const digest = twice(join(version, twice(prev), twice(seq), prev, variable(script(source.address)),
    u64(source.value), seq, twice(pay), locktime, u32(0x41)))
  return join(txDomain, digest)
}
function approvalBytes(plan, message, signature) {
  // Preserve the approved ratio even when two ratios round to the same outputs.
  // Only native signatures go on chain. This second proof stays with the order.
  return join(splitDomain, u32(plan.sellerBps), u32(plan.rate), message, bytes(signature, 2420))
}
export function signPlan(wallet, plan) {
  const message = tx(plan)
  check(members(plan.source.address).includes(wallet.address), '钱包不是此输入的持钥人')
  const proof = sign(wallet, message)
  if (plan.kind === 'proportional') {
    proof.approval = sign(wallet, approvalBytes(plan, message, proof.signature)).signature
  }
  return proof
}
// Verify the complete old payment using its original transaction version.
// New signing and assembly have no public version option.
export function verifyArchivedPayment(plan, share, transaction) {
  try {
    const fees = quote(plan)
    if (members(plan.source.address).length !== 1 || publicAddress(share.publicKey) !== plan.source.address ||
        !verify(tx(plan, undefined, 2), share)) return false
    const unlock = join(push(join(bytes(share.signature, 2420), b(0x41))),
      push(join(b(1), bytes(share.publicKey, 1312))))
    const raw = tx(plan, unlock, 2)
    fields(transaction, ['hex','txid','fee','bytes'])
    return transaction.hex === hex(raw) && transaction.txid === hex(twice(raw).reverse()) &&
      transaction.fee === fees.fee && transaction.bytes === raw.length
  } catch { return false }
}
export function verifyShare(plan, proof) {
  try {
    if (!members(plan.source.address).includes(publicAddress(proof.publicKey))) return false
    const message = tx(plan)
    if (plan.kind === 'proportional') {
      fields(proof, ['publicKey', 'signature', 'approval'])
      const { publicKey, signature, approval } = proof
      return verify(approvalBytes(plan, message, signature), { publicKey, signature: approval }) &&
        verify(message, { publicKey, signature })
    }
    return verify(message, proof)
  } catch { return false }
}
export function combine(plan, shares) {
  const fees = quote(plan)
  const who = members(plan.source.address)
  check(Array.isArray(shares) && shares.length === who.length, '签名数量错误')
  const pairs = new Map()
  for (const proof of shares) {
    check(verifyShare(plan, proof), '签名不匹配')
    const owner = publicAddress(proof.publicKey)
    check(!pairs.has(owner), '签名人重复')
    pairs.set(owner, join(push(join(bytes(proof.signature, 2420), b(0x41))),
      push(join(b(1), bytes(proof.publicKey, 1312)))))
  }
  const raw = tx(plan, join(...who.reverse().map(a => pairs.get(a))))
  check(raw.length === fees.bytes, '签名后体积不匹配')
  return { hex: hex(raw), txid: hex(twice(raw).reverse()), fee: fees.fee, bytes: raw.length }
}
export function verifyTransaction(plan, shares, transaction) {
  try {
    const expected = combine(plan, shares)
    fields(transaction, Object.keys(expected))
    return Object.keys(expected).every(k => transaction[k] === expected[k])
  } catch { return false }
}

// Only validated orders (ASCII strings and safe integers) enter this digest.
export function orderDigest(value) {
  const canonical=JSON.stringify(value,(_,v)=>{
    if(typeof v==='number') check(Number.isSafeInteger(v),'ORDER')
    if(v && typeof v==='object' && !Array.isArray(v))
      return Object.fromEntries(Object.keys(v).sort().map(key=>[key,v[key]]))
    return v
  })
  return hex(hash(utf(canonical)))
}
const sellerNotices=['freeze','refund-only']
function noticeBytes(body,kind,source,buyer,seller) {
  fields(body,['network','genesis','kind','lockId','buyer','seller','amount','item','reply','device'])
  input(source)
  check([...sellerNotices,'ack','higher','payment','split','refund-request','refund-ack','device'].includes(kind) &&
    body.kind===kind && body.network===network && body.genesis===genesis &&
    body.lockId===source.txid && body.buyer===buyer && body.seller===seller &&
    source.vout===0 && source.address===jointAddress(buyer,seller),'ORDER')
  if(['freeze','ack','higher','payment','split'].includes(kind)){
    digits(body.amount,source.value,10)
    bytes(body.item,32)
  } else check(body.amount===0 && body.item==='','ORDER')
  if(['ack','higher','refund-ack'].includes(kind) || (kind==='refund-only' && body.reply!==''))bytes(body.reply,32)
  else check(body.reply==='','ORDER')
  digits(body.device,sellerNotices.includes(kind)?0:Number.MAX_SAFE_INTEGER,0)
  return utf('xchain/order/v1/'+kind+'\0'+orderDigest([body,source]))
}
export function orderBody(address,kind,source,buyer,seller,{amount=0,item='',reply='',device=0}={}) {
  const body={kind,network,genesis,lockId:source.txid,buyer,seller,amount,item,reply,device}
  const data=noticeBytes(body,kind,source,buyer,seller)
  check(address===(sellerNotices.includes(kind)?seller:buyer),'ORDER')
  return {body,data}
}
export function orderMessage(wallet,...args) {
  const {body,data}=orderBody(wallet.address,...args)
  return {...body,proof:sign(wallet,data)}
}
export function verifyOrderMessage(message,kind,source,buyer,seller) {
  try {
    const {proof,...body}=message
    return verify(noticeBytes(body,kind,source,buyer,seller),proof) &&
      publicAddress(proof.publicKey)===(sellerNotices.includes(kind)?seller:buyer)
  } catch {return false}
}
