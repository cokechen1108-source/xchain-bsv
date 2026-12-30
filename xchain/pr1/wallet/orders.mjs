// Only the local wallet page can initiate these operations. A website never
// receives the parent transaction, its unlocking script, or its signature.
import {payment, jointAddress, refund, refundWindow, quote, combine, cumulative,
        signPlan, verifyTransaction, verifyShare} from '../../m2/sdk/sdk.mjs'
import {verifyNode} from './journal.mjs'

const need=(test,code='ORDER')=>{ if(!test)throw Error(code) }
function child(plan,txid){
  return {...plan.outputs[0],txid,vout:0}
}
function refundFor(d,txid) {
  return refund(child(d.plan,txid),d.address,d.plan.rate,d.expectedHeight,d.margin)
}
export function orderDetails(base,r,journal) {
  const {address,op}=base
  const {seller,source,amount,rate}=r
  if(op==='pair') {
    need(source.address===address && seller!==address)
    const plan=payment(source,jointAddress(address,seller),amount,rate)
    const d={...base,plan,seller,expectedHeight:r.expectedHeight,margin:r.margin??6,pause:r.pause??30}
    // The approval shows the exact terms before the randomized parent is signed.
    const preview=refundFor(d,'00'.repeat(32))
    const window=refundWindow(preview,d.expectedHeight,d.pause)
    need(!window.paused,'PAUSED')
    return {...d,quote:quote(plan),refundNet:preview.outputs[0].value,
      refundFee:quote(preview).fee,earliest:window.earliest}
  }
  const {parent,sealed,amount:prior}=journal.order(source)
  need(sealed && parent.details.address===address && parent.details.seller===seller &&
    parent.details.plan.rate===rate && amount>prior &&
    sealed.source.value===source.value && sealed.source.address===source.address)
  const plan=cumulative(source,seller,amount,rate)
  return {...base,plan,seller,prior,quote:quote(plan),earliest:parent.result.refundPlan.locktime+1}
}

export async function verifyOrder(d,journal) {
  const source=d.plan.source
  const {tip,confirmations}=await verifyNode(source,true)
  if(d.op==='pair') {
    need(!journal.get(source) && !journal.order(source).parent,'ALREADY_SIGNED')
    need(d.expectedHeight===tip+1,'HEIGHT')
  } else {
    const {parent,sealed,amount}=journal.order(source)
    need(sealed && amount===d.prior)
    need(confirmations>=6,'UNCONFIRMED')
    const window=refundWindow(parent.result.refundPlan,tip,parent.details.pause)
    // A late inclusion shortens the delivery window. Never move the signed refund.
    need(!window.paused && confirmations<=31 && window.remaining>6,'PAUSED')
    d.remaining=window.remaining
    d.height=tip-confirmations+1
  }
  return confirmations
}

// Called under the same writer lock as normal approvals. Crash between the
// two appends leaves a non-exportable parent and an authorized refund intent.
export async function reserve(d,account,journal,save) {
  need(!journal.incomplete,'INCOMPLETE')
  need(!journal.get(d.plan.source) && !journal.order(d.plan.source).parent,'ALREADY_SIGNED')
  const share=signPlan(account,d.plan)
  const transaction=combine(d.plan,[share])
  const refundPlan=refundFor(d,transaction.txid)
  await save(d,{transaction,share,refundPlan})
  return resume(journal.get(d.plan.source),account,journal,save)
}

export async function resume(parent,account,journal,save) {
  need(!journal.incomplete && !parent.result.withheld,'INCOMPLETE')
  const {details:d,result:{refundPlan:plan,transaction}}=parent
  const {offer,sealed}=journal.order(plan.source)
  if (sealed) return {transaction,lockShare:parent.result.share,refund:sealed.result,lockPlan:d.plan,pause:d.pause}
  if (offer) return offer.result
  need(d.address===account.address && plan.source.txid===transaction.txid)
  const result={lockPlan:d.plan,refundPlan:plan,buyerRefundShare:signPlan(account,plan)}
  await save({op:'offer',origin:d.origin,plan},result)
  return result
}

export async function sealRefund(response,account,journal,save) {
  need(!journal.incomplete,'INCOMPLETE')
  const {plan,shares,transaction}=response
  const {parent,offer,sealed}=journal.order(plan.source)
  need(parent && offer && !sealed && parent.details.address===account.address,'REFUND')
  const saved=parent.result.refundPlan
  // Validate both the seller's supplied fields and the original approved terms.
  // Even height/margin substitutions producing identical wire bytes are refused.
  need(plan.kind==='refund' && plan.expectedHeight===saved.expectedHeight &&
    plan.margin===saved.margin && plan.rate===saved.rate && plan.buyer===account.address &&
    verifyTransaction(plan,shares,transaction) && verifyTransaction(saved,shares,transaction) &&
    shares.some(s=>s.publicKey===account.publicKey &&
      s.signature===offer.result.buyerRefundShare.signature && verifyShare(saved,s)),'REFUND')
  const live=await verifyNode(parent.source,true)
  need(!refundWindow(saved,live.tip+1,parent.details.pause).paused,'PAUSED')
  await save({op:'sealed',origin:parent.origin,plan:saved},{plan:saved,shares,transaction})
  return resume(parent,account,journal,save)
}
