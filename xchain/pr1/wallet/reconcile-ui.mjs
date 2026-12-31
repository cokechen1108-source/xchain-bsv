// Only shown inside the extension. A refresh queries status but never signs,
// imports, downloads or transmits a transaction.
const stageText={
  approved:'已保存同意内容，尚未开始签字。可以继续或取消。',
  signing:'开始签字后中断，未保存锁款原文，也没有对外交出。需再次确认原条件。',
  parent:'锁款原文已保存。继续只签原退款请求。',
  refundSigning:'锁款原文已保存，退款签字保存中断。只继续原退款请求。',
  offer:'退款请求已保存。可原样取回，等待卖家补签，切勿提交锁款。',
  sealed:'完整退款已保存。核账通过后可以取回原始订单包，自行确认是否提交。',
  importing:'导入时中断。请再次导入同一份完整订单包。',
  legacy:'旧标记缺少原文。请核对原资金或导入完整原单。仅查到资金可用不能证明从未签过。',
  pending:'上次看到锁款在等待区。请重新核账，不要重复发送。',
  confirmed:'锁款曾经上链。请核对最新确认数及交付窗口。',
  spent:'已核实原资金被另一笔交易确认花费，原中断订单已结束。'
}
const liveText={
  spent:'原资金已有确认花费，停止本单。',
  available:'原资金可用。', pending:'锁款在等待区，等待确认。', confirmed:'已查到锁款上链。',
  unknown:'未能确认去向。保留原设备，请核对原单或向卖家索取退款单。',
  offline:'查账程序暂不可用，请恢复本机连接后再核账。',
  legacy:'旧标记与原来源匹配，仍需完整订单包。'
}

export function installReconciliation({el,rpc,save,explain}) {
  function add(parent,tag,text) {
    const node=document.createElement(tag)
    if(text)node.textContent=text
    parent.append(node)
    return node
  }
  const section=add(el('dashboard'),'section')
  add(section,'h2','锁款中断核账')
  add(section,'p','先核对原始记录和本机链上、等待区状态。仅影响该笔资金，不自动广播。缺少原文时请从原设备找回，或向卖家索取完整退款单后走单独退款流程。')
  const button=(parent,title,fn)=>{
    const b=add(parent,'button',title)
    b.type='button'
    b.onclick=async()=>{
      b.disabled=true
      try {note.textContent='';await fn()}
      catch(error){note.textContent=explain(error)}
      finally {b.disabled=false}
    }
  }
  const note=add(section,'p')
  note.setAttribute('role','status')
  const height=add(add(section,'label','已花费时可填确认交易所在高度'),'input')
  height.type='number';height.min='1'
  const file=add(add(section,'label','导入完整原订单包，或另一笔已确认花费的签字原单'),'input')
  file.type='file';file.accept='.json'
  button(section,'核验原单',async()=>{
    const input=file.files[0]
    if(!input || input.size>65536)throw Error('ORDER')
    const result=await rpc({op:'pairImport',packet:JSON.parse(await input.text()),height:Number(height.value)})
    file.value=''
    note.textContent=result.stage==='spent'?stageText.spent:'完整包已核验并保存。没有签字或广播，请更新备份。'
    await refresh()
  })
  button(section,'重新核账',()=>refresh())
  const rows=add(section,'div')
  rows.id='pairAudit'
  let current=0
  async function refresh() {
    const seq=++current
    rows.replaceChildren()
    if(el('dashboard').hidden) {
      note.textContent=file.value=height.value=''
      return
    }
    const {items}=await rpc({op:'pairAudit'})
    if(seq!==current||el('dashboard').hidden)return
    if(!items.length)add(rows,'p','没有待核对的锁款。')
    for(const info of items) {
      const {source,stage,live}=info
      const row=add(rows,'div')
      add(row,'p',info.hash?'旧标记指纹 '+info.hash:'资金来源 '+source.txid+' #'+source.vout)
      if(info.seller)add(row,'p',info.network+' · '+info.origin+' · 金额均为最小单位。锁款 '+info.amount+
        '，手续费 '+info.fee+'。卖家 '+info.seller+'。退款给买家 '+info.address+'，手续费 '+
        info.refundFee+'，最早第 '+info.earliest+' 块可退。')
      add(row,'p',(stageText[stage]??'保留现场，请核账。')+' '+(liveText[live]??''))
      if(['confirmed','spent'].includes(stage))continue
      if(stage==='legacy') {
        button(row,'按上方转账表的来源编号、序号和金额核对旧标记',async()=>{
          const original={txid:el('txid').value,vout:Number(el('vout').value),value:Number(el('value').value)}
          const result=await rpc({op:'pairCheck',source,original})
          note.textContent=liveText[result.state]
        })
        continue
      }
      const check=()=>rpc({op:'pairCheck',source,height:Number(height.value)})
      // Passive startup and restore must not advance the just-verified backup.
      // Only the explicit check below appends a durable chain observation.
      button(row,'核对链上与等待区并保存结果',async()=>{
        const status=await check()
        note.textContent=liveText[status.state]
        await refresh()
      })
      if(stage==='approved')button(row,'取消这笔未开始签字的操作',async()=>{
        await rpc({op:'pairCancel',source})
        await refresh()
      })
      if(live!=='available')continue
      const label=add(row,'label')
      const ack=add(label,'input')
      ack.type='checkbox'
      label.append('我已核对以上说明和原条件。只继续原单，已保存的签字绝不重签。')
      button(row,'按原条件继续或取回原文',async()=>{
        if(!ack.checked)throw Error('INTERRUPTED')
        const result=await rpc({op:'pairContinue',source,acknowledged:true})
        save(result,result.refund?'xchain-sealed-pair':'xchain-refund-request')
        note.textContent=result.refund?'已取回原订单包。尚未广播。':'仅交出退款请求，请等卖家补签。'
        await refresh()
      })
    }
  }
  const update=()=>refresh().catch(error=>{note.textContent=explain(error)})
  new MutationObserver(update).observe(el('dashboard'),{attributes:true,attributeFilter:['hidden']})
  update()
}
