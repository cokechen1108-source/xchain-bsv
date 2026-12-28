import {ml_dsa44} from '@noble/post-quantum/ml-dsa.js'
import {sha256} from '@noble/hashes/sha2.js'
import {hexToBytes as bytes} from '@noble/hashes/utils.js'
declare const GENESIS:string
// Canonical, type-separated approval of parties, price, file and final package.
export function approval(q:any) {
  const final=q.action==='authorize'
  const words=[q.fileHash,q.order,...(final?[q.packageHash,q.secretHash]:[])]
  const keys=[q.sellerKey,q.payeeKey,q.platformKey,...(final?[q.buyerKey]:[])]
  if (!['publish','authorize'].includes(q.action) || q.network!=='xchain-local-v2'||q.genesis!==GENESIS||
      !words.every(v=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v)) ||
      !keys.every(v=>typeof v==='string'&&/^[0-9a-f]{2624}$/.test(v)) || new Set(keys).size!==keys.length ||
      q.amount!==100000 || JSON.stringify(q.payouts)!=='[70000,30000]' || q.fee!==1000)
    throw Error('上架或交付条款异常')
  return new TextEncoder().encode(JSON.stringify(['xchain-local-v2/offer/1',GENESIS,q.action,
    ...words,...keys,100000,70000,30000,1000,6,36,37]))
}
export function verifyApproval(q:any,signature:string) {
  if (!/^[a-f0-9]{4840}$/.test(signature) ||
    !ml_dsa44.verify(bytes(signature),approval(q),bytes(q.payeeKey))) throw Error('卖家签字未通过')
}
export function termsHash(q:any){
  return sha256(approval(q))
}
