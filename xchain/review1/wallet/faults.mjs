// Interrupt the production order writer between durable entries, outside Chrome.
// No network or actual profile. The node response below is a fixed local fixture.
import assert from 'node:assert/strict'
import * as sdk from '../../m2/sdk/sdk.mjs'
import {createJournal,openJournal} from '../../pr1/wallet/journal.mjs'
import {orderDetails,reserve,resume,sealRefund} from '../../pr1/wallet/orders.mjs'

const buyer=sdk.createWallet(), seller=sdk.createWallet(), password=crypto.randomUUID()
const source={txid:'33'.repeat(32),vout:0,address:buyer.address,value:1000000}
const guardToken=crypto.randomUUID().replaceAll('-','').repeat(2)
globalThis.chrome={runtime:{id:'a'.repeat(32)},storage:{session:{get:async()=>({guardToken})}}}
globalThis.fetch=async (_,req)=>({ok:true,json:async()=>({
  network:sdk.network,genesis:sdk.genesis,nonce:JSON.parse(req.body).nonce,
  source:{...source,confirmations:1,coinbase:false,tip:600,script:sdk.lockHex(source.address)}
})})
try {
  let disk=await createJournal(await sdk.backupWallet(buyer,password),password)
  let log=await openJournal(disk,password), failAt=2
  const save=(details,result)=>log.save(details,result,async(header,record)=>{
    if(header.count===failAt)throw Error('simulated storage failure')
    disk={...header,records:[...disk.records,record]}
  })
  const d=orderDetails({op:'pair',origin:'钱包内操作',address:buyer.address},
    {source,seller:seller.address,amount:200000,rate:1000,expectedHeight:601},log)
  await assert.rejects(reserve(d,buyer,log,save),/simulated storage failure/)
  assert.equal(disk.count,1)
  const original=log.get(source).result.transaction
  log=await openJournal(disk,password)
  failAt=3
  const request=await resume(log.get(source),buyer,log,save)
  assert.equal(request.refundPlan.source.txid,original.txid)
  assert(!JSON.stringify(request).includes(original.hex))
  assert.deepEqual(await resume(log.get(source),buyer,log,save),request)
  const plan=request.refundPlan
  const shares=[request.buyerRefundShare,sdk.signPlan(seller,plan)]
  const reply={plan,shares,transaction:sdk.combine(plan,shares)}
  await assert.rejects(sealRefund(reply,buyer,log,save),/simulated storage failure/)
  assert.equal(disk.count,2)
  log=await openJournal(disk,password)
  assert.deepEqual(await resume(log.get(source),buyer,log,save),request)
  failAt=0
  const finished=await sealRefund(reply,buyer,log,save)
  assert.deepEqual(finished.transaction,original)
  assert.equal(disk.count,3)
  assert(!JSON.stringify(disk).includes(original.hex))
  log=await openJournal(disk,password)
  assert.deepEqual(await resume(log.get(source),buyer,log,save),finished)
  await assert.rejects(sealRefund(reply,buyer,log,save),/REFUND/)
  assert.deepEqual(await resume(log.get(source),buyer,log,save),finished)
  console.log(JSON.stringify({pass:true,storage:'injected failures',node:'fixture',
    parentPersistedBeforeOffer:true,failedSealWithheldParent:true,originalBytesEqual:true,
    reopens:3,duplicateSealRejected:true,broadcasts:0}))
} finally {
  sdk.destroyWallet(buyer)
  sdk.destroyWallet(seller)
}
