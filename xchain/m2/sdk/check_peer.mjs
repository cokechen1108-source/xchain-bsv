// Test-only subprocess. No real keys, logging, network, or persisted data.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import * as sdk from './sdk.mjs'

const data = JSON.parse(readFileSync(0, 'utf8'))
const { password, origin, message, alice } = data
const reply = value => process.stdout.write(JSON.stringify(value))
const flip = text => (text[0] === '0' ? '1' : '0') + text.slice(1)

if (!data.bob) {
  const a = await sdk.restoreWallet(alice.backup, password)
  const b = sdk.createWallet()
  assert.equal(a.address, alice.address)
  assert.equal(sdk.publicAddress(alice.proof.publicKey), a.address)
  assert(sdk.verifyMessage(origin, message, alice.proof))
  assert(!sdk.verifyMessage(origin, message + '!', alice.proof))
  assert(!sdk.verifyMessage(origin + ':8443', message, alice.proof))
  assert(!sdk.verifyMessage(origin, message, { ...alice.proof, signature: flip(alice.proof.signature) }))
  for (const bad of ['file://', 'http://example.org', origin + '/', origin + ':443', origin + '/private']) {
    assert.throws(() => sdk.signMessage(a, bad, message))
  }
  assert.throws(() => sdk.signMessage(a, origin, '\ud800'))
  assert.throws(() => sdk.signMessage(a, origin, 'x'.repeat(16385)))
  await assert.rejects(sdk.restoreWallet(alice.backup, password + '!'))
  await assert.rejects(sdk.restoreWallet({ ...alice.backup, ciphertext: flip(alice.backup.ciphertext) }, password))
  await assert.rejects(sdk.restoreWallet({ ...alice.backup, version: 2 }, password))
  const proof = sdk.signMessage(b, origin, message)
  const backup = await sdk.backupWallet(b, password)
  sdk.destroyWallet(a)
  sdk.destroyWallet(b)
  assert.throws(() => sdk.signMessage(a, origin, message))
  reply({ address: b.address, proof, backup })
} else {
  const { bob, cases, coin, fund } = data
  const b = await sdk.restoreWallet(bob.backup, password)
  const joint = sdk.jointAddress(b.address, alice.address)
  assert.equal(b.address, bob.address)
  assert.equal(joint, fund.address)
  assert.equal(sdk.lockHex(joint), data.jointLock)
  assert.equal(sdk.lockHex(alice.address), data.lock)
  const rate = 137
  const local = [
    sdk.payment(coin, b.address, 50000, rate),
    sdk.payment(coin, joint, 50000, rate),
    sdk.payment(coin, b.address, coin.value - 3839, 1000),
    sdk.release(fund, b.address, rate),
    sdk.split(fund, rate),
  ]
  const received = cases.map(({ plan, quote, share }, i) => {
    assert.deepEqual(local[i], plan)
    assert.deepEqual(sdk.quote(plan), quote)
    assert(sdk.verifyShare(plan, share))
    assert(!sdk.verifyMessage(origin, message, share))
    assert(!sdk.verifyShare(plan, alice.proof))
    assert(!sdk.verifyShare(plan, { ...share, signature: flip(share.signature) }))
    const changed = { ...plan, source: { ...plan.source, vout: plan.source.vout + 1 } }
    assert(!sdk.verifyShare(changed, share))
    if (i < 3) {
      assert.throws(() => sdk.signPlan(b, plan))
      return { raw: sdk.combine(plan, [share]) }
    }
    const other = sdk.signPlan(b, local[i])
    assert.throws(() => sdk.combine(plan, [share]))
    assert.throws(() => sdk.combine(plan, [share, share]))
    return { raw: sdk.combine(plan, [other, share]), other }
  })
  for (const bad of data.invalid) {
    assert.throws(() => sdk.quote(bad))
    assert.throws(() => sdk.signPlan(b, bad))
  }
  assert.throws(() => sdk.jointAddress(b.address, b.address))
  assert.throws(() => sdk.payment(coin, joint, coin.value, rate))
  assert.throws(() => sdk.payment(coin, joint, 0, rate))
  assert.throws(() => sdk.payment(coin, joint, 1.5, rate))
  assert.throws(() => sdk.payment(coin, joint, true, rate))
  assert.throws(() => sdk.release(fund, sdk.createWallet().address, rate))
  const direct = sdk.payment({ ...coin, address: b.address }, alice.address, 32100, rate)
  const share = sdk.signPlan(b, direct)
  sdk.destroyWallet(b)
  assert.throws(() => sdk.signPlan(b, direct))
  reply({ received, share, raw: sdk.combine(direct, [share]) })
}
