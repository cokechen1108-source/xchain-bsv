// Offline build. Use the dependency directory explicitly, never the old wallet build.
import {createRequire} from 'node:module'
import {resolve, dirname, join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {readFileSync, writeFileSync, copyFileSync, mkdirSync} from 'node:fs'
const root = dirname(fileURLToPath(import.meta.url))
const [modules, destination, genesis, mode] = process.argv.slice(2)
if (!destination || !modules || !/^[a-f0-9]{64}$/.test(genesis) || !['mock','node'].includes(mode))
  throw Error('usage: node build.mjs NODE_MODULES EMPTY_OUTPUT GENESIS mock|node')
const require = createRequire(import.meta.url)
const path = resolve(modules)
for (const [pkg, expected] of Object.entries({'@noble/post-quantum':'0.8.1','@noble/hashes':'2.5.1',esbuild:'0.28.2'})) {
  if(JSON.parse(readFileSync(join(path,pkg,'package.json'),'utf8')).version !== expected) throw Error('dependency mismatch '+pkg)
}
const outdir = resolve(destination)
mkdirSync(outdir, {mode:0o700})
const src = join(root, 'xchain-wallet')
const origins = ['http://127.0.0.1:39466','http://127.0.0.1:39467']
const modeText = mode==='mock' ? '模拟后端' : '隔离节点'
const manifest = {
  manifest_version:3, name:'xChain · 本地测试钱包 · '+modeText, version:'0.2.0',
  description:'仅处理 xchain-local-v2 的临时测试订单，不接入已有钱包。',
  action:{default_title:'打开测试钱包'}, permissions:['storage'],
  background:{service_worker:'worker.js',type:'module'},
  externally_connectable:{matches:origins.map(v=>v+'/*')},
  content_security_policy:{extension_pages:"default-src 'self'; object-src 'none'; connect-src 'none'; base-uri 'none'"},
}
writeFileSync(join(outdir,'manifest.json'),JSON.stringify(manifest,null,2))
for (const file of ['popup.html','popup.css','wallet.html','wallet.css']) copyFileSync(join(src,file),join(outdir,file))
await require(join(path,'esbuild')).build({
  entryPoints:[join(src,'protocol/worker.ts'),join(src,'protocol/popup.ts'),join(src,'protocol/wallet.ts')],
  bundle:true, format:'esm', platform:'browser',target:'chrome120', nodePaths:[path],
  outdir, define:{GENESIS:JSON.stringify(genesis),ORIGINS:JSON.stringify(origins),MODE:JSON.stringify(modeText)}
})
await require(join(path,'esbuild')).build({
  entryPoints:[join(src,'protocol/offer.ts')],bundle:true,format:'esm',platform:'browser',
  target:'chrome120',nodePaths:[path],outfile:join(outdir,'verify.js'),
  define:{GENESIS:JSON.stringify(genesis)}
})
