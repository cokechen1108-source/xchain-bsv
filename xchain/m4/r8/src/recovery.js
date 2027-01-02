// Recheck the wallet's original signed bytes against the interrupted operation.
// Verification and assembly only. This module never signs or sends a transaction.
import { combine, genesis, payment, readLegacyAddress, verifyArchivedPayment } from '../../../m2/sdk/sdk.mjs'
import { quote, verifyTransaction } from '../../../m3/sdk.mjs'
import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex, hexToBytes } from '@noble/hashes/utils.js'

export const recoverable = step=>['pay','paid','deliver','honest','fraud'].includes(step)
function check(ok) {
  if(!ok) throw Error('取回原文与本单不符，已阻止提交，请人工核账')
}
function equal(a,b) {
  if (a===b) return true
  return !!a && !!b && typeof a==='object' && typeof b==='object' &&
    Array.isArray(a)===Array.isArray(b) && Object.keys(a).length===Object.keys(b).length &&
    Object.keys(a).every(k=>Object.hasOwn(b,k)&&equal(a[k],b[k]))
}

export function checkPending(state,request) {
  const {step,intent}=request
  const {ids,role,source,listing,people}=state
  check(recoverable(step) && state.genesis===genesis && !state.halted &&
    !ids[step] && !ids.honest && !ids.fraud && !!ids.promise &&
    role===(step==='deliver'?'seller':'buyer') && source.address===people[role].address &&
    intent.rate===137 && equal(source,intent.source))
  if(step==='pay') {
    check(intent.op==='pay' && intent.to===people.seller.address && intent.amount===listing.price)
    return
  }
  check(!!ids.pay && intent.op==='record' && intent.record.namespace==='xchain.credit')
  const {type,ref,content}=intent.record
  check(type===step)
  if(step==='paid') check(ref===ids.promise && content.payment_txid===ids.pay && content.vout===0)
  else if(step==='deliver') check(!!ids.paid && ref===ids.paid && content.data_hash===listing.hash && request.wrap)
  else check(!!ids.paid && ref===ids[step==='honest'?'deliver':'paid'] &&
    /^[a-f0-9]{64}$/.test(content.evidence_hash))
}

export function verifyOriginal(state,request,result) {
  checkPending(state,request)
  const {step,intent,txid}=request
  const {rate}=intent
  const tx=result.transaction
  check(tx && (!txid || txid===tx.txid))
  // Read the saved plan, never change the signed bytes or a new destination.
  const archived=tx.hex.startsWith('02000000')
  const current=a=>archived && a.startsWith('xcpq') ? readLegacyAddress(a) : a
  const source={...intent.source,address:current(intent.source.address)}
  if(step==='pay') {
    const plan=payment(source,current(intent.to),intent.amount,rate)
    if(archived) {
      const old=result.plan
      const normalized={...old,source:{...old.source,address:readLegacyAddress(old.source.address)},
        outputs:old.outputs.map(o=>({...o,address:readLegacyAddress(o.address)}))}
      check(equal(plan,normalized) && verifyArchivedPayment(plan,result.share,tx))
    } else check(equal(plan,result.plan) && equal(combine(plan,[result.share]),tx))
  } else {
    const {namespace,type,ref,content}=tx.envelope
    const size=quote(source,intent.record,rate)
    check(equal({namespace,type,ref,content},intent.record) &&
          tx.bytes===size.bytes && tx.fee===size.fee &&
          verifyTransaction(source,tx.hex,tx.envelope,rate) &&
          bytesToHex(sha256(sha256(hexToBytes(tx.hex))).reverse())===tx.txid)
  }
}
