// Wallet dashboard only. No caller can supply replacement terms for a retry.
import {sha256} from '@noble/hashes/sha2.js'
import {bytesToHex} from '@noble/hashes/utils.js'
import {network,genesis,members,verifyTransaction,verifyShare} from '../../m2/sdk/sdk.mjs'
import {continuePair,mark,orderDetails,resume} from './orders.mjs'
import {verifyNode} from './journal.mjs'

const need=(ok,code='INTERRUPTED')=>{if(!ok)throw Error(code)}
const home='钱包内操作'
const hex64=s=>typeof s==='string' && /^[a-f0-9]{64}$/.test(s)
const digest=s=>bytesToHex(sha256(new TextEncoder().encode([genesis,s.txid,s.vout].join('/'))))
// An old marker only contains a hash. Its namespace never unlocks an input.
const legacyKey=hash=>({txid:hash,vout:0xfffffffe})

export async function rememberLegacy(local,log,save) {
  const {pairIntent:hash}=await local.get('pairIntent')
  if(hash==null)return
  need(hex64(hash))
  const key=legacyKey(hash)
  if(!log.attempt(key))await mark(save,key,home,'legacy',{hash})
  need(log.attempt(key)?.result.hash===hash)
}

export async function availableInput(local,log,source) {
  const {pairIntent:hash}=await local.get('pairIntent')
  const prior=log.attempt(source)
  need((hash==null || (hex64(hash) && hash!==digest(source))) &&
    !log.attempt(legacyKey(digest(source))) && (!prior || prior.result.stage==='cancelled'))
}

export async function readBack(local,bank,header,item) {
  const slot='signed:'+bank+':'+(header.count-1)
  const stored=await local.get(['vault',slot])
  need(stored.vault?.bank===bank && stored.vault.count===header.count &&
    stored.vault.proof===header.proof && stored[slot]===item,'STORAGE')
}

async function audit({txid,vout},lockId,height=0) {
  const nonce=crypto.randomUUID()
  try {
    const response=await fetch('http://127.0.0.1:39568/source',{
      method:'POST',signal:AbortSignal.timeout(6000),cache:'no-store',credentials:'omit',
      redirect:'error',referrerPolicy:'no-referrer',
      headers:{'Content-Type':'application/json','X-Wallet':chrome.runtime.id},
      body:JSON.stringify({txid,vout,nonce,lockId,height})
    })
    need(response.ok)
    const data=await response.json(), status=data.audit
    need(data.network===network && data.genesis===genesis && data.nonce===nonce &&
      status.lockId===lockId && hex64(status.head) && Number.isSafeInteger(status.tip) &&
      ['available','pending','confirmed','unknown','spent'].includes(status.state))
    return status
  } catch {throw Error('NODE')}
}

const same=(a,b)=>a?.txid===b.txid && a.vout===b.vout
const terms=d=>[d.plan.source.txid,d.plan.source.vout,d.plan.source.value,d.address,d.origin,
  d.seller,d.plan.outputs[0].value,d.plan.rate,d.earliest,d.expectedHeight,d.margin,d.pause]

// Reconstruct only from the original signed files. No signatures or outgoing
// packets are produced by this path, even if the import itself is interrupted.
async function importPacket(packet,log,account,save,height) {
  need(packet && JSON.stringify(packet).length<=65536,'ORDER')
  const replacement=!packet.lockPlan
  const lock=replacement?packet.plan:packet.lockPlan
  const source=lock.source
  const legacy=log.attempt(legacyKey(digest(source)))
  const previous=log.attempt(source), prior=previous?.result
  const parent=log.get(source)
  need(source.address===account.address && !lock.kind && (!parent || parent.op==='pair') &&
    (legacy?.result.hash===digest(source) || previous) &&
    !['spent','confirmed','cancelled'].includes(prior?.stage))
  if(replacement) {
    need(!parent || packet.transaction.txid!==parent.result.transaction.txid)
    need(verifyTransaction(lock,[packet.share],packet.transaction),'ORDER')
    const status=await audit(source,packet.transaction.txid,height)
    need(status.state==='confirmed','UNCONFIRMED')
    await mark(save,source,home,'spent',{status})
    return {stage:'spent'}
  }
  const {lockShare,transaction,refund:{plan,shares,transaction:child}}=packet
  need(verifyTransaction(lock,[lockShare],transaction) && plan.kind==='refund' &&
    verifyTransaction(plan,shares,child) && plan.source.txid===transaction.txid && plan.source.vout===0 &&
    plan.buyer===account.address && plan.rate===lock.rate && plan.source.value===lock.outputs[0].value &&
    plan.source.address===lock.outputs[0].address,'REFUND')
  const seller=members(plan.source.address).find(a=>a!==account.address)
  const origin=prior?.approved?.origin??parent?.origin??home
  const d=orderDetails({origin,op:'pair',address:account.address},{source,seller,rate:lock.rate,
    amount:lock.outputs[0].value,expectedHeight:plan.expectedHeight,margin:plan.margin,pause:packet.pause??30},log)
  const buyerRefundShare=shares.find(p=>p.publicKey===account.publicKey)
  need(buyerRefundShare && verifyShare(plan,buyerRefundShare) && (!prior?.approved ||
    JSON.stringify(terms(d))===JSON.stringify(terms(prior.approved))),'ORDER')
  need(!prior?.lockId || prior.lockId===transaction.txid)
  need(!parent || (parent.result.transaction?.hex===transaction.hex &&
    JSON.stringify(terms(parent.details))===JSON.stringify(terms(d))))
  const {offer,sealed}=log.order(plan.source)
  need(!offer || offer.result.buyerRefundShare.signature===buyerRefundShare.signature)
  if(prior?.stage==='importing')need(prior.refundId===child.txid)
  if(sealed) {
    need(sealed.result.transaction.hex===child.hex)
    if(prior?.stage==='importing')await mark(save,source,origin,'imported',{lockId:transaction.txid})
    return {stage:'imported'}
  }
  await mark(save,source,origin,'importing',{approved:d,lockId:transaction.txid,refundId:child.txid})
  if(!parent)await save(d,{share:lockShare,transaction,refundPlan:plan})
  if(!offer)await save({op:'offer',origin,plan},{lockPlan:lock,refundPlan:plan,pause:d.pause,buyerRefundShare})
  await save({op:'sealed',origin,plan},{plan,shares,transaction:child})
  await mark(save,source,origin,'imported',{lockId:transaction.txid})
  return {stage:'imported'}
}

