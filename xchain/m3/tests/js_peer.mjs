// Local test driver. The ephemeral key never crosses the child process boundary.
import { createInterface } from 'node:readline'
import { execFileSync } from 'node:child_process'
import * as sdk from '../sdk.mjs'

const send = value => process.stdout.write(JSON.stringify(value) + '\n')
const lines = createInterface({ input: process.stdin })[Symbol.asyncIterator]()
async function rpc(method, ...params) {
  send({ rpc: method, params })
  const row = await lines.next()
  if (row.done) throw new Error('missing RPC response')
  const response = JSON.parse(row.value)
  if (!Object.hasOwn(response, 'result')) throw new Error('RPC failed')
  return response.result
}
const query = filters => {
  const db = process.env.XCAI_DB
  if (!db) throw new Error('XCAI_DB not set')
  return JSON.parse(execFileSync('python3', ['-B', '-m', 'xchain.m3.query', db], {
    encoding: 'utf8', input: JSON.stringify(filters), maxBuffer: 16 * 1024 * 1024, timeout: 20000,
    stdio: ['pipe', 'pipe', 'pipe']
  }))
}
const wallet = sdk.createWallet()
try {
  send({ address: wallet.address })
  for (;;) {
    const { value: line, done } = await lines.next()
    if (done) break
    try {
      const { op, source, record, rate, envelope, script, filters, hex } = JSON.parse(line)
      switch (op) {
        case 'build': send(sdk.buildRecord(wallet, source, record, rate)); break
        case 'publish': send(await sdk.publish(rpc, wallet, source, record, rate)); break
        case 'quote': send(sdk.quote(source, record, rate)); break
        case 'verify': send({ valid: sdk.verifyRecord(source, envelope) }); break
        case 'decode': send(sdk.decodeRecord(source, script)); break
        case 'check': send({ valid: sdk.verifyTransaction(source, hex, envelope, rate) }); break
        case 'query': send(await sdk.history(query, filters)); break
        default: send({ error: 'unknown operation' })
      }
    } catch { send({ error: 'XCAI request rejected' }) }
  }
} finally { sdk.destroyWallet(wallet) }
