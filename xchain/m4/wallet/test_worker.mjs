// Offline exercise of the compiled extension worker with a simulated Chrome API.
// Keys, passwords and transaction bytes never leave this test process.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { pathToFileURL } from 'node:url'
import { join } from 'node:path'
import * as pq from '../../m2/sdk/sdk.mjs'
import * as xcai from '../../m3/sdk.mjs'
import { readArchive, stage, discard } from '../../pr1/wallet/storage.mjs'
import { openJournal } from '../../pr1/wallet/journal.mjs'

const id='abcdefghijklmnopabcdefghijklmnop'
const getURL=name=>'chrome-extension://'+id+'/'+name
const event=()=>({addListener(fn){ this.fire=fn }})
const runtime={id,getURL,onMessage:event(),onMessageExternal:event()}
const tabs={onRemoved:event(),onUpdated:event(),get:async id=>({id})}
const state={}
let opened, windowsCreated=0
const windows={
  onRemoved:event(),
  create:async opts=>(opened={...opts,id:++windowsCreated}),
  remove:async id=>{if(opened?.id===id)opened=undefined}
}
const local={
  get:async k=>Object.fromEntries([k].flat().map(i=>[i,structuredClone(state[i])])),
  set:async data=>{Object.assign(state,structuredClone(data))},
  remove:async keys=>{for(const k of keys)delete state[k]}
}
globalThis.chrome={runtime,storage:{local},tabs,windows,action:{onClicked:event()}}
const timers=new Map()
let now=Date.now()
Date.now=()=>now
globalThis.setTimeout=(fn,ms)=>{const key=Symbol();timers.set(key,{fn,end:now+ms});return key}
globalThis.clearTimeout=key=>timers.delete(key)
function advance(ms) {
  now+=ms
  for(const [key,task] of timers) if(task.end<=now) {
    timers.delete(key)
    task.fn()
  }
}
await import(pathToFileURL(join(process.argv[2],'worker.js')).href)

const allowed='http://127.0.0.1:39566'
const origin2='http://127.0.0.1:39567'
const site={origin:allowed,url:allowed+'/',tab:{id:5},frameId:0}
const request=(msg,override={})=>new Promise(reply=>{
  runtime.onMessageExternal.fire({id:crypto.randomUUID(),network:pq.network,...structuredClone(msg)},
                                 {...site,...override},reply)
})
const internal=(msg,url=getURL('wallet.html'))=>new Promise(reply=>{
  runtime.onMessage.fire(msg,{id,frameId:0,tab:{id:6},url},reply)
})
const turn=()=>new Promise(resolve=>setImmediate(resolve))
const modal=(op,window=opened)=>internal({op,token:window.url.split('#')[1]},window.url)
let refusals=0
async function refused(result,code='INVALID'){
  const r=await result
  assert(r.ok===false && r.code===code && !r.result,'missing refusal '+code)
  refusals++
}
async function prompt(msg,override){
  assert(!opened)
  const pending=request(msg,override)
  await turn()
  assert(opened,'no approval prompt')
  const view=await modal('view')
  assert(view.ok)
  return {pending,details:view.result}
}

