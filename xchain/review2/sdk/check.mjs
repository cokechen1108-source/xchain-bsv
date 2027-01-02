import { readFileSync } from 'node:fs'
import { quote } from '../../m2/sdk/sdk.mjs'

const results = JSON.parse(readFileSync(0, 'utf8')).map(plan => {
  try { quote(plan); return 'OK' } catch (error) { return error.message }
})
console.log(JSON.stringify(results))
