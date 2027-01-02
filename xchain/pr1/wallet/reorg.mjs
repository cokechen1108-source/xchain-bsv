// Local reorg test peer. Read synthetic inputs from a private pipe only.
// The parent uses guard.lookup on the independent node for each funding output.
import { createInterface } from 'node:readline'
import * as sdk from '../../m2/sdk/sdk.mjs'
import * as xcai from '../../m3/sdk.mjs'
import { createJournal, openJournal, verifyInput } from './journal.mjs'

let account,author,password,vault,journal
async function restore() {
  if(account) sdk.destroyWallet(account)
  if(author) xcai.destroyWallet(author)
  journal=await openJournal(vault,password)
  account=await sdk.restoreWallet(journal.seedVault,password)
  author=await xcai.restoreWallet(journal.seedVault,password)
  return {address:account.address,count:journal.count()}
}
async function request(r) {
  const {op,source,utxo,record,rate}=r
  if(op==='init') {
    // Test fixture only. The caller creates a fresh synthetic SDK account.
    if(vault) throw Error('ALREADY_INITIALIZED')
    password=r.password
    vault=await createJournal(r.backup,password)
    return {address:(await restore()).address}
  }
  if(op==='restore')return restore()
  if(source.address!==account.address) throw Error('OWNER')
  const signed=!!journal.get(source)
  if(op==='check') {
    if(utxo===null)return {status:'SPENT',signed}
    verifyInput(source,utxo)
    return {status:signed?'SIGNED':'AVAILABLE',signed}
  }
  verifyInput(source,utxo)
  if(signed)throw Error('ALREADY_SIGNED')
  let result
  if(op==='pay') {
    const plan=sdk.payment(source,r.to,r.amount,rate)
    const share=sdk.signPlan(account,plan)
    result={plan,share,transaction:sdk.combine(plan,[share])}
  } else if(op==='record') result={transaction:xcai.buildRecord(author,source,record,rate)}
  else throw Error('INVALID')
  await journal.save({op,origin:'reorg-test',plan:{source}},result,async (v,item)=>{
    vault={...v,records:[...(vault.records??[]),item]}
  })
  return result
}

try {
  for await(const line of createInterface({input:process.stdin,crlfDelay:Infinity})) {
    const result=await request(JSON.parse(line))
    process.stdout.write(JSON.stringify(result)+'\n')
  }
} finally {
  if(account)sdk.destroyWallet(account)
  if(author)xcai.destroyWallet(author)
}
