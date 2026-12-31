# M4 本机测试钱包

默认在快测 A 网 `xchain-pq-fast-v4` 的独立 Chrome 测试配置中使用。封闭网需要[单独构建和核对创世身份](../../review3/wallet/README.md)。创建全新的测试钱包或恢复同网 M2 或 M4 的最新第 3 版完整**测试**备份。第 1 版仅含种子，缺少签字历史，扩展拒绝导入和解锁。密钥和防重签存储需独立专家审查。直付与公开记录共用同一地址，锁定时销毁两个签名器。不要导入真实密钥、使用真实资产或发送含隐私的公开正文。资金、密钥、签名、脚本和防堵预算均**需独立专家审查**。

仅两个指定本机顶层网页可请求共享地址、签署直付、发布记录或取回本来源的已签付款和指定信用记录，每次须在独立窗口人工确认。请核对来源网页、本人身份、原始交易号与序号、正文、收款方、费用及找零。身份签名会授权将正文写入公开记录，签署曝光声明也需自行核查依据。弹窗前和确认时，扩展通过[本机只读服务](../../pr1/wallet/README.md)独立核对来源金额、锁定脚本、确认数和花费状态。扩展无法证明声明内容属实。由调用端在可信隔离节点复核并广播。

弹窗请求最长 90 秒，解锁有效期 5 分钟，确认后重新计时。浏览器提前挂起工作线程也可能让请求失效。收到拒绝、超时、网络错误或结果不确定时，立即停止并核对节点和已有记录，不能自动重签付款。扩展仅保留一份加密种子，并逐笔加密保存签字记录，签署后应立即更新备份，另存独立回执。首次恢复需核对序号和完整历史指纹。共签订单可用[通用网页签字接口](../../review1/wallet/web-orders.md)或钱包内页发起。恢复同网络的[第 3 版完整备份](../../round3/wallet/README.md)后，付款与公开记录共用同一份防重签清单。未花费时可在钱包页「查看已签记录」取回原文。旧备份不含之后的签署记录，避免并用多个副本。

**共签订单**　已经签好并交出去的单据，钱包撤不回来。要全额退款，必须在卖家给收款单签字之前，让双方进入仅退款。 在[结账冻结、全额退款与换机](../../review1/wallet/web-orders.md)中，收到卖家冻结原件才可确认最高单。确认分账也会停止本单的新付款。卖家截止前五块自动发起冻结，未及时确认就停止结账。交接中断立即暂停本单，最终结果查链。

每次签字、冻结或切换退款状态后，保存新的加密备份，另存当次独立回执，旧备份作废。中断时也能备份。本人加密备份包含未封存的锁款原文，严禁把它交给对方或网页。核验并保存双方完整退款单后，才能另行导出订单包。恢复后先只读，核对回执、完整历史并停用旧机后再启用。缺原文的旧订单可另补已核验原包，缺件范围继续受限。详见[备份和换机](../../round6/backup.md)与[中断核账](../../review2/buyer/README.md)。

## 附录 A　接口

仅允许 `http://127.0.0.1:39566`、`http://127.0.0.1:39567`。网页通过 `chrome.runtime.sendMessage(extensionId, request)` 调用。每次传入全新 `id`，推荐使用 `crypto.randomUUID()`。所有请求均包含 `network` 与 `op`。网络须与扩展完全一致，快测填 `xchain-pq-fast-v4`，封闭网填 `xchain-pq-v4`。其他字段不得混入。

| 操作 | 额外字段 | 同意后的 result |
|---|---|---|
| `connect` | 无 | `{address}` |
| `pay` | `source, to, amount, rate` | `{plan, share, transaction}` |
| `record` | `source, record, rate` | `{transaction}`，内含签名信封与完整交易 |
| `recover` | `step, source` | `pay` 返回原 `{plan, share, transaction}`，`paid`、`deliver`、`honest`、`fraud` 返回原 `{transaction}` |

`source` 为单签来源的 `{txid,vout,address,value}`。金额用测试币最小单位，费率按每千字节计算。公开记录使用 `{namespace,type,ref,content}`。返回 `{ok:true,result}` 或 `{ok:false,code}`。禁止将钱包密码、备份或节点登录凭据传给网页。

申请取回时须使用原网页来源、原账户和原输入。`step` 依次对应直付、付款凭证、履约、好评或指控。请在钱包中明确同意取回原文。不得附带新费率、金额、收款人或正文。输入已花费、已被交易池占用或来源不匹配时停止，禁止自动重签。详见 [R8 恢复步骤](../README.md)。

共签订单也沿用本表的请求外层和错误返回格式，追加 `pair`、`sealRefund`、`cumulative`、`proportional`、`closure` 及订单 `recover`。详见[字段、费率配置与确认规则](../../review1/wallet/web-orders.md)。

## 附录 B　构建与离线测试

从仓库根目录运行。需要 Node 22 和 M2 固定版本依赖。构建直接读取 M2 钱包界面与样式、M2 和 M3 签名库，写入新的本机扩展目录并复制第三方许可证。通过 Chrome 开发者模式加载该目录。

```sh
set -eu
umask 077
: "${NODE_MODULES:?}"
LAB=$(mktemp -d)
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
node xchain/m4/wallet/build.mjs "$NODE_MODULES" "$LAB/extension"
NODE_PATH="$NODE_MODULES" "$NODE_MODULES/esbuild/bin/esbuild" xchain/m4/wallet/test_worker.mjs --platform=node --bundle --format=esm --log-level=error --outfile="$LAB/test_worker.mjs"
node "$LAB/test_worker.mjs" "$LAB/extension"
```

离线回归使用模拟浏览器事件及虚拟时钟、真实签名算法。它核对来源限制、重复签署、拒绝、超时、自动锁定、恢复和签名校验。浏览器真实弹窗和链上结果单独在 R8 联调中检查。
