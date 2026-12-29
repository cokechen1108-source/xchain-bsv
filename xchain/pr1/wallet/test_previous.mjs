// Build the historical writer from the reviewed third-round source. This
// test never uses an existing wallet or exports a secret or transaction.
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'
import * as sdk from '../../m2/sdk/sdk.mjs'
import { openJournal } from './journal.mjs'
import { stage, readArchive } from './storage.mjs'

const previous=await import(pathToFileURL(process.argv[2]).href)
const owner=sdk.createWallet(), receiver=sdk.createWallet()
const password=crypto.randomUUID()
let restored
try {
  const seed=await sdk.backupWallet(owner,password)
  const old=await previous.openJournal(seed,password)
  const source={address:owner.address,txid:'0b'.repeat(32),vout:0,value:1000000}
  const plan=sdk.payment(source,receiver.address,10000,137)
  const share=sdk.signPlan(owner,plan)
  const result={plan,share,transaction:sdk.combine(plan,[share])}
  const details={origin:'http://127.0.0.1:39567',op:'pay',plan}
  let archive
  await old.save(details,result,async(header,item)=>{archive={...header,records:[item]}})
  assert.equal(archive.version,3)
  const memory=new Map()
  const local={
    get:async keys=>Object.fromEntries([keys].flat().map(k=>[k,memory.get(k)])),
    set:async values=>{for(const [k,v] of Object.entries(values))memory.set(k,v)}
  }
  const loaded=await readArchive(local,await stage(local,archive))
  const history=await openJournal(loaded,password)
  restored=await sdk.restoreWallet(history.seedVault,password)
  assert.equal(restored.address,owner.address)
  assert.equal(history.count(),1)
  assert.deepEqual(history.get(source).result,result)
  assert(sdk.verifyShare(plan,history.get(source).result.share))
  await assert.rejects(history.save(details,result,async()=>assert.fail('duplicate persisted')),
                       /ALREADY_SIGNED/)
  console.log(JSON.stringify({passed:true,network:sdk.network,version:archive.version,
    entries:history.count(),sameAddress:true,sameResult:true,signatureVerified:true,
    duplicateRejected:true,broadcasts:0}))
} finally {
  sdk.destroyWallet(owner)
  sdk.destroyWallet(receiver)
  if(restored)sdk.destroyWallet(restored)
}
