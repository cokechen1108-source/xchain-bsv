// Stage 1. Independent offline counterpart of the application team's original
// wallet_window.mjs. Only the node lookup and in-memory journal are simulated.
import assert from 'node:assert/strict'
import {randomBytes} from 'node:crypto'
import * as sdk from '../../m2/sdk/sdk.mjs'
import {orderDetails, reserve, resume, sealRefund, verifyOrder} from '../../pr1/wallet/orders.mjs'

const buyer = sdk.createWallet(), seller = sdk.createWallet()
const expectedHeight = 508, rate = 1000, earliest = 551
const credential = randomBytes(32).toString('hex')
let ready = false, reads = 0
globalThis.chrome = {
  runtime: {id: 'a'.repeat(32)},
  storage: {session: {get: async key => {
    assert.equal(key, 'guardToken')
    return ready ? {guardToken: credential} : {}
  }}}
}

async function exercise(delay, pause, id) {
  const height = expectedHeight + delay
  const source = {address: buyer.address, value: 20000000, vout: 0, txid: id.toString(16).padStart(64, '0')}
  let tip = expectedHeight - 1
  const row = {amount: 0}, writes = []
  const journal = {
    get: input => input.txid === source.txid ? row.parent : undefined,
    order: () => row
  }
  const save = async (details, result) => {
    const name = details.op === 'pair' ? 'parent' : details.op
    assert(!row[name])
    row[name] = {details, result, source: details.plan.source, origin: details.origin}
    writes.push(name)
  }
  globalThis.fetch = async (url, request) => {
    assert.equal(url, 'http://127.0.0.1:39568/source')
    assert(request.headers.Authorization === 'Bearer ' + credential)
    assert.equal(request.headers['X-Wallet'], chrome.runtime.id)
    const {txid, vout, nonce} = JSON.parse(request.body)
    const input = txid === source.txid ? source : row.sealed.source
    assert.equal(txid, input.txid)
    assert.equal(vout, input.vout)
    reads++
    return {ok: true, json: async () => ({
      network: sdk.network, genesis: sdk.genesis, nonce,
      source: {...input, script: sdk.lockHex(input.address), coinbase: false,
        confirmations: input === source ? 20 : tip - height + 1, tip}
    })}
  }
  const pair = orderDetails({address: buyer.address, op: 'pair', origin: 'test'},
    {seller: seller.address, source, amount: 10000000, rate, expectedHeight, pause}, journal)
  if (!ready) {
    await assert.rejects(verifyOrder(pair, journal), /^Error: NODE$/)
    assert.equal(reads, 0)
    ready = true
  }
  await verifyOrder(pair, journal)
  const offer = await reserve(pair, buyer, journal, save)
  const stored = row.parent.result.transaction.hex
  assert(!offer.transaction && !offer.lockShare)
  await assert.rejects(reserve(pair, buyer, journal, save), /ALREADY_SIGNED/)
  const recover = () => resume(row.parent, buyer, journal, save)
  assert.deepEqual(await recover(), offer)
  const plan = offer.refundPlan
  assert.equal(plan.locktime + 1, earliest)
  assert.equal(plan.version, 1)
  assert.equal(plan.sequence, 0xfffffffe)
  assert.equal(plan.outputs[0].address, buyer.address)
  const shares = [offer.buyerRefundShare, sdk.signPlan(seller, plan)]
  const transaction = sdk.combine(plan, shares)
  const seal = (changes = {}, persist = save) =>
    sealRefund({plan, shares, transaction, ...changes}, buyer, journal, persist)
  const rejected = [
    {shares: shares.slice(0, 1)},
    {transaction: {...transaction, hex: transaction.hex.slice(2)}},
    {transaction: {...transaction, fee: transaction.fee + 1}},
    ...[{version: 2}, {sequence: 0xffffffff}, {locktime: plan.locktime + 1},
      {expectedHeight: expectedHeight + 1, margin: plan.margin - 1},
      {rate: rate + 1}, {buyer: seller.address},
      {source: {...plan.source, txid: 'f'.repeat(64)}},
      {outputs: [{...plan.outputs[0], address: seller.address}]}
    ].map(patch => ({plan: {...plan, ...patch}}))
  ]
  for (const changes of rejected) await assert.rejects(seal(changes), /REFUND/)
  await assert.rejects(seal({}, async () => { throw Error('write failed') }), /write failed/)
  assert.deepEqual(await recover(), offer)
  assert.deepEqual(writes, ['parent', 'offer'])
  const record = {height, pause, rejected: rejected.length, sealed: false}
  tip = height - 1
  if (height + 5 > earliest - pause) {
    await assert.rejects(seal(), /PAUSED/)
    assert.deepEqual(writes, ['parent', 'offer'])
    return record
  }
  const lock = await seal()
  assert(lock.transaction.hex === stored && lock.transaction.txid === plan.source.txid)
  assert(sdk.verifyTransaction(lock.lockPlan, [lock.lockShare], lock.transaction))
  assert.deepEqual(await recover(), lock)
  await assert.rejects(seal(), /REFUND/)
  assert.deepEqual(writes, ['parent', 'offer', 'sealed'])

  const payment = amount => orderDetails({address: buyer.address, op: 'cumulative'},
    {source: plan.source, amount, seller: seller.address, rate}, journal)
  const next = payment(6000000)
  const deadline = Math.min(height + 31, earliest - 6), eligible = []
  for (tip = height; tip <= earliest; tip++) {
    if (tip < height + 5) await assert.rejects(verifyOrder(next, journal), /UNCONFIRMED/)
    else if (tip >= deadline || earliest - tip < pause)
      await assert.rejects(verifyOrder(next, journal), /PAUSED/)
    else {
      await verifyOrder(next, journal)
      assert.equal(next.height, height)
      eligible.push(tip)
    }
  }
  row.amount = 6000000
  for (const n of [5999999, 6000000]) assert.throws(() => payment(n), /AMOUNT/)
  assert.equal(payment(6000001).prior, row.amount)
  return {...record, sealed: true, deadline, eligible}
}

try {
  const rows = []
  for (const delay of [0, 6, 8, 9, 13, 14]) rows.push(await exercise(delay, 30, rows.length + 1))
  assert.deepEqual(rows.map(row => row.eligible?.length ?? null), [9, 3, 1, null, null, null])
  for (const delay of [0, 8]) rows.push(await exercise(delay, 1, rows.length + 1))
  assert.deepEqual(rows.slice(-2).map(row => row.eligible.at(-1)), [538, 544])
  console.log(JSON.stringify({offline: true, expectedHeight, earliest, reads, rows, passed: true}))
} finally {
  sdk.destroyWallet(buyer)
  sdk.destroyWallet(seller)
}
