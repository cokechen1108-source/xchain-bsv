// Stage 1. Independent offline counterpart of the application team's original
// wallet_window.mjs. Only the node lookup and in-memory journal are simulated.
import assert from 'node:assert/strict'
import {randomBytes} from 'node:crypto'
import * as sdk from '../../m2/sdk/sdk.mjs'
import {orderDetails, reserve, resume, sealRefund, verifyOrder} from '../../pr1/wallet/orders.mjs'
import {showOrder} from '../../pr1/wallet/order-popup.mjs'

const buyer = sdk.createWallet(), seller = sdk.createWallet()
const rate = 1000
const credential = randomBytes(32).toString('hex')
let ready = false, reads = 0
globalThis.chrome = {
  runtime: {id: 'a'.repeat(32)},
  storage: {session: {get: async key => {
    assert.equal(key, 'guardToken')
    return ready ? {guardToken: credential} : {}
  }}}
}

function checkPopup(details, ahead) {
  const rows = [], elements = {caption:{}, hint:{}, approve:{}}
  showOrder(details, id => elements[id], (name, value) => rows.push(name+' '+value), String)
  const text = rows.join('\n')
  for (const label of ['第 '+ahead+' 块', '停止追加', '首张', '卖家在线', '后台运行', '钱包已解锁',
                        '平台不保管', '不代签', '不会因截止自动失效']) assert(text.includes(label),label)
}

async function exercise(delay, pause, id, expectedHeight = 508) {
  const earliest = expectedHeight + 43
  const height = expectedHeight + delay
  const source = {address: buyer.address, value: 20000000, vout: 0, txid: id.toString(16).padStart(64, '0')}
  let tip = expectedHeight - 1, confirmedAt = height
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
        confirmations: input === source ? 20 : tip - confirmedAt + 1, tip}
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
  checkPopup(pair, expectedHeight + 28)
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
  const record = {expectedHeight, earliest, height, pause, rejected: rejected.length, sealed: false}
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
      if (tip === deadline - 3) checkPopup(next, deadline - 3)
      eligible.push(tip)
    }
  }
  row.amount = 6000000
  for (const n of [5999999, 6000000]) assert.throws(() => payment(n), /AMOUNT/)
  const extra = payment(6000001), additional = []
  assert.equal(extra.prior, row.amount)
  // A single approval may be opened before the cutoff and confirmed after it.
  for (tip = height + 5; tip <= deadline; tip++) {
    if (tip >= deadline || earliest - tip < pause)
      await assert.rejects(verifyOrder(extra, journal), /PAUSED/)
    else if (tip >= deadline - 3)
      await assert.rejects(verifyOrder(extra, journal), e =>
        e.message === 'PAUSED' && e.hint.includes('停止追加') && e.hint.includes(String(earliest)))
    else {
      await verifyOrder(extra, journal)
      additional.push(tip)
    }
  }
  assert.deepEqual(additional, eligible.filter(h => h < deadline - 3))
  if (pause === 10) {
    tip = deadline - 4
    const pending = payment(6000001)
    await verifyOrder(pending, journal)
    confirmedAt++
    await assert.rejects(verifyOrder(pending, journal), /HEIGHT/)
  }
  assert.deepEqual(writes, ['parent', 'offer', 'sealed'])
  return {...record, sealed: true, deadline, eligible, additional}
}

try {
  const rows = []
  for (const delay of [0, 6, 8, 9, 13, 14]) rows.push(await exercise(delay, 30, rows.length + 1))
  assert.deepEqual(rows.map(row => row.eligible?.length ?? null), [9, 3, 1, null, null, null])
  for (const delay of [0, 8]) rows.push(await exercise(delay, 1, rows.length + 1))
  assert.deepEqual(rows.slice(-2).map(row => row.eligible.at(-1)), [538, 544])
  assert.deepEqual(rows.slice(-2).map(row => row.additional.at(-1)), [535, 541])
  const example = await exercise(0, 10, rows.length + 1, 530)
  assert.equal(example.deadline, 561)
  assert.equal(example.additional.at(-1), 557)
  assert.deepEqual(example.eligible.slice(-3), [558, 559, 560])
  rows.push(example)
  console.log(JSON.stringify({offline: true, reads, rows, passed: true}))
} finally {
  sdk.destroyWallet(buyer)
  sdk.destroyWallet(seller)
}
