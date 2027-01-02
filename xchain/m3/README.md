# XCAI 第 1 版 · 本机数据与信用记录

新交易使用版本 1，XCAI 六字段不变。抗量子签名带随机数，共签一方重签会改变交易号，Chronicle 对交易版本大于 1 的普通脚本防篡改检查更宽。父交易已上链并达到所需确认数后，才能签依赖该交易号的子交易或做不可逆交付。调用方应单独核对输入和业务引用的确认状态。断线只取已签原文，旧版本 2 交易也禁止重签。见[确认规则和历史恢复边界](../round6/sdk.md)。签名与交易可塑性需独立专家审查。

本文示例与 JS SDK 用本机快测 A 网 `xchain-pq-fast-v4`。Python 随 [M2 网络配置](../m2/pq_network.py)选链。不同网络须分别使用独立钱包和索引目录。所有发布只用新建的本机测试身份和测试币。**资金、密钥、签名、脚本和防堵预算均需独立专家审查。** 不接入公网，不使用真实资产。只发布允许公开的内容。敏感凭证只放摘要，公开摘要本身也可能被关联。

一般调用方可以自定命名空间、类型、正文结构和所引用的交易。无需注册，也无需改节点。命名空间不证明真实机构身份，调用方应认准发布者地址。同名记录可以追加，已有内容不能原地改写。区块被撤销时，相关记录也会从当前链的索引移除。

- [Python 外部调用样例](example.py)只依赖公开 SDK。调用人提供可信的本机节点目录、端口、单签来源和确认回调。SDK 支持同网络的第 1 版种子备份。带已签记录的第 3 版备份请用浏览器扩展恢复。
- [JS 调用方法](JS.md)包括恢复同一身份、发布、按身份查询和离线自测。
- [交易和信用声明](CREDIT.md)列出双方身份关联、承诺、付款、成交互评和退款纠纷的规则。互评无需交付声明，到期全退纠纷单列。声明的作者可以核实，内容的真实性需另行判断。
- [本地索引](INDEX.md)介绍同步、撤块、恢复和只读查询。

## Python 快速接入

在包含 `xchain/` 的目录使用 Python 3.9 或更新版本。需要带 ML-DSA-44 的 OpenSSL 3.5 以上。若系统默认库不满足要求，把 `XCHAIN_DEPS` 指向含 `lib/libcrypto.3.dylib` 或 `lib/libcrypto.so.3` 的本地前缀。独立地址由 M2 测试钱包生成。输入口令仅交给本机钱包，不写日志或参数。使用全新的 SQLite 文件，只向可信隔离节点发请求。

```python
from xchain.m3 import sdk, credit
from xchain.m3.example import publish_sample, read_after_confirmation

def publish_notice(folder, port, db, wallet, funding_txid, vout, confirm):
    # confirm 接收命名空间、正文、来源交易号和序号、手续费、找零。核对后明确返回 True 才广播。
    return publish_sample(folder, port, db, wallet, funding_txid, vout,
                          'example.publisher', '公开测试样例', 137, confirm)

def inspect_account(folder, port, db, address):
    # 付款和声明需已在有效链上确认。切换分支后也须先同步。
    return read_after_confirmation(folder, port, db, address, 'example.publisher')

def prepare_identity(source, profile_digest, rate):
    intent = credit.identity(profile_digest)
    return intent, sdk.quote_record(source, intent, rate)
```

通用调用使用 `sdk.Client(sdk.LocalNode(folder, port), db)`。已知来源通过 `client.source(address, txid, vout)` 读取。将下面四项的字典传入 `sdk.quote_record(source, record, rate)`，核对找零和费用。批准后调用 `client.publish(wallet, source, record, rate)`，成功返回包含交易号的结果。交易入池后仍需等矿工确认。若请求结果不确定，先核对本地节点，避免重复签署。用 `client.sync()` 更新，再用 `client.get(txid)` 和 `client.history(...)` 查收录结果。上下文管理器会关闭索引。只查询已同步的文件可用 `sdk.Client(None, db)`。

