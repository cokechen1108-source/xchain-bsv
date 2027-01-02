// Built for a disposable extension origin only. No web messages, node RPC or broadcast.
import * as sdk from '../../m2/sdk/sdk.mjs'
import { createJournal, openJournal } from '../../pr1/wallet/journal.mjs'
import { activate } from '../../pr1/wallet/checkpoint.mjs'
import { append, stage, readArchive } from '../../pr1/wallet/storage.mjs'

function check(ok) { if(!ok)throw Error('Capacity test failed') }
const total=document.body.hasAttribute('data-smoke')?10:5001
const mark=stage=>{document.body.dataset.stage=stage}
const elapsed=t=>Math.round(performance.now()-t)
const input=(address,i)=>({address,txid:i.toString(16).padStart(64,'0'),vout:0,value:1000000})
const details=(address,plan)=>({origin:'http://127.0.0.1:39566',op:'pay',address,plan,
    quote:sdk.quote(plan),hasShare:false,owners:[address],locks:[],confirmations:1})

async function signAll(local,password) {
  check(await local.getBytesInUse(null)===0)
  const sender=sdk.createWallet(),receiver=sdk.createWallet()
  const expected=[]
  let maxRow=0,totalRowBytes=0
  try {
    const fresh=await createJournal(await sdk.backupWallet(sender,password),password)
    const vault=await stage(local,fresh)
    const {bank}=vault
    const log=await openJournal(fresh,password)
    const checkpoint=await activate(local,vault,fresh,sender,true)
    const start=performance.now()
    for(let i=1;i<=total;i++) {
      const source=input(sender.address,i)
      check(!log.get(source))
      const plan=sdk.payment(source,receiver.address,10000+i,137)
      const detail=details(sender.address,plan)
      const share=sdk.signPlan(sender,plan)
      // combine verifies the actual ML-DSA-44 signature before producing raw bytes.
      const transaction=sdk.combine(plan,[share])
      await log.save(detail,{plan,share,transaction},async (header,item)=>{
        check(header.count===i)
        await append(checkpoint,bank,header,item)
        totalRowBytes+=item.length
        maxRow=Math.max(maxRow,item.length)
      })
      expected.push(transaction.txid)
      if(i%500===0)document.body.dataset.progress=String(i)
    }
    check(log.count()===total && new Set(expected).size===total)
    return {expected,signMs:elapsed(start),totalRowBytes,maxRow}
  } finally {sdk.destroyWallet(sender);sdk.destroyWallet(receiver)}
}

async function exportBackup(local) {
  const {vault}=await local.get('vault')
  const archive=await readArchive(local,vault)
  check(archive.count===total && archive.records.length===total)
  const backup=JSON.stringify(archive)
  check(!backup.includes(archive.network+':') && !backup.includes('signature') &&
        !backup.includes('xcft1:') && !backup.includes(input('',1).txid))
  return backup
}

function memoryStore() {
  const data=new Map()
  return {
    getBytesInUse:async()=>{check(data.size===0);return 0},
    get:async keys=>Object.fromEntries([keys].flat().map(k=>[k,data.get(k)])),
    set:async values=>{for(const [key,value] of Object.entries(values))data.set(key,value)},
    remove:async keys=>{for(const k of keys)data.delete(k)}
  }
}