const password=crypto.randomUUID()
// Reject the authentic legacy SDK format both at the file boundary and in
// the worker. Existing ambiguous V1 state must never turn into a new account.
const stale=pq.createWallet()
const seedOnly=await pq.backupWallet(stale,password)
pq.destroyWallet(stale)
assert.equal(seedOnly.version,1)
await assert.rejects(stage(local,seedOnly),/SEED_ONLY/)
await assert.rejects(readArchive(local,seedOnly),/SEED_ONLY/)
await assert.rejects(openJournal(seedOnly,password),/SEED_ONLY/)
await refused(internal({op:'restore',password,backup:seedOnly}),'SEED_ONLY')
assert.deepEqual(state,{})
state.vault=structuredClone(seedOnly)
await refused(internal({op:'unlock',password}),'SEED_ONLY')
await refused(request({op:'connect'}),'LOCKED')
assert.deepEqual(state,{vault:seedOnly})
delete state.vault
const {result:{address}}=await internal({op:'create',password})
const fresh=await readArchive(local,state.vault)
assert.equal(fresh.version,3)
assert.equal(fresh.count,0)
assert.deepEqual(fresh.records,[])
assert.equal((await openJournal(fresh,password)).count(),0)
const temp=pq.createWallet()
const recipient=temp.address
pq.destroyWallet(temp)
const source={address,value:1000000,txid:'0a'.repeat(32),vout:1}
const record={namespace:'xchain.credit',type:'identity',ref:'',content:{profile_hash:'ab'.repeat(32)}}
const entry={op:'record',source,rate:1000,record}
const pay={op:'pay',source,to:recipient,amount:10000,rate:1000}
let spent=false,badScript=false,failRPC=false,fakeGenesis=false,confirmations=1
globalThis.fetch=async (endpoint,request)=>{
  assert.equal(endpoint,'http://127.0.0.1:39568/source')
  assert.equal(request.headers['X-Wallet'],id)
  const req=JSON.parse(request.body)
  assert.deepEqual(Object.keys(req).sort(),['nonce','txid','vout'])
  return {ok:!failRPC,json:async()=>({genesis:fakeGenesis?'11'.repeat(32):pq.genesis,
    network:pq.network,nonce:req.nonce,source:spent?null:{
      txid:req.txid,vout:req.vout,value:source.value,coinbase:false,confirmations,
      script:pq.lockHex(badScript?recipient:source.address)
    }})}
}
const connect={op:'connect'}
const fee=xcai.quote(source,record,entry.rate).fee
for(let change=1;change<=9;change++){
  const tiny={...source,value:fee+change}
  await refused(request({...entry,source:tiny}),'DUST')
  assert.throws(()=>xcai.buildRecord({},tiny,record,entry.rate),/DUST/)
  await refused(request({...pay,amount:change}),'DUST')
}
assert.equal(xcai.quote({...source,value:fee+10},record,entry.rate).change,10)
assert.equal(state.vault.count,0)

for(const override of [
  {origin:'http://127.0.0.1:39568'},{url:'http://127.0.0.1:39568/'},
  {frameId:1},{id:'other-extension'}
]) await refused(request(entry,override))
for(const altered of [
  {network:'wrong'},{op:'unlock'},{amount:1},{id:'short'},
  {source:{...source,address:recipient}},{source:{...source,extra:1}},
  {record:{...record,extra:1}},{record:{...record,content:{label:'a\u202eb'}}}
]) await refused(request({...entry,...altered}))
for (const rate of [undefined,0,999]) await refused(request({...entry,rate}),'FEE_RATE')
assert.equal(windowsCreated,0)
for(const action of [pay,entry]) {
  await refused(request({...action,source:{...source,value:source.value+1}}),'MISMATCH')
  badScript=true
  await refused(request(action),'MISMATCH')
  badScript=false
  fakeGenesis=true
  await refused(request(action),'NODE')
  fakeGenesis=false
  failRPC=true
  await refused(request(action),'NODE')
  failRPC=false
  confirmations=0
  await refused(request(action),'UNCONFIRMED')
  confirmations=1
  spent=true
  await refused(request(action),'SPENT')
  spent=false
}
const [lo,hi]=[address,recipient].map(a=>a.slice(6,-8)).sort()
function dual(payload) {
  const head='xcft2:'+payload
  return head+createHash('sha256').update(head).digest('hex').slice(0,8)
}
const targets=['1BoatSLRHtKNngkdXEeobR76b53LETtpyT',dual(hi+lo),dual(lo+lo),
               '76a914'+'00'.repeat(20)+'88ac']
for(const to of targets) {
  assert.throws(()=>pq.payment(source,to,pay.amount,pay.rate),/收款目标|双签/)
  await refused(request({...pay,to}),'INVALID_TARGET')
}
assert.equal(windowsCreated,0)
const changed=await prompt(pay)
spent=true
await modal('approve')
await refused(changed.pending,'SPENT')
spent=false
// Failure to durably save a new result must never return a usable signature.
const previous=structuredClone(state)
const noSpace=await prompt({...pay,source:{...source,vout:9}})
const write=local.set
local.set=async()=>{throw Error('quota exceeded')}
await modal('approve')
await refused(noSpace.pending,'STORAGE')
local.set=write
assert.deepEqual(state,previous)
assert.deepEqual((await internal({op:'list'})).result.items,[])

