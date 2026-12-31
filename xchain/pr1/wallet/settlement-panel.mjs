import {network} from '../../m2/sdk/sdk.mjs'

export function settlementPanel({rpc,save,el,explain}) {
  const root=el('settlement')
  const chosen=el('chosenOrder')
  async function refresh() {
    const previous=chosen.value
    const rows=await rpc({op:'orders'})
    chosen.replaceChildren(...rows.map(o=>new Option(o.lockId,o.lockId)))
    if(rows.some(o=>o.lockId===previous))chosen.value=previous
    async function show() {
      let o=rows[chosen.selectedIndex]
      if(o && o.state!=='unsealed'){
        const id=chosen.value
        try {
          o=await rpc({op:'orderStatus',lockId:id,network,id:crypto.randomUUID()})
        } catch {o.notice='无法核账，暂停交付并再次检查。'+o.notice}
        if(id!==chosen.value)return
      }
      el('orderState').textContent=o?'本机最高累计 '+o.highest+'。'+o.notice+(o.claimId?' 结账编号 '+o.claimId:''):'还没有锁款记录。'
    }
    chosen.onchange=show
    await show()
  }
  const result=el('controlResult')
  const run=fn=>async()=>{
    try{result.textContent='';await fn()}
    catch(e){result.textContent=explain(e)+' 请暂停交付，核对原消息和链上状态。'}
  }
  root.ontoggle=run(async()=>{if(root.open)await refresh()})
  el('updateOrders').onclick=run(refresh)
  async function process(op,notice) {
    const request={op,id:crypto.randomUUID(),network,...(notice?{notice}:{lockId:chosen.value})}
    const response=await rpc(['refundOnly','refundRequest','resumePayment','resumeSplit'].includes(op)?{op:'request',request}:request)
    if(response.message)save(response,'xchain-'+response.message.kind+'-'+response.message.lockId)
    await refresh()
    result.textContent=response.message?'请把保存的回复交给卖家并更新加密备份。回复不代表到账。':'已暂停，请找卖家核对原件。'
  }
  for(const [id,op] of [['haltOrder','pauseOrder'],['newDevice','device'],['askRefund','refundRequest'],['resumePayment','resumePayment'],['resumeSplit','resumeSplit']])
    el(id).onclick=run(()=>process(op))
  el('processControl').onclick=run(async()=>{
    const file=el('controlFile').files[0]
    if(!file || file.size>12000)throw Error('ORDER')
    const notice=JSON.parse(await file.text())
    if(notice.lockId!==chosen.value || !['freeze','refund-only'].includes(notice.kind))throw Error('ORDER')
    await process(notice.kind==='freeze'?'freeze':'refundOnly',notice)
  })
  el('takeRefund').onclick=async()=>{
    const out=el('refundResult')
    try {
      const file=el('originalRefund').files[0]
      if(!file || file.size>40000)throw Error('REFUND')
      const receipt=JSON.parse(await file.text())
      const {height,fee,net,txid}=await rpc({op:'inspectRefund',receipt})
      save(receipt,'xchain-original-refund-'+txid)
      out.textContent='已核实到期高度 '+height+'、退款净额 '+net+' 和手续费 '+fee+'。请交本机转发程序用 refund 提交原文件。还未到账。'
    } catch(e){
      out.textContent=e.message==='HEIGHT'?'尚未到退款高度。请到期再核账。':explain(e)
    }
  }
}
