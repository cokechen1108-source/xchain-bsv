# 通用网页签字的共签订单

只用隔离测试币。资金、钥匙、签名、脚本及存储需独立专家审查。M2、M4 共用原有 `chrome.runtime.sendMessage(extensionId, request)`。只能从 `http://127.0.0.1:39566` 或 `http://127.0.0.1:39567` 顶层网页申请。应用不接收私钥、密码、独立回执或节点凭据。扩展不提供节点写接口。

每次都有 `id`（建议 `crypto.randomUUID()`）、`network`（与扩展一致）、`op`。所有新签字仅用第 1 版，可显式传 `version:1`。来源 `source` 只有 `txid,vout,address,value` 四个字段。每个付款、分账和锁款请求都由钱包核账、展示网络、来源网页、金额和收款方、费用与后果，确认时再次核账。签字窗口 90 秒有效。成功取 `result`，失败取 `code` 和可选的 `hint`。不允许猜测结果、自动重签或替用户确认。

| op | 其他请求字段 | 结果和用途 |
|---|---|---|
| `pair` | 买家单签 `source`、`seller,amount,rate,expectedHeight`，可选 `margin,pause` | 一次同意锁款和固定退款。首次只返回 `lockPlan,refundPlan,buyerRefundShare,pause`，交卖家 `prepare`。未交出锁款原文。重复相同内容只走取回步骤。|
| `sealRefund` | `response` 为卖家完整退款包，含 `plan,shares,transaction` | 用户确认是否把原文给网页。扩展验签并先保存退款，再返回 `transaction,lockShare,lockPlan,refund,pause`。仅在可信本机用 `relay lock` 原样广播。不得把整包交给卖家。|
| `cumulative` | 共签 `source`、`seller,amount,rate` | 买家确认严格递增的累计净额。新单调价时另附原锁款费率 `previousRate`，卖家当地费率也须匹配。返回 `plan,share,transaction:null,message`。卖家 `accept` 只存单，`checkout` 须先验证买家冻结确认，只补签双方一致的最高单。|
| `proportional` | 共签 `source`、`seller,sellerBps,rate` | 不设默认比例。先扣费用，卖家拿净额乘 `sellerBps` 除以 10000 后向下取整的金额，买家拿余额。比例是 1 至 9999 的整数。将冻结和签字一起保存，返回 `plan,share,transaction:null,message,frozen:true`。交给卖家本机控制台 `split` 核对并确认，同一笔交易签齐后才提交。|
| `freeze` | 卖家原件 `notice` | 核对后先保存冻结并关闭同单付款窗口。返回 `{message}`，如买家持有更高累计单则返回 `{message,higher}` 给卖家重新冻结。 |
| `refundRequest` | `lockId` | 买家弹窗确认后永久停止本单新付款及分账，返回申请 `{message}`，等待对方确认。 |
| `refundOnly` | 卖家仅退款原件 `notice` | 买家确认后保存并返回 `{message}` 供卖家核对。不会产生退款交易。 |
| `orderStatus` | `lockId` | 原网页查询本单状态、最高金额和下一步。遇到消息丢失立即在钱包内点暂停本单。 |
| `device` | `lockId` | 提供本代设备的订单证明 `{message}` 给卖家登记，不含备份凭证。 |
| `resumePayment`、`resumeSplit` | `lockId` | 用户再次核对后取回原最高付款或原分账，必要时仅补新设备消息。交接原分账会冻结本单。 |
| `closure` | `notice` 为卖家签发的 `lockId,claimId,proof` | 不签字。原网页转交或钱包内导入。核对固定签名域、网络、创世、卖家和原订单。只记停止结账标记，返回 `closed:true`，不证明上链。|
| `recover` | `step,source`，按下表补充查找条件 | 仅原网页与原账户可取回，每次弹窗确认。不能用查询修改原单。|

| step | 来源与条件 | 可取回的原文 |
|---|---|---|
| `pair` | 原买家单签来源 | 锁款尚未封存时仅取退款请求。中断后只续签已授权的退款。封存后才取整包。 |
| `sealed` | 共签输出 | 完整退款单。只在到期、锁款仍可用时交本机 `relay refund` 提交。 |
| `cumulative` | 共签输出及原 `amount` | 该累计金额的原买家半签。 |
| `proportional` | 共签输出及原 `sellerBps,rate` | 对应比例和费率的原买家半签。 |

