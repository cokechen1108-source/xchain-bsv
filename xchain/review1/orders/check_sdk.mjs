import assert from 'node:assert/strict'
import readline from 'node:readline'
import * as sdk from '../../m2/sdk/sdk.mjs'

const wallet = sdk.createWallet()
console.log(JSON.stringify(wallet.address))
const lines = readline.createInterface({ input: process.stdin })
for await (const line of lines) {
  const { good, bad, dust, timing } = JSON.parse(line)
  const results = []
  for (const { name, args, plan, buyer } of good) {
    assert.deepEqual(sdk[name](...args), plan)
    assert.ok(sdk.verifyShare(plan, buyer))
    const seller = sdk.signPlan(wallet, plan)
    const tx = sdk.combine(plan, [buyer, seller])
    assert.ok(sdk.verifyTransaction(plan, [seller, buyer], tx))
    assert.ok(!sdk.verifyTransaction(plan, [seller, buyer], { ...tx, hex: tx.hex.slice(0, -2) }))
    results.push({ seller, tx, quote: sdk.quote(plan) })
  }
  for (const plan of bad) {
    const { buyer } = good[0]
    assert.throws(() => sdk.quote(plan))
    assert.throws(() => sdk.signPlan(wallet, plan))
    assert.ok(!sdk.verifyShare(plan, buyer))
    assert.throws(() => sdk.combine(plan, [buyer, results[0].seller]))
    assert.ok(!sdk.verifyTransaction(plan, [buyer, results[0].seller], results[0].tx))
  }
  for (const { name, args } of dust) assert.throws(() => sdk[name](...args), /^Error: DUST$/)
  for (const { plan, height, pause, result } of timing)
    assert.deepEqual(sdk.refundWindow(plan, height, pause), result)
  console.log(JSON.stringify(results))
}
sdk.destroyWallet(wallet)
