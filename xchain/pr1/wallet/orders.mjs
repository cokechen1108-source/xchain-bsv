// A web caller receives only the refund offer until both signatures are
// verified, the complete refund is durable and release is explicitly approved.
import {payment, jointAddress, refund, refundWindow, quote, combine, cumulative, cumulativeQuote, proportional, network, genesis,
        signPlan, verifyTransaction, verifyShare} from '../../m2/sdk/sdk.mjs'
import {verifyNode} from './journal.mjs'

const need=(test,code='ORDER')=>{ if(!test)throw Error(code) }
function pauseOrder(earliest,reason) {
  throw Object.assign(Error('PAUSED'),{hint:reason+'。最早可退款高度为 '+earliest+'，请暂停交付，保留原单，切勿重签锁款。'})
}
// H counts as confirmation one. A payment needs six confirmations and must
// precede both the seller deadline and the original signed refund.
export function checkWindow(plan,candidate,pause) {
  const window=refundWindow(plan,candidate+5,pause)
  if (window.paused || window.remaining<=6)
    pauseOrder(window.earliest,'按下一块锁款，满 6 次确认时已无法签累计付款单')
  return window
}
function checkAmount(amount,prior,{withChange,full}) {
  need(Number.isSafeInteger(amount) && amount>=0)
  const low=Math.max(10,prior+1), high=withChange?.[1]??0
  if (amount>=low && (amount<=high || amount===full))return
  const candidates=[]
  if (low<=high)candidates.push(Math.max(low,Math.min(high,amount)))
  if (full!==null && full>=low)candidates.push(full)
  candidates.sort((a,b)=>Math.abs(a-amount)-Math.abs(b-amount))
  const reason=amount<=prior?'累计金额须高于上次的 '+prior:
    amount<10?'卖家收款至少为 10':amount>full?'扣除手续费后余额不足':
      '找零不足 10 或不足以支付找零手续费，且不是无找零的全额'
  const advice=candidates.length?'最接近的可签金额为 '+candidates.join(' 或 ')+'，请自行选择':'已经没有更高的可签金额'
  throw Object.assign(Error('AMOUNT'),{hint:reason+'。'+advice+'。未调整金额，未生成交易。'})
}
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
    need(!journal.get(source)?.result.withheld,'INCOMPLETE')
    const plan=payment(source,jointAddress(address,seller),amount,rate)
    const d={...base,plan,seller,expectedHeight:r.expectedHeight,margin:r.margin??6,pause:r.pause??30}
    // The approval shows the exact terms before the randomized parent is signed.
    const preview=refundFor(d,'00'.repeat(32))
    const window=checkWindow(preview,d.expectedHeight,d.pause)
    return {...d,quote:quote(plan),range:cumulativeQuote(amount,rate),refundNet:preview.outputs[0].value,
      refundFee:quote(preview).fee,earliest:window.earliest}
  }
  const {parent,sealed,amount:prior}=journal.order(source)
  need(!parent?.result.withheld,'INCOMPLETE')
  need(sealed && parent.details.address===address && parent.details.seller===seller &&
    (base.origin==='钱包内操作' || parent.origin===base.origin) &&
    sealed.source.value===source.value && sealed.source.address===source.address)
  need(!journal.order(source).closed,'SETTLED')
  const earliest=parent.result.refundPlan.locktime+1
  if (op==='proportional') {
    const plan=proportional(source,address,r.sellerBps,rate)
    need(!journal.saved(source,'p'+r.sellerBps+'-'+rate),'ALREADY_SIGNED')
    return {...base,plan,seller,prior,earliest,quote:quote(plan)}
  }
  need(op==='cumulative' && (rate===parent.details.plan.rate ||
    r.previousRate===parent.details.plan.rate))
  const range=cumulativeQuote(source.value,rate)
  checkAmount(amount,prior,range)
  const plan=cumulative(source,seller,amount,rate)
  return {...base,plan,seller,prior,range,quote:quote(plan),earliest,previousRate:parent.details.plan.rate}
}

export async function verifyOrder(d,journal) {
  const source=d.plan.source
  const {tip,confirmations}=await verifyNode(source,true)
  if(d.op==='pair') {
    need(!journal.get(source) && !journal.order(source).parent,'ALREADY_SIGNED')
    checkWindow(refundFor(d,'00'.repeat(32)),tip+1,d.pause)
    need(d.expectedHeight<=tip+1 && (d.candidate===undefined || d.candidate===tip+1),'HEIGHT')
    d.candidate=tip+1
  } else {
    const {parent,sealed,amount}=journal.order(source)
    need(sealed && amount===d.prior)
    need(confirmations>=6,'UNCONFIRMED')
    const window=refundWindow(parent.result.refundPlan,tip,parent.details.pause)
    // A late inclusion shortens the delivery window. Never move the signed refund.
    const height=tip-confirmations+1
    const deadline=Math.min(height+31,window.earliest-6)
    need(height>0 && (d.height===undefined || height===d.height),'HEIGHT')
    if (tip>=deadline || (d.op==='cumulative' && window.paused))
      pauseOrder(window.earliest,'已低于交付暂停线或到达领款截止时间')
    d.remaining=window.remaining
    d.height=height
    d.deadline=deadline
  }
  return confirmations
}

// All transitions share the wallet's writer lock and encrypted, linked journal.
// The extension writer reads the committed ciphertext back before resolving.
export function mark(save,source,origin,stage,extra={}) {
  return save({op:'attempt',origin,plan:{source}},{...extra,network,genesis,stage})
}