示例只展示如何发起一次请求。取得返回值后核实当前阶段。勿自动连续调用，勿记录签字和交易原文到网页日志。

```js
async function askWallet(extensionId, network, op, fields) {
  const response = await chrome.runtime.sendMessage(extensionId, {
    ...fields, network, op, id: crypto.randomUUID()
  })
  if (!response?.ok) throw new Error(response?.hint || response?.code || 'UNAVAILABLE')
  return response.result
}
```

## 结账前和失联时

**已经签好并交出去的单据，钱包撤不回来。要全额退款，必须在卖家给收款单签字之前，让双方进入仅退款。**

卖家监控在截止前五块开始冻结。这个时间由双方共用的 `freeze-policy.json` 指定。没有提前冻结通知时，买家也会在这个窗口暂停签新单。卖家提前手动冻结、对方还没收到文件时，只有发件人能知道，另一端须在发现通信异常时手工暂停。丢件后只交接原消息。收到回复或结账通知不证明到账。未确认冻结不能补签，超过截止不能结账或重发。若没有已提交的冲突交易，买家等到期再提交完整退款单。已签交易无法撤回。

消息使用独立的订单签名用途，绑定网络、创世、双方、锁款、具体付款单和金额，回复还绑定原消息。请直接传递钱包给出的原件，不得用普通网页签名代替。换机不会远程销毁旧私钥，新设备须先向各卖家登记，旧设备必须停签。详见[卖家程序](../orders/README.md)。

## 金额与调整

- 1 币为 100,000,000 个最小单位。钱包采用本地配置。构建时 `XCHAIN_WALLET_MIN_RATE` 可调整，测试配置为每千字节 1000 个最小单位，非法设置阻止构建。网页每次须显式给出有效的整数费率，不得低于该配置。钱包页面初始值取该配置。卖家程序按 `--rate` 核对新单。SDK 的 `rate` 是调用方必须提供的配置，按实际签字体积乘费率再除以 1000 向上取整。
- 所有付款和找零至少 10。仅恰好付清可省找零，公开记录的数据输出仍为零。不得把差额并入费用。费用变化只影响新请求，不改旧原文。旧演示若仍使用每千字节 137 的显式低费率，会被默认配置拒绝。联调前应核对费率，不要靠重签修复。
- 退款从预计锁款高度加余量（默认 6）再加 37 开始。锁款实际高度为 H，最早退款高度为 F。锁款块算第 1 次确认，H+5 才可签付款或分账。链头达到 min(H+31,F−6) 停止新结账与重发，等待到期退款。交付暂停线默认 30 块。
- 确认分账后不改金额、比例、收款方或手续费。未改变的半签用原单取回。每份分账的附加确认都绑定精确比例和费率，即使取整后相同也不能挪用。旧半签无法从对方设备撤回。卖家若同意只等全退，按[控制台说明](../orders/README.md)确认 `refund-only`。关闭本次弹窗不会撤销旧付款单。
- 卖家签完后须立即把通知给买家，包括提交结果不明时。买家验到通知或查到已付款订单的锁款被占用就停止新签。买家未收到通知且本机池和链都不可见时无法判断远端已签，须暂停操作。卖家同一笔锁款只会封存一次。旧单与退款是否已上链以节点为准。
- `DENIED` 为本人拒绝，`CLOSED` 为弹窗失效，`INVALID` 为来源或请求无效，`VERSION` 为版本不符，`DUST` 为低于门槛，`FEE_RATE` 为缺少有效费率，`ORDER/REFUND/MISSING` 为订单、退款或原记录不符，`UNCONFIRMED/PAUSED` 为确认不足或时间不足，`SPENT/SETTLED` 为来源不可用或停止结账，`UNVERIFIED/INCOMPLETE` 为恢复受限，`ALREADY_SIGNED` 为已有签字。`FROZEN` 表示暂停付款和分账。若遇到 `INTERRUPTED`，允许加密备份，只在钱包中断核账栏核对并继续原单。切勿清除检查点。
