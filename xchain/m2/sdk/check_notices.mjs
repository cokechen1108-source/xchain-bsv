// Local, ephemeral buyer. No wallet, backup or key crosses the pipe.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import * as sdk from './sdk.mjs'
import * as records from '../../m3/sdk.mjs'
import {minimumRate} from '../wallet/build-network.mjs'

const {source,buyer,seller,messages}=JSON.parse(readFileSync(0,'utf8'))
const replies=[]
for(const api of [sdk,records]){
  for(const m of messages){
    const verify=(v,kind=m.kind,s=source)=>api.verifyOrderMessage(v,kind,s,buyer,seller)
    assert(verify(m))
    for(const patch of [{amount:m.amount+1},{device:m.device+1},{network:'other'},{genesis:'ab'.repeat(32)},
      {buyer:seller},{lockId:'22'.repeat(32)},{extra:1}])assert(!verify({...m,...patch}))
    assert(!verify(m,m.kind==='ack'?'higher':'ack'))
    assert(!verify(m,m.kind,{...source,value:source.value+1}))
  }
  const wallet=api.createWallet()
  try{
    const coin={...source,address:sdk.jointAddress(wallet.address,seller)}
    const ack=api.orderMessage(wallet,'ack',coin,wallet.address,seller,{amount:10000,device:4,
      item:'23'.repeat(32),reply:api.orderDigest(messages[0])})
    replies.push({buyer:wallet.address,coin,ack})
  } finally {api.destroyWallet(wallet)}
}
assert.throws(()=>minimumRate('0'))
const fees=['1000','2000'].map(rate=>sdk.quote(sdk.proportional(source,buyer,3333,Number(minimumRate(rate)))).fee)
assert.equal(fees[0]*2,fees[1])
process.stdout.write(JSON.stringify({replies,fees}))
