import assert from 'node:assert/strict'
import * as sdk from '../../m2/sdk/sdk.mjs'
const a=sdk.createWallet(), b=sdk.createWallet()
try {
  const src={address:a.address,txid:'12'.repeat(32),vout:0,value:1000000}
  const plan=sdk.payment(src,b.address,10,1000)
  const share=sdk.signPlan(a,plan)
  for(const value of [0,1,9]) {
    const altered=structuredClone(plan)
    altered.outputs[0].value=value
    assert.throws(()=>sdk.payment(src,b.address,value,1000))
    assert.throws(()=>sdk.signPlan(a,altered))
    assert.throws(()=>sdk.combine(altered,[share]))
  }
  assert.deepEqual([999,1000,1001].map(f=>sdk.feeCheck(1000,f,1000).low),[true,false,false])
  assert.deepEqual([1,10000,null].map(r=>sdk.feeCheck(1000,900,r).low),[false,true,true])
  assert.equal(sdk.feeCheck(1000,900).fallback,true)
  assert.equal(sdk.feeCheck(101,2,1).threshold,1)
  console.log(JSON.stringify({js:true,invalidRejected:[0,1,9],minimum:[1,1000,10000],fallback:true}))
} finally {
  sdk.destroyWallet(a)
  sdk.destroyWallet(b)
}
