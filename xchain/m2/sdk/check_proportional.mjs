import assert from 'node:assert/strict'
import readline from 'node:readline'
import * as sdk from './sdk.mjs'
import * as records from '../../m3/sdk.mjs'

const seller = sdk.createWallet()
const author = records.createWallet()
try {
  console.log(JSON.stringify(seller.address))
  for await (const line of readline.createInterface({ input: process.stdin })) {
    const { orders, altered, invalid, cases, badRates, badBps, record, recorded, tx } = JSON.parse(line)
    const results = orders.map(({ plan, proof }) => {
      const { source, buyer, sellerBps, rate } = plan
      assert.deepEqual(sdk.proportional(source, buyer, sellerBps, rate), plan)
      assert.ok(sdk.verifyShare(plan, proof))
      assert.throws(() => sdk.combine(plan, [proof]))
      const other = sdk.signPlan(seller, plan)
      const wire = sdk.combine(plan, [proof, other])
      assert.ok(sdk.verifyTransaction(plan, [other, proof], wire))
      assert.equal(wire.fee, Math.ceil(wire.bytes * rate / 1000))
      return { proof: other, wire }
    })
    const { plan, proof } = orders[0]
    for (const changed of [...altered, ...invalid]) {
      assert.ok(!sdk.verifyShare(changed, proof))
      assert.throws(() => sdk.combine(changed, [proof, results[0].proof]))
    }
    for (const bad of invalid) assert.throws(() => sdk.signPlan(seller, bad))
    const { approval, ...bare } = proof
    assert.ok(!sdk.verifyShare(plan, bare))
    assert.ok(!sdk.verifyShare(plan, { ...proof, approval: orders[1].proof.approval }))
    for (const bps of badBps) assert.throws(() => sdk.proportional(plan.source, plan.buyer, bps, 1000))
    for (const { name, args, reason, plan: expected, quote } of cases) {
      if (reason) assert.throws(() => sdk[name](...args), { message: reason })
      else {
        const actual = sdk[name](...args)
        assert.deepEqual(actual, expected)
        assert.deepEqual(sdk.quote(actual), quote)
        assert.throws(() => sdk.quote({ ...actual, version: 2 }))
      }
    }
    assert.ok(records.verifyTransaction(recorded, tx.hex, tx.envelope, 1000))
    const source = { ...recorded, address: author.address }
    for (const rate of [...badRates, undefined]) {
      assert.throws(() => records.buildRecord(author, source, record, rate), /FEE_RATE/)
    }
    for (let amount = 1; amount < 10; amount++) {
      const small = { ...source, value: tx.fee + amount }
      assert.throws(() => records.buildRecord(author, small, record, 1000), /DUST/)
    }
    assert.throws(() => records.buildRecord(author, source, { ...record, version: 2 }, 1000))
    const large = { ...source, value: source.value * 3 }
    assert.equal(records.quote(large, record, 2000).fee, tx.fee * 2)
    const built = records.buildRecord(author, source, record, 1000)
    assert.equal(Object.keys(built.envelope).length, 6)
    assert.ok(records.verifyTransaction(source, built.hex, built.envelope, 1000))
    console.log(JSON.stringify(results))
  }
} finally {
  sdk.destroyWallet(seller)
  records.destroyWallet(author)
}
