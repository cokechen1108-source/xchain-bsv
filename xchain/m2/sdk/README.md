# xChain M2 本地签名 SDK

**第七轮 v4。** 只用同版节点和全新目录。地址前缀区分三种用途，不能区分新旧链。付款前另行核对网络名、创世指纹和收款人。旧链备份、已签交易和数据目录原样留存，禁止导入新链或重新广播。

示例与独立 JS SDK 默认使用本机快测 A 网 `xchain-pq-fast-v4`。只用全新测试密钥和测试币。资金、密钥、签名、脚本与防堵预算均**需独立专家审查**。

Python 在导入 [pq_network.py](../pq_network.py) 时选定网络，默认也是快测 A。`XCHAIN_BENCH8336=1` 只用于回环压测 B 网 `xchain-pq-load-v4`。封闭调难网 `xchain-pq-v4` 由现场人员按[联调手册](../../round3/field/README.md)设置已核实的 `XCHAIN_FIELD_GENESIS`。网络切换须另起进程，禁止混用测试目录、备份和签名。独立 JS SDK 默认快测 A。M2 和 M4 钱包将选择的网络及创世指纹固定在扩展中，详见[第三轮说明](../../review3/wallet/README.md)。

## 确认后再签后续交易

唯一例外是买家在同一次确认中签出锁款与预签退款。钱包须先封存锁款原文，再核验并持久保存双方签好的退款。完成前不得发出锁款，重试只用原文。卖家只收锁款计划和退款请求，不收锁款签字或原文。详见[共签订单与卖家后台](../../review1/orders/README.md)。**需独立专家审查。**

新交易使用版本 1。抗量子签名使用随机数，共签一方在确认前重签会改变交易号，Chronicle 还会放宽版本大于 1 的普通脚本防篡改检查。先从可信本机节点确认父交易已上链并达到业务所需确认数，再签引用它的子交易或做不可逆交付。交易池回执不算上链。离线签名接口不会替调用人查确认状态。旧版本 2 的已签交易只能核验并取回原文，不改版本、不换地址、不重新签字。详见[第六轮核对说明](../../round6/sdk.md)。

| 使用网络 | 单签开头 | 双签开头 |
|---|---|---|
| 封闭 | `xccl1:` | `xccl2:` |
| 快测 | `xcft1:` | `xcft2:` |
| 压测 | `xcld1:` | `xcld2:` |

新付款、签字及矿池入口拒绝其他网络及旧的 `xcpq1:`、`xcpq2:` 地址。矿池只接受本网络的单签地址。应由收款人用对应钱包重新提供完整地址，禁止手改前缀。签名与交易可塑性、资金需独立专家审查。

## 复测

Python 端用标准库通过 OpenSSL 3.5 以上的 libcrypto 调用 ML-DSA-44、AES-256-GCM。若系统库不满足要求，把 `XCHAIN_DEPS` 指到含 `lib/libcrypto.3.dylib` 或 `lib/libcrypto.so.3` 的安装前缀。JS 端依赖见本目录 `package.json`，在浏览器安全上下文或 Node 20.19 以上运行。esbuild 仅用于测试打包。

在本目录执行以下命令。已有依赖可将 `NODE_MODULES` 指向现有 `node_modules` 绝对路径，未设置时使用本目录的 `node_modules`。将 `SDK_SCRATCH` 指向本轮测试临时目录。

```sh
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
python3 -B check_interop.py --scratch "${SDK_SCRATCH:?请指定本轮测试临时目录}"
```

离线测试用两个实现分别生成临时钱包，双向恢复、验网页签名和验交易签名，核对 6 笔交易的完整字节、费用和交易 ID，并检查无效输入。测试进程只通过本地管道传递加密备份和临时口令，日志仅记录结果。节点接收与出块由上层集成测试另验。

从仓库根目录复测订单和分账。设置 `NODE_MODULES`，把 `S` 指向本轮独立的空目录。

```sh
python3 -B -m xchain.review1.orders.check_sdk
python3 -B -m xchain.m2.sdk.check_proportional
```

## 订单分账

两端均调用 `proportional(source, buyer, sellerBps, rate)`，Python 第三个参数名为 `seller_bps`。先用原订单核实共同锁款和买家地址，另一位持钥人收取卖家份额。调用人必须明确给出卖家占比，单位为万分之一，取值 1 到 9999 的整数。先按完整交易字节数扣费，卖家拿剩余金额乘以占比后向下取整的数额，买家拿其余全部金额，包含取整余数。一笔交易的第一笔输出给买家，第二笔给卖家。两笔都须至少 10 个最小单位。

