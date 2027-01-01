export function showOrder(d,el,row,fmt) {
  const pair=d.op==='pair'
  const {source,outputs,rate}=d.plan
  el('caption').textContent=pair?'一起确认锁款与延时退款':'确认新的累计付款总额'
  row('资金来源',source.txid+' #'+source.vout)
  row('输入 · 测试币最小单位',fmt(source.value))
  row('卖家',d.seller)
  row('共同地址',pair?outputs[0].address:source.address)
  if (d.op==='negotiated') {
    el('caption').textContent='确认协商分账 · 同一笔交易'
    row('原最高付款单（保留）',fmt(d.prior))
    row('扣费后卖家与买家份数',d.parts.join(' 比 ')+'，不足一个单位的尾数归买家')
    row('卖家实收',fmt(outputs[1].value))
    row('退回本钱包',fmt(outputs[0].value))
    row('买家地址',outputs[0].address)
    row('每千字节费率',fmt(rate))
    row('合计手续费',fmt(d.quote.fee))
    row('领款截止高度',Math.min(d.height+31,d.earliest-6))
    row('最早可退款区块',d.earliest)
    row('竞争风险','卖家已签。历史双签交易和到期退款不会自动作废，同一锁款只能确认一笔。')
    el('hint').textContent='只签本次分账，不再追加累计付款单。把双方签好的原单交给卖家提交，以链上确认为准。'
    el('approve').textContent='确认并签署这一笔分账'
    return
  }
  if(!pair) {
    row('锁款所在高度',d.height)
    row('上次累计金额',fmt(d.prior))
    row('本次增加',fmt(outputs[0].value-d.prior))
    row('距最早退款还有',d.remaining+' 块')
  }
  row(pair?'锁款金额':'本次累计支付给卖家',fmt(outputs[0].value))
  if(outputs.length>1)row('退回本钱包',fmt(outputs[1].value))
  row('每千字节费率',fmt(rate))
  row('合计手续费',fmt(d.quote.fee))
  const {withChange,full,gap}=d.range
  const span=r=>r ? r.map(fmt).join(' 至 ') : '无'
  row('卖家累计净额 · 有找零',span(withChange))
  row('全额 · 无找零',fmt(full))
  row('不可签的中间金额',span(gap))
  if(pair){
    row('按当前链头估计的锁款高度',d.candidate)
    row('预计锁款高度 / 余量 / 暂停线',[d.expectedHeight,d.margin,d.pause].join(' / '))
    row('退款手续费',fmt(d.refundFee))
    row('退回本钱包的净额',fmt(d.refundNet))
  }
  const height=pair?d.candidate:d.height
  const tip=pair?height-1:d.earliest-d.remaining
  const deadline=Math.min(height+31,d.earliest-6)
  const ahead=deadline-3
  row('卖家最终截止'+(pair?'（预计）':''),deadline)
  row(tip>=deadline-5?'临近截止 · 提前结账':'提前结账',
    '第 '+ahead+' 块，'+(tip>=ahead?'已到时间':'还剩 '+(ahead-tip)+' 块')+
    '。截止前 5 块提醒，前 3 块起停止追加付款单。若先低于暂停线，提前停签。短窗口内，锁款满 6 次确认、未低于暂停线且未到最终截止时仍可签首张。')
  row('自动结账条件','须卖家在线、后台运行且钱包已解锁。空闲 10 分钟会锁定，须卖家本人重新解锁。平台不保管卖家钥匙，也不代签。')
  row('收款风险','到提前结账时间且锁款满 6 次确认，卖家后台按已收最高金额尝试结账。提前发出也不保证先上链。双方已签的交易不会因截止自动失效。')
  row('最早可退款区块',d.earliest)
  el('hint').textContent=pair?'先封存锁款，再签退款。只将退款请求发送给卖家。收到完整有效的退款后才能提交原锁款。':
    '旧付款单不会自动作废。只确认本次累计总额。提前发出不等于保证到账。'
  el('approve').textContent=pair?'同意一起签署':'同意本笔累计金额'
}
