// True sixth-round v3 credentials exist only in memory. No backup, secret
// or key passes over the pipe. Only public addresses and one signed wire do.
import assert from 'node:assert/strict'
import { createInterface } from 'node:readline/promises'
import { pathToFileURL } from 'node:url'
import * as current from '../m2/sdk/sdk.mjs'
import * as now from '../m3/sdk.mjs'
import { openJournal } from '../pr1/wallet/journal.mjs'
import { stage, readArchive, discard } from '../pr1/wallet/storage.mjs'

const old = await import(pathToFileURL(process.argv[2]).href)
assert.equal(old.network, 'xchain-pq-fast-v3')
assert.equal(current.network, 'xchain-pq-fast-v4')
assert.notEqual(old.genesis, current.genesis)
const sender = old.createWallet(), receiver = old.createWallet()
const author = old.record.createWallet()
const input = createInterface({input:process.stdin, terminal:false})
try {
  const joint = old.jointAddress(sender.address, receiver.address)
  for (const addr of [sender.address, receiver.address, joint]) {
    assert.deepEqual(current.members(addr), old.members(addr))
    assert.equal(current.lockHex(addr), old.lockHex(addr))
  }
  console.log(JSON.stringify([sender.address, receiver.address, joint]))
  const source = JSON.parse(await input.question(''))
  const plan = old.payment(source, receiver.address, 900001, 137)
  const payment = current.payment(source, receiver.address, 900001, 137)
  assert.deepEqual({...plan, network:current.network}, payment)
  const share = old.signPlan(sender, plan)
  const result = {plan, share, transaction:old.combine(plan, [share])}
  assert.equal(result.transaction.hex.slice(0,8),'01000000')
  assert(old.verifyShare(plan, share))
  assert(!current.verifyShare(payment, share))
  const origin = 'http://127.0.0.1:39567'
  const proof = old.signMessage(sender, origin, 'network test')
  assert(old.verifyMessage(origin, 'network test', proof))
  assert(!current.verifyMessage(origin, 'network test', proof))
  const recordSource = {...source, txid:'02'.repeat(32), address:author.address}
  const record = old.record.buildRecord(author, recordSource,
    {namespace:'local.tools', type:'notice', ref:'', content:{sample:'test'}}, 137)
  assert(old.record.verifyRecord(recordSource, record.envelope))
  assert(!now.verifyRecord(recordSource, record.envelope))

  const password = crypto.randomUUID()
  const vault = await old.backupWallet(sender, password)
  const log = await old.openJournal(await old.createJournal(vault, password), password)
  let archive
  await log.save({origin, op:'pay', plan}, result,
    async (header,item) => { archive = {...header, records:[item]} })
  assert.equal(archive.version,3)
  assert.deepEqual((await old.openJournal(archive, password)).get(source).result, result)
  const bank = new Map()
  const local = {
    get:async names=>Object.fromEntries([names].flat().map(k=>[k,bank.get(k)])),
    set:async entries=>Object.entries(entries).forEach(([k,v])=>bank.set(k,v)),
    remove:async keys=>keys.forEach(k=>bank.delete(k))
  }
  const header = await stage(local, archive)
  const loaded = await readArchive(local, header)
  await assert.rejects(openJournal(loaded, password), /^Error: INVALID$/)
  await discard(local, header)
  assert.equal(bank.size,0)
  await assert.rejects(current.restoreWallet(vault, password), /备份网络或版本不符/)
  console.log(JSON.stringify({
    wire:result.transaction.hex, oldNetwork:old.network, oldGenesis:old.genesis,
    currentNetwork:current.network, currentGenesis:current.genesis,
    oldAddressPaymentPlanAccepted:true, sameLocks:true, sameNetworkControlsPassed:true,
    oldTxShareRejected:true, oldWebProofRejected:true, oldXcaiRejected:true,
    backupVersion:archive.version, signedRows:archive.count,
    stagingSucceeded:true, journalOpenRejected:'INVALID', installed:false, stagingCleared:true
  }))
} finally {
  input.close()
  old.destroyWallet(sender)
  old.destroyWallet(receiver)
  old.record.destroyWallet(author)
}