const a=await prompt(connect,{origin:origin2,url:origin2+'/'})
assert.equal(a.details.origin,origin2)
await modal('approve')
assert.equal((await a.pending).result.address,address)
const b=await prompt(entry)
assert.deepEqual(b.details.record,record)
assert.deepEqual(b.details.quote,xcai.quote(source,record,entry.rate))
assert.equal(b.details.address,address)
assert.deepEqual(b.details.plan.source,source)
const closed=opened
await refused(request(pay),'BUSY')
await modal('reject')
await refused(b.pending,'DENIED')
await refused(modal('approve',closed))
const c=await prompt(entry)
advance(90001)
await refused(c.pending,'CLOSED')
const d=await prompt(entry)
tabs.onUpdated.fire(5,{status:'loading'})
await refused(d.pending,'CLOSED')
const e=await prompt(entry)
await internal({op:'lock'})
await refused(e.pending,'LOCKED')
await refused(request(entry),'LOCKED')
await refused(internal({op:'unlock',password:crypto.randomUUID()}))
assert.equal((await internal({op:'unlock',password})).result.address,address)
const checkpointKey=Object.keys(state).find(k=>k.startsWith('checkpoint:'))
assert(checkpointKey && state[checkpointKey].count===0 && state[checkpointKey].active)
assert.equal(Object.keys(state).length,2)

