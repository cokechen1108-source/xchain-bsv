# xChain 本机双签测试钱包

本副本只用于 M2 隔离测试链 `xchain-pq-m1`。从归档分支的 `xchain/clients/build.mjs`、`wallet_qa.py` 和钱包签名确认流程选择性移植构建、独立浏览器配置和逐次确认方式。界面和请求校验已按本轮 SDK 改写。节点负责验签和记账，**不保管钱包私钥**。资金、密钥、签名、脚本和防堵预算均**需独立专家审查**。

## 离线使用

1. 把本轮压缩包解压到新目录。在单独的 Chrome 测试配置中打开 `chrome://extensions`，开启开发者模式，选择「加载已解压的扩展程序」，指向含 `manifest.json` 的目录。不要使用日常浏览器资料、真实资产或已有私钥。
2. 点击扩展图标，创建临时钱包，使用独立测试密码。点击「下载加密备份」，把备份和密码分开保管。备份只包含加密种子和解密参数。恢复须在空白测试配置中选择「从备份恢复」并核对收款地址。密码遗失无法恢复。
3. 从本地节点核对未花费输出，包括交易编号、从 0 开始的输出序号、金额和锁定地址。点「直接付款」，填入收款地址、金额与费率，核对后在扩展窗口点击确认。金额使用测试币最小单位，费率按每 1000 字节计算。此版本仅处理单输入，自动精算找零和手续费，拒绝自付。
4. **签后立即保存结果**。钱包页点「保存签署结果」下载 JSON，网页调用方须自行妥善保留返回值。完整交易在 `transaction.hex`，由调用方送往本地隔离节点的 `sendrawtransaction`，并用交易编号查验入池与入块。签署、提交、确认是三个步骤。钱包不读取节点凭据，也不直接联网查余额或广播。
5. 选择「存入双方共同地址」时，填写另一方单签地址，核对共同地址及双方成员。支取时，双方分别填入同一笔来源、费率和方式。放款须指定双方之一。平分先扣手续费，余下的单个最小单位归地址摘要排序在后的成员。第一位导出部分签名，第二位粘贴这份 JSON，钱包核验通过并取得本人同意后才合并。**若一方始终不签，资金可能永久锁定。**

钱包只在当前扩展配置中保存加密备份和已签来源标记。签出第一份部分签名也会标记该来源。再次请求同一交易编号和序号会收到 `ALREADY_SIGNED`，即使交易尚未广播。网页关闭、扩展锁定或结果丢失时，标记仍可能保留，钱包无签署历史可供补发。不要在未核对原记录和节点状态时重签。标记未写入备份，无法跨配置防重。扩展后台重启或解锁后五分钟内没有新授权会重新锁定，必要时手动点击「锁定」。

## 网页调用

仅允许 `http://127.0.0.1:39566` 和 `http://127.0.0.1:39567` 的顶层网页。来源由 Chrome 提供。将下例中的扩展 ID 替换为本机扩展页显示的 ID，在本机测试页的模块脚本中调用。

```js
const extensionId = '替换成本机扩展ID'
async function ask(op, fields = {}) {
  const reply = await chrome.runtime.sendMessage(extensionId, {
    ...fields, op, network: 'xchain-pq-m1', id: crypto.randomUUID()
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
node xchain/m2/wallet/build.mjs "$NODE_MODULES" "$SCRATCH/extension"
TMPDIR="$SCRATCH" XCHAIN_DEPS="$OPENSSL_PREFIX" python3 -B xchain/m2/wallet/browser_qa.py \
  --chrome "$CHROME_FOR_TESTING" --extension "$SCRATCH/extension" \
  --daemon "$M2_DAEMON" --scratch "$SCRATCH" --out "$SCRATCH/evidence"
```

`OPENSSL_PREFIX` 指向 OpenSSL 3.5 以上的安装前缀。脚本使用三个新建 Chrome 测试配置和独立 M2 节点。测试页由 Playwright 本机拦截提供，签名交互使用真实扩展窗口，交易走真实隔离节点 RPC。证据目录只含合成测试地址截图、结果与指纹。脚本生成的临时浏览器资料和节点数据留在临时目录，切勿随证据分发。
