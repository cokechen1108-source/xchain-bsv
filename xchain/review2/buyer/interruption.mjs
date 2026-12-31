// Real isolated signing and encryption. Stub the trusted node and extension
// storage, and interrupt the parent/offer and seal writes at a page boundary.
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import * as sdk from '../../m2/sdk/sdk.mjs'
import {activate} from '../../pr1/wallet/checkpoint.mjs'
import {createJournal,openJournal} from '../../pr1/wallet/journal.mjs'
import {orderDetails,reserve,resume,sealRefund} from '../../pr1/wallet/orders.mjs'
import {append,readArchive,readPages,stage} from '../../pr1/wallet/storage.mjs'

const owner=sdk.createWallet(), seller=sdk.createWallet(), password=crypto.randomUUID()
const source=n=>({address:owner.address,value:1000000,txid:n.toString(16).padStart(64,'0'),vout:0})
const input=source(32)
globalThis.chrome={runtime:{id:'a'.repeat(32)}}
globalThis.fetch=async (url,r)=>{
  assert.equal(url,'http://127.0.0.1:39568/source')
  return {ok:true,json:async()=>({network:sdk.network,genesis:sdk.genesis,
    nonce:JSON.parse(r.body).nonce,source:{...input,script:sdk.lockHex(owner.address),
      confirmations:1,coinbase:false,tip:600}})}
}
const storage=()=>{
  const data={}
  return {
    get:async keys=>Object.fromEntries([keys].flat().map(k=>[k,structuredClone(data[k])])),
    set:async values=>Object.assign(data,structuredClone(values))
  }
}

