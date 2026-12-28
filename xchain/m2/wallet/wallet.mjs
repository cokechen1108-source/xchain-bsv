const el=id=>document.getElementById(id)
const rpc=async msg=>{
  const answer=await chrome.runtime.sendMessage(msg)
  if(!answer?.ok)throw Error(answer?.code)
  return answer.result
}
let screen='create', signed
const notice=(text='')=>{el('notice').textContent=text;el('notice').hidden=!text}
function screenFor(mode,address='') {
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
    el('send').reset()
    el('result').hidden=true
    el('review').hidden=false
    el('transaction').textContent=el('feedback').textContent=''
    modeChange()
  }
}
async function refresh(){
  const s=await rpc({op:'state'})
  if (s.address) screenFor('open',s.address)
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
  try {
    let backup
    if (screen==='restore') {
      const file=el('file').files[0]
      if (!file || file.size>32768)throw Error()
      backup=JSON.parse(await file.text())
    }
    const {address}=await rpc({op:screen,password,backup})
    screenFor('open',address)
    notice()
  } catch { notice('请检查备份文件和密码，钱包未更改。') }
  finally {
    el('password').value=el('confirm').value=''
    el('enter').disabled=el('restore').disabled=false
  }
}
el('copy').onclick=async()=>{await navigator.clipboard.writeText(el('address').textContent);notice('已复制收款地址。')}
el('lock').onclick=async()=>{await rpc({op:'lock'});notice();await refresh()}
el('backup').onclick=async()=>{
  try {
    const {vault}=await rpc({op:'backup'})
    if (!vault) throw Error()
    save(vault,'xchain-pq-backup')
    notice('请把加密备份和测试密码分开保管。')
  } catch {await refresh();notice('请先解锁钱包。')}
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
    const r={network:'xchain-pq-m1',op,id:crypto.randomUUID(),source,rate:Number(val('rate'))}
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
  } catch(e) {
    const hints={ALREADY_SIGNED:'这笔来源已签署，请核对原记录。',DENIED:'已取消签署。',CLOSED:'确认窗口已关闭。',LOCKED:'请先解锁钱包。'}
    el('feedback').textContent=hints[e.message]||'请检查交易来源、金额、地址和另一方的签名。'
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
