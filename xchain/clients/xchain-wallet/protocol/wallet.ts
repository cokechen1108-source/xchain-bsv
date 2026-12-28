import {hexToBytes} from '@noble/hashes/utils.js'
import {maxArchive} from '../vault'
declare const MODE:string
const el=(id:string)=>document.getElementById(id)!
const input=(id:string)=>el(id) as HTMLInputElement
const form=(id:string)=>el(id) as HTMLFormElement
const show=(id:string,on:boolean)=>{el(id).hidden=!on}
const text=(id:string,value:string)=>{el(id).textContent=value}
const links:string[]=[]
let busy=false,until=0,lastTemporary=false,draft=''
text('mode',MODE+' · xchain-local-v2')
function clearFiles(){
  el('files').replaceChildren()
  links.splice(0).forEach(url=>URL.revokeObjectURL(url))
}
function file(name:string,data:string|Uint8Array,label:string) {
  const link=document.createElement('a')
  link.download=name
  link.textContent=label
  link.href=URL.createObjectURL(new Blob([typeof data==='string'?data:Uint8Array.from(data)],{type:'application/octet-stream'}))
  links.push(link.href)
  return link
}
async function send(op:string,payload={}) {
  const response=await chrome.runtime.sendMessage({op,...payload})
  if(!response?.ok) throw Error('钱包未接受请求')
  return response.result
}
function render({saved,locked,profile,ends}:any) {
  until=ends
  lastTemporary=!saved
  text('state',locked?'已锁定':saved?'已解锁，将于 '+new Date(ends).toLocaleTimeString()+' 前锁定':'临时账户 · 未保存')
  show('lock',saved && !locked)
  show('access',!saved || locked)
  show('account',!locked)
  show('import',!saved && !profile?.orders.length)
  show('repeat',!saved)
  show('saved',saved && !locked)
  show('identity',saved && !locked)
  show('platform',saved && !locked)
  show('payment',saved && !locked)
  show('reexport',!!profile?.identity)
  input('publicKey').value=profile?.publicKey||''
  text('partner',profile?.platform||'尚未设置')
  el('payments').replaceChildren()
  for(const [source,id] of profile?.payments||[]){
    const row=document.createElement('li')
    row.textContent=source+' → '+id
    el('payments').append(row)
  }
  show('registration',!profile?.identity)
  text('heading',saved?'解锁钱包':'保留此测试账户')
  text('hint',saved?'解锁最长五分钟。扩展进程结束时会提前锁定。':'至少 16 个字符。未保存的钥匙会随扩展进程关闭而丢失。')
  text('submit',saved?'解锁':'启用加密保存')
  input('confirm').required=!saved
  text('id',profile?.id||'')
  text('address',profile?.address||'')
  text('owner',profile?.identity||'')
  el('orders').replaceChildren()
  if(locked){
    clearFiles()
    form('registration').reset()
    form('transfer').reset()
    form('partnerForm').reset()
    clearDraft()
    el('receipt').replaceChildren()
    return
  }
  for(const r of profile.orders){
    const item=document.createElement('li')
    item.textContent=[r.role,r.frozen?'恢复只读':'',r.signed.join('、')||'未签字',r.order].filter(Boolean).join(' · ')
    el('orders').append(item)
  }
}
async function run(task:()=>Promise<string>){
  if(busy)return
  busy=true
  const buttons=Array.from(document.querySelectorAll('button'))
  buttons.forEach(b=>b.disabled=true)
  text('status','正在本机核对…')
  try {
    const message=await task()
    render(await send('status'))
    text('status',message)
  } catch {
    text('status','操作未完成。请核对测试口令、角色、文件及账户状态，不会自动重试。')
    try {render(await send('status'))} catch {render({saved:true,locked:true})}
  } finally {
    document.querySelectorAll<HTMLInputElement>('input[type=password]').forEach(i=>i.value='')
    busy=false
    buttons.forEach(b=>b.disabled=false)
  }
}
const refresh=()=>run(async()=>'')
el('refresh').onclick=refresh
el('lock').onclick=()=>run(async()=>{await send('lock');return '账户已锁定。'})
form('login').onsubmit=e=>{
  e.preventDefault()
  void run(async()=>{
    const password=input('password').value
    if(lastTemporary && input('confirm').value!==password)throw Error()
    await send(lastTemporary?'enable':'unlock',{password,expected:el('id').textContent})
    return '本机加密保存已启用。'
  })
}
form('recovery').onsubmit=e=>{
  e.preventDefault()
  void run(async()=>{
    const file=input('file').files?.[0]
    if(!file || file.size>maxArchive)throw Error()
    await send('restore',{blob:await file.text(),password:input('recoverPassword').value})
    form('recovery').reset()
    return '已恢复，请核对公钥指纹。备份中的订单只读。'
  })
}
el('backup').onclick=()=>run(async()=>{
  const {blob}=await send('backup')
  const a=file('xchain-test.xcw',blob,'备份')
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),5000)
  return '已请求保存，完成后请在下载目录核对文件。'
})
form('registration').onsubmit=e=>{
  e.preventDefault()
  void run(async()=>{
    const packet=await send('register',{source:input('source').value,delay:input('delay').valueAsNumber,
      expiry:input('expiry').valueAsNumber,passwords:['daily','spare','rekey'].map(id=>input(id).value)})
    exportRoles(packet)
    return '已签署登记资料，尚未入块。请下载下方四个文件并分开保管。'
  })
}
function exportRoles(packet:any){
  el('files').replaceChildren()
  const f=el('files')
  f.append(file('registration.json',JSON.stringify(packet.descriptor),'登记资料'))
  for(const [role,label] of [['daily','日常'],['spare','备用'],['recovery','找回']])
    f.append(file(role+'.xclb',hexToBytes(packet.backups[role]),label+'备份'))
}
el('reexport').onclick=()=>run(async()=>{
  exportRoles(await send('getIdentity'))
  return '已重新读取原加密包。'
})
form('partnerForm').onsubmit=e=>{
  e.preventDefault()
  void run(async()=>{
    await send('platform',{key:input('partnerKey').value,fingerprint:input('fingerprint').value})
    form('partnerForm').reset()
    return '新的平台收款公钥仅用于后续新订单。'
  })
}
function clearDraft(){
  draft=''
  show('draft',false)
  show('transfer',true)
  text('details','')
}
form('transfer').onsubmit=e=>{
  e.preventDefault()
  void run(async()=>{
    const q=await send('review',{quote:{previous:input('previous').value,index:input('index').valueAsNumber,
      value:input('value').valueAsNumber,expiry:input('payExpiry').valueAsNumber,recipient:input('recipient').value}})
    draft=q.id
    text('details',[
      '网络　xchain-local-v2','来源　'+q.source,'原金额　'+q.available,'收款　'+q.recipient,
      '转账　'+q.value,'手续费　'+q.fee,'原地址找零　'+q.change,'到期高度　'+q.expiry
    ].join('\n'))
    show('transfer',false)
    show('draft',true)
    return '请逐项核对，90 秒内有效。'
  })
}
el('cancelPayment').onclick=clearDraft
el('confirmPayment').onclick=()=>run(async()=>{
  const id=draft
  clearDraft()
  const receipt=await send('confirmPayment',{id})
  const a=file(receipt.id+'.hex',receipt.raw,'保存已签交易 '+receipt.id)
  el('receipt').replaceChildren(a)
  form('transfer').reset()
  return '已完成签字。请保存交易原文并单独核对入块情况，切勿重复签字。'
})
window.addEventListener('pagehide',clearFiles)
window.addEventListener('focus',()=>{if(until && Date.now()>=until)void refresh()})
setInterval(()=>{if(until && Date.now()>=until)void refresh()},1000)
setInterval(async()=>{
  if(busy)return
  try {
    const state=await send('status')
    if(!busy && (state.locked || lastTemporary!==!state.saved || state.profile?.id!==el('id').textContent)) render(state)
  } catch {if(!busy)render({saved:true,locked:true})}
},15000)
void refresh()
