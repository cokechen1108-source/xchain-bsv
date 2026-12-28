// Exercise only synthetic fixtures and local extension modules. Nothing is broadcast.
import {createRequire} from 'node:module'
import {resolve, dirname, join} from 'node:path'
import {fileURLToPath} from 'node:url'
import assert from 'node:assert/strict'
import {createHash,randomBytes} from 'node:crypto'
const require=createRequire(import.meta.url)
const root=dirname(fileURLToPath(import.meta.url))
const modules=resolve(process.argv[2])
const genesis='552d10b5d9eb6af3dd4516f072608cf1c089cca886ad27dd7b55e6c3aa7ed976'
const origins=['http://127.0.0.1:39466','http://127.0.0.1:39467']
const code=await require(join(modules,'esbuild')).build({
  stdin:{contents:"export * from './protocol/offer.ts'; export * from './protocol/check.ts'; export * from './core.ts'",
    resolveDir:join(root,'xchain-wallet'),loader:'ts'},format:'esm',bundle:true,write:false,
  target:'node20',platform:'browser',nodePaths:[modules],
  define:{GENESIS:JSON.stringify(genesis),ORIGINS:JSON.stringify(origins)}
})
const lib=await import('data:text/javascript;base64,'+Buffer.from(code.outputFiles[0].contents).toString('base64'))
const h=data=>createHash('sha256').update(data).digest()
const hx=data=>data.toString('hex')
const bytes=(s)=>Buffer.from(s,'hex')
const rnd=()=>randomBytes(32)
const toN=(n,len=4)=>{const b=Buffer.alloc(len);b.writeUIntLE(n,0,Math.min(len,6));return b}
const out=(n,r)=>Buffer.concat([toN(n,8),bytes('2320'),h(r),bytes('7551')])
const pub=()=>lib.publicKey(rnd())
const seed=rnd()
const q={action:'lock',network:'xchain-local-v2',genesis,order:hx(rnd()),fileHash:hx(rnd()),packageHash:hx(rnd()),
  secretHash:hx(rnd()),sellerKey:pub(),buyerKey:pub(),payeeKey:lib.publicKey(seed),platformKey:pub(),
  fee:1000,amount:100000,payouts:[70000,30000],sourceTxid:hx(rnd()),sourceIndex:0,sourceValue:5000000000,mode:0,expiry:0}
q.publicKey=q.buyerKey
const sign=action=>lib.signMessage(seed,lib.approval({...q,action}))
q.listingApproval=sign('publish')
q.orderApproval=sign('authorize')
seed.fill(0)
const claimant=h(bytes(q.sellerKey))
const payee=h(bytes(q.payeeKey))
const buyer=h(bytes(q.buyerKey))
const basic=Buffer.concat([bytes('01'),buyer])
q.redeem=hx(basic)
const order=Buffer.concat([bytes('02'+q.order),buyer,claimant,h(bytes(q.platformKey)),bytes(q.secretHash),
  toN(70000,8),toN(30000,8),toN(1000,8),bytes(q.fileHash+q.packageHash),payee])
const raw=Buffer.concat([toN(2),bytes('01'),bytes(q.sourceTxid).reverse(),bytes('0000000000ffffffff03'),
  out(101000,order),out(4999898000,basic),bytes('000000000000000007006a040000000000000000')])
q.rawUnsigned=hx(raw)
q.digest=hx(Buffer.concat([Buffer.from('XCHAIN-xchain-local-v2-tx\0'),h(raw),toN(0),toN(5000000000,8),h(basic),bytes('00')]))
const good={origin:origins[1],frameId:0,tab:{id:1},url:origins[1]+'/',documentLifecycle:'active'}
assert.equal(lib.fromSender(good),origins[1])
const test=(quote,origin=origins[1])=>lib.validate(quote,origin,q.publicKey)
assert.equal(hx(Buffer.from(test(q).msg)),q.digest)
const wrong=String('0').repeat(64)
const fail=(id,fn)=>{assert.throws(fn);console.log('REJECT',id)}
fail('unapproved-origin',()=>lib.fromSender({...good,origin:'http://127.0.0.1:4178',url:'http://127.0.0.1:4178/'}))
fail('subframe',()=>lib.fromSender({...good,frameId:1}))
fail('wrong-role',()=>test(q,origins[0]))
for (const [name,changes] of Object.entries({
  'wrong-network':{network:'xctest2'}, 'wrong-genesis':{genesis:wrong},
  'altered-fee':{fee:1001}, 'reordered-payouts':{payouts:[30000,70000]},
  'redirect-payee':{payeeKey:pub()}, 'claimant-as-payee':{payeeKey:q.sellerKey},
  'altered-order':{order:wrong}, 'altered-file':{fileHash:wrong}, 'altered-package':{packageHash:wrong},
  'altered-wire':{rawUnsigned:q.rawUnsigned+'00'}, 'altered-message':{digest:q.digest+'00'},
  'wrong-lock-expiry':{expiry:20}, 'wrong-redeem':{redeem:'01'+wrong},
  'missing-approval':{orderApproval:''}, 'confused-approval':{listingApproval:q.orderApproval}
}))fail(name,()=>test({...q,...changes}))
console.log('PASS synthetic lock and extension rejection cases')
