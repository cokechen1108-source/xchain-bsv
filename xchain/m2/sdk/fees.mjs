// Same calculation as CFeeRate::GetFee. Does not mutate the transaction.
export function feeCheck(bytes, fee, minimum = null) {
  const rate = minimum ?? 1000
  if (![bytes, fee, rate].every(n => Number.isSafeInteger(n) && n >= 0) || !bytes || bytes > 1000000)
    throw Error('无效的交易大小或费用')
  const threshold = Math.max(Number(rate > 0), Number(BigInt(bytes) * BigInt(rate) / 1000n))
  if (!Number.isSafeInteger(threshold)) throw Error('费用超出范围')
  const low = fee < threshold, fallback = minimum == null
  let message = fallback ? '未读到节点当前值，按默认每千字节 1000 估算。' : ''
  message += `手续费 ${fee}，本笔打包门槛 ${threshold}，均为最小单位。`
  if (low) message += '低于门槛，可能一直没人打包。可以取消，确认接受风险后再继续。'
  return {bytes, fee, rate, threshold, low, fallback, message}
}
