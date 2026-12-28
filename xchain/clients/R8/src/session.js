// These records are scoped to a fresh Chrome lab profile and an existing host order.
// The page cannot restore a server or sign without the matching extension session.
import {addLocal, readLocal, readSecret, cacheFile} from './vault.js'

const recordId=(role,order)=>'xchain-local-v2/receipt/1/'+role+'/'+order
export function saveReceiver(order,receiver) {
  if(receiver.privateKey.extractable)throw Error('只允许保存不可导出的本单接收钥匙')
  return addLocal(recordId('buyer',order),receiver)
}
export async function recoverReceiver(order,publicKey) {
  const receiver=await readLocal(recordId('buyer',order))
  if(receiver?.publicKey!==publicKey || !receiver?.privateKey || receiver.privateKey.extractable)
    throw Error('此浏览器缺少本单的接收凭证，不要重新下单')
  return receiver
}
export function saveRelease(order,details) {
  // Only the release secret is needed to claim, never cache the seller's plaintext file.
  return cacheFile(recordId('seller',order),{}, {secret:details.secret},true)
}
export async function recoverRelease(order) {
  const id=recordId('seller',order)
  const item=await readLocal(id)
  if(!item)throw Error('此浏览器缺少本单的领取凭证，停止操作并核对原设备')
  return readSecret(id,item)
}
export function price(amount,rate) {
  if(!Number.isSafeInteger(amount)||amount<10000||amount>100000000||
     !Number.isSafeInteger(rate)||rate<1||rate>5000)throw Error('标价限 10,000 至 100,000,000，平台比例限 1 至 5,000 个基点')
  const platform=Math.floor(amount*rate/10000)
  return {amount,payouts:[amount-platform,platform]}
}
