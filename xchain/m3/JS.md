# M3 JavaScript 本地测试 SDK

适合外部调用方试发自定义记录，按身份查询当前链上的声明与评价。SDK 自行构造交易并签名，只通过调用方提供的本机适配器与隔离节点交互。仅使用为本轮新建的隔离测试身份与测试币。需要跨进程保留身份和花费找零时，先通过 M2 测试钱包生成并妥善保管加密备份，再由此 SDK 恢复。仅用本版 `createWallet()` 创建的一次性身份无法恢复，进程退出后可能永久无法使用找零。

查询结果取决于本地索引的同步高度，发生分叉后需先同步再查询。签名可以核实谁发起了声明，无法判断陈述的内容是否属实。对欺诈行为的曝光属于发表者的指控。公开内容避免包含个人信息、口令或未授权材料，敏感凭证建议只记录摘要。资金、密钥、签名、脚本和防堵预算均**需独立专家审查**。

## 附录 A　创建自定义记录与发布

示例模块放在 `xchain/m3/` 下时使用以下相对导入。调用方提供可信的本机 `rpc(method, ...params)` 和获得隔离测试币来源的函数 `fund(address)`。后者应返回该地址上已确认的一个未花费输出，包含 `txid`、`vout`、`value` 和 `address`，金额单位为测试币最小单位。费用按实际签后字节数向上取整，费率单位为每千字节的最小单位数。

传入从本机读取的 M2 加密备份对象 `backup`、由本人在可信本地界面输入的 `password` 和事先独立核对的 `expectedAddress`。不向网页、节点、命令行参数或日志传递口令或备份。恢复过程使用 Web Crypto 校验加密数据，校验失败即中止。在下次运行时使用同一备份及口令，可继续用同一身份签署。应保留原有备份，本模块不提供明文私钥或新备份导出。

```js
import * as xcai from './sdk.mjs'

export async function demo(rpc, fund, approve, backup, password, expectedAddress) {
  const wallet = await xcai.restoreWallet(backup, password)
  try {
    if (wallet.address !== expectedAddress) throw Error('备份与预期身份不符')
    const source = await fund(wallet.address)
    const record = {
      namespace: 'example.catalog', type: 'notice', ref: '',
      content: { text: '测试目录更新', revision: 1 }
    }
    const rate = 137
    const price = xcai.quote(source, record, rate)
    if (!await approve({ source, record, price })) return
    const tx = await xcai.publish(rpc, wallet, source, record, rate)
    if (!xcai.verifyTransaction(source, tx.hex, tx.envelope, rate)) throw Error('交易核验失败')
    return { txid: tx.txid, bytes: tx.bytes, fee: tx.fee }
  } finally {
    xcai.destroyWallet(wallet)
  }
}
```

- `quote` 返回 `bytes, fee, rate, change`。`buildRecord(wallet, source, record, rate)` 在本地签字，返回 `hex, txid, bytes, fee, envelope`，不会广播。
- `publish` 在签署前核对网络、创世块、输入脚本与金额，只向节点提交一次。请勿对同一来源重复调用。节点返回交易编号后仍需等待确认并重新同步索引。
- `verifyRecord(source, envelope)` 核实作者身份及来源交易编号和输出序号，身份签名不单独绑定金额。`decodeRecord(source, scriptHex)` 从完整零金额数据输出脚本中恢复信封并验签。`verifyTransaction` 还核对完整交易格式、来源金额、作者找零、签名及字节费用。三者均不证明区块收录。
- `ref` 为空串或被引用交易的 64 位小写十六进制编号。正文为非空对象，按规范 JSON 编码最多 8192 字节。可包含嵌套对象、数组、字符串和安全整数。使用摘要可约定 `content: { sha256: digestHex }`。示范子协议的记录格式见 [信用规则](CREDIT.md)。

## 附录 B　按身份查询

Node 调用方可注入已有的本地查询函数。以下示例在仓库根目录运行，`XCAI_DB` 指向已同步的本机隔离索引。子进程仅获得查询参数和索引路径，不传递签名器。历史按链上顺序排列，包括本人发起及经验证与其相关的记录。

```js
import { execFileSync } from 'node:child_process'
import { history } from './sdk.mjs'

function query(filters) {
  return JSON.parse(execFileSync('python3', ['-B', '-m', 'xchain.m3.query', process.env.XCAI_DB], {
    input: JSON.stringify(filters), encoding: 'utf8', maxBuffer: 16 * 1024 * 1024
  }))
}
export async function review(address) {
  const filter = { address, namespace: 'xchain.credit' }
  return {
    timeline: await history(query, filter),
    identity: await history(query, { ...filter, kind: 'identity' }),
    honest: (await history(query, { ...filter, kind: 'honest' }))
      .filter(item => item.details.subject === address),
    allegations: (await history(query, { ...filter, kind: 'fraud' }))
      .filter(item => item.details.subject === address)
  }
}
```

`history(query, filters)` 支持可选的 `address`、`namespace`、`kind` 和 `ref`。本示例使用单次读取和 16 MiB 结果缓冲区，不适合无限增长的历史查询。子协议核验与重组由本机索引器负责。

## 附录 C　离线复测

在仓库根目录运行。需 Node 22、M2 的 `@noble/post-quantum`、`@noble/hashes` 和 `esbuild`。将 `NODE_MODULES` 指向已有依赖目录，`SCRATCH` 指向独立临时输出目录。

```sh
set -eu
umask 077
NODE_PATH="$NODE_MODULES" "$NODE_MODULES/esbuild/bin/esbuild" xchain/m3/tests/test_js.mjs \
  --bundle --platform=node --format=esm --log-level=error "--outfile=$SCRATCH/test_js.mjs"
node "$SCRATCH/test_js.mjs"
```

自测覆盖正文上限、签名、非规范编码与拒绝无效输入，使用模拟节点检查广播前后的处理。还会从同一测试身份的两份独立加密备份分别恢复，核实身份一致、可继续签署上笔找零，检查错误口令、密文改动、网络版本不符、销毁后签署均被拒绝。实际节点与 Python 的互操作由独立集成测试检查。
