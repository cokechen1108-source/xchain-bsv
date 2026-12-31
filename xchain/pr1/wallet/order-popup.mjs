import {warning} from './settlement.mjs'
export function showOrder(d,el,row,fmt) {
  const pair=d.op==='pair', split=d.op==='proportional', refund=d.op==='sealed'
  const {source,outputs,rate}=d.plan
  const caption=text=>{el('caption').textContent=text}
  const decision=(notice,button)=>{
    el('hint').textContent=notice
    el('approve').textContent=button
  }
  row('资金来源',source.txid+' #'+source.vout)
  row('输入 · 测试币最小单位',fmt(source.value))
  row('买家与退款地址',d.address)
  row('卖家',d.seller)
  row('共同地址',pair?outputs[0].address:source.address)
  row('每千字节费率',fmt(rate))
  row(pair?'锁款手续费':'合计手续费',fmt(d.quote.fee))
  if(pair)row('若到期退款，两笔合计手续费',fmt(d.quote.fee+d.refundFee))
  row('最早可退款区块',d.earliest)
  if(d.lockId)row('原锁款编号',d.lockId)
  if(d.control) {
    if(['resumePayment','resumeSplit'].includes(d.op)){
      caption('换机或升级后交接原单')
      row('原单卖家所得',fmt(outputs[d.op==='resumeSplit'?1:0].value))
      if(d.op==='resumeSplit')row('原单卖家比例',d.plan.sellerBps+' / 10000')
      return decision(warning+' 仅补设备证明，不改交易。交接分账会冻结此单。','同意交出原单')
    }
    caption(d.op==='refundOnly'?'确认卖家发来的仅退款通知':'申请全额退款')
    row('退回买家',fmt(outputs[0].value))
    return decision(warning+' 确认后停止付款、分账和交付。等待对方确认，仅退款通知不代表到账。','确认停止收款并等待到期退款')
  }
  if(!pair)row('结账前请核对',warning+' 截止前五块自动发起冻结，到截止未确认则卖家停止结账。')
  if(refund) {
    row('退回买家的净额',fmt(outputs[0].value))
    caption('取回已保存的完整退款单')
    return decision('原网页将收到完整退款单，可到期提交。不会重新签字。','同意取回原文')
  }
  if(!pair) {
    row('锁款所在高度',d.height)
    row('领款截止高度',d.deadline)
    row('上次累计金额',fmt(d.prior))
    row('距最早退款还有',d.remaining+' 块')
  }
  if(split) {
    caption('确认一笔分账退款')
    row('卖家比例（万分比）',d.plan.sellerBps+' / 10000')
    row('扣费后余额',fmt(source.value-d.quote.fee))
    row('买家拿回',fmt(outputs[0].value))
    row('卖家获得',fmt(outputs[1].value))
    row('取整规则','扣费后按比例计算，卖家向下取整，全部余数归买家。')
    decision('确认后立即冻结该订单，停止签新付款单和分账单。卖家也确认同一笔交易后将自动提交。分账不会删除原退款单。分账、领款和到期退款只能有一笔上链。','同意本次分账')
  } else {
    if(!pair)row('本次增加',fmt(outputs[0].value-d.prior))
    row(pair?'锁款金额':'本次累计支付给卖家',fmt(outputs[0].value))
    if(outputs.length>1)row('退回本钱包',fmt(outputs[1].value))
    if(d.previousRate && d.previousRate!==rate)row('锁款时费率',fmt(d.previousRate))
    const {withChange,full,gap}=d.range
    const span=r=>r ? r.map(fmt).join(' 至 ') : '无'
    row('卖家累计净额 · 有找零',span(withChange))
    row('全额 · 无找零',full===null?'无':fmt(full))
    row('不可签的中间金额',span(gap))
    if(pair){
      caption('一起确认锁款与延时退款')
      row('按当前链头估计的锁款高度',d.candidate)
      row('预计锁款高度 / 余量 / 暂停线',[d.expectedHeight,d.margin,d.pause].join(' / '))
      row('退款手续费',fmt(d.refundFee))
      row('退回本钱包的净额',fmt(d.refundNet))
      decision('先封存锁款，再签退款。只交出退款请求。收到并保存有效的完整退款单后才能提交原锁款。','同意一起签署')
    } else {
      caption('确认新的累计付款总额')
      decision('旧付款单不会自动作废。买家确认冻结后卖家才能补签最高单并提交。提前发出不等于保证到账。','同意本笔累计金额')
    }
  }
  if(!d.action)return
  if(d.action==='seal'||d.action==='bundle') {
    caption(d.action==='seal'?'保存完整退款单并交出锁款原文':'取回已封存的锁款')
    return decision('该网页将收到完整订单包，可立即提交原锁款，也能到期提交原退款。只允许可信网页。','同意交出原文')
  }
  if(d.action==='resume'||d.action==='offer') {
    caption('继续原锁款的退款准备')
    return decision('仅交出退款请求。中断时只续签原来授权的退款，不会重签或交出锁款。','继续原订单')
  }
  caption('取回原买家签字')
  decision('将向原网页交出这笔半签，卖家补签后可以提交。不会重新签字。','同意取回原文')
}