const f=await prompt(entry)
await modal('approve')
const tx=(await f.pending).result.transaction
assert(xcai.verifyTransaction(source,tx.hex,tx.envelope,entry.rate))
assert.equal(f.details.quote.fee,tx.fee)
assert.equal(f.details.quote.bytes,tx.bytes)
await refused(request(pay),'ALREADY_SIGNED')
await refused(request(entry),'ALREADY_SIGNED')
const other={...pay,source:{...source,vout:2}}
const g=await prompt(other)
await modal('approve')
const payment=(await g.pending).result
assert(pq.verifyShare(payment.plan,payment.share))
assert.deepEqual(pq.combine(payment.plan,[payment.share]),payment.transaction)
await refused(request({...entry,source:other.source}),'ALREADY_SIGNED')
const signed=new Map([['pay',{source:other.source,result:payment}]])
for(const step of ['paid','deliver','honest','fraud']) {
  const src={...source,vout:signed.size+2}
  const content=step==='paid'?{payment_txid:payment.transaction.txid,vout:0}:
      step==='deliver'?{data_hash:'cd'.repeat(32)}:{evidence_hash:'ef'.repeat(32)}
  const record={namespace:'xchain.credit',type:step,ref:tx.txid,content}
  const test=await prompt({...entry,source:src,record})
  await modal('approve')
  const result=(await test.pending).result
  assert(xcai.verifyTransaction(src,result.transaction.hex,result.transaction.envelope,entry.rate))
  signed.set(step,{source:src,result})
}
advance(300001)
await refused(request(connect),'LOCKED')
assert.equal((await internal({op:'unlock',password})).result.address,address)
await refused(request(other),'ALREADY_SIGNED')
const exported=(await internal({op:'backup'})).result
const {fingerprint}=exported.receipt
const otherReceipt=(await internal({op:'backup'})).result.receipt
await internal({op:'lock'})
const backup=await readArchive(local,exported.vault)
const oldHead=createHash('sha256').update(backup.records.at(-1)).digest('hex')
assert.notEqual(fingerprint,oldHead)
assert.notEqual(fingerprint,otherReceipt.fingerprint)
assert(!JSON.stringify(backup).includes(fingerprint))
assert.equal(backup.version,3)
assert.equal(backup.records.length,6)
assert(!JSON.stringify(backup).includes(source.txid))
assert(!JSON.stringify(backup).includes(payment.share.signature))
for(const k of Object.keys(state)) delete state[k]
const flip=s=>(s[0]==='a'?'b':'a')+s.slice(1)
for(const change of [v=>{v.records[0]=flip(v.records[0])}, v=>{v.records.reverse()},
  v=>{v.records.pop();v.count--}, v=>{v.records=[];v.count=0}, v=>{v.seed=flip(v.seed)}, v=>{v.proof=flip(v.proof)}]) {
  const wrong=structuredClone(backup)
  change(wrong)
  const staged=await stage(local,wrong)
  await refused(internal({op:'restore',password,backup:staged}))
  await discard(local,staged)
  assert.deepEqual(state,{})
}
const staged=await stage(local,backup)
assert.equal((await internal({op:'restore',password,backup:staged})).result.address,address)
await refused(request(entry),'ALREADY_SIGNED')
await refused(request(other),'ALREADY_SIGNED')
await refused(request({op:'recover',source}))
await refused(request({op:'recover',source,step:'identity'}))
await refused(request({op:'recover',source,step:'paid'}),'MISSING')
for(const [step,original] of signed) {
  const msg={op:'recover',step,source:original.source}
  await refused(request(msg,{url:origin2+'/',origin:origin2}),'MISSING')
  await refused(request({...msg,step:step==='pay'?'paid':'pay'}),'MISSING')
  await refused(request({...msg,source:{...msg.source,value:msg.source.value+1}}),'MISSING')
  for(const extra of [{rate:200},{to:address},{amount:1},{evidence:'01'.repeat(32)}])
    await refused(request({...msg,...extra}))
  const again=await prompt(msg)
  assert(again.details.recovery)
  assert.equal(again.details.plan.rate,entry.rate)
  await modal('approve')
  assert.deepEqual((await again.pending).result,original.result)
}
assert.deepEqual((await internal({op:'retrieve',source:other.source})).result,payment)
spent=true
await refused(internal({op:'retrieve',source:other.source}),'SPENT')
await refused(request({op:'recover',source:other.source,step:'pay'}),'SPENT')
assert.deepEqual(await readArchive(local,state.vault),backup)
spent=false
const next=n=>({...pay, source:{...source, vout:n+10}})
assert((await internal({op:'state'})).result.readonly)
await refused(request(next(7)), 'UNVERIFIED')
await refused(internal({op:'confirmLatest',serial:'5',acknowledged:true}),'UNVERIFIED')
await refused(internal({op:'confirmLatest',serial:'6'}),'UNVERIFIED')
for(const wrong of [undefined,flip(fingerprint),fingerprint.slice(0,63),oldHead,otherReceipt.fingerprint]) {
  await refused(internal({op:'confirmLatest',serial:'6',fingerprint:wrong,acknowledged:true}),'UNVERIFIED')
}
await refused(internal({op:'confirmLatest',serial:'5',fingerprint,acknowledged:true}),'UNVERIFIED')
await refused(internal({op:'confirmLatest',serial:'6',fingerprint,acknowledged:false}),'UNVERIFIED')
const firstSlot='signed:'+state.vault.bank+':0'
state[firstSlot]=flip(backup.records[0])
await refused(internal({op:'confirmLatest',serial:'6',fingerprint,acknowledged:true}),'OLD_BACKUP')
assert((await internal({op:'state'})).result.readonly)
state[firstSlot]=backup.records[0]
assert((await internal({op:'confirmLatest',serial:'6',fingerprint,acknowledged:true})).ok)
assert.equal(state[checkpointKey].confirmation.count,6)
const originalIds=[]
let hundred
for(let n=7;n<=101;n++) {
  const sign=await prompt(next(n))
  await modal('approve')
  const signed=await sign.pending
  assert(signed.ok && pq.verifyShare(signed.result.plan,signed.result.share))
  originalIds.push(signed.result.transaction.txid)
  if(n===100)hundred=await readArchive(local,state.vault)
}
const latestExport=(await internal({op:'backup'})).result
const latest=await readArchive(local,latestExport.vault)
assert.equal(hundred.count,100)
assert.equal(latest.count,101)
assert.equal(state[checkpointKey].count,101)
await internal({op:'lock'})
// Only the active bank is replaced during a local restore. Keep the independent
// high-water key. Nothing was broadcast and the RPC mock sees the source as free.
delete state.vault
const staleHeader=await stage(local,hundred)
await refused(internal({op:'restore',password,backup:staleHeader}),'OLD_BACKUP')
assert.equal(state.vault,undefined)
assert.equal(state[checkpointKey].count,101)
await discard(local,staleHeader)
const current=await stage(local,latest)
const restoredLatest=await internal({op:'restore',password,backup:current})
assert(restoredLatest.ok && restoredLatest.result.readonly)
await refused(request(next(102)),'UNVERIFIED')
assert((await internal({op:'confirmLatest',...latestExport.receipt,acknowledged:true})).ok)
const afterActivation=await readArchive(local,state.vault)
assert.deepEqual(afterActivation.records,latest.records)
assert((await openJournal(afterActivation,password)).device()>(await openJournal(latest,password)).device())
assert.equal((await internal({op:'list'})).result.items.length,101)
await refused(request(next(101)),'ALREADY_SIGNED')
assert.equal((await internal({op:'retrieve',source:next(101).source})).result.transaction.txid,
             originalIds.at(-1))
