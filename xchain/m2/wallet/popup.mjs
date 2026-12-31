import { network } from '../../m2/sdk/sdk.mjs'
import { showOrder } from '../../pr1/wallet/order-popup.mjs'
const el=id=>document.getElementById(id)
const token=location.hash.slice(1)
const send=op=>chrome.runtime.sendMessage({op,token})
function row(name,value) {
  const tag=document.createElement('dt'), text=document.createElement('dd')
  tag.textContent=name
  text.textContent=value
  el('rows').append(tag,text)
}
const fmt=x=>x.toLocaleString('en-US')
try {
  const {ok,result:d}=await send('view')
  if (!ok) throw Error()
  el('origin').textContent=d.origin
  el('caption').textContent=({connect:'共享收款地址',signMessage:'签署网页消息',
    pay:'确认直接付款',release:'确认双方放款',split:'确认双方平分'})[d.op]
  row('当前网络',network)
  row('我的地址',d.address)
  if (d.op==='connect') {
    el('hint').textContent='该网站将获得本次收款地址。'
    el('approve').textContent='同意共享'
  } else if (d.op==='signMessage') {
    row('网页原文',d.message)
    el('hint').textContent='只签署这个网站的消息。不要签署自己看不懂的内容。'
  } else if(d.control || ['pair','sealed','cumulative','proportional'].includes(d.op)) {
    showOrder(d,el,row,fmt)
  } else {
    const {source, outputs}=d.plan
    row('输入 · 测试币最小单位',fmt(source.value))
    row('资金来源',source.txid+' #'+source.vout)
    if(d.owners.length===2) {
      row('共同地址',source.address)
      row('另一位签署人',d.owners.find(a=>a!==d.address))
    }
    for(const [i,out] of outputs.entries()){
      row((i===1&&d.op==='pay'?'退回本钱包':'收款方 '+(i+1))+' · '+fmt(out.value),out.address)
    }
    for (const pair of d.locks) {
      el('caption').textContent='存入双方共同地址（没有预签退款）'
      row('双方地址',pair.join('\n'))
    }
    row('交易体积与费率',fmt(d.quote.bytes)+' 字节 · 每千字节 '+fmt(d.quote.rate))
    row('合计手续费',fmt(d.quote.fee))
    if (d.op!=='pay') row('签字进度',d.hasShare?'对方签名已验证，你是第二位':'你是第一位，仍需对方同意')
    const risk=d.locks.length || d.op!=='pay'
      ?'仅双方签名后才能放款。若一方一直不签，资金可能永久锁定。'
      :'签名将授权花费这笔测试币。核对收款地址、找零与手续费后再确认。'
    el('hint').textContent='签前将再次查账，签后可导出原文。'+risk
  }
  if (d.plan) row('独立节点已核对金额和脚本', '未花费 · '+d.confirmations+' 次确认')
  if (d.recovery && !d.action) {
    el('caption').textContent='取回已签原文'
    el('hint').textContent='将向原网页返回此前签署的同一份交易，网页可以广播。不会产生新签名。'
    el('approve').textContent='同意取回原文'
  }
  el('approve').disabled=false
} catch {el('hint').textContent='签名请求不可用，请关闭窗口。'}
function decide(op){
  el('approve').disabled=el('cancel').disabled=true
  send(op).catch(()=>{}).finally(()=>window.close())
}
el('approve').onclick=()=>decide('approve')
el('cancel').onclick=()=>decide('reject')
