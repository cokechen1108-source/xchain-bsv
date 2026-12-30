import { network } from '../sdk/sdk.mjs'
import { readArchive, stage, discard, maxArchiveBytes } from '../../pr1/wallet/storage.mjs'
const el=id=>document.getElementById(id)
const rpc=async msg=>{
  const answer=await chrome.runtime.sendMessage(msg)
  if(!answer?.ok)throw Error(answer?.code)
  return answer.result
}
let screen='create', signed, exported
const explain=e=>({
  DUST:'收款和找零都须至少 10 个最小单位。请调整金额，本次没有签字或增加手续费。',
  UNVERIFIED:'本机无法证明备份最新，保持只读。请核对独立留存的最新签字序号和完整历史指纹。',
  OLD_BACKUP:'备份早于本机记录或签字历史不一致，停止恢复和签字。请保留原件核对。',
  SEED_ONLY:'第 1 版备份只含种子，缺少签字记录，已拒绝恢复和签字。请在空白配置中使用带签字记录的最新第 3 版完整备份。',
  ALREADY_SIGNED:'这笔来源已签署，请到下方取回原文，不要重新签署。', DENIED:'已取消签署。',
  CLOSED:'确认窗口已关闭。', LOCKED:'请先解锁钱包。', BUSY:'尚有其他操作，请稍后核对。',
  INVALID_TARGET:'收款目标必须是本链抗量子单签或公钥摘要不同且按升序排列的双签地址。',
  NODE:'无法连接本机可信节点，已停止。', SPENT:'该来源已花费、待花费或不存在，已停止。',
  MISMATCH:'来源金额或锁定脚本与节点不符，已拒绝签署。', UNCONFIRMED:'该来源尚未确认或奖励尚未成熟。',
  STORAGE:'加密记录未写入，未返回签名。请核对本机存储。', MISSING:'找不到对应的原始签署记录。'
})[e.message]||'请检查交易来源、金额、地址和另一方的签名。'
const notice=(text='')=>{el('notice').textContent=text;el('notice').hidden=!text}
function screenFor(mode,address='',readonly=false) {
  el('readonly').hidden=!readonly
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
    signed=undefined
    el('saved').replaceChildren()
    el('journal').hidden=true
    el('logstatus').textContent=''
    el('send').reset()
    el('result').hidden=true
    el('review').hidden=false
    el('transaction').textContent=el('feedback').textContent=''
    modeChange()
  }
}
async function refresh(){
  const s=await rpc({op:'state'})
  if (s.address) screenFor('open',s.address,s.readonly)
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
el('login').onsubmit=async e=>{
  e.preventDefault()
  const password=el('password').value
  if (screen==='create' && password!==el('confirm').value) return notice('两次密码不一致。')
  if (el('enter').disabled) return
  el('enter').disabled=el('restore').disabled=true
  let backup
  try {
    if (screen==='restore') {
      const file=el('file').files[0]
      if (!file || file.size>maxArchiveBytes)throw Error()
      backup=await stage(chrome.storage.local,JSON.parse(await file.text()))
    }
    const {address,readonly}=await rpc({op:screen,password,backup})
    screenFor('open',address,readonly)
    notice()
  } catch(error) {
    await discard(chrome.storage.local,backup).catch(()=>{})
    notice(['SEED_ONLY','OLD_BACKUP'].includes(error.message)?explain(error):'请检查备份文件、可用空间和密码，钱包未更改。')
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
    notice('已记录本机人工确认，签字后请立即更新备份。')
  } catch(error) {notice(explain(error))}
  finally {el('enable').disabled=false}
}
el('copy').onclick=async()=>{await navigator.clipboard.writeText(el('address').textContent);notice('已复制收款地址。')}
el('lock').onclick=async()=>{await rpc({op:'lock'});notice();await refresh()}
el('backup').onclick=async()=>{
  try {
    const {vault}=await rpc({op:'backup'})
    if (!vault) throw Error()
    const archive=await readArchive(chrome.storage.local,vault)
    const {vault:latest,receipt}=await rpc({op:'backup'})
    if (latest.bank!==vault.bank || latest.proof!==vault.proof) throw Error('OLD_BACKUP')
    save(archive,'xchain-pq-backup')
    exported={proof:vault.proof,receipt}
    el('receipt').disabled=false
    notice('确认备份下载成功后，请点“另存独立回执”，将回执、密码与备份分开保存，作废旧备份。')
  } catch(e) {await refresh();notice(explain(e))}
}
el('receipt').onclick=async()=>{
  try {
    const {vault}=await rpc({op:'backup'})
    if (!exported || exported.proof!==vault.proof) throw Error('OLD_BACKUP')
    save(exported.receipt,'xchain-pq-receipt')
    notice('请核对独立回执已下载，转存至另一处。恢复时需要序号及全部 64 位历史指纹。')
  } catch(e) {await refresh();notice(explain(e))}
}
el('history').onclick=async()=>{
  el('saved').replaceChildren()
  el('journal').hidden=true
  try {
    const {items}=await rpc({op:'list'})
    const title={pay:'付款',record:'公开记录',release:'共同放款',split:'共同平分'}
    for(const {op,txid,vout,origin} of items.reverse()){
      const option=document.createElement('option')
      option.value=JSON.stringify({txid,vout})
      option.textContent=title[op]+' · '+origin+' · '+txid+' #'+vout
      el('saved').append(option)
    }
    el('journal').hidden=!items.length
    el('logstatus').textContent=items.length?'请选择要取回的原始记录。':'当前备份没有已签记录。'
  } catch(e) {el('logstatus').textContent=explain(e)}
}
el('retrieve').onclick=async()=>{
  el('retrieve').disabled=true
  try {
    const source=JSON.parse(el('saved').value)
    const original=await rpc({op:'retrieve',source})
    save(original,'xchain-pq-original')
    el('logstatus').textContent='已导出原始签署结果。未重新签字，未广播。'
  } catch(e) {el('logstatus').textContent=explain(e)}
  finally {el('retrieve').disabled=false}
}
const mode=()=>el('mode').value
function modeChange(){
  const funding=['pay','joint'].includes(mode())
  el('peerbox').hidden=el('warning').hidden=mode()==='pay'
  el('tobox').hidden=['joint','split'].includes(mode())
  el('amountbox').hidden=!funding
  el('sharebox').hidden=funding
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
                  address:op==='pay'?one:both}
    const r={network,op,id:crypto.randomUUID(),source,rate:Number(val('rate'))}
    if (op!=='split') r.to=mode()==='joint'?both:val('to')
    if (op==='pay') r.amount=Number(val('amount'))
    else if (val('share')) {
      const part=JSON.parse(val('share'))
      r.share=part.share??part
    }
    signed=await rpc({op:'request',request:r})
    el('review').hidden=true
    el('outcome').textContent=signed.transaction?'已签署，尚未广播':'请将部分签名交给另一方'
    el('transaction').textContent=signed.transaction?.txid||'双方必须核对同一来源、金额、费率和去向。'
    el('result').hidden=false
    notice('签字已保存，请立即导出最新完整备份，另存最新独立回执并作废旧备份。')
  } catch(e) {
    el('feedback').textContent=explain(e)
  } finally { el('review').disabled=false }
}
el('download').onclick=()=>{
  if (signed) {
    save(signed,'xchain-pq-signed')
    el('review').hidden=false
  }
}
await refresh()
setInterval(async()=>{
  if(screen==='open' && !(await rpc({op:'state'})).address) await refresh()
},15000)
