// Simulated Chrome storage, actual extension worker and authenticated history.
// No sockets, node, real wallet, transaction export or credential in the log.
import assert from 'node:assert/strict'
import {pathToFileURL} from 'node:url'
import {join} from 'node:path'
import * as sdk from '../../m2/sdk/sdk.mjs'
import {createJournal,openJournal} from './journal.mjs'
import {readRecoveryFile,recoveryUI} from './recovery-ui.mjs'
import {paymentMessage,status} from './settlement.mjs'
import {orderDetails} from './orders.mjs'
import {stage,readArchive,downloadBackup} from './storage.mjs'

const old=await import(pathToFileURL(process.argv[2]).href)
const {activate}=await import(pathToFileURL(process.argv[5]).href)
const event=()=>({addListener(fn){this.fire=fn}})
const id='a'.repeat(32), getURL=p=>'chrome-extension://'+id+'/'+p
const runtime={id,getURL,onMessage:event(),onMessageExternal:event()}
let state={}
const local={
  get:async keys=>Object.fromEntries([keys].flat().map(k=>[k,structuredClone(state[k])])),
  set:async row=>Object.assign(state,structuredClone(row))
}
globalThis.chrome={runtime,storage:{local},action:{onClicked:event()},windows:{onRemoved:event()},
  tabs:{onRemoved:event(),onUpdated:event()}}