双方各确认一次后，钱包分别对同一份计划调用 `signPlan`。每份分账签字包含 `publicKey`、`signature` 和 `approval`，交接和存档时都要保留。最后一项单独签认约定比例、费率、原生交易签字与交易摘要。两个比例即使取整成相同金额，开发包也拒绝挪用原确认。链上只验证原生交易签字，比例确认留在订单中。收齐双方签字再调用 `combine`，核验原文后才能发送。旧 `split` 是共同地址平分示例，订单分账没有默认比例。

开发包离线计算，不掌握订单是否已经结账。调用方须验证当前高度、确认数、订单状态与锁款是否仍可用，禁止重复结账。谈不拢时保留原退款单。已经签出的交易不可因费率调整而改写或重签。资金、钥匙、签名和脚本需独立专家审查。

## Python 直付示例

在仓库根目录运行。示例中的交易号只用于检验序列化。实际付款前，应用必须从可信节点复核未花费输出、金额和收款锁，并让用户明确核对金额、地址、找零与费率。

```python
from xchain.m2 import sdk

a, b = sdk.create_wallet(), sdk.create_wallet()
try:
    source = dict(txid="ab"*32, vout=1, value=100000, address=a.address)
    plan = sdk.payment(source, b.address, 50000, 137)
    costs = sdk.quote(plan)
    share = sdk.sign_plan(a, plan)
    raw = sdk.combine(plan, [share])
    assert raw["bytes"] == costs["bytes"] == 3885
    assert raw["fee"] == costs["fee"] == 533
finally:
    sdk.destroy_wallet(a)
    sdk.destroy_wallet(b)
```

## JS 共签示例

本 SDK 只接受本链单签与规范双签目标。两位公钥摘要必须互异、按升序编码。付款和最终组装均复核地址。SDK 是离线构造库，直接调用时仍需应用独立核对输入。浏览器扩展使用[钱包签署与恢复模块](../../pr1/wallet/README.md)完成查链与防重签。下方 SDK 备份接口处理第 1 版种子备份。带签署原文的第 3 版备份须由同网络的 M2 或 M4 扩展恢复，详见[第三轮钱包说明](../../round3/wallet/README.md)。

从同目录导入 `sdk.mjs`。演示合并时两把临时钥匙在同一进程，实际应由双方分别确认同一计划并各自签名。仅交换计划和签名。

```js
import * as sdk from './sdk.mjs'

const a = sdk.createWallet(), b = sdk.createWallet()
try {
  const address = sdk.jointAddress(a.address, b.address)
  const source = { txid: 'cd'.repeat(32), vout: 0, value: 50000, address }
  const plan = sdk.split(source, 137)
  const first = sdk.signPlan(a, plan)
  if (!sdk.verifyShare(plan, first)) throw new Error('第一份签名无效')
  const second = sdk.signPlan(b, plan)
  const raw = sdk.combine(plan, [first, second])
  if (raw.bytes !== 7625 || raw.fee !== 1045) throw new Error('报价不符')
} finally {
  sdk.destroyWallet(a)
  sdk.destroyWallet(b)
}
```

## 接口和边界

