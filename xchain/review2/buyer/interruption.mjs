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
const guardToken=crypto.randomUUID().replaceAll('-','').repeat(2)
globalThis.chrome={runtime:{id:'a'.repeat(32)},storage:{session:{get:async()=>({guardToken})}}}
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
  const checkpoint=await activate(local,header,empty,owner,true)
  const disk=async()=>readArchive(local,(await local.get('vault')).vault)
  let journal=await openJournal(empty,password),failAt=33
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
  const original=journal.get(input).result
  assert(journal.hasUnsealed() && journal.count()===32)

  async function inspect(expectedPages){
    const active=await disk()
    const {vault}=await local.get('vault')
    const stream=journal.filteredBackup(readPages(local,vault))
    const records=[],sizes=[]
    let end
    do {
      end=await stream.next()
      if(!end.done) {
        records.push(...end.value)
        sizes.push(end.value.length)
      }
    } while (!end.done)
    assert.deepEqual(sizes,expectedPages)
    const {header,fingerprint}=end.value
    const snapshot={...header,records}
    assert.equal(snapshot.count,active.count)
    assert.equal(fingerprint,createHash('sha256').update(records.at(-1)).digest('hex'))
    assert.deepEqual(records.slice(0,31),active.records.slice(0,31))
    for(let i=31;i<records.length;i++)assert(records[i]!==active.records[i])
    assert.deepEqual(await disk(),active)
    const copy=await openJournal(snapshot,password)
    assert(copy.incomplete && copy.count()===snapshot.count)
    const parent=copy.get(input)
    assert.deepEqual(parent.result,{withheld:true,lockId:original.transaction.txid,
      refundPlan:original.refundPlan})
    assert(copy.order(original.refundPlan.source).parent===parent)
    if(snapshot.count>33)assert.deepEqual(copy.get(source(33)),journal.get(source(33)))
    const fresh=storage()
    const backup=await stage(fresh,snapshot)
    const fence=await activate(fresh,backup,snapshot,owner,false)
    assert(fence.readonly())
    await assert.rejects(fence.writable(),/UNVERIFIED/)
    await assert.rejects(fence.confirm(String(snapshot.count),'00'.repeat(32),true),/UNVERIFIED/)
    await fence.confirm(String(snapshot.count),fingerprint,true)
    await fence.writable()
    assert(!fence.readonly() && !copy.needsFilter())
    await assert.rejects(reserve(details,owner,copy,save),/INCOMPLETE/)
    await assert.rejects(resume(parent,owner,copy,save),/INCOMPLETE/)
    await assert.rejects(copy.save(details,original,()=>assert.fail()),/INCOMPLETE/)
    await assert.rejects(openJournal({...snapshot,proof:active.proof},password))
    await assert.rejects(openJournal({...snapshot,count:snapshot.count-1},password))
    const replaced=structuredClone(snapshot)
    replaced.records[31]=active.records[31]
    await assert.rejects(openJournal(replaced,password))
    return snapshot
  }
  const first=await inspect([32])
  journal=await openJournal(await disk(),password)
  failAt=0
  const request=await resume(journal.get(input),owner,journal,save)
  assert.equal(request.refundPlan.source.txid,original.transaction.txid)
  await pay(33)
  const plan=request.refundPlan
  const shares=[request.buyerRefundShare,sdk.signPlan(seller,plan)]
  const response={plan,shares,transaction:sdk.combine(plan,shares)}
  failAt=35
  await assert.rejects(sealRefund(response,owner,journal,save),/injected failure/)
  const second=await inspect([32,2])
  assert.equal(second.count,34)
  // A retained local checkpoint must reject an older or substituted suffix.
  for (const archive of [first,second]) {
    await assert.rejects(activate(local,header,archive,owner,false),/OLD_BACKUP/)
  }
  journal=await openJournal(await disk(),password)
  failAt=0
  const complete=await sealRefund(response,owner,journal,save)
  assert.deepEqual(complete.transaction,original.transaction)
  assert.deepEqual(complete.lockShare,original.share)
  assert(!journal.hasUnsealed() && journal.count()===35)
  console.log(JSON.stringify({passed:true,node:'fixture',storage:'in-memory',broadcasts:0,
    interruptedAfterParent:true,failedSealStillWithheld:true,pages:[[32],[32,2]],
    prefixIdentical:31,subsequentPaymentPreserved:true,readonlyUntilReceipt:true,withheldParentStayedBlocked:true,
    wrongProofCountOrReplacedParentRejected:true,retainedCheckpointRejectedBoth:true,
    finalLocalCount:journal.count(),originalWireAndShareRecovered:true}))
} finally {
  sdk.destroyWallet(owner)
  sdk.destroyWallet(seller)
}
