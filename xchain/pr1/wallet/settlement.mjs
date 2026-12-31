// A control receipt cannot authorize a spend. The only payment signatures here
// are the ones already in the encrypted journal. All replies are durable first.
import {network,orderDigest as digest,orderMessage,verifyOrderMessage,verifyTransaction,quote} from '../../m2/sdk/sdk.mjs'
import {verifyNode} from './journal.mjs'
import policy from '../../review1/orders/freeze-policy.json'
export const freezeLead=policy.leadBlocks
if(!Number.isInteger(freezeLead) || freezeLead<1 || freezeLead>=31)throw Error('ORDER')

const need=(v,code='ORDER')=>{if(!v)throw Error(code)}
export const warning='已经签好并交出去的单据，钱包撤不回来。要全额退款，必须在卖家给收款单签字之前，让双方进入仅退款。'
const labels={
  unsealed:'未保存完整退款单，禁止交出锁款。请到中断核账栏继续。',
  hold:'通信中断，请核对双方原消息和链上状态。',
  freezing:'已停止付款，请重新导入卖家冻结原件。',
  higher:'卖家缺少最高付款单，请交回原单并等待新的冻结请求。',
  ack:'冻结已确认，等卖家回传结账通知并核对链上结果。',
  requesting:'全额退款申请已保存，请继续导出原请求。',
  requested:'等待对方确认仅退款，尚不能保证退款。',
  agreeing:'卖家已停止收款，请继续确认仅退款。',
  agreed:'双方已同意仅退款。到期先查锁款，再提交原退款单。',
  split:'已冻结并同意分账，等待卖家确认。若卖家同时冻结了旧付款单，请停止结账，协商仅退款或等到期。',
  closed:'卖家已签或锁款已被占用，请核对链上交易，不能保证退款。'
}
const refundStates=['requesting','requested','agreeing','agreed']
const auxiliary=['device','paymentCopy']
const latest=(j,s)=>j.controls(s).findLast(e=>!auxiliary.includes(e.result.state))?.result
export function status(j,source) {
  const o=j.order(source)
  const state=o.closed?'closed':!o.sealed?'unsealed':latest(j,source)?.state || (o.proportional?.result.frozen?'split':'open')
  const notice=labels[state] || '交接中断时请立即暂停，向卖家核对原消息。截止前五块开始冻结，未确认不能结账。'
  return {state,highest:o.amount,claimId:o.closed?.result.claimId,notice:
    (state==='open'?'':'暂停交付。')+notice+' 最终收款、退款和交付请以链上确认为准。'}
}
function lookup(j,lockId,origin) {
  const ref={txid:lockId,vout:0}
  const order=j.order(ref)
  need(order.sealed && (origin==='钱包内操作'||order.parent.origin===origin),'MISSING')
  const {source}=order.sealed
  const {address:buyer,seller}=order.parent.details
  return {order,source,buyer,seller,...status(j,source)}
}
export function assertOpen(j,d) {
  if(!['cumulative','proportional'].includes(d.op))return
  const {state}=status(j,d.plan.source)
  need(state!=='closed','SETTLED')
  need(state==='open','FROZEN')
}
export function paymentMessage(account,j,plan,share,kind='payment') {
  const {source}=plan
  const {seller}=j.order(source).parent.details
  return orderMessage(account,kind,source,account.address,seller,{
    item:digest([plan,share]),amount:plan.outputs[kind==='split'?1:0].value,device:j.device()
  })
}
export function inspectControl(r,origin,j) {
  need(r.network===network && typeof r.id==='string' && /^[a-zA-Z0-9_-]{12,64}$/.test(r.id) &&
    JSON.stringify(r).length<12000)
  const {op,lockId,notice}=r
  const incoming=op==='freeze'||op==='refundOnly'
  need(Object.keys(r).sort().join()===(incoming?'id,network,notice,op':'id,lockId,network,op'))
  const ctx=lookup(j,incoming?notice.lockId:lockId,origin)
  const {source,buyer,seller,order,state}=ctx
  if(incoming)need(verifyOrderMessage(notice,op==='freeze'?'freeze':'refund-only',source,buyer,seller))
  if(op==='orderStatus')return ctx
  need(!order.closed,'SETTLED')
  if(op==='freeze') {
    need(!refundStates.includes(state) && state!=='split','FROZEN')
    const bid=j.saved(source,notice.amount)
    need(bid?.op==='cumulative' && notice.item===digest([bid.result.plan,bid.result.share]) &&
      notice.amount<=order.amount)
  } else if(op==='refundOnly'){
    if(notice.reply)need(j.controls(source).some(e=>e.result.state==='requested' &&
      notice.reply===digest(e.result.message)))
    const agreed=j.controls(source).find(e=>e.result.state==='agreeing')
    if(agreed)need(digest(agreed.result.input)===digest(notice))
  } else if(op==='refundRequest')need(!['agreed','agreeing'].includes(state),'FROZEN')
  else if(op==='resumePayment'||op==='resumeSplit'){
    need(op==='resumeSplit' ? order.proportional && ['open','split'].includes(state) :
      order.amount && state==='open','FROZEN')
  } else need(op==='device'||(op==='pauseOrder' && origin==='钱包内操作'))
  return ctx
}
export function controlDetails(r,origin,j) {
  const {source,buyer,seller,order}=inspectControl(r,origin,j)
  const refund=order.sealed.result.plan
  const previous=r.op==='resumeSplit'?order.proportional:
    r.op==='resumePayment'?j.saved(source,order.amount):null
  const plan=previous?.result.plan??refund
  return {op:r.op,origin,address:buyer,seller,lockId:source.txid,plan,quote:quote(plan),
    earliest:refund.locktime+1,control:true}
}

