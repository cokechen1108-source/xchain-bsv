// Adapt the existing runtime request/recover API. All terms displayed for
// recovery come from the authenticated local entry, never from the website.
import {checkRefund,checkWindow} from './orders.mjs'
import {verifyNode} from './journal.mjs'

const need=(ok,code='MISSING')=>{if(!ok)throw Error(code)}
const same=(a,b)=>a.txid===b.txid && a.vout===b.vout &&
  a.value===b.value && a.address===b.address
const own=(entry,origin)=>need(entry && entry.origin===origin)
export const orderSteps=['pair','sealed','cumulative','proportional']

export function webOrder(r,origin,account,journal) {
  if(r.op==='sealRefund') {
    const ref=r.response?.plan?.source
    need(ref,'REFUND')
    own(journal.order(ref).parent,origin)
    const parent=checkRefund(r.response,account,journal)
    return {...parent.details,action:'seal',lockId:ref.txid}
  }
  const {source}=r
  if(r.op==='pair') {
    const entry=journal.get(source)
    if(!entry)return
    need(entry.op==='pair' && entry.origin===origin,'ALREADY_SIGNED')
    const d=entry.details
    need(same(entry.source,source) && d.seller===r.seller && d.plan.rate===r.rate &&
      d.plan.outputs[0].value===r.amount && d.expectedHeight===r.expectedHeight &&
      d.pause===(r.pause??30) && d.margin===(r.margin??6),'ALREADY_SIGNED')
    return webOrder({op:'recover',step:'pair',source},origin,account,journal)
  }
  if(r.op!=='recover'||!orderSteps.includes(r.step))return
  let key
  if(r.step==='proportional') {
    need(Number.isSafeInteger(r.sellerBps) && Number.isSafeInteger(r.rate) && r.amount===undefined)
    key='p'+r.sellerBps+'-'+r.rate
  } else {
    need(r.sellerBps===undefined && r.rate===undefined)
    if(r.step==='cumulative') {
      need(Number.isSafeInteger(r.amount))
      key=r.amount
    } else {
      need(r.amount===undefined)
      if(r.step==='sealed')key='sealed'
    }
  }
  const entry=journal.saved(source,key)
  own(entry,origin)
  need(entry.op===r.step && same(entry.source,source))
  const order=journal.order(entry.op==='pair'?entry.result.refundPlan.source:source)
  own(order.parent,origin)
  need(!order.parent.result.withheld,'INCOMPLETE')
  need(order.parent.details.address===account.address)
  if(entry.op==='sealed') {
    const {plan,transaction}=entry.result
    return {...order.parent.details,op:'sealed',plan,quote:{fee:transaction.fee},
      action:'read',recovery:true,key}
  }
  const action=entry.op!=='pair'?'read':order.sealed?'bundle':order.offer?'offer':'resume'
  return {...entry.details,action,recovery:true,key,lockId:order.parent.result.transaction.txid}
}

export async function verifyWebOrder(d,journal,checkpoint) {
  const {source}=d.plan
  const live=await verifyNode(source,true)
  d.confirmations=live.confirmations
  if(d.op==='pair') {
    const parent=journal.get(source)
    need(parent?.result.transaction?.txid===d.lockId)
    checkWindow(parent.result.refundPlan,live.tip+1,d.pause)
    d.candidate=live.tip+1
    // Returning a parent or its refund request must first record the release.
    await checkpoint.writable()
  } else if(d.op!=='sealed') {
    need(!journal.order(source).closed,'SETTLED')
    const height=live.tip-live.confirmations+1
    need(live.confirmations>=6 && height===d.height,'UNCONFIRMED')
    d.deadline=Math.min(height+31,d.earliest-6)
    d.remaining=d.earliest-live.tip
    need(live.tip<d.deadline,'PAUSED')
  }
}