async function importThroughWallet(backup,password) {
  mark('select-file')
  const el=id=>document.getElementById(id)
  check(await chrome.storage.local.getBytesInUse(null)===0)
  const transfer=new DataTransfer()
  transfer.items.add(new File([backup],'capacity.json',{type:'application/json'}))
  el('restore').click()
  el('file').files=transfer.files
  el('password').value=password
  el('enter').click()
  mark('restore-form')
  while(el('enter').disabled)await new Promise(resolve=>setTimeout(resolve,50))
  check(!el('dashboard').hidden && !el('password').value)
  check(!el('readonly').hidden && el('payments').hidden)
  const blocked=await chrome.runtime.sendMessage({op:'backup'})
  check(!blocked.ok && blocked.code==='UNVERIFIED')
  el('serial').value=String(total)
  el('acknowledged').checked=true
  el('enable').click()
  while(el('enable').disabled)await new Promise(resolve=>setTimeout(resolve,50))
  check(el('readonly').hidden && !el('payments').hidden)
  mark('read-restored')
  const current=await chrome.runtime.sendMessage({op:'backup'})
  check(current.ok && current.result.vault.count===total)
  const restored=await readArchive(chrome.storage.local,current.result.vault)
  // chrome.storage can sort object keys. Compare every field and every
  // ciphertext in transaction order without depending on property order.
  mark('compare-backup')
  const expected=JSON.parse(backup)
  check(Object.keys(restored).sort().join()===Object.keys(expected).sort().join())
  for(const k of Object.keys(expected)) {
    if(k==='records')check(restored[k].length===total&&expected[k].every((v,i)=>v===restored[k][i]))
    else check(restored[k]===expected[k])
  }
  return restored
}

async function run() {
  mark('sign')
  const throughForm=!!document.getElementById('dashboard')
  const local=throughForm?memoryStore():chrome.storage.local,password=crypto.randomUUID()
  const {expected,...stats}=await signAll(local,password)
  mark('export')
  if(!throughForm)stats.localBytes=await local.getBytesInUse(null)
  const backup=await exportBackup(local)
  stats.archiveBytes=new TextEncoder().encode(backup).length
  const start=performance.now()
  const target=memoryStore()
  const archive=throughForm ? await importThroughWallet(backup,password) :
      await readArchive(target,await stage(target,JSON.parse(backup)))
  if(throughForm) {
    stats.localBytes=await chrome.storage.local.getBytesInUse(null)
    stats.identicalHeaderPropertyOrder=Object.keys(archive).join()===Object.keys(JSON.parse(backup)).join()
    stats.identicalHeaderFieldsAndOrderedCiphertexts=true
  }
  mark('open-journal')
  const log=await openJournal(archive,password)
  const restored=await sdk.restoreWallet(log.seedVault,password)
  stats.restoreMs=elapsed(start)
  let duplicateBlocked=0,exactTxids=0,workerRefused=0
  mark('verify-and-reject-duplicate')
  try {
    check(log.count()===total)
    for(let i=1;i<=total;i++) {
      const entry=log.get(input(restored.address,i))
      check(entry && entry.source.address===restored.address)
      const {plan,share,transaction}=entry.result
      check(transaction.txid===expected[i-1] && sdk.combine(plan,[share]).hex===transaction.hex)
      exactTxids++
      if(throughForm) {
        const request={op:'pay',network:sdk.network,id:crypto.randomUUID(),
          source:plan.source,to:plan.outputs[0].address,amount:plan.outputs[0].value,rate:plan.rate}
        const reply=await chrome.runtime.sendMessage({op:'request',request})
        check(!reply.ok && reply.code==='ALREADY_SIGNED' && !reply.result)
        workerRefused++
      }
      try {
        await log.save(entry.details,entry.result,()=>{throw Error('duplicate write')})
        throw Error('duplicate allowed')
      } catch(e) {check(e.message==='ALREADY_SIGNED');duplicateBlocked++}
    }
  } finally {sdk.destroyWallet(restored)}
  return {...stats,network:sdk.network,genesis:sdk.genesis,signed:total,verifiedAfterRestore:exactTxids,
    duplicateBlocked,workerRefused,signature:'ML-DSA-44',storage:'Chrome extension storage.local',
    restoredInto:throughForm?'wallet.html File input':'independent in-memory store',
    signedInto:throughForm?'independent in-memory store':'Chrome extension storage.local',
    inputs:'synthetic',broadcasts:0,passed:true}
}
run().then(result=>{document.body.dataset.result=JSON.stringify(result)})
  .catch(()=>{document.body.dataset.error='failed'})
