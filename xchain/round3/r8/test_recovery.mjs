// Synthetic offline transactions only. No network or wallet storage.
import assert from 'node:assert/strict'
import * as pq from '../../m2/sdk/sdk.mjs'
import * as credit from '../../m3/sdk.mjs'
import { verifyOriginal } from '../../m4/r8/src/recovery.js'

const buyer=pq.createWallet(),seller=pq.createWallet(),author=credit.createWallet()
const source={txid:'01'.repeat(32),vout:0,value:90000000,address:buyer.address}
const state={genesis:pq.genesis,role:'buyer',source,
  people:{buyer:{address:buyer.address},seller:{address:seller.address}},
  listing:{price:900001,hash:'02'.repeat(32)},ids:{promise:'03'.repeat(32)}}
const intent={op:'pay',source,to:seller.address,amount:state.listing.price,rate:137}
const plan=pq.payment(source,intent.to,intent.amount,intent.rate)
const share=pq.signPlan(buyer,plan)
const tx=pq.combine(plan,[share])
const pay={step:'pay',intent,txid:tx.txid}
const result={share,plan,transaction:tx}
const refused=[]
function reject(name,st,request,reply) {
  assert.throws(()=>verifyOriginal(st,request,reply),name)
  refused.push(name)
}
try {
  verifyOriginal(state,pay,result)
  verifyOriginal(state,{step:'pay',intent},result) // The wallet reply itself was lost.
  reject('wrong network',{...state,genesis:'00'.repeat(32)},pay,result)
  reject('halted session',{...state,halted:true},pay,result)
  reject('already submitted',{...state,ids:{...state.ids,pay:tx.txid}},pay,result)
  reject('wrong role',{...state,role:'seller'},pay,result)
  reject('different input',{...state,source:{...source,vout:1}},pay,result)
  reject('different operation',state,{...pay,step:'paid'},result)
  reject('different request fee',state,{...pay,intent:{...intent,rate:138}},result)
  reject('different recipient',state,{...pay,intent:{...intent,to:author.address}},result)
  reject('different amount',state,{...pay,intent:{...intent,amount:intent.amount+1}},result)
  reject('changed result fee',state,pay,{...result,plan:{...plan,rate:138}})
  reject('changed result outputs',state,pay,{...result,plan:{...plan,outputs:plan.outputs.slice(1)}})
  reject('changed transaction id',state,{...pay,txid:'aa'.repeat(32)},result)
  reject('changed wire payment',state,pay,{...result,transaction:{...tx,hex:tx.hex+'00'}})
  const ids={...state.ids,pay:tx.txid,paid:'04'.repeat(32)}
  const src={...source,address:author.address}
  const st={...state,source:src,people:{...state.people,buyer:{address:author.address}},ids}
  const record={namespace:'xchain.credit',type:'fraud',ref:ids.paid,content:{evidence_hash:'05'.repeat(32)}}
  const transaction=credit.buildRecord(author,src,record,137)
  const signed={transaction}
  const request={step:'fraud',intent:{op:'record',record,source:src,rate:137},txid:transaction.txid}
  verifyOriginal(st,request,signed)
  reject('wrong review type',st,{...request,step:'honest'},signed)
  reject('other payment', {...st,ids:{...ids,paid:'11'.repeat(32)}},request,signed)
  reject('changed evidence',st,{...request,intent:{...request.intent,
    record:{...record,content:{evidence_hash:'12'.repeat(32)}}}},signed)
  reject('changed wire review',st,request,{transaction:{...transaction,hex:transaction.hex+'00'}})
  reject('changed review fee',st,request,{transaction:{...transaction,fee:transaction.fee+1}})
  reject('already reviewed',{...st,ids:{...ids,honest:'11'.repeat(32)}},request,signed)
  console.log(JSON.stringify({passed:true,network:pq.network,accepted:3,rejected:refused.length,refused}))
} finally {
  pq.destroyWallet(buyer)
  pq.destroyWallet(seller)
  credit.destroyWallet(author)
}
