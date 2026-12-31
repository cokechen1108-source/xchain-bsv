import {settlementPanel} from '../../pr1/wallet/settlement-panel.mjs'
import { network, genesis } from '../sdk/sdk.mjs'
import { downloadBackup, stage, discard } from '../../pr1/wallet/storage.mjs'
import { recoveryUI,readRecoveryFile } from '../../pr1/wallet/recovery-ui.mjs'
const el=id=>document.getElementById(id)
el('chain').textContent=network+' · '+genesis
el('rate').defaultValue=el('rate').min
const rpc=async msg=>{
  const answer=await chrome.runtime.sendMessage(msg)
  if(!answer?.ok)throw Object.assign(Error(answer?.code),{hint:answer?.hint})
  return answer.result
}
let screen='create', signed, exported
const explain=e=>e.hint||({
  INTERRUPTED:'原来源已保留。请在“锁款中断核账”核对原单，其他资金和加密备份不受影响。',
  FROZEN:'本单已暂停付款和分账，请在结账冻结栏核对状态，等待双方确认。',
  SETTLED:'该订单已收到结账通知或查到锁款被占用，不能再签付款或分账。请核对链上结果。',
  VERSION:'新签署请求只接受第 1 版交易。',
  FEE_RATE:'缺少有效费率或低于钱包配置。请核对每千字节的最小单位数。',
  ORDER:'订单不匹配或付款没有增加。请核对锁款、卖家、费率和上一笔累计金额。',
  HEIGHT:'预计锁款高度已变化。请核对本机当前高度后重新确认。',
  PAUSED:'退款剩余窗口不足或领款已截止，请暂停交付。',
  REFUND:'退款单不匹配、签名错误或该单已保存。请核对原始记录，不要重新签署。',
  DUST:'收款和找零都须至少 10 个最小单位。请调整金额，本次没有签字或增加手续费。',
  UNVERIFIED:'本机无法证明备份最新，保持只读。请核对同次导出的独立回执序号、全部 64 位指纹和旧设备停用情况。只有旧版指纹时保持只读。',
  INCOMPLETE:'本单缺少锁款原文，已保留原交易号并锁定来源。请保留原设备并人工核对，切勿重新签锁款。',
  OLD_BACKUP:'备份早于本机记录或签字历史不一致，停止恢复和签字。请保留原件核对。',
  WRONG_NETWORK:'备份属于旧链或其他网络，本钱包不能导入。请检查页面顶部的链和网络。钱包未更改。',
  SEED_ONLY:'第 1 版备份只含种子，无法列出缺少哪些签字或订单，已拒绝恢复和签字。请从原设备导出带签字记录的最新第 3 版完整备份，分开保存独立回执。原机丢失时可向卖家索取原始退款单。',
  ALREADY_SIGNED:'这笔来源已签署，请到下方取回原文，不要重新签署。', DENIED:'已取消签署。',
  CLOSED:'确认窗口已关闭。', LOCKED:'请先解锁钱包。', BUSY:'尚有其他操作，请稍后核对。',
  INVALID_TARGET:'收款目标必须是本链抗量子单签或公钥摘要不同且按升序排列的双签地址。',
  NODE:'无法连接本机可信节点，已停止。', SPENT:'该来源已花费、待花费或不存在，已停止。',
  MISMATCH:'来源金额或锁定脚本与节点不符，已拒绝签署。', UNCONFIRMED:'该来源尚未确认或奖励尚未成熟。',
  STORAGE:'加密记录未写入，未返回签名。请核对本机存储。', MISSING:'找不到对应的原始签署记录。'
})[e.message]||'请检查交易来源、金额、地址和另一方的签名。'
const notice=(text='')=>{el('notice').textContent=text;el('notice').hidden=!text}
function screenFor(mode,address='',readonly=false,incomplete=false) {
  el('readonly').hidden=!readonly
  el('incomplete').hidden=!incomplete
  el('payments').hidden=readonly
  el('backup').disabled=readonly
  exported=undefined
  el('receipt').disabled=true
  el('confirmLatest').reset()
  screen=mode
  el('login').hidden=!!address
  el('dashboard').hidden=!address
  el('address').textContent=address
  el('login').reset()
  el('filegroup').hidden=mode!=='restore'
  el('file').required=mode==='restore'
  el('again').hidden=mode!=='create'
  el('confirm').required=mode==='create'
  el('restore').hidden=mode==='unlock'
  el('restore').textContent=mode==='create'?'从备份恢复':'返回创建'
  el('title').textContent=({create:'创建测试钱包',restore:'恢复测试钱包',unlock:'解锁测试钱包'})[mode]||''
  el('enter').textContent=({create:'创建钱包',restore:'恢复钱包',unlock:'解锁钱包'})[mode]||''
  if (!address) {
    el('settlement').open=false
    el('chosenOrder').replaceChildren()
    for(const id of ['controlFile','originalRefund'])el(id).value=''
    for(const id of ['controlResult','orderState','refundResult'])el(id).textContent=''
    signed=undefined
    el('saved').replaceChildren()
    el('journal').hidden=true
    el('logstatus').textContent=''
    el('send').reset()
    el('refundFile').value=''
    el('result').hidden=true
    el('review').hidden=false
    el('transaction').textContent=el('feedback').textContent=''
    modeChange()
  }
}
const showRecovery=recoveryUI({rpc,refresh,notice,explain})
async function refresh(){
  const s=await rpc({op:'state'})
  if (s.address) screenFor('open',s.address,s.readonly,s.incomplete)
  else if(s.saved) screenFor('unlock')
  else screenFor('create')
  showRecovery(s)
}
function save(data, name) {
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([JSON.stringify(data)],{type:'application/json'}))
  a.download=name+'.json'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),3000)
}
el('restore').onclick=()=>{notice();screenFor(screen==='restore'?'create':'restore')}
el('login').onsubmit=async e=>{
  e.preventDefault()
  const password=el('password').value
  if (screen==='create' && password!==el('confirm').value) return notice('两次密码不一致。')
  if (el('enter').disabled) return
  el('enter').disabled=el('restore').disabled=true
  let backup
  try {
    if (screen==='restore') {
      backup=await stage(chrome.storage.local,await readRecoveryFile(el('file').files[0]))
    }
    await rpc({op:screen,password,backup})
    await refresh()
    notice()
  } catch(error) {
    await discard(chrome.storage.local,backup).catch(()=>{})
    notice(['SEED_ONLY','OLD_BACKUP','WRONG_NETWORK'].includes(error.message)?explain(error):'无法核验备份。请检查口令、文件完整性、网络和可用空间。钱包未更改。')
  }
  finally {
    el('password').value=el('confirm').value=''
    el('enter').disabled=el('restore').disabled=false
  }
}
el('confirmLatest').onsubmit=async event=>{
  event.preventDefault()
  el('enable').disabled=true
  try {
    await rpc({op:'confirmLatest',serial:el('serial').value,fingerprint:el('fingerprint').value,acknowledged:el('acknowledged').checked})
    await refresh()
    notice('新设备已接替。请向卖家交接设备通知，立即更新备份和独立回执。')
  } catch(error) {notice(explain(error))}
  finally {el('enable').disabled=false}
}
el('copy').onclick=async()=>{await navigator.clipboard.writeText(el('address').textContent);notice('已复制收款地址。')}
el('lock').onclick=async()=>{await rpc({op:'lock'});notice();await refresh()}
el('backup').onclick=()=>exportFiles(false)
el('handover').onclick=()=>{
  if(!el('handoverAck').checked)return notice('请先阅读并确认停用旧设备。')
  return exportFiles(true)
}
async function exportFiles(handover){
  exported=undefined
  el('receipt').disabled=true
  el('backup').disabled=true
  el('handover').disabled=true
  try {
    const {archive,receipt,stamp,withheld}=await downloadBackup(rpc,chrome.storage.local,handover)
    if(handover)await refresh()
    save(archive,'xchain-pq-backup')
    exported={stamp,receipt}
    el('receipt').disabled=false
    el('backup').disabled=false
    notice((handover?'本机已停止签字。':'')+(withheld?'仍有旧订单缺少原文，保留原机并核账。':'')+
      '确认备份下载成功后，请点“另存独立回执”。将回执、密码与备份分开保存，旧备份作废。')
  } catch(e) {await refresh();notice(explain(e))}
  finally {el('handover').disabled=false}
}
el('receipt').onclick=async()=>{
  try {
    const snapshot=exported
    if (!snapshot) throw Error('OLD_BACKUP')
    await rpc({op:'backupStatus',stamp:snapshot.stamp})
    if (snapshot!==exported) throw Error('OLD_BACKUP')
    save(snapshot.receipt,'xchain-pq-receipt')
    notice('请核对独立回执已下载，转存至另一处。恢复时需要序号及全部 64 位历史指纹。')
  } catch(e) {await refresh();notice(explain(e))}
}
el('history').onclick=async()=>{
  el('saved').replaceChildren()
  el('journal').hidden=true
  try {
    const {items}=await rpc({op:'list'})
    const title={proportional:'分账退款半签',pair:'共签锁款或退款请求',sealed:'完整退款单',cumulative:'累计付款单',pay:'付款',record:'公开记录',release:'共同放款',split:'共同平分'}
    for(const {op,txid,vout,origin,amount,withheld} of items.reverse()){
      const option=document.createElement('option')
      option.value=JSON.stringify({txid,vout,amount})
      option.textContent=(withheld?'缺原文，请人工核对 · ':'')+title[op]+(['cumulative','proportional'].includes(op)?' '+amount:'')+' · '+origin+' · '+txid+' #'+vout
      el('saved').append(option)
    }
    el('journal').hidden=!items.length
    el('logstatus').textContent=items.length?'请选择要取回的原始记录。':'当前备份没有已签记录。'
  } catch(e) {el('logstatus').textContent=explain(e)}
}
el('retrieve').onclick=async()=>{
  el('retrieve').disabled=true
  try {
    const {amount,...source}=JSON.parse(el('saved').value)
    const original=await rpc({op:'retrieve',source,amount})
    save(original,'xchain-pq-original')
    el('logstatus').textContent=original.buyerRefundShare?'仅导出退款请求。未释放锁款原文。':'已导出原始签署结果。未重新签字，未广播。'
  } catch(e) {el('logstatus').textContent=explain(e)}
  finally {el('retrieve').disabled=false}
}
const mode=()=>el('mode').value
function modeChange(){
  const funding=['pay','joint','pair','cumulative'].includes(mode())
  const pair=mode()==='pair', proportional=mode()==='proportional'
  el('bpsbox').hidden=el('bps').disabled=!proportional
  el('bps').required=proportional
  el('oldratebox').hidden=el('oldrate').disabled=mode()!=='cumulative'
  el('terms').hidden=el('terms').disabled=!pair
  el('warning').textContent=proportional?'先扣手续费，卖家向下取整，余数归买家。卖家须确认同一笔分账。原退款单仍保留。':
    pair?'一次确认两份单据。先交给卖家退款请求。退款单保存前不要广播锁款，否则卖家失联时钱可能卡住。请保留本机资料。':
    mode()==='cumulative'?'输入已确认的共同锁款和累计总额，不能填写本次增量。提前发出不等于保证到账。':
    '普通共同存款没有预签退款。一方一直不签，资金可能永久锁定。'
  el('peerbox').hidden=el('warning').hidden=mode()==='pay'
  el('tobox').hidden=['joint','split','pair','cumulative','proportional'].includes(mode())
  el('amountbox').hidden=!funding
  el('sharebox').hidden=funding||proportional
  el('to').required=!el('tobox').hidden
  el('other').required=mode()!=='pay'
  el('amount').required=funding
  el('share').value=''
}
el('mode').onchange=modeChange
el('send').onsubmit=async e=>{
  e.preventDefault()
  if (el('review').disabled || el('review').hidden) return
  el('review').disabled=true
  el('result').hidden=true
  signed=undefined
  el('feedback').textContent=''
  try {
    const val=id=>el(id).value.trim()
    const one=el('address').textContent
    const both=mode()==='pay'?null:(await rpc({op:'joint',other:val('other')})).address
    const op=mode()==='joint'?'pay':mode()
    const source={txid:val('txid'),vout:Number(val('vout')),value:Number(val('value')),
                  address:op==='pay'||op==='pair'?one:both}
    const r={network,op,id:crypto.randomUUID(),source,rate:Number(val('rate'))}
    if (['pair','cumulative','proportional'].includes(op)) r.seller=val('other')
    else if (op!=='split') r.to=mode()==='joint'?both:val('to')
    if (op==='proportional') r.sellerBps=Number(val('bps'))
    if (op==='cumulative' && val('oldrate')) r.previousRate=Number(val('oldrate'))
    if (op==='pair') Object.assign(r,{expectedHeight:Number(val('height')),margin:Number(val('margin')),pause:Number(val('pause'))})
    if (['pay','pair','cumulative'].includes(op)) r.amount=Number(val('amount'))
    else if (op!=='proportional' && val('share')) {
      const part=JSON.parse(val('share'))
      r.share=part.share??part
    }
    signed=await rpc({op:'request',request:r})
    el('review').hidden=true
    el('outcome').textContent=signed.buyerRefundShare?'锁款原文已封存。仅将退款请求交给卖家':signed.transaction?'已签署，尚未广播':'请将部分签名交给另一方'
    el('transaction').textContent=signed.transaction?.txid||signed.refundPlan?.source.txid||'双方必须核对同一来源、金额、费率和去向。'
    el('result').hidden=false
    notice('签字已保存，请立即导出最新备份，另存最新独立回执。退款单保存前请保留本机资料。')
  } catch(e) {
    el('feedback').textContent=explain(e)
  } finally { el('review').disabled=false }
}
el('seal').onclick=async()=>{
  const file=el('refundFile').files[0]
  el('seal').disabled=true
  el('feedback').textContent=''
  el('result').hidden=true
  signed=undefined
  try {
    if(!file || file.size>40000)throw Error('REFUND')
    signed=await rpc({op:'sealRefund',response:JSON.parse(await file.text())})
    el('outcome').textContent='退款单已验签、已保存。仅在本机提交原始锁款'
    el('transaction').textContent=signed.transaction.txid
    el('result').hidden=false
    el('feedback').textContent='请重新保存最新备份及独立回执。原文和退款单仅供自己保管。'
  } catch(e){el('feedback').textContent=explain(e)}
  finally {el('seal').disabled=false;el('refundFile').value='';el('review').hidden=false}
}
el('markClosed').onclick=async()=>{
  const file=el('closureFile').files[0]
  try {
    if (!file || file.size>9000)throw Error('ORDER')
    await rpc({op:'closure',network,id:crypto.randomUUID(),notice:JSON.parse(await file.text())})
    notice('已核验卖家通知并停止本单新签。请更新备份，另存回执。实际到账仍须查链。')
  } catch(error) {notice(explain(error))}
  finally {el('closureFile').value=''}
}
el('download').onclick=()=>{
  if (signed) {
    save(signed,signed.buyerRefundShare?'xchain-refund-request':signed.refund?'xchain-sealed-pair':'xchain-pq-signed')
    el('review').hidden=false
  }
}
import {installReconciliation} from '../../pr1/wallet/reconcile-ui.mjs'
installReconciliation({el,rpc,save,explain})
settlementPanel({rpc,save,el,explain})
await refresh()
setInterval(async()=>{
  if(screen==='open' && !(await rpc({op:'state'})).address) await refresh()
},15000)