- JS 的 `backupWallet(wallet, password)`、`restoreWallet(backup, password)` 需 `await`，Python 的 `backup_wallet`、`restore_wallet` 为同步调用。口令至少 12 个字符，UTF-8 不超过 1024 字节。备份使用随机 16 字节盐、PBKDF2-HMAC-SHA256 600000 轮、随机 12 字节 IV、AES-256-GCM 和 16 字节标签。仅持久化加密备份，口令单独保管。销毁钱包会释放句柄、清理可写私钥缓冲，无法保证运行时的临时副本全部擦除。
- `members(address)` 校验前缀、长度、排序和校验码，返回一个或两个单签地址。`publicAddress(publicKey)` 从 1312 字节公钥生成单签地址，Python 名为 `public_address`。地址主体为本网络的单签前缀加一个摘要，或双签前缀加两个互异升序摘要。摘要为 SHA-256(01 字节拼接公钥) 的小写十六进制，主体后追加其 ASCII 字节的 SHA-256 前 8 个十六进制字符。`lockHex` 和 `lock_hex` 返回对应锁定脚本。
- `signMessage(wallet, origin, message)` 和 `verifyMessage(origin, message, proof)` 对应 Python 的 `sign_message`、`verify_message`。网页签名域与交易签名域分开。来源必须取自浏览器实际页面，使用规范小写 HTTPS 来源或本机 localhost、127.0.0.1 的 HTTP 来源，不带路径。消息为 1 至 16384 字节 UTF-8。调用方还要核对 `publicAddress(proof.publicKey)` 与预期地址相同，并自行生成和消费一次性挑战。
- 交易只接收普通 JSON。来源为单个未花费输出，交易号为显示顺序的小写十六进制，序号从 0 开始，金额用最小单位整数。调用方提供有效配置费率，单位为每 1000 字节的最小单位数，SDK 接受 1 至 100000000 的整数，非法费率报 `FEE_RATE`。手续费等于完整签字后的字节数乘费率再除以 1000，向上取整。没有隐含默认值。费率 1000 即每字节 1 个最小单位，节点接收和矿工打包仍受实际策略影响。
- `payment(source, to, amount, rate)` 支持支付至单签或双方地址，找零固定回付款地址。恰好付清金额和无找零交易费时省略找零。差额不够含找零交易费就拒绝。`release(source, to, rate)` 付给共签双方之一，`split(source, rate)` 扣费后对半分，余 1 单位时给排序靠后的地址。
- 所有收款和找零至少 10 个最小单位。金额为 1 到 9 时，计划和签字前检查报 `DUST`，请调整付款金额或选择其他来源。不会自动增加手续费。
- `refund(source, buyer, rate, expectedHeight, margin=6)` 仅向买家退回扣费后全部锁款。Python 参数名为 `expected_height`。计划固定版本 1、标记 `0xfffffffe` 和写入高度 `expectedHeight + margin + 36`。最早入块高度比写入值高 1。写入值须小于 500000000。调用方必须用原始订单核实买家身份和费率，双签地址本身无法区分买家、卖家。
- `cumulativeQuote(value, rate)` 对应 Python `cumulative_quote(value, rate)`。输入共同锁款金额和每千字节费率，返回有找零时卖家累计净额范围 `withChange`、无找零全额 `full` 和不可签间隙 `gap`。区间包含两端，没有对应金额时为 `null`。旧单还需高于上一笔累计金额并满足时间条件。金额与手续费均不自动调整。
- `refundWindow(plan, height, pause=30)` 对应 Python `refund_window`，返回 `earliest`、`remaining` 和 `paused`。先用实际入块高度核算，再按最新有效链高重算。低于暂停线停止新交付，已收单仍须及时结账。余量和暂停线是可配置试用值。
- `cumulative(source, seller, amount, rate)` 第一笔输出是卖家累计金额，找零只退给另一方。整笔付清时无找零。签字顺序和最高金额由应用层核对。SDK 无状态，不能代替卖家结账锁。
- `verifyTransaction(plan, shares, transaction)` 对应 Python `verify_transaction`，重建交易、核验双方签字、逐字节比对原文并检查交易号、费用和大小。原始预计高度和余量等业务字段仍需与双方约定核对。
- `quote(plan)` 完整复算输出和费用。`signPlan` 与 `verifyShare` 对应 Python 的 `sign_plan` 与 `verify_share`。签名包含 `{publicKey, signature}`，订单分账还须附上 `approval`，字段均为小写十六进制。`combine(plan, shares)` 复核签名和身份，按锁定脚本顺序的逆序组装，返回 `{hex, txid, bytes, fee}`，无自动广播。
- 单签锁长 37 字节，双方锁长 74 字节。双签中双方都签完整锁定脚本和同一笔交易，解锁区先放第二人的 3740 字节，再放第一人的 3740 字节。链上要求双方授权。放款对象和对半分规则由本 SDK 审核，双方若都同意可通过其他实现签出不同分配方案。缺少任何一份有效签名时资金继续锁定。

## 买卖双方的文件消息

M2 与 M3 共享 `orderMessage / order_message`、`verifyOrderMessage / verify_order_message`、`orderDigest / order_digest`。传入本地钱包、用途、原锁款输出、买家及卖家，额外参数按用途传金额、原单摘要、被回复消息的摘要和设备代次。只处理已核实的订单字段。付款和分账的原单摘要取 `[plan,share]`。不同用途、网络、创世、锁款、金额、原件或签署人不可替换。SDK 本身不存订单，不能用普通网页消息充当确认，也不能根据验签成功认定到账。持久化与顺序由[钱包](../../review1/wallet/web-orders.md)和[卖家程序](../../review1/orders/README.md)核对。互验用 `python3 -B -m xchain.m2.sdk.check_notices`，环境沿用钱包测试，另设空白 `LAB`。