function checkApproved(d,account) {
  const {plan,quote:cost,address,seller,expectedHeight,margin,pause}=d
  const preview=refundFor(d,'00'.repeat(32))
  const price=quote(plan)
  need(d.op==='pair' && address===account.address && plan.source.address===address &&
    jointAddress(address,seller)===plan.outputs[0].address && price.fee===cost.fee &&
    price.bytes===cost.bytes && price.rate===cost.rate && d.refundNet===preview.outputs[0].value &&
    d.refundFee===quote(preview).fee && d.earliest===expectedHeight+margin+37 &&
    d.earliest===preview.locktime+1 && Number.isSafeInteger(pause),'ORDER')
}

async function fresh(d,account) {
  checkApproved(d,account)
  const live=await verifyNode(d.plan.source,true)
  need(d.expectedHeight<=live.tip+1,'HEIGHT')
  checkWindow(refundFor(d,'00'.repeat(32)),live.tip+1,d.pause)
}

export async function reserve(d,account,journal,save) {
  need(!journal.get(d.plan.source)?.result.withheld,'INCOMPLETE')
  need(!journal.get(d.plan.source) && !journal.order(d.plan.source).parent,'ALREADY_SIGNED')
  const prior=journal.attempt(d.plan.source)
  need(!prior || prior.result.stage==='cancelled','INTERRUPTED')
  checkApproved(d,account)
  await mark(save,d.plan.source,d.origin,'approved',{approved:d})
  return continuePair(d.plan.source,account,journal,save,false)
}

// No caller-supplied terms are accepted here. "signing" without an encrypted
// parent can only result from failure before any return to the caller.
export async function continuePair(source,account,journal,save,acknowledged) {
  const row=journal.attempt(source)
  need(row && !journal.get(source) && !journal.order(source).parent,'INTERRUPTED')
  const {stage,approved:d}=row.result
  need((stage==='approved'||(stage==='signing' && acknowledged===true)) &&
    row.result.network===network && row.result.genesis===genesis &&
    d.origin===row.origin && d.plan.source.txid===source.txid && d.plan.source.vout===source.vout,'INTERRUPTED')
  await fresh(d,account)
  await mark(save,d.plan.source,d.origin,'signing',{approved:d})
  await fresh(d,account)
  const share=signPlan(account,d.plan)
  const transaction=combine(d.plan,[share])
  const refundPlan=refundFor(d,transaction.txid)
  await save(d,{transaction,share,refundPlan})
  return resume(journal.get(d.plan.source),account,journal,save)
}

export async function resume(parent,account,journal,save,acknowledged=false) {
  need(!parent.result.withheld,'INCOMPLETE')
  const {details:d,result:{refundPlan:plan,transaction}}=parent
  const {offer,sealed}=journal.order(plan.source)
  const pause=d.pause??30
  const source=d.plan.source
  const stage=journal.attempt(source)?.result.stage
  need(!['importing','confirmed','spent'].includes(stage),'INTERRUPTED')
  need(d.address===account.address && plan.source.txid===transaction.txid &&
    verifyTransaction(d.plan,[parent.result.share],transaction),'ORDER')
  const live=await verifyNode(source,true)
  checkWindow(plan,live.tip+1,pause)
  if (sealed) {
    need(verifyTransaction(plan,sealed.result.shares,sealed.result.transaction),'REFUND')
    if(stage!=='sendingLock')await mark(save,source,d.origin,'sendingLock',{lockId:transaction.txid})
    return {transaction,lockShare:parent.result.share,refund:sealed.result,lockPlan:d.plan,pause}
  }
  if (offer) {
    need(verifyShare(plan,offer.result.buyerRefundShare),'REFUND')
    if(stage!=='sendingOffer')await mark(save,source,d.origin,'sendingOffer',{lockId:transaction.txid})
    return {...offer.result,pause}
  }
  need(stage!=='refundSigning' || acknowledged===true,'INTERRUPTED')
  await mark(save,source,d.origin,'refundSigning',{lockId:transaction.txid})
  const result={lockPlan:d.plan,refundPlan:plan,pause,buyerRefundShare:signPlan(account,plan)}
  await save({op:'offer',origin:d.origin,plan},result)
  await mark(save,source,d.origin,'sendingOffer',{lockId:transaction.txid})
  return result
}

export function checkRefund(response,account,journal) {
  need(response && Object.keys(response).sort().join()==='plan,shares,transaction','REFUND')
  const {plan,shares,transaction}=response
  const {parent,offer,sealed}=journal.order(plan.source)
  need(!parent?.result.withheld,'INCOMPLETE')
  need(parent && offer && !sealed && parent.details.address===account.address,'REFUND')
  need(journal.attempt(parent.source)?.result.stage!=='importing','INTERRUPTED')
  const saved=parent.result.refundPlan
  // Validate both the seller's supplied fields and the original approved terms.
  // Even height/margin substitutions producing identical wire bytes are refused.
  need(plan.kind==='refund' && plan.expectedHeight===saved.expectedHeight &&
    plan.margin===saved.margin && plan.rate===saved.rate && plan.buyer===account.address &&
    verifyTransaction(plan,shares,transaction) && verifyTransaction(saved,shares,transaction) &&
    shares.some(s=>s.publicKey===account.publicKey &&
      s.signature===offer.result.buyerRefundShare.signature && verifyShare(saved,s)),'REFUND')
  return parent
}

export async function sealRefund(response,account,journal,save) {
  const parent=checkRefund(response,account,journal)
  const {shares,transaction}=response
  const saved=parent.result.refundPlan
  const live=await verifyNode(parent.source,true)
  checkWindow(saved,live.tip+1,parent.details.pause)
  await save({op:'sealed',origin:parent.origin,plan:saved},{plan:saved,shares,transaction})
  return resume(parent,account,journal,save)
}
