// Only the trusted popup can approve. Compare the same exact byte/fee pairs
// on both reads, including the pre-authorized refund of a two-step order.
import {feeCheck} from '../../m2/sdk/fees.mjs'

export function feeNotice(d,minimum) {
  if (d.recovery || !d.plan) return []
  const lines=[feeCheck(d.quote.bytes,d.quote.fee,minimum)]
  if (d.op==='pair') lines.push(feeCheck(d.refundBytes,d.refundFee,minimum))
  return lines
}

export function showFees(lines,el,row) {
  if (!lines?.length) return
  const low=lines.some(item=>item.low)
  lines.forEach((item,i)=>{
    const name=lines.length===1?'本笔':i===0?'锁款':'退款'
    row(name+'打包门槛',item.message || '每千字节 '+item.threshold+' 个最小单位')
  })
  if (low) {
    el('hint').textContent=lines.filter(item=>item.low).map(item=>item.message).join(' ')+
      ' 可取消，确认也不会自动加费。'+el('hint').textContent
    el('approve').textContent='已知可能一直没人打包，仍确认签字'
  }
}
