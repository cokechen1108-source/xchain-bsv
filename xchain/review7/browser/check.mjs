// In-memory synthetic keys only. Historical journal reader is an optional local control.
import assert from 'node:assert/strict'
import {pathToFileURL} from 'node:url'
import * as sdk from '../../m2/sdk/sdk.mjs'
import {createJournal,openJournal} from '../../pr1/wallet/journal.mjs'

const buyer=sdk.createWallet(), seller=sdk.createWallet()
try {
  const source={txid:'01'.repeat(32),vout:0,address:buyer.address,value:1000000}
  const to=seller.address, rate=1000
  const pay=(amount,coin=source)=>sdk.payment(coin,to,amount,rate)
  const fee=sdk.quote(pay(10)).fee
  for(let d=1;d<10;d++) {
    assert.throws(()=>pay(d),/DUST/)
    assert.throws(()=>pay(source.value-fee-d),/DUST/)
  }
  assert.equal(pay(10).outputs[0].value,10)
  assert.equal(pay(source.value-fee-10).outputs[1].value,10)
  const joint={...source,address:sdk.jointAddress(buyer.address,to)}
  const plans=[pay(10),sdk.refund(joint,buyer.address,rate,508),
               sdk.cumulative(joint,to,1000,rate),sdk.release(joint,to,rate),sdk.split(joint,rate)]
  for(const plan of plans) {
    assert.throws(()=>sdk.signPlan(buyer,{...plan,version:2}))
    assert.throws(()=>sdk.signPlan(buyer,plan,2))
    const share=sdk.signPlan(buyer,plan)
    const shares=plan.source.address===buyer.address
      ? [share] : [share,sdk.signPlan(seller,plan)]
    assert.equal(sdk.combine(plan,shares).hex.slice(0,8),'01000000')
  }
  const password=crypto.randomUUID()
  let disk=await createJournal(await sdk.backupWallet(buyer,password),password)
  const log=await openJournal(disk,password)
  // Build a linked history spanning several batches. Do not write the archive to disk.
  for(let n=0;n<64;n++) {
    const plan=pay(10+n,{...source,vout:n})
    const share=sdk.signPlan(buyer,plan)
    const result={plan,share,transaction:sdk.combine(plan,[share])}
    await log.save({op:'pay',origin:'钱包内操作',plan},result,async (header,item)=>{
      disk={...header,records:disk.records.concat(item)}
    })
  }
  for(const n of [0,3,4,32,63]) {
    const copy=structuredClone(disk)
    copy.records[n]=copy.records[n===0 ? 1 : n-1]
    await assert.rejects(openJournal(copy,password))
  }
  const swapped=structuredClone(disk)
  ;[swapped.records[3],swapped.records[4]]=[swapped.records[4],swapped.records[3]]
  await assert.rejects(openJournal(swapped,password))
  await assert.rejects(openJournal({...disk,count:63,records:disk.records.slice(0,-1)},password))
  await assert.rejects(openJournal(disk,crypto.randomUUID()))
  const baseline=process.argv[2] && (await import(pathToFileURL(process.argv[2]).href)).openJournal
  const timings={current:[],baseline:[]}
  async function measure(name,reader) {
    const start=performance.now()
    const opened=await reader(disk,password)
    timings[name].push(Math.round(performance.now()-start))
    assert.equal(opened.count(),64)
    assert.deepEqual(opened.list(),log.list())
  }
  for(let n=0;n<4;n++){
    if(baseline && n%2===0)await measure('baseline',baseline)
    await measure('current',openJournal)
    if(baseline && n%2===1)await measure('baseline',baseline)
  }
  console.log(JSON.stringify({passed:true,test:'JavaScript SDK and journal',runtime:process.version,
    recipientAndChangeRejected:[1,2,3,4,5,6,7,8,9],accepted:10,rate,fee,wire:1,
    versionTwoRefused:['pay','refund','cumulative','release','split'],extraArgumentRefused:true,
    historyCount:64,overwrittenRecordRefused:[0,3,4,32,63],swappedAcrossBatchRefused:true,
    truncatedRefused:true,wrongPasswordRefused:true,allRowsCompared:true,unlockMs:timings},null,2))
} finally {
  sdk.destroyWallet(buyer)
  sdk.destroyWallet(seller)
}
