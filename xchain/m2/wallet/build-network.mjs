// Build-time only. Never read the selected network from a wallet, website or node.
// Local operator setting, in minimum units per 1000 bytes. A website cannot
// lower this floor. An invalid override aborts the build.
export function minimumRate(value=process.env.XCHAIN_WALLET_MIN_RATE ?? '1000') {
  if (!/^[1-9][0-9]{0,8}$/.test(value) || Number(value)>100000000)
    throw Error('FEE_RATE')
  return value
}

export function buildNetwork(args) {
  const field = process.env.XCHAIN_FIELD_GENESIS
  const name = args.length ? args[1] : field === undefined ? 'xchain-pq-fast-v4' : 'xchain-pq-v4'
  if ((args.length && (args.length !== 2 || args[0] !== '--network')) ||
      (process.env.XCHAIN_BENCH8336 ?? '0') !== '0') throw Error('钱包仅支持快测网和封闭网')
  if (name === 'xchain-pq-fast-v4' && field === undefined)
    return {pin:'null', label:'本机测试链'}
  // Match xchain/m2/pq_network.py (0x1a0290ef). This checks the target,
  // not the provenance of a pin. The operator must verify it independently.
  if (name !== 'xchain-pq-v4' || typeof field !== 'string' || field.length !== 64 ||
      !/^[a-f0-9]+$/.test(field) || BigInt('0x'+field) === 0n ||
      BigInt('0x'+field) > (0x0290efn << (8n*(0x1an-3n))))
    throw Error('封闭网须单独提供经独立核实的 XCHAIN_FIELD_GENESIS，不能混用网络')
  return {pin:JSON.stringify(field), label:'封闭测试网'}
}