// Run under the signer's exclusive writer. In particular, importing a freeze
// closes a pending approval *before* any await of a signing or storage operation.
export async function exchange(r,origin,j,account,checkpoint,save) {
  const {source,buyer,seller,order,state}=inspectControl(r,origin,j)
  const {op,notice}=r
  if(op==='orderStatus'){
    const result=status(j,source)
    try {
      const live=await verifyNode(source,true)
      const deadline=Math.min(live.tip-live.confirmations+32,order.sealed.result.plan.locktime-5)
      result.tip=live.tip
      result.deadline=deadline
      if(state==='open' && live.tip>=deadline-freezeLead){
        result.state='paused'
        result.notice=live.tip>=deadline?'收款已截止。暂停交付，先查是否有已签交易，再等原单到期退款。':
          '已到自动冻结时间，暂停交付和新付款。请索取原冻结消息，到截止未确认就停止结账。'
      }
    } catch(error) {
      result.notice='暂停交付。'+(error.message==='SPENT'?'锁款不存在或已被占用，请核对等待区和链上确认。':
        '本机暂时无法核账，请恢复连接。')+result.notice
    }
    return result
  }
  need(buyer===account.address)
  await checkpoint.writable()
  const events=j.controls(source).map(e=>e.result)
  const store=result=>save({op:'control',origin:order.parent.origin,plan:{source}},result)
  const key=notice?digest(notice):op+'/'+j.device()
  const previous=events.find(e=>e.response && e.key===key && e.response.message.device===j.device())
  if(previous && !['resumePayment','resumeSplit'].includes(op))return previous.response
  if(op==='pauseOrder'){
    if(state==='open')await store({state:'hold'})
    return status(j,source)
  }
  const sign=(kind,body={})=>orderMessage(account,kind,source,buyer,seller,{device:j.device(),...body})
  async function finish(next,message,higher) {
    const response=higher?{message,higher}:{message}
    await store({state:next,key,message,response})
    return response
  }
  if(op==='device')return finish('device',sign('device'))
  if(op==='refundRequest'){
    if(state!=='requesting')await store({state:'requesting'})
    return finish('requested',sign('refund-request'))
  }
  if(op==='refundOnly'){
    if(!['agreeing','agreed'].includes(state))await store({state:'agreeing',input:notice})
    return finish('agreed',sign('refund-ack',{reply:key}))
  }
  if(op==='freeze' && !events.some(e=>e.input && digest(e.input)===key))
    await store({state:'freezing',input:notice})
  const live=await verifyNode(source,true)
  const deadline=Math.min(live.tip-live.confirmations+32,order.sealed.result.plan.locktime-5)
  need(live.confirmations>=6 && live.tip<deadline,'PAUSED')
  const packet=j.saved(source,order.amount)?.result
  if(op==='resumePayment'||op==='resumeSplit'){
    const split=op==='resumeSplit'
    const saved=split?order.proportional.result:packet
    const {plan,share}=saved
    // Only refresh a device envelope. Never sign the same payment plan again.
    const item=digest([plan,share])
    const prior=events.find(e=>e.key===key && e.response?.message.item===item)
    if(prior)return prior.response
    if(saved.message?.device===j.device())return saved
    const message=paymentMessage(account,j,plan,share,split?'split':'payment')
    const response={...saved,message,...(split?{frozen:true}:{})}
    await store({state:split?'split':'paymentCopy',key,response})
    return response
  }
  const {plan,share}=packet
  const body={item:digest([plan,share]),amount:order.amount,reply:key}
  if(order.amount>notice.amount) {
    const message=packet.message?.device===j.device()?packet.message:paymentMessage(account,j,plan,share)
    return finish('higher',sign('higher',body),{...packet,message})
  }
  return finish('ack',sign('ack',body))
}

// A standalone recovery uses no signing key. Original bytes only, never a fee change.
export async function inspectRefund(receipt,account,j) {
  need(receipt && Object.keys(receipt).sort().join()==='plan,shares,transaction','REFUND')
  const {plan,shares,transaction}=receipt
  need(plan.kind==='refund' && plan.source.vout===0 && plan.buyer===account.address &&
    plan.outputs.length===1 && plan.outputs[0].address===account.address &&
    verifyTransaction(plan,shares,transaction) && quote(plan).fee===transaction.fee,'REFUND')
  const {parent,sealed}=j.order(plan.source)
  if(parent)need(digest(plan)===digest(parent.result.refundPlan),'REFUND')
  if(sealed)need(digest(sealed.result)===digest(receipt),'REFUND')
  const live=await verifyNode(plan.source,true)
  need(live.tip+1>=plan.locktime+1,'HEIGHT')
  return {height:plan.locktime+1,fee:transaction.fee,net:plan.outputs[0].value,txid:transaction.txid}
}
