import { stage,discard,maxArchiveBytes } from './storage.mjs'
import { network } from '../../m2/sdk/sdk.mjs'

// Give a specific reason before allocating any local pages. The worker
// independently verifies the network and authenticated genesis on import.
export async function readRecoveryFile(file) {
  if(!file || file.size>maxArchiveBytes)throw Error('STORAGE')
  const archive=JSON.parse(await file.text())
  if(archive?.network!==undefined && archive.network!==network)throw Error('WRONG_NETWORK')
  return archive
}

// Dashboard only. Never let a site choose files or see a recovery credential.
export function recoveryUI({rpc,refresh,notice,explain}) {
  const el=id=>document.getElementById(id)
  el('upgrade').onsubmit=async event=>{
    event.preventDefault()
    const form=event.currentTarget
    let backup
    el('upgradeButton').disabled=true
    try {
      backup=await stage(chrome.storage.local,await readRecoveryFile(el('upgradeFile').files[0]),true)
      await rpc({op:'upgrade',backup,password:el('upgradePassword').value})
      await refresh()
      notice('已核对旧记录并保留旧文件。新副本仍只读，请用最新独立回执启用。')
    } catch(e) {
      await discard(chrome.storage.local,backup).catch(()=>{})
      notice('补充失败。'+(['WRONG_NETWORK','SEED_ONLY','OLD_BACKUP','STORAGE'].includes(e.message)?
        explain(e):'请用同一钱包的最新完整备份，核对口令和文件是否完整。'))
    } finally {form.reset();el('upgradeButton').disabled=false}
  }
  el('supplement').onsubmit=async event=>{
    event.preventDefault()
    const form=event.currentTarget
    el('supplementButton').disabled=true
    try {
      const file=el('packetFile').files[0]
      if(!file || file.size>65536)throw Error('REFUND')
      await rpc({op:'restoreWithheld',packet:JSON.parse(await file.text())})
      await refresh()
      notice('已核对旧锁款和双方签字，未签新单、未广播。请重新保存最新备份和独立回执。')
    } catch(e) {notice(explain(e))}
    finally {form.reset();el('supplementButton').disabled=false}
  }
  return s=>{
    el('handoverAck').checked=false
    el('upgrade').reset()
    el('supplement').reset()
    el('recoveryText').replaceChildren()
    el('handoverArea').hidden=!!s.readonly
    el('confirmLatest').hidden=!!s.retired
    el('upgrade').hidden=!!s.retired
    el('supplement').hidden=!s.incomplete || s.readonly
    el('backup').disabled=!!s.readonly && !s.retired
    if(!s.address)return
    const {mode,count,orders,gaps,gapCount}=s.recovery
    const lines=['设备代次 '+s.device+' · '+count+' 条记录 · '+orders+' 笔共签订单']
    if(s.retired)lines.push('此设备已交接，停止签字。下载失败可重试下载，再单独保存回执。')
    else if(s.readonly){
      if(s.upgraded)lines.push('已核对并补充同一钱包的历史，等待独立回执。')
      lines.push(mode==='handover'?'已核对原设备交接记录。请再核对独立回执。':
        mode==='legacy'?'旧备份没有独立回执校验信息，无法判断还有哪些新记录。请在原设备升级并导出最新资料，再在下方补充。':
        '缺少交接记录。旧设备仍可用时请先在原机停签交接。若旧设备已损坏或遗失，确认不再使用后才可接替。')
    }
    for (const gap of gaps)lines.push(gap.id+' '+(gap.withheld?'缺少锁款原文，核对回执后可补充原订单包。':
      gap.requested?'缺少完整退款单，请向卖家索取原退款单。':'未保存退款请求，请核账后接续。'))
    if(gapCount>gaps.length)lines.push('以上为前 '+gaps.length+' 笔。请在已签记录中核对其余订单。')
    if(gapCount)lines.push('若各处都没有原始退款单，不能保证到期能取回。')
    for(const text of lines) {
      const p=document.createElement('p')
      p.textContent=text
      el('recoveryText').append(p)
    }
  }
}
