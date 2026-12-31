// Scoped adaptation of the archived local-only extension build.
import {createRequire} from 'node:module'
import {join, dirname, resolve} from 'node:path'
import {fileURLToPath} from 'node:url'
import {readFileSync, writeFileSync, mkdirSync, copyFileSync} from 'node:fs'

const src = dirname(fileURLToPath(import.meta.url))
const original = resolve(src, '../../m2/wallet')
import {buildNetwork,minimumRate} from '../../m2/wallet/build-network.mjs'
const [modules, destination, ...args] = process.argv.slice(2)
const {pin,label} = buildNetwork(args)
const floor = minimumRate()
if (!modules || !destination) throw Error('node build.mjs NODE_MODULES NEW_OUTPUT_DIRECTORY')
const root = resolve(modules), outdir = resolve(destination)
for (const [name, version] of Object.entries({
  '@noble/post-quantum':'0.8.1', '@noble/hashes':'2.5.1', esbuild:'0.28.2'
})) {
  const pkg = JSON.parse(readFileSync(join(root, name, 'package.json'), 'utf8'))
  if (pkg.version !== version) throw Error('Unexpected dependency version ' + name)
}
mkdirSync(outdir, {mode:0o700})
const origins = ['http://127.0.0.1:39566', 'http://127.0.0.1:39567']
const manifest = {
  manifest_version:3, version:'0.4.0', name:'xChain · '+label+' · R8 测试钱包',
  description:'仅供本机隔离链测试。直付和公开记录均需本人逐笔核对。',
  action:{default_title:'打开 xChain 测试钱包'},
  permissions:['storage','unlimitedStorage'], host_permissions:['http://127.0.0.1/*'], background:{service_worker:'worker.js',type:'module'},
  externally_connectable:{matches:['http://127.0.0.1/*']},
  content_security_policy:{extension_pages:"default-src 'self'; object-src 'none'; connect-src http://127.0.0.1:39568; base-uri 'none'; frame-ancestors 'none'"},
}
writeFileSync(join(outdir, 'manifest.json'), JSON.stringify(manifest,null,2))
for (const file of ['popup.html','wallet.html','style.css']) {
  const page=readFileSync(join(original,file),'utf8')
  writeFileSync(join(outdir,file),page.replace('本机测试链',label).replace('MINIMUM_RATE',floor))
}
for (const pkg of ['post-quantum','hashes'])
  copyFileSync(join(root,'@noble',pkg,'LICENSE'),join(outdir,'LICENSE-noble-'+pkg+'.txt'))
await createRequire(import.meta.url)(join(root,'esbuild')).build({
  entryPoints:[join(src,'worker.mjs'),join(original,'wallet.mjs'),join(src,'popup.mjs')],
  entryNames:'[name]', nodePaths:[root], outdir, bundle:true, platform:'browser', format:'esm', target:'chrome120',
  minifyWhitespace:true, legalComments:'inline', define:{WALLET_MIN_RATE:floor,XCHAIN_FIELD_PIN:pin,ORIGINS:JSON.stringify(origins)}
})
