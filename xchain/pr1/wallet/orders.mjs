// Only the local wallet page can initiate these operations. A website never
// receives the parent transaction, its unlocking script, or its signature.
import {payment, jointAddress, refund, refundWindow, quote, combine, cumulative, cumulativeQuote,
        signPlan, verifyTransaction, verifyShare, publicAddress, negotiated as splitOrder} from '../../m2/sdk/sdk.mjs'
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
      refundFee:quote(preview).fee,refundBytes:quote(preview).bytes,earliest:window.earliest}
  }
  const {parent,sealed,amount:prior,negotiated}=journal.order(source)
  need(!negotiated,'ALREADY_SIGNED')
  need(sealed && parent.details.address===address && parent.details.seller===seller &&
    parent.details.plan.rate===rate &&
    sealed.source.value===source.value && sealed.source.address===source.address)
  const range=cumulativeQuote(source.value,rate)
  if (op==='negotiated') {
    const offer=r.agreement
    need(offer && Object.keys(offer).sort().join()==='parts,rate,share,source' &&
      offer.rate===rate && Object.keys(offer.source).sort().join()==='address,txid,value,vout' &&
      Object.keys(offer.source).every(k=>offer.source[k]===source[k]))
    const {parts,share}=offer
    need(Array.isArray(parts) && parts.length===2 && parts.every(n=>Number.isSafeInteger(n)&&n>0))
    need(range.withChange && publicAddress(share.publicKey)===seller)
    const [s,b]=parts.map(BigInt)
    const net=range.withChange[1]+10
    const payment=Number(BigInt(net)*s/(s+b))
    need(payment>=10 && net-payment>=10)
    const plan=splitOrder(source,seller,payment,rate)
    need(plan.outputs.length===2 && plan.outputs[0].address===address &&
      plan.outputs[0].value===net-payment && verifyShare(plan,share))
    return {...base,plan,seller,prior,parts,quote:quote(plan),earliest:parent.result.refundPlan.locktime+1}
  }
  checkAmount(amount,prior,range)
  const plan=cumulative(source,seller,amount,rate)
  return {...base,plan,seller,prior,range,quote:quote(plan),earliest:parent.result.refundPlan.locktime+1}
}

export async function verifyOrder(d,journal,noteRate) {
  const source=d.plan.source
  const {tip,confirmations}=await verifyNode(source,true,noteRate)
  if(d.op==='pair') {
    need(!journal.get(source) && !journal.order(source).parent,'ALREADY_SIGNED')
    checkWindow(refundFor(d,'00'.repeat(32)),tip+1,d.pause)
    need(d.expectedHeight<=tip+1 && (d.candidate===undefined || d.candidate===tip+1),'HEIGHT')
    d.candidate=tip+1
  } else {
    const {parent,sealed,amount,negotiated}=journal.order(source)
    need(!negotiated,'ALREADY_SIGNED')
    need(sealed && amount===d.prior)
    need(confirmations>=6,'UNCONFIRMED')
    const window=refundWindow(parent.result.refundPlan,tip,parent.details.pause)
    // A late inclusion shortens the delivery window. Never move the signed refund.
    const height=tip-confirmations+1
    const deadline=Math.min(height+31,window.earliest-6)
    if (d.op==='negotiated' && tip>=deadline)
      pauseOrder(window.earliest,'已到领款截止时间，停止签署协商分账')
    if (d.op!=='negotiated' && (window.paused || tip>=deadline))
      pauseOrder(window.earliest,'已低于暂停线或到达领款截止时间')
    // The same check runs at preview and approval. A short window can still
    // admit one first offer, never an increase after automatic checkout starts.
    if (d.op!=='negotiated' && amount>0 && tip>=deadline-3)
      pauseOrder(window.earliest,'已到提前结账高度 '+(deadline-3)+'，停止追加付款单')
    need(d.height===undefined || d.height===height,'HEIGHT')
    d.remaining=window.remaining
    d.height=height
  }
  return confirmations
}

// Called under the same writer lock as normal approvals. Crash between the
// two appends leaves a non-exportable parent and an authorized refund intent.
export async function reserve(d,account,journal,save) {
  need(!journal.get(d.plan.source)?.result.withheld,'INCOMPLETE')
  need(!journal.get(d.plan.source) && !journal.order(d.plan.source).parent,'ALREADY_SIGNED')
  const share=signPlan(account,d.plan)
  const transaction=combine(d.plan,[share])
  const refundPlan=refundFor(d,transaction.txid)
  await save(d,{transaction,share,refundPlan})
  return resume(journal.get(d.plan.source),account,journal,save)
}

export async function resume(parent,account,journal,save) {
  need(!parent.result.withheld,'INCOMPLETE')
  const {details:d,result:{refundPlan:plan,transaction}}=parent
  const {offer,sealed}=journal.order(plan.source)
  const pause=d.pause??30
  if (sealed) return {transaction,lockShare:parent.result.share,refund:sealed.result,lockPlan:d.plan,pause}
  if (offer) return {...offer.result,pause}
  need(d.address===account.address && plan.source.txid===transaction.txid)
  const result={lockPlan:d.plan,refundPlan:plan,pause,buyerRefundShare:signPlan(account,plan)}
  await save({op:'offer',origin:d.origin,plan},result)
  return result
}

export async function sealRefund(response,account,journal,save) {
  const {plan,shares,transaction}=response
  const {parent,offer,sealed}=journal.order(plan.source)
  need(!parent?.result.withheld,'INCOMPLETE')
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
  checkWindow(saved,live.tip+1,parent.details.pause)
  await save({op:'sealed',origin:parent.origin,plan:saved},{plan:saved,shares,transaction})
  return resume(parent,account,journal,save)
}
