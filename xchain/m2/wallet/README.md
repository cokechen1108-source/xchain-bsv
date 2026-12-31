# xChain 本机双签测试钱包

**第七轮 v4。** 只用同版节点和全新目录。地址前缀区分三种用途，不能区分新旧链。付款前另行核对网络名、创世指纹和收款人。旧链备份、已签交易和数据目录原样留存，禁止导入新链或重新广播。

本副本默认使用快测 A 网 `xchain-pq-fast-v4`。封闭网需要[单独构建和核对创世身份](../../review3/wallet/README.md)。从归档分支的 `xchain/clients/build.mjs`、`wallet_qa.py` 和钱包签名确认流程选择性移植构建、独立浏览器配置和逐次确认方式。界面和请求校验已按本轮 SDK 改写。节点负责验签和记账，**不保管钱包私钥**。资金、密钥、签名、脚本和防堵预算均**需独立专家审查**。

## 确认与地址

快测扩展只接受 `xcft1:`、`xcft2:`，封闭网扩展只接受 `xccl1:`、`xccl2:`。旧开头和其他网络地址不能用于新交易。新交易一律使用版本 1。抗量子签名有随机数，任一共签人在上链前重签会改变交易号，Chronicle 对版本高于 1 的普通脚本防篡改检查更宽。必须等父交易上链且满足所需确认数，才可签依赖它的子交易或做不可逆交付。断线取回的旧版本 2 已签交易须保留原文，禁止重签。见[三网地址与恢复范围](../../round6/sdk.md)。资金、签名与交易可塑性需独立专家审查。

## 隔离环境使用

1. 按下方命令从本分支源码构建扩展，使用全新目录。在单独的 Chrome 测试配置中打开 `chrome://extensions`，开启开发者模式，选择「加载已解压的扩展程序」，指向含 `manifest.json` 的目录。不要使用日常浏览器资料、真实资产或已有私钥。
2. 点击扩展图标，创建临时钱包，使用独立测试密码。点击「下载加密备份」，把备份和密码分开保管。每次签署后更新备份。恢复须在空白测试配置中选择「从备份恢复」并核对收款地址。新建钱包从零笔开始使用带认证记录头的第 3 版备份。第 1 版仅含种子，无法恢复签字历史，扩展拒绝导入和解锁。密钥和防重签存储需独立专家审查。密码遗失无法恢复。
3. 从本地节点核对未花费输出，包括交易编号、从 0 开始的输出序号、金额和锁定地址。点「直接付款」，填入收款地址、金额与费率，核对后在扩展窗口点击确认。金额使用测试币最小单位，费率按每 1000 字节计算。此版本仅处理单输入，自动精算找零和手续费，拒绝自付。
4. **签后立即保存结果并更新加密备份**。钱包页点「保存签署结果」下载 JSON。完整交易在 `transaction.hex`，由调用方送往本地隔离节点的 `sendrawtransaction`，并用交易编号查验入池与入块。签署、提交、确认是三个步骤。扩展只向[本机只读服务](../../pr1/wallet/README.md)查询指定来源，不读取节点凭据，也不广播。服务未启动时拒绝签署。
5. 选择「存入双方共同地址」时，填写另一方单签地址，核对共同地址及双方成员。支取时，双方分别填入同一笔来源、费率和方式。放款须指定双方之一。平分先扣手续费，余下的单个最小单位归地址摘要排序在后的成员。第一位导出部分签名，第二位粘贴这份 JSON，钱包核验通过并取得本人同意后才合并。**若一方始终不签，资金可能永久锁定。**

付款、放款或平分前，钱包独立向本机节点核对金额、锁定脚本、确认数与花费状态。只接受本链单签地址或摘要严格升序且互异的双签地址。种子只保存一份，每笔签署结果独立加密，写入成功后才会返回。最新完整备份使用第 3 版格式，参见[备份与恢复说明](../../round3/wallet/README.md)。首次半签也占用该来源。再次请求同一来源会收到 `ALREADY_SIGNED`。传输中断后可在「查看已签记录」中选中来源，点击「核账并保存原文」。来源仍可花费时，钱包返回原半签或完整交易，交由第二位签署或手工核对并重播。已入池、已花费或无法查询时停止。下载的签署结果可以直接用于后续交易，请妥善保管。

