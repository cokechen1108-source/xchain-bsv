import { chooseBackup, writeBackup } from '../../review8/wall/backup.mjs'
import { network, genesis } from '../sdk/sdk.mjs'
import { downloadBackup, stage, discard, maxArchiveBytes } from '../../pr1/wallet/storage.mjs'
const el=id=>document.getElementById(id)
el('chain').textContent=network+' · '+genesis
const rpc=async msg=>{
  const answer=await chrome.runtime.sendMessage(msg)
  if(!answer?.ok)throw Object.assign(Error(answer?.code),{hint:answer?.hint})
  return answer.result
}
let screen='create', signed, exported
const explain=e=>e.hint||({
  ORDER:'订单不匹配或付款没有增加。请核对锁款、卖家、费率和上一笔累计金额。',
  HEIGHT:'预计锁款高度已变化。请核对本机当前高度后重新确认。',
  PAUSED:'退款剩余窗口不足或领款已截止，请暂停交付。',
  REFUND:'退款单不匹配、签名错误或该单已保存。请核对原始记录，不要重新签署。',
  DUST:'收款和找零都须至少 10 个最小单位。请调整金额，本次没有签字或增加手续费。',
  UNVERIFIED:'本机无法证明备份最新，保持只读。请核对独立留存的最新签字序号和完整历史指纹。',
  INCOMPLETE:'本单缺少锁款原文，已保留原交易号并锁定来源。请保留原设备并人工核对，切勿重新签锁款。',
  OLD_BACKUP:'备份早于本机记录或签字历史不一致，停止恢复和签字。请保留原件核对。',
  SEED_ONLY:'第 1 版备份只含种子，缺少签字记录，已拒绝恢复和签字。请在空白配置中使用带签字记录的最新第 3 版完整备份。',
  ALREADY_SIGNED:'这笔来源已签署，请到下方取回原文，不要重新签署。', DENIED:'已取消签署。',
  CLOSED:'确认窗口已关闭。', LOCKED:'请先解锁钱包。', BUSY:'尚有其他操作，请稍后核对。',
  INVALID_TARGET:'收款目标必须是本链抗量子单签或公钥摘要不同且按升序排列的双签地址。',
  NODE:'无法连接本机可信节点，已停止。请检查查账服务和本次查账令牌。', SPENT:'该来源已花费、待花费或不存在，已停止。',
  MISMATCH:'来源金额或锁定脚本与节点不符，已拒绝签署。', UNCONFIRMED:'该来源尚未确认或奖励尚未成熟。',
  STORAGE:'加密记录未写入，未返回签名。请核对本机存储。', MISSING:'找不到对应的原始签署记录。'
})[e.message]||'请检查交易来源、金额、地址和另一方的签名。'
const notice=(text='')=>{el('notice').textContent=text;el('notice').hidden=!text}
el('pairGuard').onsubmit=async event=>{
  event.preventDefault()
  const guardToken=el('guardToken').value
  el('pairGuard').reset()
  if(!/^[0-9a-f]{64}$/.test(guardToken))return notice('查账令牌格式错误。')
  try {
    await chrome.storage.session.set({guardToken})
    notice('已保存本次查账令牌。首次查账时会核对，关闭浏览器后失效。')
  } catch {notice('查账令牌未保存，请重新设置。')}
}
function screenFor(mode,address='',readonly=false,incomplete=false) {
  el('readonly').hidden=!readonly
  el('incomplete').hidden=!incomplete
  el('payments').hidden=readonly
  el('backup').disabled=el('pickBackup').disabled=readonly
  el('pairGuard').reset()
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
async function refresh(){
  const s=await rpc({op:'state'})
  if (s.address) screenFor('open',s.address,s.readonly,s.incomplete)
  else if(s.saved) screenFor('unlock')
  else screenFor('create')
}
function save(data, name) {
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([JSON.stringify(data)],{type:'application/json'}))
  a.download=name+'.json'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),3000)
}
el('restore').onclick=()=>{notice();screenFor(screen==='restore'?'create':'restore')}
el('login').addEventListener('invalid',()=>{
  el('password').value=el('confirm').value=''
  notice('请核对备份和至少 12 位的测试密码。')
},true)
el('pairGuard').addEventListener('invalid',()=>el('pairGuard').reset(),true)
el('login').onsubmit=async e=>{
  e.preventDefault()
  let password=el('password').value
  const mismatch=screen==='create' && password!==el('confirm').value
  el('password').value=el('confirm').value=''
  if (mismatch) return notice('两次密码不一致。')
  if (el('enter').disabled) return
  el('enter').disabled=el('restore').disabled=true
  let backup
  try {
    if (screen==='restore') {
      const file=el('file').files[0]
      if (!file || file.size>maxArchiveBytes)throw Error()
      backup=await stage(chrome.storage.local,JSON.parse(await file.text()))
    }
    const {address,readonly,incomplete}=await rpc({op:screen,password,backup})
    screenFor('open',address,readonly,incomplete)
    notice()
  } catch(error) {
    await discard(chrome.storage.local,backup).catch(()=>{})
    notice(['SEED_ONLY','OLD_BACKUP'].includes(error.message)?explain(error):'请检查备份文件、可用空间和密码，钱包未更改。')
  }
  finally {
    password=undefined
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
    notice('已记录本机人工确认，签字后请立即更新备份。')
  } catch(error) {notice(explain(error))}
  finally {el('enable').disabled=false}
}
el('copy').onclick=async()=>{await navigator.clipboard.writeText(el('address').textContent);notice('已复制收款地址。')}
el('lock').onclick=async()=>{await rpc({op:'lock'});notice();await refresh()}
el('pickBackup').onclick=()=>backup(true)
el('backup').onclick=()=>backup(false)
async function backup(choose){
  notice()
  exported=undefined
  el('receipt').disabled=true
  el('pickBackup').disabled=el('backup').disabled=true
  try {
    const handle=choose?await chooseBackup():null
    const {archive,receipt,stamp,withheld}=await downloadBackup(rpc,chrome.storage.local)
    if (handle) {
      await writeBackup(handle,archive)
      await rpc({op:'backupStatus',stamp})
    } else save(archive,'xchain-pq-backup')
    exported={stamp,receipt}
    el('receipt').disabled=false
    el('backup').disabled=el('pickBackup').disabled=false
    notice((handle?'已保存到所选位置并读回核对一致。':
      (choose?'浏览器不支持选择保存位置，已请求普通下载。':'')+
      '确认下载成功后，立刻将备份移到加密的离线介质，核实副本可读，再删除下载目录里的原文件。') +
      (withheld?'这份备份不含未封存订单的锁款原文和签字。核对回执后，只有缺原文的订单受限。请另存本次回执，保留原设备。退款单保存前不要广播锁款，否则卖家失联时钱可能卡住。':
      '请点“另存独立回执”，将回执、密码与备份分开保存，作废旧备份。'))
  } catch(e) {
    await refresh()
    notice(!choose?explain(e):e.name==='AbortError'?'已取消，未转为普通下载。':
      '备份未核实，请保留原件。请选新建的 .json 文件，不要覆盖回执或其他文件。')
  }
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
    const title={pair:'共签锁款或退款请求',sealed:'完整退款单',cumulative:'累计付款单',negotiated:'已签协商分账',pay:'付款',record:'公开记录',release:'共同放款',split:'共同平分'}
    for(const {op,txid,vout,origin,amount,withheld} of items.reverse()){
      const option=document.createElement('option')
      option.value=JSON.stringify({txid,vout,amount})
      option.textContent=(withheld?'缺原文，请人工核对 · ':'')+title[op]+(op==='cumulative'?' '+amount:'')+' · '+origin+' · '+txid+' #'+vout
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
    const q={op:'retrieve',source,amount}
    const original=await rpc(q).catch(error=>{
      if (error.message!=='FEE' || !error.hint) throw error
      if (!confirm('上次中断，尚需签署退款单。'+error.hint+' 是否继续签字？')) throw Error('DENIED')
      return rpc({...q,acceptFee:error.hint})
    })
    save(original,'xchain-pq-original')
    el('logstatus').textContent=original.buyerRefundShare?'仅导出退款请求。未释放锁款原文。':'已导出原始签署结果。未重新签字，未广播。'
  } catch(e) {el('logstatus').textContent=explain(e)}
  finally {el('retrieve').disabled=false}
}
const mode=()=>el('mode').value
function modeChange(){
  const funding=['pay','joint','pair','cumulative'].includes(mode())
  const pair=mode()==='pair'
  const negotiated=mode()==='negotiated'
  el('terms').hidden=el('terms').disabled=!pair
  el('warning').textContent=pair?'一次确认两份单据。先交给卖家退款请求。退款单保存前不要广播锁款，否则卖家失联时钱可能卡住。请保留本机资料。':
    mode()==='cumulative'?'输入已确认的共同锁款和累计总额，不能填写本次增量。提前发出不等于保证到账。':
    negotiated?'请粘贴卖家已签的协商单。按扣费后的金额分账，签后不能再追加。历史双签交易仍可竞争。':
    '普通共同存款没有预签退款。一方一直不签，资金可能永久锁定。'
  el('peerbox').hidden=el('warning').hidden=mode()==='pay'
  el('tobox').hidden=['joint','split','pair','cumulative','negotiated'].includes(mode())
  el('amountbox').hidden=!funding
  el('sharebox').hidden=funding
  el('sharelabel').textContent=negotiated?'卖家签好的协商单（必填）':'对方的部分签名（可选）'
  el('share').required=negotiated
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
    if (['pair','cumulative','negotiated'].includes(op)) r.seller=val('other')
    else if (op!=='split') r.to=mode()==='joint'?both:val('to')
    if (op==='pair') Object.assign(r,{expectedHeight:Number(val('height')),margin:Number(val('margin')),pause:Number(val('pause'))})
    if (['pay','pair','cumulative'].includes(op)) r.amount=Number(val('amount'))
    else if (op==='negotiated') r.agreement=JSON.parse(val('share'))
    else if (val('share')) {
      const part=JSON.parse(val('share'))
      r.share=part.share??part
    }
    signed=await rpc({op:'request',request:r})
    el('review').hidden=true
    el('outcome').textContent=signed.shares?'分账已双签，尚未广播。请导出原单交给卖家提交。':
      signed.buyerRefundShare?'锁款原文已封存。仅将退款请求交给卖家':signed.transaction?'已签署，尚未广播':'请将部分签名交给另一方'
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
el('download').onclick=()=>{
  if (signed) {
    save(signed,signed.buyerRefundShare?'xchain-refund-request':signed.refund?'xchain-sealed-pair':'xchain-pq-signed')
    el('review').hidden=false
  }
}
await refresh()
setInterval(async()=>{
  if(screen==='open' && !(await rpc({op:'state'})).address) await refresh()
},15000)