```python
record = dict(namespace='example.catalog', type='entry', ref='',
              content={'revision': 1, 'text': '自定义目录样例'})
```

## 附录 A　六项数据和字节编码

| 字段 | 定义 |
|---|---|
| `version` | 固定整数 1，由 SDK 填写 |
| `namespace` | 应用命名空间。首字符为小写英文字母，其余可用小写字母、数字、点、下划线和短横线，最多 64 个字符 |
| `type` | 记录类型，格式与命名空间相同 |
| `ref` | 空串或引用的交易号，后者用 64 位小写十六进制表示。通用命名空间的引用由应用解释 |
| `content` | 非空对象。可放正文或约定的摘要字段。键以英文字母开头，其余允许英文字母、数字、点、下划线和短横线，最长 64。值可为对象、列表、字符串或绝对值不超过 2⁵³−1 的整数。根深度为 0，最深 8 层，规范编码最多 8,192 字节 |
| `auth` | ML-DSA-44 的 `publicKey` 和 `signature`，分别为 1,312 和 2,420 字节的原始数据，编码成小写十六进制 |

规范 JSON 按 ASCII 键递归排序，UTF-8 无 BOM，无额外空白，非 ASCII 字符不转义。拒收重复字段、额外字段、非法代理字符、非规范数字和尾随数据。身份签名消息依次是当前网络名拼接 `/xcai/v1` 的 ASCII 字节（快测 A 为 `xchain-pq-fast-v4/xcai/v1`）、一个零字节、反序创世块哈希、反序来源交易号、来源输出序号的小端 32 位表示和前五项的规范 JSON。更换来源必须重新签字。

普通原生单签交易的第一项输出将找零还给发布者，第二项金额为零。数据脚本为 `00 6a 4d` 加两字节小端长度、ASCII 标记 `XCAI` 和六项规范 JSON。长度包括标记，最多 16,384 字节。没有到期高度或额外交易尾字段。交易级签名还覆盖金额、全部输出及原生网络域。索引验证签名并要求声明人与真实输入签署者一致。通用信封的格式和信用规则均属于应用层，未加入节点共识。

报价按完整签后字节数乘以费率再除以 1,000，向上取整。正文上限、标签约束和演示子协议均为本版 SDK 与索引规则。单独调用 `verify_record` 仅核对身份和来源，`verify_transaction` 另核对原生交易。收录状态以可信节点和当前有效链为准。

## 附录 B　复测

完整仓库内从根目录执行。独立 SDK 包只含调用代码、使用说明和必要依赖源码。以下验收脚本随完整补丁提供。需使用现有 Node 22 依赖目录，版本见 M2 SDK 清单，`DAEMON` 指向本分支正式构建的节点。验收自动创建临时隔离目录，真实使用本机回环节点、测试币和临时钱包。

```sh
set -eu
umask 077
: "${XCHAIN_DEPS:?}" "${DAEMON:?}" "${NODE_MODULES:?}"
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export XCHAIN_DEPS NODE_MODULES
LAB=$(mktemp -d)
export TMPDIR="$LAB"
python3 -B -m unittest -v xchain.m3.tests.test_envelope xchain.m3.tests.test_credit xchain.m3.tests.test_index xchain.m3.tests.test_compactsize
NODE_PATH="$NODE_MODULES" "$NODE_MODULES/esbuild/bin/esbuild" xchain/m3/tests/test_js.mjs --bundle --platform=node --format=esm --outfile="$LAB/check.mjs"
node "$LAB/check.mjs"
python3 -B -m xchain.m3.tests.acceptance --daemon "$DAEMON" --scratch "$LAB"
```

成功时末行报告 `complete`。对比两种同步路径时按规范 JSON 比较全部逻辑行，另核查常用查询。测试不比较 SQLite 页布局。每次临时密钥、交易号、链头和摘要都会变化。
