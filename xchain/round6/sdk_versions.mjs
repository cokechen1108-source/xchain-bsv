// Test-only, ephemeral wallets. The historical SDK comes from the audited fifth-round commit.
// Send public addresses and signed fixture bytes to the Python harness through a private pipe.
import assert from 'node:assert/strict'
import { createInterface } from 'node:readline/promises'
import { pathToFileURL } from 'node:url'
import * as current from '../m2/sdk/sdk.mjs'
import * as xcai from '../m3/sdk.mjs'
import { verifyOriginal } from '../m4/r8/src/recovery.js'

const { pq, record } = await import(pathToFileURL(process.argv[2]).href)
assert.equal(current.network,pq.network)
assert.equal(current.genesis,pq.genesis)
const sender=pq.createWallet(), receiver=pq.createWallet(), author=record.createWallet()
const fresh=xcai.createWallet()
const addresses=[sender,author].map(w=>current.readLegacyAddress(w.address))
addresses.push(fresh.address)
const stream=createInterface({input:process.stdin,terminal:false})
try {
  for(const wallet of [sender,receiver,author]) {
    assert.throws(()=>current.lockHex(wallet.address),/旧前缀/)
    assert.equal(current.publicAddress(wallet.publicKey),current.readLegacyAddress(wallet.address))
    assert.equal(current.lockHex(current.publicAddress(wallet.publicKey)),pq.lockHex(wallet.address))
  }
  const joint=pq.jointAddress(sender.address,receiver.address)
  assert.throws(()=>current.members(joint),/旧前缀/)
  assert.equal(current.lockHex(current.readLegacyAddress(joint)),pq.lockHex(joint))
  for (const text of ['xccl','xcld']) {
    for (const own of [addresses[0],current.readLegacyAddress(joint)]) {
      const tag=text+own.slice(4,-8)
      const checksum=Buffer.from(await crypto.subtle.digest('SHA-256',Buffer.from(tag))).toString('hex').slice(0,8)
      assert.throws(()=>current.members(tag+checksum),/地址不属于当前网络/)
    }
  }
  console.log(JSON.stringify(addresses))
  const info=JSON.parse(await stream.question(''))
  const rate=137, amount=900001
  function recovery(wallet,source,step,intent,result) {
    const reference={genesis:current.genesis,role:'buyer',source,
      people:{buyer:{address:wallet.address},seller:{address:receiver.address}},listing:{price:amount},
      ids:{promise:'03'.repeat(32),...(step==='pay'?{}:{pay:'04'.repeat(32),paid:'05'.repeat(32)})}}
    const pending={step,intent,txid:result.transaction.txid}
    const before=structuredClone(result)
    verifyOriginal(reference,pending,result)
    verifyOriginal(reference,{step,intent},result)
    assert.deepEqual(before,result)
    const tx=result.transaction
    for (const changed of [
      {...tx,fee:tx.fee+1}, {...tx,hex:'01000000'+tx.hex.slice(8)}, {...tx,hex:tx.hex+'00'}
    ]) assert.throws(()=>verifyOriginal(reference,pending,{...result,transaction:changed}))
  }
  const first={...info[0],address:sender.address}
  const plan=pq.payment(first,receiver.address,amount,rate)
  const share=pq.signPlan(sender,plan), payment={plan,share,transaction:pq.combine(plan,[share])}
  recovery(sender,first,'pay',{op:'pay',source:first,to:receiver.address,amount,rate},payment)
  const expected=current.payment(info[0],current.readLegacyAddress(receiver.address),amount,rate)
  assert(current.verifyArchivedPayment(expected,share,payment.transaction))
  assert(!current.verifyShare(expected,share))
  assert.throws(()=>current.combine(expected,[share]))
  const memo={namespace:'xchain.credit',type:'fraud',ref:'05'.repeat(32),content:{evidence_hash:'06'.repeat(32)}}
  const second={...info[1],address:author.address}
  const past=record.buildRecord(author,second,memo,rate)
  recovery(author,second,'fraud',{op:'record',source:second,record:memo,rate},{transaction:past})
  const next=xcai.buildRecord(fresh,info[2],{namespace:'local.tools',type:'notice',ref:'',content:{sample:'test'}},rate)
  assert.deepEqual([payment.transaction,past,next].map(t=>t.hex.slice(0,8)),['02000000','02000000','01000000'])
  console.log(JSON.stringify({payment,past,next}))
} finally {
  stream.close()
  pq.destroyWallet(sender);pq.destroyWallet(receiver)
  record.destroyWallet(author);xcai.destroyWallet(fresh)
}
