// Compare the same authenticated archive in the same process, alternating
// old/new order. Record only elapsed times, never a wallet or an archive.
import assert from 'node:assert/strict'
import {pathToFileURL} from 'node:url'
import * as sdk from '../../m2/sdk/sdk.mjs'
import {createJournal,openJournal} from '../../pr1/wallet/journal.mjs'

const before=await import(pathToFileURL(process.argv[2]).href)
const buyer=sdk.createWallet(), seller=sdk.createWallet(), password=crypto.randomUUID()
const measure=[]
const derive=crypto.subtle.deriveKey
let deriveMs
try {
  let vault=await createJournal(await sdk.backupWallet(buyer,password),password)
  const log=await openJournal(vault,password)
  const source={address:buyer.address,value:1000000,txid:'01'.repeat(32)}
  crypto.subtle.deriveKey=async function(...args) {
    const start=performance.now()
    try {return await derive.apply(this,args)}
    finally {deriveMs=performance.now()-start}
  }
  for (const count of [64,256,1024]) {
    for(let vout=vault.count;vout<count;vout++) {
      const plan=sdk.payment({...source,vout},seller.address,10+vout,1000)
      const share=sdk.signPlan(buyer,plan)
      const result={plan,share,transaction:sdk.combine(plan,[share])}
      await log.save({op:'pay',origin:'钱包内操作',plan},result,async(header,item)=>{
        vault={...header,records:vault.records.concat(item)}
      })
    }
    const results={before:[],after:[]}
    for (let trial=0;trial<4;trial++) {
      const order=trial%2?['after','before']:['before','after']
      for (const key of order) {
        deriveMs=undefined
        const read=key==='before'?before.openJournal:openJournal
        const start=performance.now()
        const opened=await read(vault,password)
        const ms=performance.now()-start
        assert.ok(deriveMs>0 && deriveMs<=ms)
        assert.deepEqual(opened.list(),log.list())
        results[key].push({ms:Math.round(ms),keyMs:Math.round(deriveMs),otherMs:Math.round(ms-deriveMs)})
      }
    }
    measure.push({count,...results})
  }
  const altered=vault.records.slice()
  altered[1]=altered[1].replace(/^./,v=>v==='A'?'B':'A')
  await assert.rejects(openJournal({...vault,records:altered},password))
  const swap=vault.records.slice()
  ;[swap[127],swap[128]]=[swap[128],swap[127]]
  await assert.rejects(openJournal({...vault,records:swap},password))
  await assert.rejects(openJournal({...vault,records:vault.records.slice(0,-1),count:1023},password))
  await assert.rejects(openJournal(vault,crypto.randomUUID()))
  console.log(JSON.stringify({passed:true,baseline:'b7349a8',node:process.version,measure,
    rejected:['tamper','swap','truncate','wrong-password']}))
} finally {
  crypto.subtle.deriveKey=derive
  sdk.destroyWallet(buyer)
  sdk.destroyWallet(seller)
}