globalThis.fetch=()=>assert.fail('recovery must not query or send')
globalThis.setTimeout=()=>0
await import(pathToFileURL(join(process.argv[3],'worker.js')).href)
const rpc=async r=>{
  const answer=await new Promise(reply=>runtime.onMessage.fire(r,{id,frameId:0,url:getURL('wallet.html')},reply))
  if(!answer.ok)throw Error(answer.code)
  return answer.result
}
const buyer=sdk.createWallet(),seller=sdk.createWallet(),password=crypto.randomUUID()
const account=buyer.address,origin='钱包内操作',rate=1000
const source=n=>({address:account,txid:n.toString(16).padStart(64,'0'),vout:0,value:1000000})
const restore=async archive=>{
  state={}
  return rpc({op:'restore',password,backup:await stage(local,archive)})
}
const confirm=(ticket,acknowledged=true)=>rpc({op:'confirmLatest',...ticket,acknowledged})
const lock=()=>rpc({op:'lock'})
const activeLog=async()=>openJournal(await readArchive(local,state.vault),password)
// Only presentation logic. Actual HTML/download behaviour is covered by
// the separate browser suite, not by these in-memory elements.
function showReview(info) {
  const documentBefore=globalThis.document
  const fields={}
  globalThis.document={createElement:()=>({}),getElementById:key=>fields[key]??={
    reset(){},replaceChildren(){this.lines=[]},append(p){this.lines.push(p.textContent)}
  }}
  try {recoveryUI({})(info);return fields}
  finally {globalThis.document=documentBefore}
}
try {
  const seed=await sdk.backupWallet(buyer,password)
  await assert.rejects(stage(local,await readRecoveryFile(new Blob([JSON.stringify(seed)]))),/SEED_ONLY/)
  await assert.rejects(rpc({op:'restore',password,backup:seed}),/SEED_ONLY/)
  assert(!state.vault)
  const empty=await old.createJournal(seed,password)
  const historical=await old.openJournal(empty,password)
  const records=[]
  let archive
  const save=(d,result)=>historical.save(d,result,async(header,item)=>{
    records.push(item)
    archive={...header,records:records.slice()}
  })
  const lockPlan=sdk.payment(source(5),sdk.jointAddress(account,seller.address),500000,rate)
  const lockShare=sdk.signPlan(buyer,lockPlan),transaction=sdk.combine(lockPlan,[lockShare])
  const child={...lockPlan.outputs[0],txid:transaction.txid,vout:0}
  const plan=sdk.refund(child,account,rate,600,6),buyerRefundShare=sdk.signPlan(buyer,plan)
  const shares=[buyerRefundShare,sdk.signPlan(seller,plan)]
  const refund={plan,shares,transaction:sdk.combine(plan,shares)}
  const packet={transaction,lockShare,lockPlan,refund,pause:30}
  await save({op:'pair',plan:lockPlan,origin,address:account,seller:seller.address,pause:30},
    {transaction,share:lockShare,refundPlan:plan})
  await save({op:'offer',origin,plan},{lockPlan,refundPlan:plan,buyerRefundShare})
  const legacy=structuredClone(archive),before=JSON.stringify(legacy)
  const stream=historical.filteredBackup([records])
  const filtered=(await stream.next()).value
  const {header,fingerprint}=(await stream.next()).value
  const reduced={...header,records:filtered}
  const reducedTicket={serial:'2',fingerprint}

  // Old data with its real original active checkpoint can be re-exported.
  const base=await stage(local,legacy)
  await activate(local,base,legacy,buyer,true,historical)
  assert(!(await rpc({op:'unlock',password})).readonly)
  await assert.rejects(rpc({op:'handover'}),/UNVERIFIED/)
  const ordinary=await downloadBackup(rpc,local)
  const handover=await downloadBackup(rpc,local,true)
  assert.deepEqual(handover.archive.records,legacy.records)
  assert(!JSON.stringify(handover.archive).includes(handover.receipt.fingerprint))
  assert(!JSON.stringify(handover.archive).includes(transaction.hex))
  assert(!JSON.stringify(handover.archive).includes(lockShare.signature))
  assert((await rpc({op:'state'})).retired)
  await assert.rejects(confirm(handover.receipt),/UNVERIFIED/)
  await lock()
  assert((await rpc({op:'unlock',password})).readonly)
  assert((await rpc({op:'state'})).retired)
  await assert.rejects(confirm(ordinary.receipt),/UNVERIFIED/)
  await downloadBackup(rpc,local)
  const site='http://127.0.0.1:39566'
  for(const op of ['backup','handover','upgrade','confirmLatest','restoreWithheld']) {
    const result=await new Promise(reply=>runtime.onMessageExternal.fire({op,network:sdk.network},
      {origin:site,url:site+'/',tab:{id:1},frameId:0},reply))
    assert(!result.ok && !result.result)
  }
  await lock()

  // A plain legacy file never authorizes use. Stage the new original-device
  // backup separately, retaining all prior bytes. No transaction is appended.
  assert((await restore(legacy)).readonly)
  await assert.rejects(confirm(handover.receipt),/UNVERIFIED/)
  const originalBank=state.vault
  const supplement=async archive=>rpc({op:'upgrade',password,backup:await stage(local,archive,true)})
  for(const network of ['xchain-pq-v4','old-chain']) {
    const foreign={...handover.archive,network}
    await assert.rejects(readRecoveryFile(new Blob([JSON.stringify(foreign)])),/WRONG_NETWORK/)
    await assert.rejects(supplement(foreign),/INVALID/)
  }
  const altered=structuredClone(handover.archive)
  altered.records.reverse()
  await assert.rejects(supplement(altered),/INVALID/)
  await assert.rejects(supplement(legacy),/OLD_BACKUP/)
  const withoutHistory=async vault=>{
    const log=await openJournal(vault,password)
    return (await log.exportReceipt(vault)).vault
  }
  await assert.rejects(supplement(await withoutHistory(empty)),/OLD_BACKUP/)
  const unrelated=await createJournal(await sdk.backupWallet(seller,password),password)
  await assert.rejects(supplement(await withoutHistory(unrelated)),/OLD_BACKUP/)
  assert.deepEqual(state.vault,originalBank)
  const unchanged=await rpc({op:'state'})
  assert(unchanged.readonly && !unchanged.upgraded && unchanged.recovery.mode==='legacy')
  const legacyPanel=showReview(unchanged)
  assert(!legacyPanel.confirmLatest.hidden && !legacyPanel.upgrade.hidden && legacyPanel.backup.disabled)
  assert(legacyPanel.recoveryText.lines.some(line=>line.includes('没有独立回执校验信息')))
  assert(legacyPanel.recoveryText.lines.some(line=>line.includes(child.txid) && line.includes('缺少完整退款单')))
  assert.deepEqual(await readArchive(local,originalBank),legacy)
  assert((await rpc({op:'upgrade',password,backup:await stage(local,handover.archive,true)})).readonly)
  const review=await rpc({op:'state'})
  assert(review.upgraded && review.recovery.mode==='handover' && review.recovery.gapCount===1)
  const newPanel=showReview(review)
  assert(!newPanel.confirmLatest.hidden && !newPanel.upgrade.hidden && newPanel.backup.disabled)
  assert.deepEqual(await readArchive(local,originalBank),legacy)
  await assert.rejects(confirm(ordinary.receipt),/UNVERIFIED/)
  await assert.rejects(confirm(handover.receipt,false),/UNVERIFIED/)
  assert.equal((await confirm(handover.receipt)).device,1)
  await lock()
  assert(!(await rpc({op:'unlock',password})).readonly)
  const migrated=await activeLog()
  assert(migrated.device()===1 && migrated.count()===2)
  assert.deepEqual(migrated.get(source(5)).result.transaction,transaction)
  assert.deepEqual(migrated.order(child).offer.result.buyerRefundShare,buyerRefundShare)
  assert(!migrated.order(child).sealed)
  assert.equal(JSON.stringify(legacy),before)
  const next=await downloadBackup(rpc,local)
  await lock()
  assert((await restore(next.archive)).readonly)
  assert.equal((await confirm(next.receipt)).device,2)
  assert.equal((await activeLog()).count(),2)
  await lock()

  // Prior-release projection with a legitimate per-export receipt. Restore
  // only the exact matching original parent and its fully signed refund.
  assert((await restore(reduced)).incomplete)
  await assert.rejects(rpc({op:'restoreWithheld',packet}),/UNVERIFIED/)
  await confirm(reducedTicket)
  const wrong=structuredClone(packet)
  wrong.refund.plan.rate++
  await assert.rejects(rpc({op:'restoreWithheld',packet:wrong}),/REFUND/)
  assert((await activeLog()).incomplete)
  assert((await rpc({op:'restoreWithheld',packet})).restored)
  await assert.rejects(rpc({op:'restoreWithheld',packet}),/INCOMPLETE/)
  const repaired=await downloadBackup(rpc,local)
  await lock()
  assert(!(await restore(repaired.archive)).incomplete)
  const reloaded=await activeLog()
  assert.deepEqual(reloaded.order(child).sealed.result,refund)
  assert.deepEqual(reloaded.get(source(5)).result.transaction,transaction)
  await lock()
  // Construct buyer histories at exact pre-handoff phases. Each scenario
  // has its own simulated store. Only assertions leave the process.
  const modes=['freezing','ack','agreed','split']
  for(const scenario of modes) {
    const log=await openJournal(repaired.archive,password)
    const rows=repaired.archive.records.slice()
    let lastHeader,bid
    const persist=async(h,item)=>{lastHeader=h;rows.push(item)}
    const details=orderDetails({op:'pair',origin,address:account},
      {source:source(6),amount:400000,rate,seller:seller.address,expectedHeight:610},log)
    await log.save({op:'attempt',origin,plan:{source:source(6)}},
      {stage:'signing',network:sdk.network,genesis:sdk.genesis,approved:details},persist)
    for(const amount of [15000,20000]) {
      const plan=sdk.cumulative(child,seller.address,amount,rate)
      const share=sdk.signPlan(buyer,plan)
      bid={plan,share,transaction:null,message:paymentMessage(buyer,log,plan,share)}
      await log.save({op:'cumulative',origin,plan},bid,persist)
    }
    if(scenario==='split') {
      const plan=sdk.proportional(child,account,4500,rate)
      const share=sdk.signPlan(buyer,plan)
      await log.save({op:'proportional',origin,plan},
        {plan,share,transaction:null,frozen:true,message:paymentMessage(buyer,log,plan,share,'split')},persist)
    } else {
      const control={op:'control',origin,plan:{source:child}}
      if(scenario==='freezing'||scenario==='ack'){
        const input=sdk.orderMessage(seller,'freeze',child,account,seller.address,
          {amount:20000,item:sdk.orderDigest([bid.plan,bid.share])})
        await log.save(control,{state:'freezing',input},persist)
        if(scenario==='ack') {
          const key=sdk.orderDigest(input)
          const message=sdk.orderMessage(buyer,'ack',child,account,seller.address,
            {amount:20000,item:sdk.orderDigest([bid.plan,bid.share]),reply:key,device:log.device()})
          await log.save(control,{state:'ack',key,message,response:{message}},persist)
        }
      } else {
        const input=sdk.orderMessage(seller,'refund-only',child,account,seller.address)
        await log.save(control,{state:'agreeing',input},persist)
        const message=sdk.orderMessage(buyer,'refund-ack',child,account,seller.address,
          {reply:sdk.orderDigest(input),device:log.device()})
        await log.save(control,{state:'agreed',key:sdk.orderDigest(input),message,response:{message}},persist)
      }
    }
    const exported=await log.exportReceipt(lastHeader,'handover')
    const saved={...exported.vault,records:rows}
    assert((await restore(saved)).readonly)
    await confirm(exported.receipt)
    const copy=await activeLog()
    assert.deepEqual(Array.from(copy.historyEntries()),Array.from(log.historyEntries()))
    assert.equal(copy.attempt(source(6)).result.stage,'signing')
    assert.equal(status(copy,child).state,scenario)
    const extra=sdk.cumulative(child,seller.address,30000,rate)
    await assert.rejects(copy.save({op:'cumulative',origin,plan:extra},
      {plan:extra},()=>assert.fail('a restored freeze must disallow further payments')),/ALREADY_SIGNED/)
    assert.equal(copy.order(child).amount,20000)
    assert.deepEqual(copy.saved(child,15000),log.saved(child,15000))
    assert.deepEqual(copy.order(child).sealed.result,refund)
    assert.deepEqual((await downloadBackup(rpc,local)).archive.records,rows)
    await lock()
  }
  console.log(JSON.stringify({passed:true,network:sdk.network,worker:process.argv[4],
    oldWalletStoppedAcrossUnlock:true,oldFileUnmodified:true,handoverVerified:true,
    noNewSignaturesOnRestore:true,originalUnsealedParentRetained:true,webReceiptDenied:true,
    wrongReceiptRejected:true,deviceGenerations:[0,1,2],wrongPacketRejected:true,
    seedOnlyRefused:true,foreignNetworkLabelsRefused:true,alteredHistoryRefused:true,
    differentOwnerRefused:true,shorterHistoryRefused:true,rejectedUpgradeKeptOriginal:true,
    exactParentAndRefundRestored:true,paymentsRestored:[15000,20000],stagesRestored:modes,
    interruptedAttemptRestored:true,simulatedChrome:true,simulatedUpgradePrompt:true,broadcasts:0}))
} finally {
  sdk.destroyWallet(buyer)
  sdk.destroyWallet(seller)
}