function progress(log,row) {
  const {source,result:{stage,approved,hash}}=row
  const parent=log.get(source)
  const info={source,stage,hash}
  if(parent?.op==='pair') {
    const {offer,sealed}=log.order(parent.result.refundPlan.source)
    info.lockId=parent.result.transaction?.txid
    if(!['confirmed','pending','spent','importing'].includes(stage))
      info.stage=sealed?'sealed':offer?'offer':stage==='refundSigning'?'refundSigning':'parent'
  }
  const d=parent?.details??approved
  if(d?.seller)Object.assign(info,{seller:d.seller,amount:d.plan.outputs[0].value,fee:d.quote.fee,
    address:d.address,refundFee:d.refundFee,earliest:d.earliest,origin:d.origin,network})
  return info
}

async function probe(log,row,save,height) {
  const {source,lockId,stage}=progress(log,row)
  if(!lockId) {
    try {
      const state=await verifyNode(source,true)
      return {state:'available',tip:state.tip}
    } catch(error) {
      const approved=row.result.approved
      const fundingHeight=approved?.candidate-approved?.confirmations
      if(error.message!=='SPENT' || !['signing','approved'].includes(stage) ||
         !Number.isSafeInteger(fundingHeight) || fundingHeight<=0)throw error
      const status=await audit(source,null,fundingHeight)
      if(save && status.state==='spent')await mark(save,source,row.origin,'spent',{status,fundingHeight})
      return status
    }
  }
  const status=await audit(source,lockId,height)
  if(save && ['confirmed','pending'].includes(status.state) && stage!==status.state &&
     stage!=='importing' && stage!=='spent' && stage!=='confirmed')
    await mark(save,source,row.origin,status.state,{lockId,status})
  return status
}

export async function reconcile(r,log,account,save) {
  if(r.op==='pairAudit') {
    const rows=log.attempts(), known=new Set(rows.map(e=>digest(e.source)))
    const items=[]
    for(const row of rows) {
      if(row.result.stage==='cancelled' || known.has(row.result.hash))continue
      const info=progress(log,row)
      if(!['legacy','confirmed','spent'].includes(info.stage)) {
        try {info.live=(await probe(log,row,save,0)).state}
        catch(error){info.live=error.message==='NODE'?'offline':'unknown'}
      }
      items.push(info)
    }
    return {items}
  }
  need(save,'UNVERIFIED')
  if(r.op==='pairImport')return importPacket(r.packet,log,account,save,r.height??0)
  const row=log.attempt(r.source)
  need(row && same(row.source,r.source))
  const {stage}=row.result
  if(r.op==='pairCheck') {
    if(stage==='legacy') {
      need(digest(r.original)===row.result.hash)
      const live=await verifyNode({...r.original,address:account.address},true)
      return {state:'legacy',tip:live.tip}
    }
    return probe(log,row,save,r.height??0)
  }
  const {source}=row, parent=log.get(source)
  if(r.op==='pairCancel') {
    need(!parent && stage==='approved')
    await mark(save,source,row.origin,'cancelled')
    return {stage:'cancelled'}
  }
  need(r.op==='pairContinue' && r.acknowledged===true && !['legacy','spent','confirmed','cancelled'].includes(stage))
  if(!parent)return continuePair(source,account,log,save,true)
  if(stage==='importing') {
    need(log.order(parent.result.refundPlan.source).sealed?.result.transaction.txid===row.result.refundId)
    await mark(save,source,row.origin,'imported',{lockId:parent.result.transaction.txid})
  }
  return resume(parent,account,log,save,true)
}
