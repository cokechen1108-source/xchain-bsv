// Simulate storage failures on both sides of every commit. No node, files,
// browser profile, credentials or transaction bytes leave this process.
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import * as sdk from '../../m2/sdk/sdk.mjs'
import {createJournal,openJournal} from '../../pr1/wallet/journal.mjs'
import {orderDetails,reserve,resume,sealRefund} from '../../pr1/wallet/orders.mjs'
import {availableInput,reconcile,rememberLegacy,readBack} from '../../pr1/wallet/reconcile.mjs'

const buyer=sdk.createWallet(), seller=sdk.createWallet(), password=crypto.randomUUID()
const source={txid:'33'.repeat(32),vout:0,address:buyer.address,value:1000000}
globalThis.chrome={runtime:{id:'a'.repeat(32)}}
let live='available',tip=600
globalThis.fetch=async (_,req)=>{
  const {nonce,lockId,txid,vout}=JSON.parse(req.body)
  const result=lockId!==undefined?{audit:{lockId,state:live,tip,head:'aa'.repeat(32)}}:
    {source:live==='available'?{...source,txid,vout,confirmations:1,coinbase:false,tip,
      script:sdk.lockHex(source.address)}:null}
  return {ok:true,json:async()=>({network:sdk.network,genesis:sdk.genesis,nonce,...result})}
}
const empty=await createJournal(await sdk.backupWallet(buyer,password),password)
const fields={source,seller:seller.address,amount:200000,rate:1000,expectedHeight:601}
const details=log=>orderDetails({op:'pair',origin:'钱包内操作',address:buyer.address},fields,log)
const ordered=['approved','signing','pair','refundSigning','offer','sendingOffer','sealed','sendingLock']
const results=[]
let disk,log,fault,side,reply
async function restart() {log=await openJournal(disk,password)}
const save=(d,r)=>log.save(d,r,async(header,item)=>{
  if(header.count===fault && side==='before')throw Error('disk failure')
  disk={...header,records:[...disk.records,item]}
  await readBack({get:async()=>({vault:{...header,bank:'test'},['signed:test:'+(header.count-1)]:item})},
    'test',header,item)
  if(header.count===fault && side==='after')throw Error('simulated crash')
})
function counter(request) {
  assert.deepEqual(Object.keys(request).sort(),['buyerRefundShare','lockPlan','pause','refundPlan'])
  const plan=request.refundPlan
  const shares=[request.buyerRefundShare,sdk.signPlan(seller,plan)]
  return {plan,shares,transaction:sdk.combine(plan,shares)}
}
const action=(op,extra={})=>reconcile({op,source,...extra},log,buyer,save)
async function proceed() {
  if(!disk.count)return reserve(details(log),buyer,log,save)
  return action('pairContinue',{acknowledged:true})
}
try {
  let bundle
  for(const position of ['before','after'])for(let index=1;index<=ordered.length;index++) {
    disk=empty; await restart()
    fault=index; side=position
    reply=undefined
    let released=false
    await assert.rejects((async()=>{
      const request=await reserve(details(log),buyer,log,save)
      reply=counter(request)
      await sealRefund(reply,buyer,log,save)
      released=true
    })(),/disk failure|simulated crash/)
    assert(!released && disk.count===index-(position==='before'?1:0))
    fault=0
    await restart()
    const original=log.get(source)?.result
    const before=disk.count
    const steps=Array.from(log.historyEntries(),e=>e.op==='attempt'?e.result.stage:e.op)
    assert.deepEqual(steps,ordered.slice(0,before))
    const {records,...header}=disk
    const backup=await log.exportReceipt(header)
    const restored=await openJournal({...backup.vault,records},password)
    assert.equal(restored.count(),before)
    assert.deepEqual(restored.attempt(source),log.attempt(source))
    assert(!JSON.stringify(disk).includes(source.txid))
    if(before) {
      await assert.rejects(availableInput({get:async()=>({})},log,source),/INTERRUPTED/)
      await availableInput({get:async()=>({})},log,{...source,vout:1})
      await assert.rejects(action('pairContinue'),/INTERRUPTED/)
      if(before!==1)await assert.rejects(action('pairCancel'),/INTERRUPTED/)
    }
    if(before===2) {
      live='pending'
      await assert.rejects(proceed(),/SPENT/)
      live='available';tip=640
      await assert.rejects(proceed(),/PAUSED/)
      tip=600
      // Crash in the recovery operation itself, before persisting the wire.
      fault=disk.count+2;side='before'
      await assert.rejects(proceed(),/disk failure/)
      await restart();fault=0
    }
    const recovered=await proceed()
    if(recovered.refund)bundle=recovered
    else {
      if(!reply)reply=counter(recovered)
      else assert.equal(reply.shares[0].signature,recovered.buyerRefundShare.signature)
      assert(!JSON.stringify(recovered).includes(log.get(source).result.transaction.hex))
      assert.deepEqual(await resume(log.get(source),buyer,log,save),recovered)
      bundle=await sealRefund(reply,buyer,log,save)
    }
    if(original)assert.deepEqual(bundle.transaction,original.transaction)
    assert.deepEqual(bundle.refund,reply)
    assert.equal(bundle.transaction.txid,bundle.refund.plan.source.txid)
    assert.equal(Array.from(log.historyEntries()).filter(e=>e.op==='pair').length,1)
    await restart()
    assert.deepEqual(await proceed(),bundle)
    await assert.rejects(sealRefund(reply,buyer,log,save),/REFUND/)
    results.push({position,step:ordered[index-1],durable:before,onlyOneStoredParent:true,
      recoveredOriginal:!!original,noUnsavedReply:true})
  }
  live='pending'
  assert.equal((await action('pairCheck')).state,'pending')
  await assert.rejects(proceed(),/SPENT/)
  live='confirmed'
  assert.equal((await action('pairCheck')).state,'confirmed')
  await restart()
  await assert.rejects(proceed(),/INTERRUPTED/)
  live='available'
  disk=empty;await restart()
  side='before';fault=2
  await assert.rejects(reserve(details(log),buyer,log,save),/disk failure/)
  fault=0
  await action('pairCancel')
  await restart()
  await availableInput({get:async()=>({})},log,source)
  await assert.rejects(proceed(),/INTERRUPTED/)
  disk=empty;await restart()
  fault=3
  await assert.rejects(reserve({...details(log),candidate:601,confirmations:1},buyer,log,save),/disk failure/)
  fault=0
  live='unknown'
  assert.equal((await action('pairCheck')).state,'unknown')
  assert.equal(log.attempt(source).result.stage,'signing')
  live='spent'
  assert.equal((await action('pairCheck')).state,'spent')
  await restart()
  assert.equal(log.attempt(source).result.fundingHeight,600)
  await assert.rejects(proceed(),/INTERRUPTED/)
  live='available'
  disk=empty;await restart()
  const pairIntent=createHash('sha256').update([sdk.genesis,source.txid,source.vout].join('/')).digest('hex')
  const local={get:async()=>({pairIntent})}
  await rememberLegacy(local,log,save)
  await restart()
  await rememberLegacy(local,log,save)
  assert.equal(disk.count,1)
  await assert.rejects(availableInput({get:async()=>({})},log,source),/INTERRUPTED/)
  const legacy=log.attempts()[0].source
  await assert.rejects(action('pairContinue',{source:legacy,acknowledged:true}),/INTERRUPTED/)
  await assert.rejects(action('pairImport',{packet:{...bundle,transaction:{...bundle.transaction,fee:1}}}),/REFUND/)
  const separate=structuredClone(disk)
  // An interrupted import can be completed only with the same signed packet.
  fault=4
  await assert.rejects(action('pairImport',{packet:bundle}),/disk failure/)
  await restart()
  await assert.rejects(proceed(),/INTERRUPTED/)
  fault=0
  await action('pairImport',{packet:bundle})
  assert.deepEqual(await proceed(),bundle)
  disk=separate;await restart()
  const plan=sdk.payment(source,seller.address,100000,1000)
  const share=sdk.signPlan(buyer,plan)
  const packet={plan,share,transaction:sdk.combine(plan,[share])}
  await assert.rejects(action('pairImport',{packet}),/UNCONFIRMED/)
  live='confirmed'
  assert.equal((await action('pairImport',{packet})).stage,'spent')
  await restart()
  assert.equal(log.attempt(source).result.stage,'spent')
  await assert.rejects(readBack({get:async()=>({})},'test',disk,'broken'),/STORAGE/)
  console.log(JSON.stringify({pass:true,storage:'simulated',node:'fixture',results,
    recoveryInterruptedAgain:true,cancelOnlyBeforeSigning:true,confirmedAndPoolBlocked:true,
    verifiedOriginalImported:true,legacyRetained:true,otherInputAvailable:true,
    confirmedOtherSpendRecorded:true,automaticFundingCheck:true,missingReadBackRejected:true,broadcasts:0}))
} finally {
  sdk.destroyWallet(buyer)
  sdk.destroyWallet(seller)
}
