// Invoke while the user gesture is still active. Only lack of the API
// permits a fallback. Never change destinations after a cancellation.
export function chooseBackup() {
  if (typeof window.showSaveFilePicker!=='function') return null
  return window.showSaveFilePicker({
    suggestedName:'xchain-pq-backup.json',
    types:[{description:'加密钱包备份',accept:{'application/json':['.json']}}]
  })
}

export async function writeBackup(handle,archive) {
  if (!handle || !/\.json$/i.test(handle.name) || /receipt/i.test(handle.name) ||
      (await handle.getFile()).size) throw Error('DESTINATION')
  const encoded=new TextEncoder().encode(JSON.stringify(archive))
  const writer=await handle.createWritable()
  try {
    if ((await handle.getFile()).size) throw Error('DESTINATION')
    await writer.write(encoded)
    await writer.close()
  } catch (error) {
    await writer.abort().catch(()=>{})
    throw error
  }
  const copy=await handle.getFile()
  if (copy.size!==encoded.length) throw Error('VERIFY')
  for (let off=0;off<copy.size;off+=65536) {
    const chunk=new Uint8Array(await copy.slice(off,off+65536).arrayBuffer())
    if (chunk.length!==Math.min(65536,copy.size-off) ||
        chunk.some((byte,i)=>byte!==encoded[off+i])) throw Error('VERIFY')
  }
}
