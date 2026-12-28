// Local test peer. Keys stay inside this process. No listening socket.
import { createInterface } from 'node:readline'
import * as sdk from '../sdk/sdk.mjs'
const wallet = sdk.createWallet()
const send = result => process.stdout.write(JSON.stringify(result) + '\n')
try {
  send(wallet.address)
  for await (const line of createInterface({ input: process.stdin })) {
    const { method, args } = JSON.parse(line)
    switch (method) {
      case 'sign': send(sdk.signPlan(wallet, args[0])); break
      case 'payment':
      case 'release':
      case 'split':
      case 'jointAddress':
      case 'quote':
      case 'combine':
      case 'verifyShare': send(sdk[method](...args)); break
      default: throw new Error('unknown test method')
    }
  }
} finally { sdk.destroyWallet(wallet) }
