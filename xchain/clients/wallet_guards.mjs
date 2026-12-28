// Exercise quote boundaries and offline transfer guards with generated test inputs only.
import {createRequire} from 'node:module'
import {resolve, dirname, join} from 'node:path'
import {fileURLToPath} from 'node:url'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
const root=dirname(fileURLToPath(import.meta.url)),modules=resolve(process.argv[2])
const require=createRequire(import.meta.url)
const origins=['http://127.0.0.1:39466','http://127.0.0.1:39467']
const genesis='552d10b5d9eb6af3dd4516f072608cf1c089cca886ad27dd7b55e6c3aa7ed976'
const code=await require(join(modules,'esbuild')).build({
  stdin:{contents:"export * from './protocol/offer.ts'; export * from './vault.ts'; export * from './payment.ts'",
    resolveDir:join(root,'xchain-wallet'),loader:'ts'},format:'esm',bundle:true,write:false,
  target:'node20',platform:'browser',nodePaths:[modules],
  define:{GENESIS:JSON.stringify(genesis),ORIGINS:JSON.stringify(origins),MODE:JSON.stringify('隔离节点')}
})
const v=await import('data:text/javascript;base64,'+Buffer.from(code.outputFiles[0].contents).toString('base64'))
const reject=(label,fn)=>{assert.throws(fn);console.log('PASS rejects',label)}
const base={amount:10000,payouts:[5000,5000],fee:1000}
v.checkPrice(base)
v.checkPrice({...base,amount:100000000,payouts:[99990000,10000]})
for(const [label,changes] of Object.entries({
  minimum:{amount:9999,payouts:[5000,4999]},maximum:{amount:100000001,payouts:[99990001,10000]},
  fractional:{payouts:[5000.5,4999.5]},negative:{payouts:[10001,-1]},zero:{payouts:[10000,0]},
  format:{payouts:['5000','5000']},count:{payouts:[5000,4999,1]},sum:{payouts:[5000,4999]},
  platform:{payouts:[4999,5001]},fee:{fee:999}
}))reject(label,()=>v.checkPrice({...base,...changes}))
const a=v.newAccount(),dest=v.newAccount()
const hash=x=>createHash('sha256').update(x).digest('hex')
const payload=v.accountSummary(a).address.slice(5,69)
const previous='0200000001'+'0'.repeat(64)+'ffffffff0151ffffffff01'+'1027000000000000'+'2320'+payload+'755100000000'
const q={previous,index:0,value:9000,expiry:500,recipient:v.accountSummary(dest).address}
const out=v.review(a,q)
assert.equal(out.source,Buffer.from(hash(Buffer.from(hash(Buffer.from(previous,'hex')),'hex')),'hex').reverse().toString('hex')+':0')
assert.equal(out.available,10000)
assert.equal(out.change,0)
assert.equal(v.review(a,{...q,value:1}).change,8999)
for(const [label,changes] of Object.entries({
  foreign:{recipient:'xcl1:'+q.recipient.slice(5)},checksum:{recipient:q.recipient.slice(0,-1)+(q.recipient.endsWith('f')?'e':'f')},
  trailing:{previous:previous+'00'},truncated:{previous:previous.slice(0,-2)},
  owner:{previous:previous.replace(payload,v.accountSummary(dest).address.slice(5,69))},
  index:{index:1},overspend:{value:9001},nothing:{value:0},unsafe:{value:1.1},
  expired:{expiry:0},range:{expiry:2**32}
}))reject(label,()=>v.review(a,{...q,...changes}))
a.payments.set(out.source,'0'.repeat(64))
reject('duplicate source',()=>v.review(a,q))
v.wipe(a);v.wipe(dest)
console.log('PASS offline payment and variable price guards')
