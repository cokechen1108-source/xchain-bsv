export function fromSender(sender: chrome.runtime.MessageSender) {
  const origin = sender.origin
  requireOk(
    !sender.id &&
      sender.frameId === 0 &&
      typeof sender.tab?.id === 'number' &&
      !!sender.url &&
      !!origin &&
      origins.includes(origin) &&
      new URL(sender.url).origin === origin &&
      sender.url.startsWith(origin + '/') &&
      (!sender.documentLifecycle || sender.documentLifecycle === 'active'),
    'ORIGIN',
  )
  return origin
}

import { verifyApproval } from './offer'
import { bytesToHex as hex, hexToBytes as decode, concatBytes as join } from '@noble/hashes/utils.js'
import { sha256 } from '@noble/hashes/sha2.js'
declare const GENESIS: string, ORIGINS: string[]
export const origins = ORIGINS
export const network = 'xchain-local-v2'
export function requireOk(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message)
}
const b = (...ns: number[]) => Uint8Array.of(...ns)
const le = (n: number, bytes=4) => {
  requireOk(Number.isSafeInteger(n) && n >= 0 && (bytes!==4 || n<=0xffffffff), '整数范围不符')
  const dst = new Uint8Array(bytes)
  const view = new DataView(dst.buffer)
  if (bytes===4) view.setUint32(0,n,true)
  else view.setBigUint64(0,BigInt(n),true)
  return dst
}
function field(v: unknown, length=32) {
  requireOk(typeof v==='string' && v.length===length*2 && /^[0-9a-f]+$/.test(v), '字段编码不符')
  return decode(v)
}
const amount = (n:number) => le(n,8)
const output = (v:number, redeem:Uint8Array) => join(amount(v), b(35,32), sha256(redeem), b(0x75,0x51))
const ordinary = (keyHash:Uint8Array) => join(b(1),keyHash)
export const shortKey = (v:string) => hex(sha256(field(v,1312)))
// The extension builds both preimage and unsigned transaction from the reviewed fields.
// Direct binary comparisons reject a different network, fee, output order or recipient.
export function validate(p:any, origin:string, ownKey:string, platform?:string) {
  const mode = ['lock','claim','refund'].indexOf(p.action)
  requireOk(mode>=0 && (mode===1?origins[0]:origins[1])===origin,'角色不符')
  requireOk(p.network===network && p.genesis===GENESIS && p.mode===mode && p.sourceIndex===0,'网络或输入不符')
  requireOk(p.publicKey===ownKey && ownKey===(mode===1?p.sellerKey:p.buyerKey),'签字身份不符')
  if (mode===1) requireOk(platform===p.platformKey,'平台地址不符')
  const keys = [p.buyerKey,p.sellerKey,p.platformKey,p.payeeKey]
  requireOk(new Set(keys).size===4 && p.fee===1000 && p.amount===100000 &&
    Array.isArray(p.payouts) && p.payouts.length===2 && p.payouts[0]===70000 && p.payouts[1]===30000,'分账或费用不符')
  const [buyer,seller,partner,payee] = keys.map(k=>sha256(field(k,1312)))
  const id = field(p.order)
  const terms = join(b(2),id,buyer,seller,partner,field(p.secretHash),amount(70000),amount(30000),
    amount(1000),field(p.fileHash),field(p.packageHash),payee)
  // Recheck both independent seller approvals inside the extension, including for refunds.
  verifyApproval({...p,action:'publish'},p.listingApproval)
  verifyApproval({...p,action:'authorize'},p.orderApproval)
  const source = mode===0 ? ordinary(buyer) : terms
  const value = mode===0 ? 5000000000 : 101000
  requireOk(p.redeem===hex(source) && p.sourceValue===value, '原锁不符')
  const extra = mode===1 ? field(p.secret) : new Uint8Array()
  requireOk(mode===1 ? hex(sha256(extra))===p.secretHash : !('secret' in p),'交付承诺不符')
  if (mode!==0) {
    const lock=p.lock
    requireOk(lock && lock.txid===p.sourceTxid && Number.isSafeInteger(lock.height) && lock.height>0 &&
      lock.genesis===GENESIS && lock.network===network,'锁款回执不符')
    field(lock.blockHash)
    requireOk(Number.isSafeInteger(p.tip) && (mode===1?
      p.tip>=lock.height+5 && p.tip<lock.height+36 : p.tip>=lock.height+36),'交易窗口不符')
  }
  const expiry = mode===1 ? p.lock.height+36 : 0
  requireOk(p.expiry===expiry, '到期高度不符')
  const outputs = mode===0 ? [output(101000,terms),output(value-102000,ordinary(buyer))] :
    mode===1 ? [output(70000,ordinary(payee)),output(30000,ordinary(partner))] : [output(100000,ordinary(buyer))]
  outputs.push(join(amount(0), b(7,0,0x6a,4), le(expiry)))
  const raw=join(le(2),b(1),field(p.sourceTxid).reverse(),le(0),b(0),le(0xffffffff),b(outputs.length),...outputs,le(0))
  requireOk(p.rawUnsigned===hex(raw),'待签交易不符')
  const msg=join(new TextEncoder().encode('XCHAIN-xchain-local-v2-tx\0'),sha256(raw),le(0),amount(value),sha256(source),b(mode),extra)
  requireOk(p.digest===hex(msg),'签字内容不符')
  return {msg,terms:hex(sha256(terms))}
}