await internal({op:'lock'})
for(const k of Object.keys(state))delete state[k]
const clean=await stage(local,hundred)
assert((await internal({op:'restore',password,backup:clean})).result.readonly)
await refused(request(next(101)),'UNVERIFIED')
await internal({op:'lock'})
assert((await internal({op:'unlock',password})).result.readonly)
await refused(request(next(101)),'UNVERIFIED')
await internal({op:'lock'})
// Fail after the first signature but before the parent ciphertext reaches storage.
// A portable backup must contain the interrupted input and permit other spends.
for(const k of Object.keys(state))delete state[k]
const freshBuyer=(await internal({op:'create',password})).result.address
const preservedFetch=globalThis.fetch
const funding={...source,address:freshBuyer}
globalThis.fetch=async(_,r)=>{
  const {nonce,txid,vout,lockId}=JSON.parse(r.body)
  return {ok:true,json:async()=>({
    network:pq.network,genesis:pq.genesis,nonce,
    audit:lockId?{lockId,head:'0c'.repeat(32),state:'available',tip:650}:undefined,
    source:{...funding,txid,vout,script:pq.lockHex(freshBuyer),tip:650,coinbase:false,confirmations:2}
  })}
}
const lockRequest={op:'pair',source:funding,seller:recipient,amount:200000,rate:1000,expectedHeight:651}
const set=local.set
local.set=async data=>{
  if(data.vault?.count===3)throw Error('injected first parent write failure')
  return set(data)
}
const interrupted=await prompt(lockRequest)
await modal('approve')
await refused(interrupted.pending,'STORAGE')
local.set=set
assert(!state.pairIntent && state.vault.count===2)
await internal({op:'lock'})
assert((await internal({op:'unlock',password})).ok)
await refused(request(lockRequest),'INTERRUPTED')
await refused(request({...pay,source:funding}),'INTERRUPTED')
const archive=(await internal({op:'backup'})).result
const copy=await readArchive(local,archive.vault)
assert.equal((await openJournal(copy,password)).attempt(funding).result.stage,'signing')
await internal({op:'lock'})
for(const k of Object.keys(state))delete state[k]
const loadedCopy=await stage(local,copy)
assert((await internal({op:'restore',password,backup:loadedCopy})).result.readonly)
await refused(internal({op:'pairContinue',source:funding,acknowledged:true}),'UNVERIFIED')
assert((await internal({op:'confirmLatest',...archive.receipt,acknowledged:true})).ok)
await refused(request(lockRequest),'INTERRUPTED')
await refused(internal({op:'pairContinue',source:funding}),'INTERRUPTED')
await refused(internal({op:'pairCancel',source:funding}),'INTERRUPTED')
const another=await prompt({...lockRequest,source:{...funding,vout:2}})
await modal('approve')
assert.ok((await another.pending).result.buyerRefundShare)
const resumed=await internal({op:'pairContinue',source:funding,acknowledged:true})
assert(resumed.ok && resumed.result.buyerRefundShare && !resumed.result.transaction)
assert.deepEqual(await internal({op:'pairContinue',source:funding,acknowledged:true}),resumed)
const legacySource={...funding,vout:3}
state.pairIntent=createHash('sha256').update([pq.genesis,legacySource.txid,legacySource.vout].join('/')).digest('hex')
await internal({op:'lock'})
assert((await internal({op:'unlock',password})).ok)
await refused(request({...lockRequest,source:legacySource}),'INTERRUPTED')
const legacyReceipt=(await internal({op:'backup'})).result
const copiedLog=await openJournal(await readArchive(local,legacyReceipt.vault),password)
assert(copiedLog.attempts().some(r=>r.result.hash===state.pairIntent))
assert.equal(copiedLog.get(funding).result.transaction.txid,resumed.result.refundPlan.source.txid)
await internal({op:'lock'})
globalThis.fetch=preservedFetch
let legacyV2=null
if(process.argv[3]) {
  // Explicitly supply the independently bundled fifth-round SDK and journal.
  const old=await import(pathToFileURL(process.argv[3]).href)
  const owner=old.createWallet(),receiver=old.createWallet()
  const archived={...source,address:owner.address}
  const plan=old.payment(archived,receiver.address,10000,137)
  const share=old.signPlan(owner,plan)
  const result={plan,share,transaction:old.combine(plan,[share])}
  assert.equal(result.transaction.hex.slice(0,8),'02000000')
  assert(archived.address.startsWith('xcpq1:'))
  const empty=await old.createJournal(await old.backupWallet(owner,password),password)
  const log=await old.openJournal(empty,password)
  let oldBackup
  await log.save({origin:allowed,op:'pay',plan,address:owner.address,
      quote:old.quote(plan),owners:[owner.address],locks:[],hasShare:false},result,
    async(header,item)=>{oldBackup={...header,records:[item]}})
  old.destroyWallet(owner)
  old.destroyWallet(receiver)
  for(const k of Object.keys(state))delete state[k]
  const loaded=await stage(local,oldBackup)
  const restored=await internal({op:'restore',password,backup:loaded})
  assert.equal(restored.result.address,pq.readLegacyAddress(archived.address))
  source.address=restored.result.address
  const oldRequest=await prompt({op:'recover',step:'pay',source:archived})
  await modal('approve')
  const original=(await oldRequest.pending).result
  assert.deepEqual(original,result)
  assert.deepEqual((await internal({op:'retrieve',source:archived})).result,result)
  const currentPlan=pq.payment(source,pq.readLegacyAddress(plan.outputs[0].address),10000,137)
  assert(pq.verifyArchivedPayment(currentPlan,share,original.transaction))
  await refused(request({...pay,source}),'ALREADY_SIGNED')
  await internal({op:'lock'})
  legacyV2={oldPrefix:true,version:2,exactBytes:true,signatureVerified:true,
            readonlyRecovery:true,duplicateRefused:true}
}
console.log(JSON.stringify({passed:true,chrome:'simulated',refusals,windowsCreated,legacyV2,
  directPayment:true,record:true,timeout:true,autoLock:true,restore:true,
  snapshot:100,latestRestored:101,olderRejected:true,latestHistoryIdentical:true,
  latestDuplicateBlocked:true,blankProfileReadOnly:true,readonlyAfterRelock:true,
  independentConfirmationRecorded:true,derivedAndOtherExportRefused:true,sameHostImportReadOnly:true,
  changedAfterUnlockRefused:true,failedParentWriteBlocksResignAndAllowsExport:true,legacyIntentRetained:true,otherLockAvailable:true,
  broadcasts:0,mempool:0,blocks:0,
  blockedTargetsPerLayer:targets.length,noSignatureOnStorageFailure:true,recovered:[...signed.keys()],
  alteredOrIncompleteBackupsRejected:6,seedOnlyImportRejected:true,seedOnlyUnlockRejected:true,
  seedOnlyCode:'SEED_ONLY',freshAuthenticatedEmptyJournal:true,newWalletSigns:true,
  restoredSignatures:backup.records.length,duplicateBlockedAfterRestore:true,
  chainCheckedBeforeAndAfterPrompt:true,exactRecovery:true,rejectedSpentAndTamperedBackup:true}))
