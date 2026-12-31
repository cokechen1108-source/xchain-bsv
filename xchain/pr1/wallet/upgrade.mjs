// A supplement may add evidence but cannot remove or rewrite known history.
// No signing, relaying or input lookup takes place during migration.
import { verifyTransaction } from '../../m2/sdk/sdk.mjs'

function same(a,b) {
  if(a===b)return true
  if(!a || !b || typeof a!=='object' || typeof b!=='object' || Array.isArray(a)!==Array.isArray(b))return false
  return Object.keys(a).length===Object.keys(b).length &&
    Object.keys(a).every(k=>Object.hasOwn(b,k) && same(a[k],b[k]))
}

export function extendsEntry(old,next) {
  if(!next)return false
  if(old.op!=='pair' || !old.result.withheld || next.result.withheld)return same(old,next)
  return old.result.lockId===next.result.transaction.txid &&
    same(old.result.refundPlan,next.result.refundPlan) && same(old,{...next,result:old.result})
}

export function validSupplement(parent,packet,offer) {
  if(!parent?.result.withheld || !packet)return false
  const {transaction,lockPlan,lockShare,refund,pause}=packet
  const {plan,shares,transaction:refundTx}=refund??{}
  const saved=parent.result
  return Object.keys(packet).every(k=>['transaction','lockPlan','lockShare','refund','pause'].includes(k)) &&
    transaction?.txid===saved.lockId && (pause??30)===(parent.details.pause??30) &&
    same(lockPlan,parent.details.plan) && same(plan,saved.refundPlan) &&
    verifyTransaction(lockPlan,[lockShare],transaction) && verifyTransaction(plan,shares,refundTx) &&
    (!offer || shares.some(share=>same(share,offer.result.buyerRefundShare)))
}