**共签订单**　已经签好并交出去的单据，钱包撤不回来。要全额退款，必须在卖家给收款单签字之前，让双方进入仅退款。 在[结账冻结、全额退款与换机](../../review1/wallet/web-orders.md)中，收到卖家冻结原件才可确认最高单。确认分账也会停止本单的新付款。卖家截止前五块自动发起冻结，未及时确认就停止结账。交接中断立即暂停本单，最终结果查链。

每次签字、冻结或切换退款状态后，保存新的加密备份，另存当次独立回执，旧备份作废。中断时也能备份。本人加密备份包含未封存的锁款原文，严禁把它交给对方或网页。核验并保存双方完整退款单后，才能另行导出订单包。恢复后先只读，核对回执、完整历史并停用旧机后再启用。缺原文的旧订单可另补已核验原包，缺件范围继续受限。详见[备份和换机](../../round6/backup.md)与[中断核账](../../review2/buyer/README.md)。

完整备份在空白环境恢复时默认为只读，须核对独立保存的序号和历史指纹并人工确认后才可签字。详见[备份回退防护](../../round6/backup.md)。旧备份不含之后签出的记录。节点可查已花费和池内占用，无法发现仅存在于其他离线副本的签名。请只使用一个活跃副本和最新备份。扩展后台重启或解锁后五分钟内没有新授权会重新锁定，必要时手动点击「锁定」。

## 网页调用

仅允许 `http://127.0.0.1:39566` 和 `http://127.0.0.1:39567` 的顶层网页。来源由 Chrome 提供。将下例中的扩展 ID 替换为本机扩展页显示的 ID，在本机测试页的模块脚本中调用。

```js
const extensionId = '替换成本机扩展ID'
async function ask(op, fields = {}) {
  const reply = await chrome.runtime.sendMessage(extensionId, {
    ...fields, op, network: 'xchain-pq-fast-v4', id: crypto.randomUUID()
  })
  if (!reply?.ok) throw Error(reply?.code || '未获得钱包授权')
  return reply.result
}
const {address} = await ask('connect')
const message = '测试签名 ' + crypto.randomUUID()
const proof = await ask('signMessage', {message})
const {verified} = await ask('verifyMessage', {message, proof})
```

获取地址和签署均逐次弹出本人确认窗口，一次只受理一个请求，90 秒失效。验证消息只使用公钥，无需解锁。消息签名绑定来源、网络和原文。业务调用方还应核对 `publicAddress(proof.publicKey) === address`，并检查自己的随机挑战没有被用过。网页无法调用备份、解锁和密钥管理。

- `ask('pay', {source, to, amount, rate})` 的 `source` 为 `{txid, vout, value, address}`。收款方可为单签地址，也可为包含付款人在内的共同地址。
- `ask('split', {source, rate})` 或 `ask('release', {source, rate, to})` 的来源为共同地址。第一位得到 `{share, plan, transaction:null}`，第二位在完全相同的请求中增加字段 `share`，完成后返回 `{share, plan, transaction}`。
- 收到 `DENIED`、`CLOSED`、`LOCKED`、`BUSY`、`INVALID` 或通信中断时停止，先核对本地状态，切勿自动重复请求。

## 离线构建与复测

从仓库根目录执行。预装 Node.js 22、Python 3.9 以上、Playwright 和 Chrome for Testing。指定已有的 `node_modules`，内含 `esbuild@0.28.2`、`@noble/post-quantum@0.8.1` 和 `@noble/hashes@2.5.1`。构建会复制后两者的 MIT 许可证。所有路径均为临时测试专用路径，扩展和证据目录必须尚不存在。

```sh
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
node xchain/m2/wallet/build.mjs "$NODE_MODULES" "$SCRATCH/extension"
TMPDIR="$SCRATCH" XCHAIN_DEPS="$OPENSSL_PREFIX" python3 -B xchain/m2/wallet/browser_qa.py \
  --chrome "$CHROME_FOR_TESTING" --extension "$SCRATCH/extension" \
  --daemon "$M2_DAEMON" --scratch "$SCRATCH" --out "$SCRATCH/evidence"
```

`OPENSSL_PREFIX` 指向 OpenSSL 3.5 以上的安装前缀。脚本使用五个新建 Chrome 测试配置和独立节点，自动启动本机只读服务。测试页由 Playwright 本机拦截提供，签名交互使用真实扩展窗口，交易走真实隔离节点 RPC。证据目录只含合成测试地址截图、结果与指纹。脚本生成的临时浏览器资料和节点数据留在临时目录，切勿随证据分发。