try {
  const origin='钱包内操作',local=storage()
  const empty=await createJournal(await sdk.backupWallet(owner,password),password)
  const header=await stage(local,empty)
  const checkpoint=await activate(local,header,empty,owner,true,await openJournal(empty,password))
  const disk=async()=>readArchive(local,(await local.get('vault')).vault)
  let journal=await openJournal(empty,password),failAt=35
  const save=(details,result)=>journal.save(details,result,async (h,item)=>{
    if(h.count===failAt)throw Error('injected failure')
    await append(checkpoint,header.bank,h,item)
  })
  async function pay(n) {
    const plan=sdk.payment(source(n),seller.address,10000,1000)
    const share=sdk.signPlan(owner,plan)
    await save({origin,op:'pay',plan},{plan,share,transaction:sdk.combine(plan,[share])})
  }
  for(let i=1;i<=31;i++)await pay(i)
  const details=orderDetails({origin,op:'pair',address:owner.address},
    {source:input,seller:seller.address,amount:200000,rate:1000,expectedHeight:601},journal)
  await assert.rejects(reserve(details,owner,journal,save),/injected failure/)
  const original=journal.get(input).result,firstHeader=empty.proof
  assert(journal.hasUnsealed() && journal.count()===34)

  async function inspect(expectedPages){
    const active=await disk()
    const {vault}=await local.get('vault')
    const sizes=[]
    for await(const page of readPages(local,vault))sizes.push(page.length)
    await journal.verifyPages(readPages(local,vault))
    const {vault:exported,receipt:{fingerprint}}=await journal.exportReceipt(vault)
    const snapshot=await readArchive(local,exported)
    const {records}=snapshot
    assert.deepEqual(sizes,expectedPages)
    assert.equal(snapshot.count,active.count)
    const oldHead=createHash('sha256').update(records.at(-1)).digest('hex')
    assert.notEqual(fingerprint,oldHead)
    assert.deepEqual(records,active.records)
    assert.deepEqual(await disk(),active)
    const copy=await openJournal(snapshot,password)
    assert(!copy.incomplete && copy.count()===snapshot.count)
    const parent=copy.get(input)
    assert.deepEqual(parent.result,original)
    assert(copy.order(original.refundPlan.source).parent===parent)
    assert.deepEqual(copy.attempt(input),journal.attempt(input))
    if(snapshot.count>34)assert.deepEqual(copy.get(source(33)),journal.get(source(33)))
    const fresh=storage()
    const backup=await stage(fresh,snapshot)
    const fence=await activate(fresh,backup,snapshot,owner,false,copy)
    assert(fence.readonly())
    await assert.rejects(fence.writable(),/UNVERIFIED/)
    await assert.rejects(fence.confirm(String(snapshot.count),'00'.repeat(32),true),/UNVERIFIED/)
    await assert.rejects(fence.confirm(String(snapshot.count),oldHead,true),/UNVERIFIED/)
    await fence.confirm(String(snapshot.count),fingerprint,true)
    await fence.writable()
    assert(!fence.readonly() && copy.device()===1)
    await assert.rejects(reserve(details,owner,copy,save),/ALREADY_SIGNED/)
    await assert.rejects(copy.save(details,original,()=>assert.fail()),/INVALID|ALREADY_SIGNED/)
    assert(!JSON.stringify(snapshot).includes(original.transaction.hex))
    await assert.rejects(openJournal({...snapshot,proof:firstHeader},password))
    await assert.rejects(openJournal({...snapshot,count:snapshot.count-1},password))
    const replaced=structuredClone(snapshot)
    replaced.records[31]=active.records[30]
    await assert.rejects(openJournal(replaced,password))
    return snapshot
  }
  const first=await inspect([32,2])
  journal=await openJournal(await disk(),password)
  failAt=0
  const request=await resume(journal.get(input),owner,journal,save,true)
  assert.equal(request.refundPlan.source.txid,original.transaction.txid)
  await pay(33)
  const plan=request.refundPlan
  const shares=[request.buyerRefundShare,sdk.signPlan(seller,plan)]
  const response={plan,shares,transaction:sdk.combine(plan,shares)}
  const closed={op:'closed',origin,plan:{source:plan.source}}
  const spent={reason:'spent',claimId:null}
  await assert.rejects(journal.save(closed,spent,()=>assert.fail()),/ORDER/)
  failAt=39
  await assert.rejects(sealRefund(response,owner,journal,save),/injected failure/)
  const second=await inspect([32,6])
  assert.equal(second.count,38)
  // A retained local checkpoint must reject an older or substituted suffix.
  const alternate=await openJournal(first,password)
  const branch=first.records.slice()
  let substituted
  for(const e of Array.from(journal.historyEntries()).slice(first.count)) {
    await alternate.save(e.details,e.result,async(h,item)=>{
      branch.push(item)
      substituted={...h,records:branch}
    })
  }
  assert.equal(substituted.count,second.count)
  assert.notEqual(substituted.records.at(-1),second.records.at(-1))
  for (const archive of [first,substituted]) {
    const verified=await openJournal(archive,password)
    await assert.rejects(activate(local,header,archive,owner,false,verified,true),/OLD_BACKUP/)
  }
  journal=await openJournal(await disk(),password)
  failAt=0
  const complete=await sealRefund(response,owner,journal,save)
  assert.deepEqual(complete.transaction,original.transaction)
  assert.deepEqual(complete.lockShare,original.share)
  assert(!journal.hasUnsealed() && journal.count()===40)
  // Signed proposals are indexed by the agreed share AND fee rate. Changing
  // either requires a new approval, and never resets the cumulative high mark.
  const snapshot=await disk(), records=snapshot.records.slice()
  let checked=await openJournal(snapshot,password), latest
  const childSource=plan.source
  const proposal=(sellerBps,rate=1000)=>orderDetails({origin,op:'proportional',address:owner.address},
    {source:childSource,seller:seller.address,sellerBps,rate},checked)
  const cumulative=(amount,rate=1000)=>orderDetails({origin,op:'cumulative',address:owner.address},
    {source:childSource,seller:seller.address,amount,rate,previousRate:1000},checked)
  const sign=async d=>{
    const result={plan:d.plan,share:sdk.signPlan(owner,d.plan),transaction:null}
    await checked.save(d,result,async(header,item)=>{records.push(item);latest={...header,records}})
    return result
  }
  await sign(cumulative(50000))
  // Historical pre-freeze half-signatures remain readable, with no new wire release.
  const firstProposal=await sign(proposal(3000))
  const newestProposal=await sign(proposal(3000,2000))
  checked=await openJournal(latest,password)
  assert.deepEqual(checked.saved(childSource,'p3000-1000').result,firstProposal)
  assert.deepEqual(checked.order(childSource).proportional.result,newestProposal)
  assert(checked.list().some(item=>item.op==='proportional' && item.amount==='p3000-2000'))
  assert.throws(()=>proposal(3000),/ALREADY_SIGNED/)
  assert.throws(()=>cumulative(49999),/AMOUNT/)
  const alien={...proposal(1000),origin:'http://127.0.0.1:39567'}
  await assert.rejects(checked.save(alien,firstProposal,()=>assert.fail()),/ORDER/)
  await sign(cumulative(50001,2000))
  assert.equal(checked.order(childSource).amount,50001)
  const future=[cumulative(60000),proposal(5000)], before=checked.list()
  for(const bad of [{reason:'wrong',claimId:null},{reason:'seller',claimId:'00'},
                    {...spent,amount:123},{reason:'seller'}])
    await assert.rejects(checked.save(closed,bad,()=>assert.fail()),/ORDER/)
  await assert.rejects(checked.save({...closed,origin:alien.origin},spent,()=>assert.fail()),/ORDER/)
  await assert.rejects(checked.save({...closed,plan:{source:{...childSource,value:1}}},
    spent,()=>assert.fail()),/ORDER/)
  for (const marker of [spent,{claimId:'a1'.repeat(32),reason:'seller'}]) {
    checked=await openJournal(latest,password)
    let marked
    await checked.save(closed,marker,async(header,item)=>{marked={...header,records:[...records,item]}})
    const {records:items,...header}=marked
    const projection=await checked.exportReceipt(header)
    const restored=await openJournal({...projection.vault,records:items},password)
    for (const log of [checked,restored]) {
      checked=log
      assert.throws(()=>cumulative(60000),/SETTLED/)
      assert.throws(()=>proposal(5000),/SETTLED/)
      assert.deepEqual(log.order(childSource).closed.result,marker)
      assert.deepEqual(log.order(childSource).sealed.result,response)
      assert.deepEqual(log.list(),before)
      await assert.rejects(log.save(closed,marker,()=>assert.fail()),/ALREADY_SIGNED/)
      for(const d of future)
        await assert.rejects(log.save(d,{plan:d.plan},()=>assert.fail()),/ALREADY_SIGNED/)
    }
  }
  assert.equal(journal.count(),40)
  console.log(JSON.stringify({passed:true,node:'fixture',storage:'in-memory',broadcasts:0,
    proportionalHistoryRestored:true,duplicateAndWrongOriginRefused:true,cumulativeHighMarkRetained:true,
    closedBlocksBothAfterRestore:true,closedRefusedBeforeSigning:true,
    closedKeepsOriginalRefund:true,malformedClosureRejected:true,
    interruptedAfterParent:true,failedSealStillWithheld:true,pages:[[32,2],[32,6]],
    prefixIdentical:31,subsequentPaymentPreserved:true,readonlyUntilReceipt:true,completeParentInEncryptedBackup:true,
    wrongProofCountOrReplacedParentRejected:true,retainedCheckpointRejectedBoth:true,
    finalLocalCount:journal.count(),originalWireAndShareRecovered:true}))
} finally {
  sdk.destroyWallet(owner)
  sdk.destroyWallet(seller)
}
