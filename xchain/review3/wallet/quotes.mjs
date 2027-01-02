import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import * as sdk from '../../m2/sdk/sdk.mjs'

const buyer=sdk.createWallet(), seller=sdk.createWallet()
let probes=0,signed=0
try {
  const address=sdk.jointAddress(buyer.address,seller.address)
  for(const c of JSON.parse(readFileSync(0,'utf8'))) {
    const {value,rate,quote,results}=c
    assert.deepEqual(sdk.cumulativeQuote(value,rate),quote)
    for (const [index,amount] of c.probes.entries()) {
      const source={address,txid:(++probes).toString(16).padStart(64,'0'),value,vout:0}
      const build=()=>sdk.cumulative(source,seller.address,amount,rate)
      if (!results[index]) {
        assert.throws(build)
        continue
      }
      const plan=build(),shares=[buyer,seller].map(w=>sdk.signPlan(w,plan))
      const tx=sdk.combine(plan,shares)
      assert(sdk.verifyTransaction(plan,shares,tx))
      assert(plan.outputs[0].value===amount)
      assert(plan.outputs.reduce((sum,out)=>sum+out.value,tx.fee)===value)
      signed++
    }
  }
  console.log(JSON.stringify({probes,signed,rejected:probes-signed}))
} finally {
  sdk.destroyWallet(buyer)
  sdk.destroyWallet(seller)
}
