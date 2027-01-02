// Offline file integrity regression. Only disposable synthetic material.
import assert from 'node:assert/strict'
import {createHash, randomBytes} from 'node:crypto'
import {fileProgress} from './src/file-progress.js'
import {encrypt,decrypt,identity,hex,preflight,wrap} from './src/transfer.js'
import {seal,open as restoreVault} from './src/vault.js'

const h=x=>createHash('sha256').update(x).digest('hex')
const buyer=identity(), other=identity()
const source=randomBytes(4*1024*1024+37)
const progress=fileProgress(()=>{})
const {packet,secret,meta}=await encrypt(new Blob([source]),progress)
assert.equal(meta.hash,h(source))
assert.equal(packet.size,source.length+32)
const state={
  ids:{catalog:h('catalog'),promise:h('promise'),pay:h('payment'),paid:h('paid'),deliver:h('delivered')},
  people:{buyer:{address:'a',public:hex(buyer.publicKey),identity:h('buyer')},seller:{address:'b'}},
  listing:{...meta,buyer:'a',recipient:h('buyer')}
}
const changed=new Uint8Array(await packet.arrayBuffer())
changed[changed.length-1]^=1
const bad=new Blob([changed])
await preflight(meta,packet)
await assert.rejects(preflight(meta,bad))
await assert.rejects(preflight(meta,packet.slice(0,-1)))
await assert.rejects(wrap({...state,ids:{...state.ids,paid:null}},secret))
await assert.rejects(wrap({...state,listing:{...state.listing,recipient:h('other')}},secret))
state.wrap=await wrap(state,secret)
secret.fill(0)
const open=(s,key,p)=>decrypt(s,key,p,progress)
await assert.rejects(open(state,other.secretKey,packet))
await assert.rejects(open(state,buyer.secretKey,bad))
await assert.rejects(open({...state,ids:{...state.ids,pay:h('different payment')}},buyer.secretKey,packet))
await assert.rejects(open({...state,listing:{...state.listing,hash:h('different file')}},buyer.secretKey,packet))
await assert.rejects(open({...state,wrap:{...state.wrap,cipher:'00'.repeat(48)}},buyer.secretKey,packet))
const restored=await open(state,buyer.secretKey,packet)
assert.equal(h(new Uint8Array(await restored.arrayBuffer())),h(source))
await assert.rejects(encrypt(new Blob([])))
buyer.secretKey.fill(0)
other.secretKey.fill(0)
const context={context:['lab',h('order'),h('genesis'),'buyer'],anchor:[h('catalog'),h('payment'),null]}
const temporary=new Uint8Array(randomBytes(32))
const sealed=await seal(context,temporary)
assert(!sealed.key.extractable)
await assert.rejects(crypto.subtle.exportKey('raw',sealed.key))
const delivered={...context,anchor:[h('catalog'),h('payment'),h('delivery')]}
assert.deepEqual(await restoreVault(sealed,delivered),temporary)
await assert.rejects(restoreVault(sealed,{...delivered,context:['other']}))
await assert.rejects(restoreVault(sealed,{...delivered,anchor:[h('catalog'),null,null]}))
await assert.rejects(restoreVault(sealed,{...delivered,anchor:[h('catalog'),h('new-payment'),null]}))
const forged={...sealed,bind:{...context,anchor:[h('catalog'),null,null]}}
await assert.rejects(restoreVault(forged,delivered))
new Uint8Array(sealed.cipher)[1]^=1
await assert.rejects(restoreVault(sealed,delivered))
temporary.fill(0)
console.log(JSON.stringify({passed:true,negative:10,vault_rejections:6,bytes:source.length,cipherBytes:packet.size,
  blocks:2,sha256:meta.hash,matching:true}))
