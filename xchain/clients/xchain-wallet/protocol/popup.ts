function rows(list: Row[], target = 'rows') {
  for (const [name, value] of list) {
    const dt = document.createElement('dt'),
      dd = document.createElement('dd')
    dt.textContent = name
    dd.textContent = value
    el(target).append(dt, dd)
  }
}

declare const MODE:string
type Row=[string,string]
const el=(id:string)=>document.getElementById(id)!
const id=location.hash.slice(1)
const send=(op:string)=>chrome.runtime.sendMessage({id,op})
const accept=el('approve') as HTMLButtonElement
const cancel=el('cancel') as HTMLButtonElement
el('mode').textContent=MODE
async function respond(op:string) {
  accept.disabled=cancel.disabled=true
  try { await send(op) } finally { window.close() }
}
cancel.onclick=()=>respond('cancel')
async function show() {
  const summary=await send('summary')
  if(!summary?.title) throw Error()
  el('title').textContent=summary.title
  el('note').textContent=summary.note
  rows(summary.rows)
  const frozen=el('rows').textContent
  accept.onclick=()=>respond(el('rows').textContent===frozen?'approve':'cancel')
  accept.disabled=false
}
show().catch(()=>{el('title').textContent='请求已失效，请关闭窗口'})
